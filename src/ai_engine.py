"""FreshGuard AI Engine — multi-fruit 3-class classification, shelf-life estimation, risk scoring,
per-node clean-air baseline calibration, and isolated per-specimen trend & transit tracking.

Model bundle (models/model.joblib):
- v3.0.0 multi-fruit bundle:
  - 'classifier': multi-fruit classifier (FRESH / RIPENING / SPOILED) on FEATURES_V3
  - 'regressor': multi-fruit shelf-life regressor (remaining days) on FEATURES_V3
  - 'features': FEATURES_V3
  - 'legacy_classifier' / 'legacy_regressor': 3-feature banana fallback for legacy callers
- v2.0.0 legacy bundle:
  - 'classifier' & 'regressor' on STANDARD_FEATURES
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.produce_profiles import (
    DEFAULT_FRUIT,
    SUPPORTED_FRUITS,
    ProduceProfile,
    get_profile,
    normalize_fruit_type,
    thermal_decay_multiplier,
)

logger = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
PRIMARY_MODEL_PATH = MODELS_DIR / "model.joblib"
SECONDARY_MODEL_PATH = MODELS_DIR / "model.pkl"
CALIBRATIONS_PATH = MODELS_DIR / "calibrations.json"

STANDARD_FEATURES = ["gas_raw", "temperature_c", "humidity_percent"]
FEATURES_V3 = [
    "gas_mq3_norm",
    "gas_mq135_norm",
    "gas_cross_ratio",
    "temperature_c",
    "humidity_percent",
    "cumulative_bruise_load",
    "fruit_code",
]

DEFAULT_BASELINE_MQ3 = 470.0
DEFAULT_BASELINE_MQ135 = 450.0

LABELS = ["FRESH", "RIPENING", "SPOILED"]

RISK_LEVELS = [
    (0, 25, "LOW", "🟢"),
    (25, 55, "MEDIUM", "🟡"),
    (55, 80, "HIGH", "🟠"),
    (80, 101, "CRITICAL", "🔴"),
]

_CACHED_BUNDLE: Any = None
_CACHED_MTIME: float = 0.0
_CACHED_PATH: Optional[Path] = None
_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# Per-node clean-air baseline calibration & fruit assignment store
# ---------------------------------------------------------------------------
_CALIBRATIONS: Dict[str, Dict[str, Any]] = {}
_CALIBRATIONS_LOADED = False


def _load_calibrations_from_disk() -> None:
    global _CALIBRATIONS_LOADED
    if _CALIBRATIONS_LOADED:
        return
    _CALIBRATIONS_LOADED = True
    if CALIBRATIONS_PATH.is_file():
        try:
            data = json.loads(CALIBRATIONS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _CALIBRATIONS.update(data)
        except Exception as exc:
            logger.warning("Could not read calibrations.json: %s", exc)


def _save_calibrations_to_disk() -> None:
    try:
        CALIBRATIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
        CALIBRATIONS_PATH.write_text(json.dumps(_CALIBRATIONS, indent=2), encoding="utf-8")
    except Exception as exc:
        logger.warning("Could not persist calibrations.json: %s", exc)


def set_node_calibration(
    node_key: str,
    baseline_mq3: Optional[float] = None,
    baseline_mq135: Optional[float] = None,
    fruit_type: Optional[str] = None,
    offset_mq3: Optional[float] = None,
    persist: bool = True,
) -> Dict[str, Any]:
    """Store clean-air baseline ADC values and/or assigned fruit_type for a node/specimen."""
    with _LOCK:
        _load_calibrations_from_disk()
        existing = dict(_CALIBRATIONS.get(node_key, {}))
        if baseline_mq3 is not None and baseline_mq3 > 10:
            existing["baseline_mq3"] = round(float(baseline_mq3), 2)
        if baseline_mq135 is not None and baseline_mq135 > 10:
            existing["baseline_mq135"] = round(float(baseline_mq135), 2)
        if offset_mq3 is not None:
            existing["offset_mq3"] = round(float(offset_mq3), 2)
        if fruit_type is not None:
            existing["fruit_type"] = normalize_fruit_type(fruit_type)
        existing["updated_at"] = datetime.now().isoformat()
        _CALIBRATIONS[node_key] = existing
        if persist:
            _save_calibrations_to_disk()
        return dict(existing)


def get_node_calibration(node_key: Optional[str], fallback_key: Optional[str] = None) -> Dict[str, Any]:
    """Retrieve stored calibration for a node_id or specimen_id."""
    with _LOCK:
        _load_calibrations_from_disk()
        for key in (node_key, fallback_key):
            if key and key in _CALIBRATIONS:
                return dict(_CALIBRATIONS[key])
        return {}


def list_calibrations() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        _load_calibrations_from_disk()
        return {k: dict(v) for k, v in _CALIBRATIONS.items()}


def clear_calibrations(node_key: Optional[str] = None, persist: bool = True) -> None:
    with _LOCK:
        _load_calibrations_from_disk()
        if node_key is None:
            _CALIBRATIONS.clear()
        else:
            _CALIBRATIONS.pop(node_key, None)
        if persist:
            _save_calibrations_to_disk()


# ---------------------------------------------------------------------------
# Trend tracker — sliding window for real-time analysis
# ---------------------------------------------------------------------------
class TrendTracker:
    """Maintains a sliding window of recent sensor readings for trend analysis."""

    def __init__(self, window_size: int = 60) -> None:
        self.window_size = window_size
        self.readings: Deque[Dict[str, Any]] = deque(maxlen=window_size)

    def add(self, reading: Dict[str, Any]) -> None:
        self.readings.append({
            "gas_raw": float(reading["gas_raw"]),
            "gas_mq135": float(reading.get("gas_mq135") or reading["gas_raw"]),
            "temperature_c": float(reading["temperature_c"]),
            "humidity_percent": float(reading["humidity_percent"]),
            "timestamp": reading.get("timestamp", time.time()),
        })

    def get_trend(self) -> Dict[str, Any]:
        """Compute trend statistics over the sliding window."""
        if len(self.readings) < 2:
            last = self.readings[-1] if self.readings else None
            return {
                "samples": len(self.readings),
                "gas_trend": "INSUFFICIENT_DATA",
                "gas_rate": 0.0,
                "gas_avg": last["gas_raw"] if last else 0,
                "gas_min": last["gas_raw"] if last else 0,
                "gas_max": last["gas_raw"] if last else 0,
                "temp_avg": last["temperature_c"] if last else 0,
                "humidity_avg": last["humidity_percent"] if last else 0,
                "deterioration_speed": "UNKNOWN",
            }

        gas_values = [r["gas_raw"] for r in self.readings]
        temps = [r["temperature_c"] for r in self.readings]
        humidities = [r["humidity_percent"] for r in self.readings]

        n = len(gas_values)
        gas_arr = np.array(gas_values, dtype=float)
        x = np.arange(n, dtype=float)
        slope = np.polyfit(x, gas_arr, 1)[0] if n >= 2 else 0.0
        gas_rate = slope

        if abs(slope) < 2.0:
            gas_trend = "STABLE"
        elif slope > 0:
            gas_trend = "RISING" if slope < 15 else "RISING_FAST"
        else:
            gas_trend = "FALLING" if slope > -15 else "FALLING_FAST"

        recent_half = gas_arr[n // 2:]
        early_half = gas_arr[: n // 2]
        accel = float(recent_half.mean() - early_half.mean()) if len(early_half) > 0 else 0.0

        if accel > 100:
            deterioration = "ACCELERATING"
        elif accel > 30:
            deterioration = "MODERATE"
        elif accel > 5:
            deterioration = "SLOW"
        elif abs(accel) <= 5:
            deterioration = "STABLE"
        else:
            deterioration = "IMPROVING"

        return {
            "samples": n,
            "gas_trend": gas_trend,
            "gas_rate": round(float(gas_rate), 2),
            "gas_avg": round(float(gas_arr.mean()), 1),
            "gas_min": int(gas_arr.min()),
            "gas_max": int(gas_arr.max()),
            "gas_std": round(float(gas_arr.std()), 1),
            "temp_avg": round(float(np.mean(temps)), 1),
            "temp_min": round(float(np.min(temps)), 1),
            "temp_max": round(float(np.max(temps)), 1),
            "humidity_avg": round(float(np.mean(humidities)), 1),
            "deterioration_speed": deterioration,
        }


# ---------------------------------------------------------------------------
# Transit tracker — MPU-6050 physical handling, shock, tilt, and road stress
# ---------------------------------------------------------------------------
class TransitTracker:
    """Tracks physical transit telemetry: shocks, drops, orientation, vibrations, and handling stress."""

    def __init__(self, window_size: int = 60, severe_drop_g: float = 2.5, shock_sensitivity: float = 1.0) -> None:
        self.window_size = window_size
        self.severe_drop_g = severe_drop_g
        self.shock_sensitivity = shock_sensitivity
        self.readings: Deque[Dict[str, Any]] = deque(maxlen=window_size)
        self.peak_shock_g: float = 1.0
        self.severe_drop_count: int = 0
        self.mild_bump_count: int = 0
        self.tilt_violation_count: int = 0
        self.incident_log: Deque[Dict[str, Any]] = deque(maxlen=20)
        self._last_incident_time: float = 0.0

    def configure_profile(self, profile: ProduceProfile) -> None:
        self.severe_drop_g = profile.severe_drop_g
        self.shock_sensitivity = profile.shock_sensitivity

    def add(self, reading: Dict[str, Any]) -> None:
        raw_ts = reading.get("timestamp", time.time())
        if isinstance(raw_ts, (int, float)):
            ts_str = time.strftime("%H:%M:%S", time.localtime(raw_ts))
            now_sec = float(raw_ts)
        else:
            ts_str = str(raw_ts).split()[-1] if " " in str(raw_ts) else str(raw_ts)
            now_sec = time.time()

        ax = float(reading.get("accel_x", 0.0))
        ay = float(reading.get("accel_y", 0.0))
        az = float(reading.get("accel_z", 1.0))

        if "shock_g" in reading and float(reading["shock_g"]) > 0:
            shock = float(reading["shock_g"])
        else:
            shock = float(np.sqrt(ax * ax + ay * ay + az * az))
        if not np.isfinite(shock) or shock <= 0:
            shock = 1.0

        if "pitch_deg" in reading:
            pitch = float(reading["pitch_deg"])
        else:
            pitch = float(np.degrees(np.arctan2(-ax, np.sqrt(ay * ay + az * az))))

        if "roll_deg" in reading:
            roll = float(reading["roll_deg"])
        else:
            roll = float(np.degrees(np.arctan2(ay, az)))

        if shock > self.peak_shock_g:
            self.peak_shock_g = round(shock, 2)

        can_log = (now_sec - self._last_incident_time) >= 1.5

        if shock >= self.severe_drop_g:
            self.severe_drop_count += 1
            if can_log:
                self.incident_log.append({
                    "timestamp": ts_str,
                    "type": "SEVERE_DROP",
                    "severity": f"{shock:.1f}g",
                    "level": "CRITICAL",
                    "icon": "💥",
                    "message": f"High impact drop ({shock:.1f}g). Severe bruising risk.",
                })
                self._last_incident_time = now_sec
        elif shock >= 1.6:
            self.mild_bump_count += 1
            if can_log and len(self.incident_log) < 20:
                self.incident_log.append({
                    "timestamp": ts_str,
                    "type": "MILD_BUMP",
                    "severity": f"{shock:.1f}g",
                    "level": "CAUTION",
                    "icon": "⚠️",
                    "message": f"Transit bump detected ({shock:.1f}g).",
                })
                self._last_incident_time = now_sec

        is_tilted = abs(pitch) > 35.0 or abs(roll) > 35.0
        if is_tilted:
            self.tilt_violation_count += 1
            if can_log and (now_sec - self._last_incident_time) >= 4.0:
                self.incident_log.append({
                    "timestamp": ts_str,
                    "type": "TILT_VIOLATION",
                    "severity": f"P:{pitch:.0f}° R:{roll:.0f}°",
                    "level": "WARNING",
                    "icon": "📦",
                    "message": f"Crate tilted (Pitch: {pitch:.0f}°, Roll: {roll:.0f}°). Risk of crush injury.",
                })
                self._last_incident_time = now_sec

        self.readings.append({
            "accel_x": ax, "accel_y": ay, "accel_z": az,
            "shock_g": shock, "pitch_deg": pitch, "roll_deg": roll,
            "timestamp": ts_str,
        })

    def get_transit_state(self) -> Dict[str, Any]:
        """Compute transit indicators, handling integrity, and bruise penalty."""
        if not self.readings:
            return {
                "live_shock_g": 1.0,
                "peak_shock_g": 1.0,
                "accel_x": 0.0, "accel_y": 0.0, "accel_z": 1.0,
                "pitch_deg": 0.0, "roll_deg": 0.0,
                "tilt_status": "LEVEL & UPRIGHT",
                "road_condition": "STATIONARY",
                "vibration_rms": 0.0,
                "severe_drops": 0,
                "mild_bumps": 0,
                "tilt_violations": 0,
                "handling_integrity_score": 100.0,
                "bruise_penalty_percent": 0.0,
                "cumulative_bruise_load": 0.0,
                "incident_log": [],
            }

        latest = self.readings[-1]
        shocks = [r["shock_g"] for r in self.readings]
        devs = [s - 1.0 for s in shocks]
        rms = float(np.sqrt(np.mean(np.square(devs))))

        if rms < 0.12:
            road = "STATIONARY"
        elif rms < 0.45:
            road = "SMOOTH_HIGHWAY"
        else:
            road = "ROUGH_ROAD"

        pitch = latest["pitch_deg"]
        roll = latest["roll_deg"]
        az = latest["accel_z"]

        if az < -0.3:
            tilt = "INVERTED (UPSIDE DOWN)"
        elif abs(pitch) > 45 or abs(roll) > 45:
            tilt = "CRITICAL TILT / TIPPING"
        elif abs(pitch) > 25 or abs(roll) > 25:
            tilt = "MODERATE TILT"
        else:
            tilt = "LEVEL & UPRIGHT"

        sens = self.shock_sensitivity
        drop_loss = self.severe_drop_count * 15.0 * sens
        bump_loss = min(20.0, self.mild_bump_count * 2.0 * sens)
        tilt_loss = min(15.0, (self.tilt_violation_count // 5) * 3.0)
        rough_loss = 10.0 if road == "ROUGH_ROAD" else 0.0

        integrity = max(0.0, 100.0 - (drop_loss + bump_loss + tilt_loss + rough_loss))
        raw_penalty = (self.severe_drop_count * 0.15 + self.mild_bump_count * 0.02 + (0.05 if road == "ROUGH_ROAD" else 0.0)) * sens
        penalty = min(0.75, raw_penalty)

        return {
            "live_shock_g": round(latest["shock_g"], 2),
            "peak_shock_g": round(self.peak_shock_g, 2),
            "accel_x": round(latest["accel_x"], 2),
            "accel_y": round(latest["accel_y"], 2),
            "accel_z": round(latest["accel_z"], 2),
            "pitch_deg": round(pitch, 1),
            "roll_deg": round(roll, 1),
            "tilt_status": tilt,
            "road_condition": road,
            "vibration_rms": round(rms, 3),
            "severe_drops": self.severe_drop_count,
            "mild_bumps": self.mild_bump_count,
            "tilt_violations": self.tilt_violation_count,
            "handling_integrity_score": round(integrity, 1),
            "bruise_penalty_percent": round(penalty * 100.0, 1),
            "cumulative_bruise_load": round(raw_penalty, 3),
            "incident_log": list(self.incident_log)[::-1],
        }


# Isolated per-specimen tracker registries + default backwards-compat alias
_TREND_TRACKERS: Dict[str, TrendTracker] = {}
_TRANSIT_TRACKERS: Dict[str, TransitTracker] = {}
_LAST_DF_KEY: Dict[str, str] = {}

_DEFAULT_TRACKER_KEY = "__default__"
_trend_tracker = TrendTracker(window_size=60)
_transit_tracker = TransitTracker(window_size=60)
_TREND_TRACKERS[_DEFAULT_TRACKER_KEY] = _trend_tracker
_TRANSIT_TRACKERS[_DEFAULT_TRACKER_KEY] = _transit_tracker


def get_trend_tracker(specimen_id: Optional[str] = None) -> TrendTracker:
    key = specimen_id or _DEFAULT_TRACKER_KEY
    with _LOCK:
        if key not in _TREND_TRACKERS:
            _TREND_TRACKERS[key] = TrendTracker(window_size=60)
        return _TREND_TRACKERS[key]


def get_transit_tracker(specimen_id: Optional[str] = None, profile: Optional[ProduceProfile] = None) -> TransitTracker:
    key = specimen_id or _DEFAULT_TRACKER_KEY
    with _LOCK:
        if key not in _TRANSIT_TRACKERS:
            _TRANSIT_TRACKERS[key] = TransitTracker(window_size=60)
        tracker = _TRANSIT_TRACKERS[key]
        if profile is not None:
            tracker.configure_profile(profile)
        return tracker


def reset_trackers(specimen_id: Optional[str] = None) -> None:
    """Clear trend & transit trackers (either for one specimen or all non-default specimens)."""
    with _LOCK:
        if specimen_id is not None:
            _TREND_TRACKERS[specimen_id] = TrendTracker(window_size=60)
            _TRANSIT_TRACKERS[specimen_id] = TransitTracker(window_size=60)
            _LAST_DF_KEY.pop(specimen_id, None)
        else:
            for k in list(_TREND_TRACKERS.keys()):
                _TREND_TRACKERS[k] = TrendTracker(window_size=60)
                _TRANSIT_TRACKERS[k] = TransitTracker(window_size=60)
            _LAST_DF_KEY.clear()


# ---------------------------------------------------------------------------
# Model loading with hot-reload
# ---------------------------------------------------------------------------
def get_model_file() -> Optional[Path]:
    if PRIMARY_MODEL_PATH.is_file():
        return PRIMARY_MODEL_PATH
    if SECONDARY_MODEL_PATH.is_file():
        return SECONDARY_MODEL_PATH
    return None


def load_model_bundle() -> Tuple[Optional[Any], Optional[Path]]:
    global _CACHED_BUNDLE, _CACHED_MTIME, _CACHED_PATH

    model_file = get_model_file()
    if model_file is None:
        _CACHED_BUNDLE = None
        _CACHED_MTIME = 0.0
        _CACHED_PATH = None
        return None, None

    try:
        mtime = model_file.stat().st_mtime
        if _CACHED_BUNDLE is None or _CACHED_PATH != model_file or mtime > _CACHED_MTIME:
            import joblib

            _CACHED_BUNDLE = joblib.load(model_file)
            _CACHED_MTIME = mtime
            _CACHED_PATH = model_file
            logger.info(
                "Loaded model bundle from %s (v%s)",
                model_file.name,
                _CACHED_BUNDLE.get("version", "unknown") if isinstance(_CACHED_BUNDLE, dict) else "legacy",
            )
    except Exception as exc:
        logger.warning("Failed to load model from %s: %s", model_file, exc)
        return None, None

    return _CACHED_BUNDLE, _CACHED_PATH


def load_collaborator_model() -> Tuple[Optional[Any], Optional[Path]]:
    bundle, path = load_model_bundle()
    if bundle is None:
        return None, None
    if isinstance(bundle, dict) and "classifier" in bundle:
        return bundle["classifier"], path
    return bundle, path


def _get_classifier_and_regressor(bundle: Any, legacy: bool = False):
    if bundle is None:
        return None, None
    if isinstance(bundle, dict):
        if legacy and "legacy_classifier" in bundle:
            return bundle.get("legacy_classifier"), bundle.get("legacy_regressor")
        return bundle.get("classifier"), bundle.get("regressor")
    if hasattr(bundle, "predict"):
        return bundle, None
    return None, None


# ---------------------------------------------------------------------------
# Risk score & contextual alerts
# ---------------------------------------------------------------------------
def compute_risk_score(
    label: str,
    probabilities: Dict[str, float],
    gas_raw: float,
    temp_c: float,
    humidity: float,
    trend: Optional[Dict[str, Any]] = None,
    gas_ratio: Optional[float] = None,
    profile: Optional[ProduceProfile] = None,
) -> Tuple[float, str, str]:
    """Compute a composite risk score (0-100), risk level, and emoji indicator."""
    p_spoiled = probabilities.get("SPOILED", probabilities.get("spoiled", 0.0))
    p_ripening = probabilities.get("RIPENING", probabilities.get("ripe", probabilities.get("ripening", 0.0)))
    prob_risk = p_spoiled * 100.0 + p_ripening * 30.0

    if gas_ratio is not None:
        spoiled_r = profile.spoiled_ratio_thresh if profile else 2.35
        gas_risk = min(100.0, max(0.0, ((gas_ratio - 0.8) / max(0.5, spoiled_r - 0.6)) * 100.0))
    else:
        gas_risk = min(100.0, max(0.0, (gas_raw - 300.0) / 22.0))

    opt_temp_hi = profile.optimal_temp_c[1] if profile else 25.0
    temp_stress = max(0.0, (temp_c - max(22.0, opt_temp_hi)) * 4.0)
    humid_stress = max(0.0, (humidity - 75.0) * 2.0)
    env_risk = min(100.0, temp_stress + humid_stress)

    trend_risk = 0.0
    if trend:
        speed = trend.get("deterioration_speed")
        if speed == "ACCELERATING":
            trend_risk = 40.0
        elif speed == "MODERATE":
            trend_risk = 20.0
        elif speed == "SLOW":
            trend_risk = 10.0
        elif speed == "IMPROVING":
            trend_risk = -10.0
        rate = trend.get("gas_rate", 0)
        if rate > 10:
            trend_risk += 15.0
        elif rate > 5:
            trend_risk += 8.0
    trend_risk = max(0.0, min(100.0, trend_risk))

    risk_score = prob_risk * 0.60 + gas_risk * 0.20 + env_risk * 0.10 + trend_risk * 0.10
    risk_score = round(float(np.clip(risk_score, 0.0, 100.0)), 1)

    for lo, hi, level, emoji in RISK_LEVELS:
        if lo <= risk_score < hi:
            return risk_score, level, emoji

    return risk_score, "CRITICAL", "🔴"


def generate_alerts(
    label: str,
    risk_score: float,
    risk_level: str,
    shelf_life_days: Optional[float],
    trend: Optional[Dict[str, Any]],
    gas_raw: float,
    temp_c: float,
    transit: Optional[Dict[str, Any]] = None,
    profile: Optional[ProduceProfile] = None,
    gas_ratio: Optional[float] = None,
    battery_pct: Optional[float] = None,
) -> List[Dict[str, str]]:
    """Generate context-aware alerts across biological spoilage, handling, and power."""
    alerts: List[Dict[str, str]] = []
    fruit_label = profile.display_name.lower() if profile else "produce"

    if risk_level == "CRITICAL":
        alerts.append({
            "level": "CRITICAL", "icon": "🔴",
            "message": f"SPOILAGE DETECTED — {fruit_label} batch has likely spoiled. Remove from storage.",
        })
    elif risk_level == "HIGH":
        alerts.append({
            "level": "WARNING", "icon": "🟠",
            "message": f"HIGH SPOILAGE RISK — {fruit_label} deteriorating rapidly. Prioritize dispatch.",
        })

    if shelf_life_days is not None:
        if shelf_life_days < 0.5:
            alerts.append({"level": "URGENT", "icon": "⏰", "message": "Less than 12 hours of shelf life remaining."})
        elif shelf_life_days < 1.0:
            alerts.append({"level": "WARNING", "icon": "⏳", "message": f"Approximately {shelf_life_days * 24:.0f} hours of shelf life remaining."})
        elif shelf_life_days < 2.0:
            alerts.append({"level": "CAUTION", "icon": "📢", "message": f"Estimated {shelf_life_days:.1f} days until spoilage."})

    if trend:
        if trend.get("deterioration_speed") == "ACCELERATING":
            alerts.append({"level": "WARNING", "icon": "📈", "message": "Gas readings accelerating — spoilage may arrive sooner than estimated."})
        if trend.get("gas_trend") == "RISING_FAST":
            alerts.append({"level": "CAUTION", "icon": "⚡", "message": f"Gas readings rising rapidly ({trend.get('gas_rate', 0):+.1f} ADC/reading)."})

    if temp_c > 30:
        alerts.append({"level": "INFO", "icon": "🌡️", "message": f"High temperature ({temp_c:.1f}°C) accelerates ripening. Consider cooler storage."})

    if (gas_ratio is not None and gas_ratio >= 2.2) or (gas_ratio is None and gas_raw > 2000):
        alerts.append({"level": "WARNING", "icon": "💨", "message": f"Strong VOC surge ({gas_raw:.0f} ADC) detected."})

    if transit:
        shock = transit.get("live_shock_g", 1.0)
        drop_thresh = profile.severe_drop_g if profile else 2.5
        if shock >= drop_thresh:
            alerts.append({"level": "CRITICAL", "icon": "💥", "message": f"SEVERE IMPACT DETECTED ({shock:.1f}g) — crate dropped! Bruising cuts shelf life."})
        elif shock >= 1.6:
            alerts.append({"level": "CAUTION", "icon": "⚠️", "message": f"Transit bump recorded ({shock:.1f}g)."})

        tilt = transit.get("tilt_status", "")
        if "INVERTED" in tilt or "CRITICAL TILT" in tilt:
            alerts.append({"level": "WARNING", "icon": "📦", "message": f"CRATE TILT HAZARD: {tilt} — risk of crushing fruit under crate weight."})

        if transit.get("road_condition") == "ROUGH_ROAD":
            alerts.append({"level": "CAUTION", "icon": "🚛", "message": "Rough road transit active — ongoing vibration stress on fruit."})

        if transit.get("severe_drops", 0) > 0 and transit.get("bruise_penalty_percent", 0) > 0:
            alerts.append({"level": "WARNING", "icon": "📉", "message": f"Shelf life reduced by {transit.get('bruise_penalty_percent', 0):.0f}% due to handling drops."})

    if battery_pct is not None and battery_pct < 20.0:
        alerts.append({"level": "WARNING", "icon": "🔋", "message": f"Low shared battery pack ({battery_pct:.0f}%). Recharge 2S 18650 soon."})

    return alerts


# ---------------------------------------------------------------------------
# Heuristic fallback (multi-fruit & legacy)
# ---------------------------------------------------------------------------
def compute_baseline_prediction(
    gas_raw: float,
    temp_c: float,
    humidity: float,
    sample: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Domain-heuristic fallback supporting both legacy raw banana ADC and calibrated multi-fruit inputs."""
    fruit_type = normalize_fruit_type(sample.get("fruit_type") if sample else None)
    profile = get_profile(fruit_type)
    specimen_id = str(sample.get("specimen_id")) if sample and sample.get("specimen_id") else None
    node_id = str(sample.get("node_id")) if sample and sample.get("node_id") else None

    cal = get_node_calibration(node_id, specimen_id)
    has_calibration = "baseline_mq3" in cal
    baseline_mq3 = float(cal.get("baseline_mq3", DEFAULT_BASELINE_MQ3))
    effective_gas = (gas_raw / baseline_mq3) * 1000.0 if has_calibration else gas_raw

    if not sample or ("fruit_type" not in sample and not has_calibration):
        # Exact backwards-compatible legacy heuristic thresholds
        if effective_gas < 1500:
            label = "fresh"
            base_conf = 0.90 - (effective_gas / 1500.0) * 0.15
            risk_score = (effective_gas / 1500.0) * 28.0
            shelf_life = max(1.0, 5.0 - (effective_gas / 1500.0) * 2.5)
            probs = {"FRESH": round(base_conf, 4), "RIPENING": round(1.0 - base_conf, 4), "SPOILED": 0.0}
        elif effective_gas < 2300:
            label = "ripe"
            progress = (effective_gas - 1500.0) / 800.0
            base_conf = 0.82 + progress * 0.10
            risk_score = 35.0 + progress * 35.0
            shelf_life = max(0.2, 2.5 - progress * 2.0)
            probs = {"FRESH": round(max(0.0, 0.2 - progress * 0.2), 4), "RIPENING": round(base_conf, 4), "SPOILED": round(max(0.0, 1.0 - base_conf), 4)}
        else:
            label = "spoiled"
            overflow = min(1.0, (effective_gas - 2300.0) / 1000.0)
            base_conf = 0.90 + overflow * 0.08
            risk_score = min(100.0, 75.0 + overflow * 25.0)
            shelf_life = max(0.0, 0.5 - overflow * 0.5)
            probs = {"FRESH": 0.0, "RIPENING": round(max(0.0, 0.1 - overflow * 0.1), 4), "SPOILED": round(base_conf, 4)}
        gas_ratio = None
    else:
        gas_ratio = gas_raw / max(10.0, baseline_mq3)
        r_ripe = profile.ripening_ratio_thresh
        r_spoil = profile.spoiled_ratio_thresh
        if gas_ratio < r_ripe:
            label = "FRESH"
            frac = max(0.0, min(1.0, (gas_ratio - 0.8) / max(0.2, r_ripe - 0.8)))
            base_conf = 0.92 - frac * 0.14
            risk_score = frac * 26.0
            shelf_life = max(1.0, profile.max_shelf_days * (1.0 - 0.45 * frac))
            probs = {"FRESH": round(base_conf, 4), "RIPENING": round(1.0 - base_conf, 4), "SPOILED": 0.0}
        elif gas_ratio < r_spoil:
            label = "RIPENING"
            frac = (gas_ratio - r_ripe) / max(0.2, r_spoil - r_ripe)
            base_conf = 0.82 + frac * 0.10
            risk_score = 34.0 + frac * 38.0
            shelf_life = max(0.3, profile.max_shelf_days * 0.50 * (1.0 - 0.75 * frac))
            probs = {"FRESH": round(max(0.0, 0.18 * (1.0 - frac)), 4), "RIPENING": round(base_conf, 4), "SPOILED": round(max(0.0, 1.0 - base_conf), 4)}
        else:
            label = "SPOILED"
            overflow = min(1.0, (gas_ratio - r_spoil) / 1.2)
            base_conf = 0.88 + overflow * 0.10
            risk_score = min(100.0, 75.0 + overflow * 25.0)
            shelf_life = max(0.0, 0.45 * (1.0 - overflow))
            probs = {"FRESH": 0.0, "RIPENING": round(max(0.0, 0.12 * (1.0 - overflow)), 4), "SPOILED": round(base_conf, 4)}

    temp_penalty = max(0.0, (temp_c - 25.0) * 0.8)
    humidity_penalty = max(0.0, (humidity - 70.0) * 0.3)
    adjusted_risk = min(100.0, max(0.0, risk_score + temp_penalty + humidity_penalty))

    if temp_c > 25:
        shelf_life /= thermal_decay_multiplier(profile, temp_c, humidity)

    for lo, hi, lvl, emj in RISK_LEVELS:
        if lo <= adjusted_risk < hi:
            risk_level, risk_emoji = lvl, emj
            break
    else:
        risk_level, risk_emoji = "CRITICAL", "🔴"

    trend_tr = get_trend_tracker(specimen_id)
    trend = trend_tr.get_trend()

    transit_tr = get_transit_tracker(specimen_id, profile=profile)
    if sample:
        transit_tr.add(sample)
    transit = transit_tr.get_transit_state()

    bio_freshness_score = round(max(0.0, min(100.0, 100.0 - adjusted_risk)), 1)
    handling_integrity_score = transit.get("handling_integrity_score", 100.0)
    composite_transit_score = round(0.60 * bio_freshness_score + 0.40 * handling_integrity_score, 1)

    bruise_penalty = transit.get("bruise_penalty_percent", 0.0) / 100.0
    shelf_life_baseline = round(shelf_life, 2)
    shelf_life_transit = round(max(0.05, shelf_life * (1.0 - bruise_penalty)), 2)

    battery_pct = float(sample["battery_pct"]) if sample and sample.get("battery_pct") is not None else None
    alerts = generate_alerts(
        label, adjusted_risk, risk_level, shelf_life_transit, trend, gas_raw, temp_c,
        transit=transit, profile=profile, gas_ratio=gas_ratio, battery_pct=battery_pct,
    )

    return {
        "label": label,
        "fruit_type": fruit_type,
        "confidence": float(np.clip(base_conf, 0.50, 0.99)),
        "probabilities": probs,
        "risk_score": round(float(adjusted_risk), 1),
        "risk_level": risk_level,
        "risk_emoji": risk_emoji,
        "shelf_life_days": shelf_life_transit,
        "shelf_life_days_baseline": shelf_life_baseline,
        "shelf_life_hours": round(shelf_life_transit * 24, 1),
        "bio_freshness_score": bio_freshness_score,
        "handling_integrity_score": handling_integrity_score,
        "composite_transit_score": composite_transit_score,
        "transit": transit,
        "trend": trend,
        "alerts": alerts,
        "calibrated": has_calibration,
        "baseline_mq3": baseline_mq3,
        "gas_mq3_norm": round(gas_ratio, 3) if gas_ratio is not None else None,
        "model_source": "baseline_heuristic",
        "model_info": "Domain biochemical baseline heuristic",
        "features": {"gas_raw": gas_raw, "temperature_c": temp_c, "humidity_percent": humidity},
    }


# ---------------------------------------------------------------------------
# Main prediction functions
# ---------------------------------------------------------------------------
def _prepare_v3_row(
    sample: Dict[str, Any],
    profile: ProduceProfile,
    cal: Dict[str, Any],
    transit: Dict[str, Any],
) -> Tuple[pd.DataFrame, float, float]:
    gas_mq3 = float(sample.get("gas_raw", 0))
    baseline_mq3 = float(cal.get("baseline_mq3", DEFAULT_BASELINE_MQ3))
    gas_mq3_norm = max(0.1, gas_mq3 / max(10.0, baseline_mq3))

    has_mq135 = sample.get("gas_mq135") is not None
    if has_mq135:
        gas_mq135 = float(sample["gas_mq135"])
        baseline_mq135 = float(cal.get("baseline_mq135", DEFAULT_BASELINE_MQ135))
        gas_mq135_norm = max(0.1, gas_mq135 / max(10.0, baseline_mq135))
    else:
        gas_mq135_norm = gas_mq3_norm * (profile.mq135_sensitivity / max(0.2, profile.mq3_sensitivity))

    gas_cross_ratio = (gas_mq3_norm + 1e-3) / (gas_mq135_norm + 1e-3)
    bruise_load = float(transit.get("cumulative_bruise_load", 0.0))

    row = pd.DataFrame([{
        "gas_mq3_norm": round(gas_mq3_norm, 4),
        "gas_mq135_norm": round(gas_mq135_norm, 4),
        "gas_cross_ratio": round(gas_cross_ratio, 4),
        "temperature_c": float(sample.get("temperature_c", 25.0)),
        "humidity_percent": float(sample.get("humidity_percent", 60.0)),
        "cumulative_bruise_load": round(bruise_load, 4),
        "fruit_code": profile.fruit_code,
    }])[FEATURES_V3]
    return row, gas_mq3_norm, gas_mq135_norm


def predict_sample(sample: Dict[str, Any], track_state: bool = True) -> Dict[str, Any]:
    """Predict spoilage state for a single sensor sample dictionary."""
    gas = float(sample.get("gas_raw", 0))
    temp = float(sample.get("temperature_c", 25.0))
    hum = float(sample.get("humidity_percent", 50.0))

    specimen_id = str(sample["specimen_id"]) if sample.get("specimen_id") else None
    node_id = str(sample["node_id"]) if sample.get("node_id") else None
    cal = get_node_calibration(node_id, specimen_id)

    raw_fruit = sample.get("fruit_type") or cal.get("fruit_type")
    if not raw_fruit and specimen_id:
        prefix = specimen_id.split("-")[0].lower()
        if prefix in SUPPORTED_FRUITS:
            raw_fruit = prefix
    fruit_type = normalize_fruit_type(raw_fruit)
    profile = get_profile(fruit_type)

    trend_tr = get_trend_tracker(specimen_id)
    transit_tr = get_transit_tracker(specimen_id, profile=profile)
    if track_state:
        trend_tr.add(sample)
        transit_tr.add(sample)
    trend = trend_tr.get_trend()
    transit = transit_tr.get_transit_state()

    bundle, path = load_model_bundle()
    is_v3_bundle = isinstance(bundle, dict) and bundle.get("features") == FEATURES_V3
    has_calibration = "baseline_mq3" in cal
    has_multi_inputs = bool(raw_fruit or sample.get("gas_mq135") is not None or has_calibration)

    use_legacy = is_v3_bundle and (not has_multi_inputs) and ("legacy_classifier" in bundle)
    classifier, regressor = _get_classifier_and_regressor(bundle, legacy=use_legacy)

    if classifier is not None:
        try:
            gas_mq3_norm: Optional[float] = None
            gas_mq135_norm: Optional[float] = None

            if is_v3_bundle and not use_legacy:
                row, gas_mq3_norm, gas_mq135_norm = _prepare_v3_row(sample, profile, cal, transit)
            else:
                features = STANDARD_FEATURES
                if isinstance(bundle, dict) and not use_legacy and "features" in bundle:
                    features = bundle["features"]
                effective_gas = (gas / float(cal["baseline_mq3"])) * DEFAULT_BASELINE_MQ3 if has_calibration else gas
                local_sample = dict(sample)
                local_sample["gas_raw"] = effective_gas
                row = pd.DataFrame([{f: local_sample.get(f, 0) for f in features}])[features].apply(
                    pd.to_numeric, errors="coerce"
                )

            if row.isna().any().any():
                raise ValueError("Invalid numeric values in sensor readings")

            label = str(classifier.predict(row)[0])
            probabilities: Dict[str, float] = {}
            confidence: Optional[float] = None

            if hasattr(classifier, "predict_proba"):
                probs_arr = classifier.predict_proba(row)[0]
                classes = [str(c) for c in getattr(classifier, "classes_", LABELS)]
                probabilities = {c: round(float(p), 4) for c, p in zip(classes, probs_arr)}
                confidence = float(probs_arr.max())

            shelf_life_days: Optional[float] = None
            if regressor is not None:
                try:
                    shelf_pred = regressor.predict(row)[0]
                    shelf_life_days = round(max(0.0, float(shelf_pred)), 2)
                except Exception as e:
                    logger.warning("Shelf-life prediction failed: %s", e)

            if shelf_life_days is None and probabilities:
                p_fresh = probabilities.get("FRESH", 0)
                p_ripe = probabilities.get("RIPENING", 0)
                p_spoil = probabilities.get("SPOILED", 0)
                shelf_life_days = round(
                    p_fresh * profile.max_shelf_days * 0.85 + p_ripe * profile.max_shelf_days * 0.35 + p_spoil * 0.2,
                    2,
                )

            risk_score, risk_level, risk_emoji = compute_risk_score(
                label,
                probabilities,
                gas,
                temp,
                hum,
                trend,
                gas_ratio=gas_mq3_norm if has_multi_inputs else None,
                profile=profile if has_multi_inputs else None,
            )

            bio_freshness_score = round(max(0.0, min(100.0, 100.0 - risk_score)), 1)
            handling_integrity_score = transit.get("handling_integrity_score", 100.0)
            composite_transit_score = round(0.60 * bio_freshness_score + 0.40 * handling_integrity_score, 1)

            shelf_life_days_baseline = shelf_life_days
            bruise_penalty = transit.get("bruise_penalty_percent", 0.0) / 100.0
            shelf_life_days_transit = (
                round(max(0.05, shelf_life_days * (1.0 - bruise_penalty)), 2)
                if shelf_life_days is not None
                else None
            )

            battery_pct = float(sample["battery_pct"]) if sample.get("battery_pct") is not None else None
            alerts = generate_alerts(
                label,
                risk_score,
                risk_level,
                shelf_life_days_transit,
                trend,
                gas,
                temp,
                transit=transit,
                profile=profile if has_multi_inputs else None,
                gas_ratio=gas_mq3_norm if has_multi_inputs else None,
                battery_pct=battery_pct,
            )

            return {
                "label": label,
                "fruit_type": fruit_type,
                "confidence": confidence,
                "probabilities": probabilities,
                "risk_score": risk_score,
                "risk_level": risk_level,
                "risk_emoji": risk_emoji,
                "shelf_life_days": shelf_life_days_transit if shelf_life_days_transit is not None else shelf_life_days,
                "shelf_life_days_baseline": shelf_life_days_baseline,
                "shelf_life_hours": round(shelf_life_days_transit * 24, 1) if shelf_life_days_transit is not None else None,
                "bio_freshness_score": bio_freshness_score,
                "handling_integrity_score": handling_integrity_score,
                "composite_transit_score": composite_transit_score,
                "transit": transit,
                "trend": trend,
                "alerts": alerts,
                "calibrated": has_calibration,
                "baseline_mq3": float(cal.get("baseline_mq3", DEFAULT_BASELINE_MQ3)),
                "gas_mq3_norm": round(gas_mq3_norm, 3) if gas_mq3_norm is not None else None,
                "gas_mq135_norm": round(gas_mq135_norm, 3) if gas_mq135_norm is not None else None,
                "model_source": "trained_model",
                "model_file": path.name if path else "model.joblib",
                "model_version": bundle.get("version", "unknown") if isinstance(bundle, dict) else "legacy",
                "features": {
                    "gas_raw": gas,
                    "gas_mq135": float(sample["gas_mq135"]) if sample.get("gas_mq135") is not None else None,
                    "temperature_c": temp,
                    "humidity_percent": hum,
                },
            }
        except Exception as exc:
            logger.warning("Model inference failed: %s; falling back to heuristic", exc)

    return compute_baseline_prediction(gas, temp, hum, sample=sample)


def _row_to_sample_dict(row: pd.Series, specimen_id: Optional[str] = None) -> Dict[str, Any]:
    sample: Dict[str, Any] = {
        "gas_raw": float(row["gas_raw"]),
        "temperature_c": float(row["temperature_c"]),
        "humidity_percent": float(row["humidity_percent"]),
    }
    if specimen_id:
        sample["specimen_id"] = specimen_id
    elif "specimen_id" in row and pd.notna(row["specimen_id"]):
        sample["specimen_id"] = str(row["specimen_id"])

    for k in [
        "node_id", "fruit_type", "gas_mq135", "accel_x", "accel_y", "accel_z",
        "shock_g", "pitch_deg", "roll_deg", "timestamp", "battery_pct",
    ]:
        if k in row and pd.notna(row[k]):
            sample[k] = row[k]
    return sample


def predict_dataframe(df: pd.DataFrame) -> Optional[Dict[str, Any]]:
    """Predict spoilage state from the latest row of a DataFrame (backwards compatible)."""
    if df.empty:
        return None
    latest_row = df.iloc[-1]
    return predict_sample(_row_to_sample_dict(latest_row))


def analyze_dataframe(df: pd.DataFrame, specimen_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Synchronize specimen trackers without double-counting on 2s UI refreshes and return latest prediction."""
    if df.empty:
        return None

    ordered = df.sort_values("timestamp") if "timestamp" in df.columns else df
    sid = specimen_id or (str(ordered.iloc[-1]["specimen_id"]) if "specimen_id" in ordered.columns else _DEFAULT_TRACKER_KEY)
    tail_key = f"{len(ordered)}:{ordered.iloc[-1].get('timestamp', '')}:{ordered.iloc[-1].get('gas_raw', '')}"

    with _LOCK:
        already_synced = _LAST_DF_KEY.get(sid) == tail_key
        if not already_synced:
            reset_trackers(sid)
            fruit_raw = ordered.iloc[-1].get("fruit_type") if "fruit_type" in ordered.columns else None
            profile = get_profile(str(fruit_raw)) if pd.notna(fruit_raw) else None
            trend_tr = get_trend_tracker(sid)
            transit_tr = get_transit_tracker(sid, profile=profile)
            for _, row in ordered.tail(60).iterrows():
                s = _row_to_sample_dict(row, specimen_id=sid)
                trend_tr.add(s)
                transit_tr.add(s)
            _LAST_DF_KEY[sid] = tail_key

    latest_sample = _row_to_sample_dict(ordered.iloc[-1], specimen_id=sid)
    return predict_sample(latest_sample, track_state=False)

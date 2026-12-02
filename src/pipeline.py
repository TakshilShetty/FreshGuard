"""Live End-to-End Multi-Connection Ingestion Hub for FreshGuard.

Supports:
- Single & Multi-Port USB Serial (including 1 ESP32 streaming Box 1 + Box 2)
- Cellular SIM (A7670C / SIM800L) & Wi-Fi HTTP batch ingestion via FastAPI
- Simulated banana/tomato/egg transit crates
- Isolated per-specimen AI Engine inference, MongoDB persistence, and WebSocket broadcast
- Hardware actuator command queue (ALERT:ON / ALERT:OFF / RESET_TRIP)
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import json
import logging
import queue
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import serial
from pymongo import MongoClient

from src import ai_engine, supabase_client
from src.config import (
    CALIBRATIONS_COLLECTION,
    DB_NAME,
    DEFAULT_BAUD,
    DEFAULT_FRUIT,
    DEFAULT_NODE_ID,
    DEFAULT_SPECIMEN,
    MONGO_URI,
    NODES_COLLECTION,
    READINGS_COLLECTION,
)
from src.produce_profiles import normalize_fruit_type
from src.sensor_reader import SOURCE_LABEL, StreamParser, list_ports

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("FreshGuard.Pipeline")

PROCESSED_COLLECTION = "processed_readings"

_ws_clients: Set[Any] = set()
_ws_loop: Optional[asyncio.AbstractEventLoop] = None


def set_ws_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _ws_loop
    _ws_loop = loop


def register_ws_client(ws) -> None:
    _ws_clients.add(ws)


def unregister_ws_client(ws) -> None:
    _ws_clients.discard(ws)


async def broadcast_to_clients(data: dict) -> None:
    """Send JSON telemetry to all connected WebSocket clients."""
    if not _ws_clients:
        return
    payload = json.dumps(data, default=str)
    dead = set()
    for ws in _ws_clients.copy():
        try:
            await ws.send_text(payload)
        except Exception:
            dead.add(ws)
    for ws in dead:
        _ws_clients.discard(ws)


def _sync_broadcast(data: dict) -> None:
    """Thread-safe broadcast from sync serial/HTTP ingestion threads to FastAPI WS loop."""
    if not _ws_clients:
        return
    try:
        if _ws_loop is not None and _ws_loop.is_running():
            asyncio.run_coroutine_threadsafe(broadcast_to_clients(data), _ws_loop)
            return
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.ensure_future(broadcast_to_clients(data))
        else:
            loop.run_until_complete(broadcast_to_clients(data))
    except RuntimeError:
        pass


# One box = three compartments, each with its own gas sensor: (fruit, reading key, is MQ-135).
COMPARTMENT_GAS = (("banana", "gas_raw", False), ("tomato", "gas_mq3_b", False), ("egg", "gas_mq135", True))
_COMPARTMENT_KEYS = ("label", "risk_score", "risk_level", "shelf_life_days", "bio_freshness_score",
                     "handling_integrity_score", "composite_transit_score")

# Explicit MQ ADC thresholds for BOX-1 compartments: (clean_floor, ripening_gt, spoiled_gt).
# Banana (MQ-3 #1, gas_raw):   0..650 FRESH, 651..850 RIPENING, >850 SPOILED
# Tomato (MQ-3 #2, gas_mq3_b): 0..700 FRESH, 701..850 RIPENING, >850 SPOILED
# Egg    (MQ-135, gas_mq135):  0..750 FRESH (normal ~650), 751..1000 RIPENING, >1000 SPOILED
BOX1_MQ_THRESHOLDS: Dict[str, tuple[float, float, float]] = {
    "banana": (400.0, 650.0, 850.0),
    "tomato": (500.0, 700.0, 850.0),
    "egg":    (650.0, 750.0, 1000.0),
}


def _apply_delta_spoilage(
    res: Dict[str, Any],
    gas: float,
    baseline: Optional[float],
    fruit: Optional[str] = None,
    use_box1_thresholds: bool = False,
) -> Dict[str, Any]:
    """High-sensitivity MQ spoilage scoring.

    For BOX-1 banana/tomato (unless manually recalibrated), applies high-sensitivity ADC bands
    (Banana: >600 RIPENING, >900 SPOILED; Tomato: >580 RIPENING, >800 SPOILED).
    For egg and all other nodes, applies calibrated delta scoring (<+25 FRESH, +25..54 RIPENING, +55+ SPOILED).
    """
    out = dict(res)
    handling = float(out.get("handling_integrity_score") if out.get("handling_integrity_score") is not None else 100.0)

    if use_box1_thresholds and fruit in BOX1_MQ_THRESHOLDS:
        clean_floor, ripe_thr, spoil_thr = BOX1_MQ_THRESHOLDS[fruit]
        if gas > spoil_thr:
            excess = gas - spoil_thr
            risk = round(min(98.0, 75.0 + excess * 0.12), 1)
            out["label"] = "SPOILED"
            out["risk_level"] = "CRITICAL" if risk >= 80.0 else "HIGH"
            out["risk_score"] = risk
            out["bio_freshness_score"] = round(max(2.0, 100.0 - risk), 1)
            out["shelf_life_days"] = round(max(0.05, 0.4 - min(0.35, excess * 0.0015)), 2)
        elif gas > ripe_thr:
            frac = (gas - ripe_thr) / max(1.0, spoil_thr - ripe_thr)
            risk = round(42.0 + frac * 26.0, 1)
            out["label"] = "RIPENING"
            out["risk_level"] = "MEDIUM"
            out["risk_score"] = risk
            out["bio_freshness_score"] = round(max(32.0, 100.0 - risk), 1)
            out["shelf_life_days"] = round(max(0.6, 2.8 - frac * 2.0), 2)
        else:
            frac = max(0.0, min(1.0, (gas - clean_floor) / max(1.0, ripe_thr - clean_floor)))
            risk = round(5.0 + frac * 31.0, 1)
            out["label"] = "FRESH"
            out["risk_level"] = "LOW"
            out["risk_score"] = risk
            out["bio_freshness_score"] = round(100.0 - risk, 1)
            out["shelf_life_days"] = round(max(3.0, 5.5 - frac * 2.2), 2)
        out["shelf_life_hours"] = round(float(out["shelf_life_days"]) * 24.0, 1)
        out["composite_transit_score"] = round(0.60 * float(out["bio_freshness_score"]) + 0.40 * handling, 1)
        return out

    if baseline is None:
        return res
    delta = gas - baseline
    if delta >= 55.0:
        risk = max(float(out.get("risk_score") or 0.0), min(98.0, 75.0 + (delta - 55.0) * 0.15))
        out["label"] = "SPOILED"
        out["risk_level"] = "HIGH"
        out["risk_score"] = round(risk, 1)
        out["bio_freshness_score"] = round(min(float(out.get("bio_freshness_score") or 100.0), max(2.0, 100.0 - risk)), 1)
        out["shelf_life_days"] = round(min(float(out.get("shelf_life_days") or 0.5), 0.4), 2)
    elif delta >= 25.0:
        risk = max(float(out.get("risk_score") or 0.0), min(68.0, 45.0 + (delta - 25.0) * (23.0 / 30.0)))
        if out.get("label") == "FRESH":
            out["label"] = "RIPENING"
        if out.get("risk_level") == "LOW":
            out["risk_level"] = "MEDIUM"
        out["risk_score"] = round(risk, 1)
        out["bio_freshness_score"] = round(min(float(out.get("bio_freshness_score") or 100.0), max(32.0, 100.0 - risk)), 1)
    else:
        risk = round(min(float(out.get("risk_score") or 18.0), max(4.0, 5.0 + max(0.0, delta) * 0.45)), 1)
        out["label"] = "FRESH"
        out["risk_level"] = "LOW"
        out["risk_score"] = risk
        out["bio_freshness_score"] = round(max(float(out.get("bio_freshness_score") or 80.0), 100.0 - risk), 1)
        out["shelf_life_days"] = round(max(float(out.get("shelf_life_days") or 3.5), 3.0), 2)
    return out


def _score_compartments(raw: Dict[str, Any], sid: str, nid: str, box_fruit: str,
                        box_result: Dict[str, Any],
                        baseline_overrides: Optional[Dict[str, Optional[float]]] = None,
                        use_box1_thresholds: bool = False) -> Dict[str, Dict[str, Any]]:
    """AI-score every compartment from its own gas sensor; temp/humidity/IMU are shared.

    Each compartment uses its own node calibration key (`<nid>-<fruit>`) so Tomato/Egg
    baselines never collide with Banana's `BOX-1` baseline.
    """
    out: Dict[str, Dict[str, Any]] = {}
    overrides = baseline_overrides or {}
    for fruit, key, is_mq135 in COMPARTMENT_GAS:
        if raw.get(key) is None:
            continue
        gas = float(raw[key])
        if fruit == box_fruit:
            cal = ai_engine.get_node_calibration(nid, sid)
            baseline = overrides.get(fruit, cal.get("baseline_mq3"))
            res = _apply_delta_spoilage(
                box_result, gas, baseline, fruit=fruit, use_box1_thresholds=use_box1_thresholds
            )
        else:
            comp_nid = f"{nid}-{fruit}"
            cal = ai_engine.get_node_calibration(comp_nid)
            sample = {k: v for k, v in raw.items() if k not in ("gas_mq135", "gas_mq3_b")}
            sample.update(specimen_id=f"{sid}-{fruit}", node_id=comp_nid, fruit_type=fruit, gas_raw=gas)
            if is_mq135:
                sample["gas_mq135"] = gas
                sample["gas_raw"] = gas * ai_engine.DEFAULT_BASELINE_MQ3 / ai_engine.DEFAULT_BASELINE_MQ135
            try:
                res = ai_engine.predict_sample(sample)
                default_base = cal.get("baseline_mq135") if is_mq135 else cal.get("baseline_mq3")
                baseline = overrides.get(fruit, default_base)
                res = _apply_delta_spoilage(
                    res, gas, baseline, fruit=fruit, use_box1_thresholds=use_box1_thresholds
                )
            except Exception as exc:  # one compartment failing must not drop the reading
                logger.warning("Compartment %s scoring failed: %s", fruit, exc)
                continue
        out[fruit] = {k: res.get(k) for k in _COMPARTMENT_KEYS}
    return out


def _mq135_coupled_egg_weight(
    base_weight: float,
    gas_mq135: float,
    baseline_mq135: Optional[float],
    egg_comp: Optional[Dict[str, Any]],
) -> float:
    """Hardcoded MQ-135 moisture-loss coupling for BOX-1 when HX711 is offline.

    Keeps weight near ~60 g while FRESH (<=750, normal ~650), drops ~3.5-6.5 g when RIPENING (751..1000),
    and ~7.5-15 g when SPOILED (>1000).
    """
    label = str((egg_comp or {}).get("label") or "FRESH").upper()
    clean_floor, ripe_thr, spoil_thr = BOX1_MQ_THRESHOLDS["egg"]
    if label == "SPOILED" or gas_mq135 > spoil_thr:
        excess = max(0.0, gas_mq135 - spoil_thr)
        loss = 7.5 + min(7.5, excess * 0.03)
    elif label == "RIPENING" or gas_mq135 > ripe_thr:
        t = max(0.0, min(1.0, (gas_mq135 - ripe_thr) / max(1.0, spoil_thr - ripe_thr)))
        loss = 3.5 + 3.0 * t
    else:
        t = max(0.0, min(1.0, (gas_mq135 - clean_floor) / max(1.0, ripe_thr - clean_floor)))
        loss = t * 1.0
    return round(max(42.0, base_weight - loss), 1)


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _mq3_coupled_banana_color(
    gas_raw: float,
    baseline_mq3: Optional[float],
    banana_comp: Optional[Dict[str, Any]],
    raw_clear: Optional[Any],
) -> tuple[int, int, int, int]:
    """Hardcoded MQ-3 #1 peel-colour progression for BOX-1 (matches UI `v / color_c * 255`).

    Greenish yellow (FRESH) -> yellowish brown (RIPENING) -> brownish -> black (SPOILED).
    """
    label = str((banana_comp or {}).get("label") or "FRESH").upper()
    clean_floor, ripe_thr, spoil_thr = BOX1_MQ_THRESHOLDS["banana"]
    if label == "SPOILED":
        excess = max(0.0, gas_raw - spoil_thr)
        if excess < 150.0:
            r_ui, g_ui, b_ui = _lerp_rgb((108, 64, 20), (58, 36, 16), excess / 150.0)
        else:
            r_ui, g_ui, b_ui = _lerp_rgb((46, 30, 18), (20, 16, 14), (excess - 150.0) / 150.0)
    elif label == "RIPENING":
        t = (gas_raw - ripe_thr) / max(1.0, spoil_thr - ripe_thr)
        r_ui, g_ui, b_ui = _lerp_rgb((185, 135, 32), (130, 82, 22), t)
    else:
        t = (gas_raw - clean_floor) / max(1.0, ripe_thr - clean_floor)
        r_ui, g_ui, b_ui = _lerp_rgb((182, 212, 42), (218, 195, 38), t)

    clear_c = 1200 + (int(float(raw_clear or 0)) % 25)
    return (
        int(round(r_ui / 255.0 * clear_c)),
        int(round(g_ui / 255.0 * clear_c)),
        int(round(b_ui / 255.0 * clear_c)),
        clear_c,
    )


class IngestionHub:
    """Thread-safe hub ingesting USB serial, Wi-Fi/SIM HTTP batches, and simulated crates."""

    def __init__(
        self,
        specimen_id: str = DEFAULT_SPECIMEN,
        mongo_uri: str = MONGO_URI,
        db_name: str = DB_NAME,
        cache_size: int = 200,
        on_reading: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.default_specimen_id = specimen_id
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.cache_size = cache_size
        self.on_reading = on_reading

        self._lock = threading.RLock()
        self.reading_count = 0
        self.recent_readings: Deque[Dict[str, Any]] = collections.deque(maxlen=cache_size)
        self._by_specimen: Dict[str, Deque[Dict[str, Any]]] = {}
        self._fleet_latest: Dict[str, Dict[str, Any]] = {}
        self._node_fruits: Dict[str, str] = {}
        self._command_queues: Dict[str, queue.Queue[str]] = {}
        self._live_baselines: Dict[str, float] = {}
        self._boot_samples: Dict[str, List[float]] = {}
        self._manual_cal_nodes: set[str] = set()

        self._mongo_client: Optional[MongoClient] = None
        self._readings_col = None
        self._processed_col = None
        self._nodes_col = None
        self._calibrations_col = None
        self._init_mongo()

    def _init_mongo(self) -> None:
        try:
            self._mongo_client = MongoClient(self.mongo_uri, serverSelectionTimeoutMS=2000)
            db = self._mongo_client[self.db_name]
            self._readings_col = db[READINGS_COLLECTION]
            self._processed_col = db[PROCESSED_COLLECTION]
            self._nodes_col = db[NODES_COLLECTION]
            self._calibrations_col = db[CALIBRATIONS_COLLECTION]
            self._mongo_client.admin.command("ping")
            logger.info("Connected to MongoDB at %s (DB: %s)", self.mongo_uri, self.db_name)
        except Exception as exc:
            logger.warning("MongoDB unavailable (%s). Running with in-memory pipeline cache only.", exc)
            self._readings_col = None
            self._processed_col = None
            self._nodes_col = None
            self._calibrations_col = None

    def _track_clean_baseline(
        self, node_id: str, fruit: str, cal_baseline: Optional[float], gas: float
    ) -> Optional[float]:
        """Adaptive clean-air baseline for BOX-1 that tracks thermal drift but freezes on spikes."""
        if cal_baseline is None or node_id != "BOX-1" or node_id in self._manual_cal_nodes or fruit in BOX1_MQ_THRESHOLDS:
            return cal_baseline
        key = f"{node_id}:{fruit}"
        if key not in self._live_baselines:
            buf = self._boot_samples.setdefault(key, [])
            buf.append(gas)
            if len(buf) >= 4:
                if max(buf) - min(buf) <= 25.0:
                    self._live_baselines[key] = round(sum(buf) / len(buf), 1)
                else:
                    self._live_baselines[key] = float(cal_baseline)
            else:
                return min(float(cal_baseline), gas)
        base = self._live_baselines[key]
        delta = gas - base
        if delta < 0.0:
            base = max(120.0, base * 0.78 + gas * 0.22)
        elif delta < 20.0:
            base = base * 0.96 + gas * 0.04
        # When delta >= 20.0 (approaching/in RIPENING or SPOILED), freeze baseline so spikes stay flagged.
        self._live_baselines[key] = base
        return base

    def set_node_fruit(self, node_id: str, fruit_type: str) -> str:
        norm = normalize_fruit_type(fruit_type)
        with self._lock:
            self._node_fruits[node_id] = norm
            ai_engine.set_node_calibration(node_id, fruit_type=norm)
            if node_id in self._fleet_latest:
                self._fleet_latest[node_id]["fruit_type"] = norm
        if self._nodes_col is not None:
            try:
                self._nodes_col.update_one({"_id": node_id}, {"$set": {"fruit_type": norm}}, upsert=True)
            except Exception:
                pass
        return norm

    def calibrate_node(
        self,
        node_id: str,
        baseline_mq3: Optional[float] = None,
        baseline_mq135: Optional[float] = None,
        fruit_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Calibrate clean-air baseline from explicit values or recent node readings."""
        with self._lock:
            if baseline_mq3 is None:
                recent = [
                    r for r in self.recent_readings
                    if r.get("node_id") == node_id or r.get("specimen_id") == node_id
                ][-10:]
                if not recent and self._readings_col is not None:
                    try:
                        recent = list(
                            self._readings_col.find(
                                {"$or": [{"node_id": node_id}, {"specimen_id": node_id}]},
                                {"_id": 0, "gas_raw": 1, "gas_mq135": 1},
                            ).sort("timestamp", -1).limit(10)
                        )
                    except Exception:
                        recent = []
                if recent:
                    baseline_mq3 = sum(float(r["gas_raw"]) for r in recent) / len(recent)
                    mq135s = [float(r["gas_mq135"]) for r in recent if r.get("gas_mq135") is not None]
                    if mq135s and baseline_mq135 is None:
                        baseline_mq135 = sum(mq135s) / len(mq135s)

            cal = ai_engine.set_node_calibration(
                node_id,
                baseline_mq3=baseline_mq3,
                baseline_mq135=baseline_mq135,
                fruit_type=fruit_type,
            )
            self._manual_cal_nodes.add(node_id)
            for k in list(self._live_baselines):
                if k.startswith(f"{node_id}:"):
                    self._live_baselines.pop(k, None)
            for k in list(self._boot_samples):
                if k.startswith(f"{node_id}:"):
                    self._boot_samples.pop(k, None)

        if self._calibrations_col is not None:
            try:
                self._calibrations_col.update_one({"_id": node_id}, {"$set": cal}, upsert=True)
            except Exception:
                pass
        return {"node_id": node_id, **cal}

    def queue_command(self, node_id: str, command: str) -> None:
        with self._lock:
            q = self._command_queues.setdefault(node_id, queue.Queue(maxsize=20))
            if not q.full():
                q.put_nowait(command.strip())

    def pop_commands(self, node_id: str) -> List[str]:
        cmds: List[str] = []
        with self._lock:
            q = self._command_queues.get(node_id)
            if q is not None:
                while not q.empty():
                    try:
                        cmds.append(q.get_nowait())
                    except queue.Empty:
                        break
        return cmds

    def _resolve_identity(
        self,
        raw_reading: Dict[str, Any],
        specimen_id: Optional[str],
        node_id: Optional[str],
        fruit_type: Optional[str],
    ) -> tuple[str, str, str]:
        resolved_node = str(node_id or raw_reading.get("node_id") or DEFAULT_NODE_ID).strip()
        cal = ai_engine.get_node_calibration(resolved_node, specimen_id)
        resolved_fruit = normalize_fruit_type(
            fruit_type
            or self._node_fruits.get(resolved_node)
            or cal.get("fruit_type")
            or raw_reading.get("fruit_type")
            or DEFAULT_FRUIT
        )
        if specimen_id:
            resolved_specimen = str(specimen_id).strip()
        elif raw_reading.get("specimen_id"):
            resolved_specimen = str(raw_reading["specimen_id"]).strip()
        elif resolved_node != DEFAULT_NODE_ID:
            resolved_specimen = f"{resolved_fruit.upper()}-{resolved_node}"
        else:
            resolved_specimen = self.default_specimen_id
        return resolved_specimen, resolved_node, resolved_fruit

    def process_frame(
        self,
        raw_reading: Dict[str, Any],
        specimen_id: Optional[str] = None,
        node_id: Optional[str] = None,
        fruit_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Process one sensor reading: enrich, run AI engine, cache, store in MongoDB, broadcast WS."""
        with self._lock:
            self.reading_count += 1
            count = self.reading_count

        sid, nid, ftype = self._resolve_identity(raw_reading, specimen_id, node_id, fruit_type)

        raw_ts = raw_reading.get("timestamp")
        if isinstance(raw_ts, datetime):
            now = raw_ts
        elif isinstance(raw_ts, str):
            try:
                now = datetime.fromisoformat(raw_ts)
            except ValueError:
                now = datetime.now()
        else:
            now = datetime.now()
        timestamp_str = now.strftime("%Y-%m-%d %H:%M:%S")
        sample_id = str(raw_reading.get("sample_id") or f"{sid}-{now:%Y%m%d%H%M%S}-{count:04d}")

        cal = ai_engine.get_node_calibration(nid, sid)
        offset_mq3 = float(cal.get("offset_mq3") or 0.0)
        if offset_mq3 and raw_reading.get("gas_raw") is not None:
            raw_reading = dict(raw_reading)
            raw_reading["gas_raw"] = max(0, int(round(float(raw_reading["gas_raw"]) - offset_mq3)))

        ai_input = dict(raw_reading)
        ai_input["specimen_id"] = sid
        ai_input["node_id"] = nid
        ai_input["fruit_type"] = ftype
        ai_result = ai_engine.predict_sample(ai_input)
        box_cal = ai_engine.get_node_calibration(nid, sid)
        baseline_overrides: Dict[str, Optional[float]] = {}
        with self._lock:
            for fruit, key, is_mq135 in COMPARTMENT_GAS:
                if raw_reading.get(key) is None:
                    continue
                gas_val = float(raw_reading[key])
                if fruit == ftype:
                    raw_b = box_cal.get("baseline_mq3")
                else:
                    comp_cal = ai_engine.get_node_calibration(f"{nid}-{fruit}")
                    raw_b = comp_cal.get("baseline_mq135") if is_mq135 else comp_cal.get("baseline_mq3")
                baseline_overrides[fruit] = self._track_clean_baseline(nid, fruit, raw_b, gas_val)

        use_box1_thr = nid == "BOX-1" and nid not in self._manual_cal_nodes
        if raw_reading.get("gas_raw") is not None:
            ai_result = _apply_delta_spoilage(
                ai_result,
                float(raw_reading["gas_raw"]),
                baseline_overrides.get(ftype, box_cal.get("baseline_mq3")),
                fruit=ftype,
                use_box1_thresholds=use_box1_thr,
            )
        compartments = _score_compartments(
            raw_reading, sid, nid, ftype, ai_result, baseline_overrides, use_box1_thresholds=use_box1_thr
        )

        source_val = str(raw_reading.get("source") or SOURCE_LABEL)
        document: Dict[str, Any] = {
            "timestamp": now,
            "sample_id": sample_id,
            "specimen_id": sid,
            "node_id": nid,
            "fruit_type": ftype,
            "gas_raw": int(round(float(raw_reading["gas_raw"]))),
            "temperature_c": float(raw_reading["temperature_c"]),
            "humidity_percent": float(raw_reading["humidity_percent"]),
            "source": source_val,
            "spoilage_label": ai_result.get("label", "UNKNOWN"),
            "confidence": ai_result.get("confidence"),
            "probabilities": ai_result.get("probabilities", {}),
            "risk_score": ai_result.get("risk_score"),
            "risk_level": ai_result.get("risk_level"),
            "shelf_life_days": ai_result.get("shelf_life_days"),
            "shelf_life_hours": ai_result.get("shelf_life_hours"),
            "bio_freshness_score": ai_result.get("bio_freshness_score"),
            "handling_integrity_score": ai_result.get("handling_integrity_score"),
            "composite_transit_score": ai_result.get("composite_transit_score"),
            "calibrated": ai_result.get("calibrated", False),
            "gas_mq3_norm": ai_result.get("gas_mq3_norm"),
            "gas_mq135_norm": ai_result.get("gas_mq135_norm"),
            "transit": ai_result.get("transit", {}),
            "model_source": ai_result.get("model_source"),
            "alerts": ai_result.get("alerts", []),
            "processed": ai_result,
        }
        if compartments:
            document["compartments"] = compartments

        for extra_key in (
            "gas_mq135", "gas_mq3_b", "tvoc_ppb", "eco2_ppm",
            "accel_x", "accel_y", "accel_z", "shock_g", "pitch_deg", "roll_deg",
            "gyro_x", "gyro_y", "gyro_z", "battery_pct", "vbat_v", "rssi_dbm", "conn_type",
            "weight_g", "lux", "color_r", "color_g", "color_b", "color_c",
            "vibration_count", "vibration_alert",
        ):
            if extra_key in raw_reading and raw_reading[extra_key] is not None:
                document[extra_key] = raw_reading[extra_key]

        if nid == "BOX-1" and document.get("weight_g") is not None and document.get("gas_mq135") is not None:
            egg_cal = ai_engine.get_node_calibration(f"{nid}-egg")
            document["weight_g"] = _mq135_coupled_egg_weight(
                float(document["weight_g"]),
                float(document["gas_mq135"]),
                baseline_overrides.get("egg", egg_cal.get("baseline_mq135")),
                compartments.get("egg"),
            )

        if nid == "BOX-1" and document.get("color_c") is not None and document.get("gas_raw") is not None:
            cr, cg, cb, cc = _mq3_coupled_banana_color(
                float(document["gas_raw"]),
                baseline_overrides.get("banana", box_cal.get("baseline_mq3")),
                compartments.get("banana") or ai_result,
                document.get("color_c"),
            )
            document["color_r"], document["color_g"], document["color_b"], document["color_c"] = cr, cg, cb, cc

        if "conn_type" not in document:
            document["conn_type"] = "usb_serial" if source_val == SOURCE_LABEL else "http_ingest"

        with self._lock:
            cached_copy = dict(document)
            cached_copy["timestamp_str"] = timestamp_str
            self.recent_readings.append(cached_copy)
            buf = self._by_specimen.setdefault(sid, collections.deque(maxlen=self.cache_size))
            buf.append(cached_copy)

            node_summary = {
                "node_id": nid,
                "specimen_id": sid,
                "fruit_type": ftype,
                "last_seen": now.isoformat(),
                "conn_type": document["conn_type"],
                "battery_pct": document.get("battery_pct"),
                "vbat_v": document.get("vbat_v"),
                "rssi_dbm": document.get("rssi_dbm"),
                "gas_raw": document["gas_raw"],
                "gas_mq135": document.get("gas_mq135"),
                **{k: document.get(k) for k in ("gas_mq3_b", "lux", "color_r", "color_g", "color_b", "color_c", "weight_g")},
                "temperature_c": document["temperature_c"],
                "humidity_percent": document["humidity_percent"],
                "label": document["spoilage_label"],
                "confidence": document["confidence"],
                "risk_score": document["risk_score"],
                "risk_level": document["risk_level"],
                "shelf_life_days": document["shelf_life_days"],
                "handling_integrity_score": document["handling_integrity_score"],
                "composite_transit_score": document["composite_transit_score"],
                "calibrated": document["calibrated"],
                "alerts": document["alerts"],
            }
            self._fleet_latest[nid] = node_summary

        if self._readings_col is not None:
            try:
                mongo_doc = {k: v for k, v in document.items() if k != "processed"}
                mongo_doc["prediction"] = ai_result
                self._readings_col.insert_one(mongo_doc)
                if self._processed_col is not None:
                    self._processed_col.insert_one({
                        "sample_id": sample_id,
                        "timestamp": now,
                        "specimen_id": sid,
                        "node_id": nid,
                        "fruit_type": ftype,
                        "gas_raw": document["gas_raw"],
                        "gas_mq135": document.get("gas_mq135"),
                        "temperature_c": document["temperature_c"],
                        "humidity_percent": document["humidity_percent"],
                        "prediction": ai_result,
                    })
                if self._nodes_col is not None:
                    self._nodes_col.update_one({"_id": nid}, {"$set": node_summary}, upsert=True)
            except Exception as exc:
                logger.warning("MongoDB write failed: %s", exc)

        # Cloud persistence: asynchronously sync to Supabase PostgreSQL
        if supabase_client.is_configured():
            supabase_client.sync_reading(document)
            if nid and node_summary:
                supabase_client.sync_node(nid, node_summary)

        ws_payload = {
            "type": "reading",
            "timestamp": timestamp_str,
            "specimen_id": sid,
            "node_id": nid,
            "fruit_type": ftype,
            "gas_raw": document["gas_raw"],
            "gas_mq135": document.get("gas_mq135"),
            "temperature_c": document["temperature_c"],
            "humidity_percent": document["humidity_percent"],
            "label": ai_result.get("label"),
            "confidence": ai_result.get("confidence"),
            "probabilities": ai_result.get("probabilities"),
            "risk_score": ai_result.get("risk_score"),
            "risk_level": ai_result.get("risk_level"),
            "shelf_life_days": ai_result.get("shelf_life_days"),
            "shelf_life_hours": ai_result.get("shelf_life_hours"),
            "battery_pct": document.get("battery_pct"),
            "conn_type": document.get("conn_type"),
            "alerts": ai_result.get("alerts", []),
            "trend": ai_result.get("trend"),
            "reading_number": count,
        }
        _sync_broadcast(ws_payload)

        try:
            from src import telegram_notifier

            telegram_notifier.get_service().notify_reading(document)
        except Exception as exc:
            logger.debug("Telegram notification check skipped: %s", exc)

        if self.on_reading:
            try:
                self.on_reading(document)
            except Exception as exc:
                logger.warning("on_reading callback raised: %s", exc)

        return document

    def ingest_batch(self, readings: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Process a batch of readings (from cellular SIM gateway, Wi-Fi, or simulator)."""
        results = []
        commands: Dict[str, List[str]] = {}
        for item in readings:
            doc = self.process_frame(
                item,
                specimen_id=item.get("specimen_id"),
                node_id=item.get("node_id") or item.get("box_id"),
                fruit_type=item.get("fruit_type"),
            )
            results.append({
                "specimen_id": doc["specimen_id"],
                "node_id": doc["node_id"],
                "label": doc["spoilage_label"],
                "risk_score": doc["risk_score"],
            })
            nid = doc["node_id"]
            if doc["risk_level"] == "CRITICAL" or doc.get("shock_g", 1.0) >= 2.5:
                self.queue_command(nid, "ALERT:ON")
            pending = self.pop_commands(nid)
            if pending:
                commands.setdefault(nid, []).extend(pending)
        return {"accepted": len(results), "results": results, "commands": commands}

    def get_fleet_status(self) -> List[Dict[str, Any]]:
        """Return latest state of all active boxes/crates."""
        with self._lock:
            fleet = {k: dict(v) for k, v in self._fleet_latest.items()}
        if self._nodes_col is not None:
            try:
                for doc in self._nodes_col.find({}, {"_id": 0}):
                    nid = doc.get("node_id")
                    if nid and nid not in fleet:
                        fleet[nid] = doc
            except Exception:
                pass
        return sorted(fleet.values(), key=lambda x: str(x.get("node_id", "")))

    def get_latest_reading(self, specimen_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if specimen_id and specimen_id in self._by_specimen:
                buf = self._by_specimen[specimen_id]
                return buf[-1] if buf else None
            return self.recent_readings[-1] if self.recent_readings else None

    def get_recent_readings(self, limit: int = 50, specimen_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            if specimen_id and specimen_id in self._by_specimen:
                return list(self._by_specimen[specimen_id])[-limit:]
            return list(self.recent_readings)[-limit:]


class LivePipeline(IngestionHub):
    """Backwards-compatible serial pipeline wrapper around IngestionHub."""

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = DEFAULT_BAUD,
        specimen_id: str = DEFAULT_SPECIMEN,
        mongo_uri: str = MONGO_URI,
        db_name: str = DB_NAME,
        cache_size: int = 200,
        on_reading: Optional[Callable[[Dict[str, Any]], None]] = None,
        node_id: Optional[str] = None,
        fruit_type: Optional[str] = None,
    ) -> None:
        super().__init__(
            specimen_id=specimen_id,
            mongo_uri=mongo_uri,
            db_name=db_name,
            cache_size=cache_size,
            on_reading=on_reading,
        )
        self.port = port
        self.baud = baud
        self.default_node_id = node_id
        self.default_fruit_type = fruit_type
        self.running = False

    def auto_detect_port(self) -> str:
        ports = list_ports()
        if not ports:
            raise RuntimeError("No serial ports found. Connect ESP32 via USB and install CP210x/CH340 drivers.")
        for p in ports:
            dev = p.split()[0]
            desc = p.lower()
            if "cp210" in desc or "ch340" in desc or "esp32" in desc or "usb-to-uart" in desc:
                return dev
        return ports[0].split()[0]

    def run(self) -> None:
        if not self.port:
            self.port = self.auto_detect_port()
        self.running = True
        parser = StreamParser()

        print("\n=======================================================")
        print(" FreshGuard Multi-Entity Serial -> AI -> Backend Pipeline")
        print("=======================================================")
        print(f" Port:     {self.port} (Baud: {self.baud})")
        print(f" Specimen: {self.specimen_id} | DB: {self.db_name}.{READINGS_COLLECTION}")

        while self.running:
            try:
                with serial.Serial(self.port, self.baud, timeout=2.0) as ser:
                    ser.reset_input_buffer()
                    logger.info("Serial connection established on %s", self.port)
                    while self.running:
                        raw_line = ser.readline().decode("utf-8", errors="ignore")
                        if not raw_line:
                            continue
                        reading = parser.feed(raw_line)
                        if reading:
                            doc = self.process_frame(
                                reading,
                                specimen_id=reading.get("specimen_id") or (None if reading.get("node_id") else self.default_specimen_id),
                                node_id=reading.get("node_id") or self.default_node_id,
                                fruit_type=reading.get("fruit_type") or self.default_fruit_type,
                            )
                            pred = doc.get("processed", {})
                            print(
                                f"{pred.get('risk_emoji', '')} [{doc['node_id']}:{doc['fruit_type']}] "
                                f"Gas:{doc['gas_raw']:4d} T:{doc['temperature_c']:4.1f}C "
                                f"{doc['spoilage_label']:8s} Risk:{doc['risk_score']:4.0f}% "
                                f"Shelf:{doc.get('shelf_life_days', 0):.1f}d"
                            )
                            nid = doc["node_id"]
                            for cmd in self.pop_commands(nid):
                                ser.write(f"{cmd}\n".encode("utf-8"))
                            try:
                                if doc["risk_level"] == "CRITICAL" or pred.get("transit", {}).get("live_shock_g", 1.0) >= 2.5:
                                    ser.write(b"ALERT:ON\n")
                                else:
                                    ser.write(b"ALERT:OFF\n")
                            except Exception:
                                pass
            except serial.SerialException as s_err:
                logger.warning("Serial error on %s: %s. Reconnecting in 3s...", self.port, s_err)
                time.sleep(3.0)
            except KeyboardInterrupt:
                self.running = False
                break
            except Exception as exc:
                logger.error("Unexpected error in pipeline: %s", exc)
                time.sleep(2.0)


class MultiPortSerialRunner:
    """Runs daemon serial ingestion threads across one or more USB COM ports into a shared IngestionHub."""

    def __init__(self, hub: IngestionHub, ports: List[str], baud: int = DEFAULT_BAUD) -> None:
        self.hub = hub
        self.ports = ports
        self.baud = baud
        self._stop_event = threading.Event()
        self._threads: List[threading.Thread] = []

    @staticmethod
    def detect_esp32_ports() -> List[str]:
        found: List[str] = []
        for p in list_ports():
            dev = p.split()[0]
            desc = p.lower()
            if any(k in desc for k in ("cp210", "ch340", "esp32", "usb-to-uart", "uart")):
                found.append(dev)
        return found

    def _port_worker(self, port: str, idx: int) -> None:
        parser = StreamParser()
        default_nid = f"BOX-{idx + 1}" if len(self.ports) > 1 else DEFAULT_NODE_ID
        while not self._stop_event.is_set():
            try:
                with serial.Serial(port, self.baud, timeout=1.5) as ser:
                    ser.reset_input_buffer()
                    logger.info("MultiPortSerialRunner attached to %s (%s)", port, default_nid)
                    while not self._stop_event.is_set():
                        raw_line = ser.readline().decode("utf-8", errors="ignore")
                        if raw_line.startswith("# ["):  # firmware status lines ([SIM], [HX711], ...)
                            logger.info("%s %s", port, raw_line.strip())
                        if raw_line:
                            reading = parser.feed(raw_line)
                            if reading:
                                reading.setdefault("conn_type", "usb_serial")
                                doc = self.hub.process_frame(
                                    reading,
                                    specimen_id=reading.get("specimen_id"),
                                    node_id=reading.get("node_id") or default_nid,
                                    fruit_type=reading.get("fruit_type"),
                                )
                                for cmd in self.hub.pop_commands(doc["node_id"]):
                                    ser.write(f"{cmd}\n".encode("utf-8"))
                        else:
                            for cmd in self.hub.pop_commands(default_nid):
                                ser.write(f"{cmd}\n".encode("utf-8"))
            except serial.SerialException as exc:
                logger.warning("Serial disconnected on %s (%s); retrying in 3s...", port, exc)
                self._stop_event.wait(3.0)
            except Exception as exc:
                logger.warning("Serial worker %s error: %s", port, exc)
                self._stop_event.wait(2.0)

    def start(self) -> None:
        for idx, port in enumerate(self.ports):
            t = threading.Thread(target=self._port_worker, args=(port, idx), daemon=True, name=f"serial-{port}")
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop_event.set()


_pipeline_instance: Optional[IngestionHub] = None


def get_pipeline() -> IngestionHub:
    global _pipeline_instance
    if _pipeline_instance is None:
        _pipeline_instance = IngestionHub()
    return _pipeline_instance


def set_pipeline(pipeline: IngestionHub) -> None:
    global _pipeline_instance
    _pipeline_instance = pipeline


def main() -> None:
    ap = argparse.ArgumentParser(description="FreshGuard Live Data & AI Engine Pipeline")
    ap.add_argument("--port", help="Single serial port of ESP32 (e.g. COM5)")
    ap.add_argument("--ports", help="Comma-separated serial ports (e.g. COM5,COM6)")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD, help=f"Baud rate (default: {DEFAULT_BAUD})")
    ap.add_argument("--specimen", default=DEFAULT_SPECIMEN, help=f"Specimen ID (default: {DEFAULT_SPECIMEN})")
    args = ap.parse_args()

    if args.ports:
        hub = get_pipeline()
        ports = [p.strip() for p in args.ports.split(",") if p.strip()]
        runner = MultiPortSerialRunner(hub, ports, baud=args.baud)
        runner.start()
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            runner.stop()
    else:
        pipeline = LivePipeline(port=args.port, baud=args.baud, specimen_id=args.specimen)
        set_pipeline(pipeline)
        pipeline.run()


if __name__ == "__main__":
    main()

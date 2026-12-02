"""Gemini (web-grounded) second analyst, blended with the RandomForest into ONE verdict.

fuse(pred, df, fruit_type, specimen_id) never blocks: it returns the RF prediction
unchanged until a background Gemini call for that crate has finished, then a blended
copy. No key / quota / network error -> RF-only, silently.

Env: GEMINI_API_KEY (required), GEMINI_MODEL (gemini-2.5-flash),
     GEMINI_WEIGHT (0.6 prior for Gemini), GEMINI_TTL_SEC (900).
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

from src import ai_engine
from src.produce_profiles import get_profile

logger = logging.getLogger("freshguard.gemini")

LABELS = ("FRESH", "RIPENING", "SPOILED")
SOURCE_NAME = "RF + Gemini (web)"
ERROR_BACKOFF_SEC = 300
# Only sensor columns go to Gemini — never true_label / true_remaining_days (simulator ground truth).
SENSOR_COLS = ("gas_raw", "gas_mq135", "temperature_c", "humidity_percent", "cumulative_bruise_load", "shock_g")

# ponytail: in-process cache, lost on restart; persist to Supabase if cold-start calls become a problem.
_CACHE: Dict[str, tuple] = {}  # specimen_id -> (fetched_at, result | None)
_PENDING: set = set()
_LOCK = threading.Lock()
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="gemini")


def _env(key: str, default: str = "") -> str:
    val = os.environ.get(key, "").strip()
    if val:
        return val
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#") and k.strip() == key:
                return v.strip().strip('"').strip("'")
    return default


def _weight() -> float:
    try:
        return min(1.0, max(0.0, float(_env("GEMINI_WEIGHT", "0.6"))))
    except ValueError:
        return 0.6


def parse_response(text: str) -> Optional[Dict[str, Any]]:
    """Extract and validate Gemini's JSON verdict. Returns None if unusable."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        raw = {k.upper(): float(v) for k, v in data["probabilities"].items()}
        probs = {lbl: max(0.0, raw.get(lbl, 0.0)) for lbl in LABELS}
        total = sum(probs.values())
        if total <= 0:
            return None
        probs = {k: v / total for k, v in probs.items()}
        shelf = max(0.0, float(data["shelf_life_days"]))
        conf = min(1.0, max(0.0, float(data.get("confidence", max(probs.values())))))
    except (ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return None
    return {"probabilities": probs, "shelf_life_days": shelf, "confidence": conf,
            "reason": str(data.get("reason", ""))[:300]}


def _build_prompt(pred: Dict[str, Any], df: pd.DataFrame, fruit_type: str) -> str:
    p = get_profile(fruit_type)
    tail = df.tail(30)
    lines = []
    for col in SENSOR_COLS:
        if col in tail.columns:
            s = pd.to_numeric(tail[col], errors="coerce").dropna()
            if not s.empty:
                lines.append(f"- {col}: latest={s.iloc[-1]:.2f} min={s.min():.2f} max={s.max():.2f} "
                             f"delta={s.iloc[-1] - s.iloc[0]:+.2f}")
    span = ""
    if "timestamp" in tail.columns and len(tail) > 1:
        ts = pd.to_datetime(tail["timestamp"], errors="coerce").dropna()
        if len(ts) > 1:
            span = f" over {(ts.iloc[-1] - ts.iloc[0]).total_seconds() / 3600:.1f} h"
    rf_probs = {k: round(float(v), 3) for k, v in (pred.get("probabilities") or {}).items()}
    return f"""You are a post-harvest food-spoilage expert. Assess one storage crate of {p.display_name}.
Use Google Search for published shelf-life / ethylene / VOC data for {p.display_name} at the observed temperature and humidity.

Commodity facts: optimal storage {p.optimal_temp_c[0]}-{p.optimal_temp_c[1]} °C, baseline shelf life {p.max_shelf_days} days at 25 °C, watch: {p.monitoring_focus}.
Sensors: gas_raw = MQ3 alcohol/VOC ADC (fresh baseline ~{pred.get('baseline_mq3', 480)}), gas_mq135 = MQ135 NH3/CO2/VOC ADC (baseline ~455), bruise load = cumulative mechanical damage.
Last {len(tail)} readings{span}:
{chr(10).join(lines)}
Our RandomForest says {pred.get('label')} (probabilities {rf_probs}, shelf life {pred.get('shelf_life_days')} days).

Give your own independent verdict. Reply with ONLY this JSON, nothing else:
{{"probabilities":{{"FRESH":p,"RIPENING":p,"SPOILED":p}},"shelf_life_days":x,"confidence":c,"reason":"max 2 short sentences"}}"""


def _call_gemini(prompt: str) -> Optional[Dict[str, Any]]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=_env("GEMINI_API_KEY"))
    resp = client.models.generate_content(
        model=_env("GEMINI_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.2),
    )
    return parse_response(resp.text or "")


def _worker(sid: str, prompt: str) -> None:
    result = None
    try:
        result = _call_gemini(prompt)
        if result is None:
            logger.warning("Gemini reply for %s was not valid JSON", sid)
    except Exception as e:  # quota, network, auth — never break the dashboard
        logger.warning("Gemini call failed for %s: %s", sid, type(e).__name__)
    with _LOCK:
        _CACHE[sid] = (time.time(), result)
        _PENDING.discard(sid)


def blend(pred: Dict[str, Any], g: Dict[str, Any], df: pd.DataFrame, fruit_type: str) -> Dict[str, Any]:
    """Confidence-weighted blend of RF and Gemini into a single prediction dict."""
    rf_probs = {lbl: float((pred.get("probabilities") or {}).get(lbl, 0.0)) for lbl in LABELS}
    w = _weight()
    w_g = w * g["confidence"]
    w_rf = (1 - w) * float(pred.get("confidence") or 0.0)
    if w_g + w_rf <= 0:
        w_g, w_rf = w, 1 - w
    w_g, w_rf = w_g / (w_g + w_rf), w_rf / (w_g + w_rf)

    probs = {lbl: round(w_rf * rf_probs[lbl] + w_g * g["probabilities"][lbl], 4) for lbl in LABELS}
    label = max(probs, key=probs.get)
    rf_shelf = pred.get("shelf_life_days")
    shelf = g["shelf_life_days"] if rf_shelf is None else w_rf * float(rf_shelf) + w_g * g["shelf_life_days"]
    shelf = round(shelf, 2)

    latest = df.iloc[-1]
    num = lambda k, d: float(latest[k]) if k in latest and pd.notna(latest[k]) else d  # noqa: E731
    profile = get_profile(fruit_type)
    risk, level, emoji = ai_engine.compute_risk_score(
        label, probs, num("gas_raw", 0.0), num("temperature_c", 25.0), num("humidity_percent", 60.0),
        pred.get("trend"), gas_ratio=pred.get("gas_mq3_norm"), profile=profile)
    alerts = ai_engine.generate_alerts(
        label, risk, level, shelf, pred.get("trend"), num("gas_raw", 0.0), num("temperature_c", 25.0),
        transit=pred.get("transit"), profile=profile, gas_ratio=pred.get("gas_mq3_norm"),
        battery_pct=num("battery_pct", None))

    out = dict(pred)
    out.update(label=label, probabilities=probs, confidence=max(probs.values()),
               shelf_life_days=shelf, shelf_life_hours=round(shelf * 24, 1),
               risk_score=risk, risk_level=level, risk_emoji=emoji, alerts=alerts,
               model_source=SOURCE_NAME, gemini_reason=g["reason"], gemini_status="ok",
               gemini_weight=round(w_g, 2))
    return out


def fuse(pred: Optional[Dict[str, Any]], df: pd.DataFrame, fruit_type: str, specimen_id: str) -> Optional[Dict[str, Any]]:
    """Return the single blended verdict (or the RF one while Gemini is pending/unavailable)."""
    if not pred or df is None or df.empty:
        return pred
    if not _env("GEMINI_API_KEY"):
        return {**pred, "gemini_status": "off"}

    now = time.time()
    ttl = float(_env("GEMINI_TTL_SEC", "900"))
    with _LOCK:
        fetched_at, result = _CACHE.get(specimen_id, (0.0, None))
        age = now - fetched_at
        stale = age > (ttl if result else ERROR_BACKOFF_SEC)
        if stale and specimen_id not in _PENDING:
            _PENDING.add(specimen_id)
            _POOL.submit(_worker, specimen_id, _build_prompt(pred, df, fruit_type))
        pending = specimen_id in _PENDING

    if result:
        return blend(pred, result, df, fruit_type)
    return {**pred, "gemini_status": "pending" if pending else "error"}

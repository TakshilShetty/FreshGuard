"""Supabase Cloud Database integration for FreshGuard.

Provides non-blocking cloud syncing for telemetry readings, node states,
and alert logs into PostgreSQL on Supabase via PostgREST REST API.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("freshguard.supabase")

_SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
_SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()


def _ensure_env() -> None:
    global _SUPABASE_URL, _SUPABASE_KEY
    if not _SUPABASE_URL or not _SUPABASE_KEY:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if env_path.is_file():
            for raw_line in env_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    if k == "SUPABASE_URL" and not _SUPABASE_URL:
                        _SUPABASE_URL = v.rstrip("/")
                    elif k == "SUPABASE_KEY" and not _SUPABASE_KEY:
                        _SUPABASE_KEY = v


def is_configured() -> bool:
    """Return True if Supabase URL and Key are available."""
    _ensure_env()
    return bool(_SUPABASE_URL and _SUPABASE_KEY)


def get_config() -> Dict[str, str]:
    _ensure_env()
    return {
        "url": _SUPABASE_URL,
        "configured": str(is_configured()),
        "project_id": os.environ.get("SUPABASE_PROJECT_ID", ""),
    }


_col_state: Dict[str, Dict[str, Any]] = {}


def _has_column(name: str) -> bool:
    """True once `readings.<name>` exists (re-probed every 60 s). Sending an unknown column would make PostgREST reject the whole row."""
    import time
    st = _col_state.setdefault(name, {"ok": False, "checked": 0.0})
    if st["ok"] or time.time() - st["checked"] < 60:
        return st["ok"]
    st["checked"] = time.time()
    try:
        req = urllib.request.Request(f"{_SUPABASE_URL}/rest/v1/readings?select={name}&limit=1", headers=_postgrest_headers())
        with urllib.request.urlopen(req, timeout=3.0):
            st["ok"] = True
    except Exception:
        pass
    return st["ok"]


def _postgrest_headers() -> Dict[str, str]:
    _ensure_env()
    return {
        "apikey": _SUPABASE_KEY,
        "Authorization": f"Bearer {_SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return f if f == f else None  # Filter out NaN
    except (ValueError, TypeError):
        return None


def _safe_int(val: Any) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None


def sync_reading(document: Dict[str, Any], block: bool = False) -> None:
    """Write an ingested telemetry reading into Supabase public.readings in the background."""
    if not is_configured():
        return

    def _worker():
        try:
            pred = document.get("processed") or document.get("prediction") or {}
            transit = pred.get("transit") or {}

            # Construct clean PostgREST row
            payload = {
                "specimen_id": str(document.get("specimen_id") or "SPECIMEN-UNKNOWN"),
                "node_id": str(document.get("node_id") or "NODE-UNKNOWN"),
                "fruit_type": str(document.get("fruit_type") or "banana"),
                "gas_raw": _safe_float(document.get("gas_raw")),
                "gas_mq135": _safe_float(document.get("gas_mq135")),
                "temperature_c": _safe_float(document.get("temperature_c")),
                "humidity_percent": _safe_float(document.get("humidity_percent")),
                "weight_g": _safe_float(document.get("weight_g")),
                **{
                    col: _safe_float(document.get(col))
                    for col in ("gas_mq3_b", "shock_g", "pitch_deg", "roll_deg")
                    if _has_column(col)
                },
                **({"compartments": document["compartments"]}
                   if document.get("compartments") and _has_column("compartments") else {}),
                "lux": _safe_float(document.get("lux")),
                "color_r": _safe_int(document.get("color_r")),
                "color_g": _safe_int(document.get("color_g")),
                "color_b": _safe_int(document.get("color_b")),
                "color_c": _safe_int(document.get("color_c")),
                "vibration_count": _safe_int(document.get("vibration_count") or 0),
                "battery_pct": _safe_float(document.get("battery_pct")),
                "conn_type": str(document.get("conn_type") or "wifi"),
                "risk_score": _safe_float(pred.get("risk_score")),
                "risk_level": str(pred.get("risk_level") or "LOW"),
                "shelf_life_days": _safe_float(pred.get("shelf_life_days")),
                "bio_freshness_score": _safe_float(pred.get("bio_freshness_score")),
                "handling_integrity_score": _safe_float(pred.get("handling_integrity_score")),
                "composite_transit_score": _safe_float(pred.get("composite_transit_score")),
            }

            req = urllib.request.Request(
                f"{_SUPABASE_URL}/rest/v1/readings",
                data=json.dumps(payload).encode("utf-8"),
                headers=_postgrest_headers(),
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                pass
        except Exception as exc:
            logger.debug("Supabase reading sync ignored exception: %s", exc)

    if block:
        _worker()
    else:
        threading.Thread(target=_worker, daemon=True).start()


def sync_node(node_id: str, summary: Dict[str, Any], block: bool = False) -> None:
    """Upsert node metadata and live status into Supabase public.nodes."""
    if not is_configured():
        return

    def _worker():
        try:
            headers = _postgrest_headers()
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            payload = {
                "node_id": node_id,
                "specimen_id": str(summary.get("specimen_id") or ""),
                "fruit_type": str(summary.get("fruit_type") or ""),
                "status": str(summary.get("status") or "ONLINE"),
                "last_seen": datetime.now(timezone.utc).isoformat(),
            }
            req = urllib.request.Request(
                f"{_SUPABASE_URL}/rest/v1/nodes?on_conflict=node_id",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                pass
        except Exception as exc:
            logger.debug("Supabase node sync ignored exception: %s", exc)

    if block:
        _worker()
    else:
        threading.Thread(target=_worker, daemon=True).start()


def fetch_recent_readings(
    limit: int = 50,
    fruit_type: Optional[str] = None,
    specimen_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch latest readings from Supabase for UI or fallback queries."""
    if not is_configured():
        return []
    try:
        url = f"{_SUPABASE_URL}/rest/v1/readings?select=*&order=id.desc&limit={limit}"
        if fruit_type:
            url += f"&fruit_type=eq.{fruit_type}"
        if specimen_id:
            url += f"&specimen_id=eq.{urllib.request.quote(specimen_id)}"
        headers = _postgrest_headers()
        del headers["Prefer"]
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data if isinstance(data, list) else []
    except Exception as exc:
        logger.warning("Supabase fetch failed: %s", exc)
        return []


def fetch_distinct_specimens(limit: int = 30) -> List[str]:
    """Fetch list of distinct specimen IDs present in Supabase."""
    if not is_configured():
        return []
    try:
        readings = fetch_recent_readings(limit=100)
        seen = set()
        out = []
        for r in readings:
            sid = r.get("specimen_id")
            if sid and sid not in seen:
                seen.add(sid)
                out.append(sid)
                if len(out) >= limit:
                    break
        return out
    except Exception as exc:
        logger.debug("Supabase distinct specimens query failed: %s", exc)
        return []

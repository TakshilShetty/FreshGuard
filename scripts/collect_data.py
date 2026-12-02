"""Collect REAL readings from ESP32 (single or dual-box) and save them to data/raw/.

Usage:
  python scripts/collect_data.py --list-ports
  python scripts/collect_data.py --port COM5 --specimen BANANA-001 --fruit banana --minutes 30
  python scripts/collect_data.py --port COM5 --specimen TOMATO-001 --fruit tomato --minutes 30 --label ripe --auto-baseline

Ctrl+C stops early and still saves what was read.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

# Ensure project root is in sys.path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import ai_engine
from src import sensor_reader as sr
from src.config import DATA_DIR, DEFAULT_BAUD, DEFAULT_FRUIT, DEFAULT_NODE_ID, DEFAULT_SPECIMEN
from src.data_manager import save_dataset
from src.produce_profiles import SUPPORTED_FRUITS, normalize_fruit_type


def main() -> None:
    ap = argparse.ArgumentParser(description="Collect real sensor readings from ESP32 into data/raw/")
    ap.add_argument("--list-ports", action="store_true", help="List available serial COM ports")
    ap.add_argument("--port", help="Serial port of ESP32 (e.g. COM3, COM5, /dev/ttyUSB0)")
    ap.add_argument("--specimen", default=DEFAULT_SPECIMEN, help=f"Specimen identifier (default: {DEFAULT_SPECIMEN})")
    ap.add_argument("--node-id", default=DEFAULT_NODE_ID, help=f"Hardware node/box ID (default: {DEFAULT_NODE_ID})")
    ap.add_argument("--fruit", default=DEFAULT_FRUIT, choices=SUPPORTED_FRUITS, help="Produce entity in the box")
    ap.add_argument("--minutes", type=float, default=10, help="Duration to record in minutes (default: 10)")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD, help=f"Serial baud rate (default: {DEFAULT_BAUD})")
    ap.add_argument("--label", default=None, help="Human observation label (e.g. fresh / ripe / spoiled)")
    ap.add_argument("--auto-baseline", action="store_true", help="Record 10s clean-air baseline into calibrations.json first")
    a = ap.parse_args()

    if a.list_ports:
        print("\n".join(sr.list_ports()) or "No serial ports found.")
        return
    if not a.port:
        ap.error("--port is required (use --list-ports to find it)")

    fruit_type = normalize_fruit_type(a.fruit)
    if a.auto_baseline:
        print(f"Recording 10s clean-air baseline on {a.port} for {a.node_id} ({fruit_type})...")
        base_rows = sr.read_samples(a.port, a.baud, 10.0)
        if base_rows:
            avg_mq3 = sum(r["gas_raw"] for r in base_rows) / len(base_rows)
            mq135_vals = [r["gas_mq135"] for r in base_rows if "gas_mq135" in r]
            avg_mq135 = (sum(mq135_vals) / len(mq135_vals)) if mq135_vals else None
            cal = ai_engine.set_node_calibration(a.node_id, baseline_mq3=avg_mq3, baseline_mq135=avg_mq135, fruit_type=fruit_type)
            ai_engine.set_node_calibration(a.specimen, baseline_mq3=avg_mq3, baseline_mq135=avg_mq135, fruit_type=fruit_type)
            print("Saved clean-air baseline:", cal)

    print(f"Reading {a.port} ({fruit_type}) for {a.minutes} min... Ctrl+C to stop early.")
    rows = sr.read_samples(
        a.port,
        a.baud,
        a.minutes * 60,
        lambda r, n: print(f"{n:4d}  gas={r['gas_raw']}  mq135={r.get('gas_mq135', '-')}  {r['temperature_c']}C  {r['humidity_percent']}%"),
    )
    df = sr.build_dataframe(rows, a.specimen, a.label, fruit_type=fruit_type)
    if df.empty:
        print("No valid readings received. Check port, baud rate and wiring.")
        return

    dest = DATA_DIR / "raw" / f"{fruit_type}_{a.specimen}_{datetime.now():%Y%m%d_%H%M%S}.csv"
    res = save_dataset(df, dest, origin="real")
    print("Saved" if res.saved else "NOT saved", dest, "|", len(df), "rows")
    for msg in list(getattr(res, "errors", [])) + list(getattr(res, "warnings", [])):
        print(" -", msg)


if __name__ == "__main__":
    main()

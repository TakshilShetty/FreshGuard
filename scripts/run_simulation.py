"""CLI runner for FreshGuard multi-fruit simulation (dataset generation or live fleet streaming).

Usage:
    python scripts/run_simulation.py --mode generate
    python scripts/run_simulation.py --mode stream --fruits banana,mango,tomato,apple,strawberry --accelerated
"""
from __future__ import annotations

import argparse
import sys
import time
import urllib.request
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import API_PORT, DATA_DIR
from src.data_manager import mark_as_synthetic, save_dataset
from src.produce_profiles import SUPPORTED_FRUITS, normalize_fruit_type
from src.simulator import CrateSimState, MultiFruitSimulator, generate_multi_fruit_dataset


def _post_batch(api_url: str, frames: list[dict]) -> bool:
    if not frames:
        return True
    payload = json.dumps({"readings": frames}).encode("utf-8")
    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/api/ingest/batch",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def main() -> None:
    ap = argparse.ArgumentParser(description="FreshGuard Multi-Fruit Transit & Cellular Simulator")
    ap.add_argument("--mode", choices=["generate", "stream"], default="generate")
    ap.add_argument("--fruits", default=",".join(SUPPORTED_FRUITS), help="Comma-separated fruits (3-5)")
    ap.add_argument("--steps", type=int, default=40, help="Number of simulation steps when streaming")
    ap.add_argument("--dt-hours", type=float, default=2.5, help="Simulated hours per step")
    ap.add_argument("--interval", type=float, default=1.0, help="Wall-clock seconds between streamed ticks")
    ap.add_argument("--accelerated", action="store_true", help="Fast stream mode (0.4s interval, 4h/step)")
    ap.add_argument("--api-url", default=f"http://127.0.0.1:{API_PORT}", help="FastAPI ingest base URL")
    ap.add_argument("--direct-mongo", action="store_true", help="Write directly via IngestionHub if API server is offline")
    ap.add_argument("--no-outages", action="store_true", help="Disable simulated cellular SIM dead-zones")
    args = ap.parse_args()

    fruits = tuple(normalize_fruit_type(f) for f in args.fruits.split(",") if f.strip())

    if args.mode == "generate":
        df = generate_multi_fruit_dataset(fruits=fruits)
        df = mark_as_synthetic(df, source_label="synthetic_physics_v3")
        dest = DATA_DIR / "processed" / "multi_fruit_sim.csv"
        res = save_dataset(df, dest, origin="synthetic", overwrite=True)
        print(f"Generated {len(df)} rows across {fruits} -> {dest} (saved={res.saved})")
        if res.errors:
            print("Errors:", res.errors)
        return

    dt_h = 4.0 if args.accelerated else args.dt_hours
    interval = 0.4 if args.accelerated else args.interval

    scenarios = ("normal", "warm_chain_break", "rough_transit", "normal", "rough_transit")
    crates = [
        CrateSimState(
            specimen_id=f"SIM-{f.upper()}-{i + 1:02d}",
            node_id=f"SIM-BOX-{i + 1}",
            fruit_type=f,
            baseline_mq3=460.0 + i * 35.0,
            baseline_mq135=445.0 + i * 30.0,
            ambient_temp_c=25.5 + (i % 3) * 1.2,
            scenario=scenarios[i % len(scenarios)],
        )
        for i, f in enumerate(fruits)
    ]

    sim = MultiFruitSimulator(crates=crates, simulate_cellular_outages=not args.no_outages)

    hub = None
    if args.direct_mongo:
        from src.pipeline import IngestionHub
        hub = IngestionHub()

    print(f"Streaming {len(crates)} simulated crates ({', '.join(fruits)}) for {args.steps} steps...")
    for _ in range(args.steps):
        tick = sim.step(dt_hours=dt_h)
        frames = tick["transmitted"]
        ok = _post_batch(args.api_url, frames)
        if not ok and hub is not None:
            for fr in frames:
                hub.process_frame(fr, specimen_id=fr["specimen_id"], node_id=fr["node_id"], fruit_type=fr["fruit_type"])
            ok = True
        status = "ONLINE" if tick["online"] else f"OFFLINE (buffered={tick['buffered_count']})"
        print(
            f"[Step {tick['step']:03d}] SIM={status} RSSI={tick['rssi_dbm']}dBm "
            f"Bat={tick['battery_pct']:.1f}% ({tick['vbat_v']}V) Sent={len(frames)} ok={ok}"
        )
        time.sleep(interval)


if __name__ == "__main__":
    main()

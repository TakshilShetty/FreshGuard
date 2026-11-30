"""Stream ESP32 serial sensor readings -> AI Engine -> MongoDB / Multi-Port IngestionHub.

Usage:
    python scripts/ingest.py [--port COM5] [--ports COM5,COM6] [--specimen BANANA-LIVE] [--baud 115200]
Ctrl+C stops.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Ensure project root is in sys.path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import DEFAULT_BAUD, DEFAULT_FRUIT, DEFAULT_NODE_ID, DEFAULT_SPECIMEN
from src.pipeline import LivePipeline, MultiPortSerialRunner, get_pipeline
from src.produce_profiles import SUPPORTED_FRUITS


def main() -> None:
    ap = argparse.ArgumentParser(description="Stream ESP32 serial sensor readings through AI Engine into MongoDB")
    ap.add_argument("--port", help="Serial port of ESP32 (auto-detected if omitted)")
    ap.add_argument("--ports", help="Comma-separated serial ports (e.g. COM5,COM6)")
    ap.add_argument("--specimen", default=DEFAULT_SPECIMEN, help=f"Specimen label (default: {DEFAULT_SPECIMEN})")
    ap.add_argument("--node-id", default=DEFAULT_NODE_ID, help=f"Node/Box ID (default: {DEFAULT_NODE_ID})")
    ap.add_argument("--fruit", default=DEFAULT_FRUIT, choices=SUPPORTED_FRUITS, help="Produce entity in box")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD, help=f"Serial baud rate (default: {DEFAULT_BAUD})")
    a = ap.parse_args()

    if a.ports:
        hub = get_pipeline()
        ports = [p.strip() for p in a.ports.split(",") if p.strip()]
        runner = MultiPortSerialRunner(hub, ports, baud=a.baud)
        runner.start()
        print(f"Streaming multi-port ESP32s: {ports} (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            runner.stop()
    else:
        pipeline = LivePipeline(
            port=a.port,
            baud=a.baud,
            specimen_id=a.specimen,
            node_id=a.node_id,
            fruit_type=a.fruit,
        )
        pipeline.run()


if __name__ == "__main__":
    main()

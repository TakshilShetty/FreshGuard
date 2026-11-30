"""Live End-to-End Multi-Connection Ingestion Hub for FreshGuard.

Supports:
- Single & Multi-Port USB Serial (including 1 ESP32 streaming Box 1 + Box 2)
- Cellular SIM (A7670C / SIM800L) & Wi-Fi HTTP batch ingestion via FastAPI
- Simulated 5-fruit transit crates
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

        ai_input = dict(raw_reading)
        ai_input["specimen_id"] = sid
        ai_input["node_id"] = nid
        ai_input["fruit_type"] = ftype
        ai_result = ai_engine.predict_sample(ai_input)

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

        for extra_key in (
            "gas_mq135", "tvoc_ppb", "eco2_ppm",
            "accel_x", "accel_y", "accel_z", "shock_g", "pitch_deg", "roll_deg",
            "gyro_x", "gyro_y", "gyro_z", "battery_pct", "vbat_v", "rssi_dbm", "conn_type",
        ):
            if extra_key in raw_reading and raw_reading[extra_key] is not None:
                document[extra_key] = raw_reading[extra_key]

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

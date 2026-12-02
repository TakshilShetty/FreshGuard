"""FreshGuard Backend API Server with Multi-Connection Ingestion, Fleet State & WebSockets.

Run with:
    python -m src.server
    uvicorn src.server:app --port 8000 --reload
"""
from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from pymongo import MongoClient

from src import ai_engine, supabase_client, telegram_notifier
from src.config import API_HOST, API_PORT, DB_NAME, MONGO_URI, READINGS_COLLECTION
from src.pipeline import (
    MultiPortSerialRunner,
    get_pipeline,
    register_ws_client,
    set_ws_loop,
    unregister_ws_client,
)
from src.produce_profiles import SUPPORTED_FRUITS, normalize_fruit_type
from src.sensor_reader import list_ports


class SensorReadingInput(BaseModel):
    gas_raw: float = Field(..., ge=0, le=4095, description="MQ-3 raw ADC count (0-4095)")
    gas_mq135: Optional[float] = Field(None, ge=0, le=4095, description="MQ-135 raw ADC count (0-4095)")
    gas_mq3_b: Optional[float] = Field(None, ge=0, le=4095, description="2nd MQ-3 (tomato compartment) raw ADC count")
    temperature_c: float = Field(..., description="Ambient temperature in degrees Celsius")
    humidity_percent: float = Field(..., ge=0, le=100, description="Relative humidity percentage (0-100)")
    fruit_type: Optional[str] = Field(None, description="Produce entity (banana, egg, tomato, etc.)")
    node_id: Optional[str] = Field(None, description="Hardware node/box identifier (e.g. BOX-1, BOX-2)")
    box_id: Optional[str] = Field(None, description="Alias for node_id accepted from legacy firmware")
    specimen_id: Optional[str] = Field(None, description="Specimen batch identifier")
    weight_g: Optional[float] = Field(None, description="Egg compartment weight in grams from HX711 load cell")
    color_r: Optional[float] = Field(None, description="TCS34725 Red channel count (Banana compartment)")
    color_g: Optional[float] = Field(None, description="TCS34725 Green channel count (Banana compartment)")
    color_b: Optional[float] = Field(None, description="TCS34725 Blue channel count (Banana compartment)")
    color_c: Optional[float] = Field(None, description="TCS34725 Clear/intensity channel count")
    lux: Optional[float] = Field(None, description="Ambient illuminance in lux from TCS34725")
    vibration_count: Optional[int] = Field(None, description="Vibration / shock pulse counter from vibration sensor")
    vibration_alert: Optional[bool] = Field(None, description="Vibration threshold alert flag")
    accel_x: Optional[float] = None
    accel_y: Optional[float] = None
    accel_z: Optional[float] = None
    gyro_x: Optional[float] = None
    gyro_y: Optional[float] = None
    gyro_z: Optional[float] = None
    shock_g: Optional[float] = None
    pitch_deg: Optional[float] = None
    roll_deg: Optional[float] = None
    battery_pct: Optional[float] = Field(None, ge=0, le=100)
    vbat_v: Optional[float] = None
    rssi_dbm: Optional[float] = None
    conn_type: Optional[str] = None
    timestamp: Optional[str] = None
    source: Optional[str] = None


class BatchIngestInput(BaseModel):
    readings: List[SensorReadingInput]


class CalibrationInput(BaseModel):
    baseline_mq3: Optional[float] = Field(None, gt=10, le=4095)
    baseline_mq135: Optional[float] = Field(None, gt=10, le=4095)
    fruit_type: Optional[str] = None


class FruitAssignmentInput(BaseModel):
    fruit_type: str


class CommandInput(BaseModel):
    command: str


class SimulationStartInput(BaseModel):
    fruits: List[str] = Field(default_factory=lambda: list(SUPPORTED_FRUITS))
    dt_hours: float = Field(default=3.0, gt=0.05, le=24.0)
    interval_sec: float = Field(default=1.5, ge=0.2, le=30.0)
    simulate_outages: bool = True


class TelegramConfigInput(BaseModel):
    enabled: Optional[bool] = None
    bot_token: Optional[str] = None
    clear_token: bool = False
    chat_id: Optional[str] = None
    cooldown_sec: Optional[int] = Field(None, ge=10, le=86400)
    shelf_life_warn_hours: Optional[float] = Field(None, ge=0.0, le=720.0)
    notify_high_risk: Optional[bool] = None
    notify_shock_tilt: Optional[bool] = None
    notify_low_battery: Optional[bool] = None
    notify_simulated: Optional[bool] = None
    public_url: Optional[str] = None


class TelegramDetectInput(BaseModel):
    bot_token: Optional[str] = None


_serial_runner: Optional[MultiPortSerialRunner] = None
_sim_thread: Optional[threading.Thread] = None
_sim_stop = threading.Event()
_sim_status: Dict[str, Any] = {"running": False, "step": 0, "fruits": []}


def _sim_worker(cfg: SimulationStartInput) -> None:
    from src.simulator import CrateSimState, MultiFruitSimulator

    hub = get_pipeline()
    fruits = [normalize_fruit_type(f) for f in cfg.fruits] or list(SUPPORTED_FRUITS)
    scenarios = ("normal", "warm_chain_break", "rough_transit", "normal", "rough_transit")
    crates = [
        CrateSimState(
            specimen_id=f"SIM-{f.upper()}-{i + 1:02d}",
            node_id=f"SIM-BOX-{i + 1}",
            fruit_type=f,
            baseline_mq3=470.0 + i * 35.0,
            baseline_mq135=450.0 + i * 30.0,
            ambient_temp_c=25.5 + (i % 3) * 1.4,
            scenario=scenarios[i % len(scenarios)],
        )
        for i, f in enumerate(fruits)
    ]
    sim = MultiFruitSimulator(crates=crates, simulate_cellular_outages=cfg.simulate_outages)
    _sim_status.update({"running": True, "step": 0, "fruits": fruits})
    while not _sim_stop.is_set():
        tick = sim.step(dt_hours=cfg.dt_hours)
        if tick["transmitted"]:
            hub.ingest_batch(tick["transmitted"])
        _sim_status.update({
            "running": True,
            "step": tick["step"],
            "online": tick["online"],
            "battery_pct": tick["battery_pct"],
            "buffered_count": tick["buffered_count"],
        })
        _sim_stop.wait(cfg.interval_sec)
    _sim_status["running"] = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _serial_runner
    set_ws_loop(asyncio.get_running_loop())

    ports_env = os.environ.get("FRESHGUARD_SERIAL_PORTS", "").strip()
    if ports_env:
        if ports_env.lower() == "auto":
            ports = MultiPortSerialRunner.detect_esp32_ports()
        else:
            ports = [p.strip() for p in ports_env.split(",") if p.strip()]
        if ports:
            _serial_runner = MultiPortSerialRunner(get_pipeline(), ports)
            _serial_runner.start()

    if os.environ.get("FRESHGUARD_SIMULATE", "").strip().lower() in ("1", "true", "yes"):
        start_simulation(SimulationStartInput())

    if os.environ.get("FRESHGUARD_TELEGRAM_POLLING", "1").strip().lower() not in ("0", "false", "no"):
        telegram_notifier.get_service().start_polling(fleet_provider=lambda: get_pipeline().get_fleet_status())

    try:
        yield
    finally:
        _sim_stop.set()
        telegram_notifier.get_service().stop_polling()
        if _serial_runner is not None:
            _serial_runner.stop()


app = FastAPI(
    title="FreshGuard Multi-Fruit Sensor & AI Engine API",
    description=(
        "Unified backend service supporting dual-box ESP32 USB/Wi-Fi/SIM cellular ingestion, "
        "multi-fruit spoilage AI inference, per-node calibration, and real-time WebSockets."
    ),
    version="3.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_mongo_db():
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
        return client[DB_NAME]
    except Exception:
        return None


@app.get("/")
def root():
    return {
        "service": "FreshGuard Multi-Fruit Sensor & AI Engine API",
        "version": "3.0.0",
        "status": "online",
        "timestamp": datetime.now().isoformat(),
        "supported_fruits": list(SUPPORTED_FRUITS),
        "capabilities": [
            "3-entity classification (banana, tomato, egg)",
            "Dual-box shared ESP32 + cellular SIM batch ingestion",
            "Per-node clean-air baseline calibration",
            "Shelf-life estimation (days/hours) & transit bruise scoring",
            "Real-time WebSocket streaming",
        ],
        "endpoints": {
            "status": "/api/status",
            "fleet": "/api/fleet",
            "ingest": "/api/ingest",
            "ingest_batch": "/api/ingest/batch",
            "latest_reading": "/api/readings/latest",
            "history": "/api/readings/history",
            "predict": "/api/predict",
            "calibrate_node": "/api/nodes/{node_id}/calibrate",
            "assign_fruit": "/api/nodes/{node_id}/fruit",
            "node_command": "/api/nodes/{node_id}/command",
            "simulation_start": "/api/simulation/start",
            "simulation_stop": "/api/simulation/stop",
            "reload_model": "/api/model/reload",
            "model_info": "/api/model/info",
            "trend": "/api/trend",
            "websocket": "ws://localhost:8000/ws/live",
        },
    }


@app.get("/api/status")
def get_system_status():
    db = get_mongo_db()
    mongo_ok = False
    doc_count = 0
    if db is not None:
        try:
            doc_count = db[READINGS_COLLECTION].count_documents({})
            mongo_ok = True
        except Exception:
            mongo_ok = False

    bundle, path = ai_engine.load_model_bundle()
    classifier, regressor = ai_engine._get_classifier_and_regressor(bundle)

    model_info = {
        "available": classifier is not None,
        "source": "trained_model" if classifier is not None else "baseline_heuristic",
        "file": path.name if path else None,
        "version": bundle.get("version", "unknown") if isinstance(bundle, dict) else None,
        "has_classifier": classifier is not None,
        "has_regressor": regressor is not None,
        "classes": [str(c) for c in getattr(classifier, "classes_", [])] if classifier else ["FRESH", "RIPENING", "SPOILED"],
        "supported_fruits": bundle.get("supported_fruits", list(SUPPORTED_FRUITS)) if isinstance(bundle, dict) else list(SUPPORTED_FRUITS),
        "dataset_info": bundle.get("dataset_info") if isinstance(bundle, dict) else None,
    }

    ports = list_ports()
    hub = get_pipeline()

    return {
        "status": "healthy",
        "hardware": {
            "available_ports": ports,
            "connected": len(ports) > 0,
        },
        "database": {
            "connected": mongo_ok,
            "database": DB_NAME,
            "readings_collection": READINGS_COLLECTION,
            "total_documents": doc_count,
        },
        "supabase": supabase_client.get_config(),
        "fleet": {
            "active_nodes": len(hub.get_fleet_status()),
            "calibrations": ai_engine.list_calibrations(),
            "simulation": _sim_status,
        },
        "ai_engine": model_info,
        "timestamp": datetime.now().isoformat(),
    }


@app.get("/api/fleet")
def get_fleet():
    """Return latest live telemetry & AI summary across all active crates/boxes."""
    hub = get_pipeline()
    nodes = hub.get_fleet_status()
    return {
        "count": len(nodes),
        "nodes": nodes,
        "calibrations": ai_engine.list_calibrations(),
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/ingest")
def ingest_single(reading: SensorReadingInput):
    """Ingest a single telemetry frame from ESP32 Wi-Fi, USB forwarder, or simulator."""
    hub = get_pipeline()
    payload = reading.model_dump(exclude_none=True)
    nid = payload.get("node_id") or payload.get("box_id")
    doc = hub.process_frame(
        payload,
        specimen_id=payload.get("specimen_id"),
        node_id=nid,
        fruit_type=payload.get("fruit_type"),
    )
    cmds = hub.pop_commands(doc["node_id"])
    return {
        "accepted": 1,
        "specimen_id": doc["specimen_id"],
        "node_id": doc["node_id"],
        "fruit_type": doc["fruit_type"],
        "prediction": doc["processed"],
        "commands": cmds,
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/ingest/batch")
def ingest_batch(batch: BatchIngestInput):
    """Ingest batched frames (ideal for A7670C/SIM800L cellular bursts and dual-box payloads)."""
    hub = get_pipeline()
    items = [r.model_dump(exclude_none=True) for r in batch.readings]
    res = hub.ingest_batch(items)
    return {**res, "timestamp": datetime.now().isoformat()}


@app.post("/api/nodes/{node_id}/calibrate")
def calibrate_node(node_id: str, body: CalibrationInput = CalibrationInput()):
    """Capture/set clean-air baseline ADC values for a specific node or box."""
    hub = get_pipeline()
    cal = hub.calibrate_node(
        node_id,
        baseline_mq3=body.baseline_mq3,
        baseline_mq135=body.baseline_mq135,
        fruit_type=body.fruit_type,
    )
    return {"calibrated": True, "calibration": cal, "timestamp": datetime.now().isoformat()}


@app.post("/api/nodes/{node_id}/fruit")
def assign_node_fruit(node_id: str, body: FruitAssignmentInput):
    """Assign a produce type (banana/tomato/egg) to a box/node."""
    hub = get_pipeline()
    assigned = hub.set_node_fruit(node_id, body.fruit_type)
    return {"node_id": node_id, "fruit_type": assigned, "timestamp": datetime.now().isoformat()}


@app.post("/api/nodes/{node_id}/command")
def send_node_command(node_id: str, body: CommandInput):
    """Queue a hardware actuator command (ALERT:ON, ALERT:OFF, RESET_TRIP, HW:CHECK)."""
    hub = get_pipeline()
    hub.queue_command(node_id, body.command)
    return {"queued": True, "node_id": node_id, "command": body.command}


@app.post("/api/simulation/start")
def start_simulation(cfg: SimulationStartInput = SimulationStartInput()):
    global _sim_thread
    if _sim_thread is not None and _sim_thread.is_alive():
        return {"started": False, "reason": "Simulation already running", "status": _sim_status}
    _sim_stop.clear()
    _sim_thread = threading.Thread(target=_sim_worker, args=(cfg,), daemon=True, name="freshguard-sim")
    _sim_thread.start()
    return {"started": True, "fruits": cfg.fruits}


@app.post("/api/simulation/stop")
def stop_simulation():
    _sim_stop.set()
    _sim_status["running"] = False
    return {"stopped": True, "status": _sim_status}


@app.get("/api/simulation/status")
def simulation_status():
    return _sim_status


@app.get("/api/readings/latest")
def get_latest_reading(specimen: Optional[str] = None):
    db = get_mongo_db()
    if db is not None:
        try:
            query = {"specimen_id": specimen} if specimen else {}
            doc = db[READINGS_COLLECTION].find_one(query, {"_id": 0}, sort=[("timestamp", -1)])
            if doc:
                if isinstance(doc.get("timestamp"), datetime):
                    doc["timestamp"] = doc["timestamp"].isoformat()
                return doc
        except Exception:
            pass
    cached = get_pipeline().get_latest_reading(specimen_id=specimen)
    if cached:
        return cached
    raise HTTPException(status_code=404, detail="No readings found")


@app.get("/api/readings/history")
def get_readings_history(limit: int = 50, specimen: Optional[str] = None):
    limit = max(1, min(limit, 500))
    db = get_mongo_db()
    if db is not None:
        try:
            query = {"specimen_id": specimen} if specimen else {}
            docs = list(db[READINGS_COLLECTION].find(query, {"_id": 0}).sort("timestamp", -1).limit(limit))[::-1]
            for d in docs:
                if isinstance(d.get("timestamp"), datetime):
                    d["timestamp"] = d["timestamp"].isoformat()
            if docs:
                return {"specimen": specimen or "all", "count": len(docs), "readings": docs}
        except Exception:
            pass
    cached = get_pipeline().get_recent_readings(limit=limit, specimen_id=specimen)
    return {"specimen": specimen or "all", "count": len(cached), "readings": cached}


@app.post("/api/predict")
def predict_sample(reading: SensorReadingInput):
    """Run the AI pipeline on a single sensor reading."""
    sample_dict = reading.model_dump(exclude_none=True)
    prediction = ai_engine.predict_sample(sample_dict)
    return {
        "input": sample_dict,
        "prediction": prediction,
        "timestamp": datetime.now().isoformat(),
    }


@app.post("/api/model/reload")
def reload_model():
    ai_engine._CACHED_BUNDLE = None
    ai_engine._CACHED_MTIME = 0.0
    bundle, path = ai_engine.load_model_bundle()
    classifier, regressor = ai_engine._get_classifier_and_regressor(bundle)
    return {
        "reloaded": True,
        "model_file": path.name if path else None,
        "classifier_loaded": classifier is not None,
        "regressor_loaded": regressor is not None,
        "version": bundle.get("version") if isinstance(bundle, dict) else None,
        "timestamp": datetime.now().isoformat(),
    }


@app.get("/api/model/info")
def model_info():
    bundle, path = ai_engine.load_model_bundle()
    if bundle is None:
        return {"loaded": False, "info": "No model file found in models/ directory."}

    classifier, regressor = ai_engine._get_classifier_and_regressor(bundle)
    features = bundle.get("features") if isinstance(bundle, dict) else ai_engine.STANDARD_FEATURES
    return {
        "loaded": True,
        "file": path.name if path else None,
        "version": bundle.get("version") if isinstance(bundle, dict) else "legacy",
        "supported_fruits": bundle.get("supported_fruits", ["banana"]) if isinstance(bundle, dict) else ["banana"],
        "classifier": {
            "type": type(classifier).__name__ if classifier else None,
            "classes": [str(c) for c in getattr(classifier, "classes_", [])],
            "n_estimators": getattr(classifier, "n_estimators", None),
            "feature_importances": dict(zip(
                features,
                [round(float(x), 4) for x in getattr(classifier, "feature_importances_", [])]
            )) if classifier else None,
        },
        "regressor": {
            "type": type(regressor).__name__ if regressor else None,
            "available": regressor is not None,
        },
        "features": features,
        "dataset_info": bundle.get("dataset_info") if isinstance(bundle, dict) else None,
        "thresholds": bundle.get("thresholds") if isinstance(bundle, dict) else None,
    }


@app.get("/api/trend")
def get_trend(specimen: Optional[str] = None):
    tracker = ai_engine.get_trend_tracker(specimen)
    return {"specimen": specimen or "default", "trend": tracker.get_trend(), "timestamp": datetime.now().isoformat()}


@app.get("/api/telegram/status")
def telegram_status():
    """Return masked Telegram bot configuration and recent delivery status."""
    return {**telegram_notifier.get_service().get_status(), "timestamp": datetime.now().isoformat()}


@app.post("/api/telegram/config")
def telegram_update_config(body: TelegramConfigInput):
    """Update Telegram bot token, chat_id, cooldown, or trigger flags."""
    svc = telegram_notifier.get_service()
    cfg = svc.update_config(body.model_dump(exclude_unset=True))
    if os.environ.get("FRESHGUARD_TELEGRAM_POLLING", "1").strip().lower() not in ("0", "false", "no") and cfg.bot_token:
        svc.start_polling(fleet_provider=lambda: get_pipeline().get_fleet_status())
    return {"saved": True, **svc.get_status(), "timestamp": datetime.now().isoformat()}


@app.post("/api/telegram/detect-chat")
def telegram_detect_chat(body: TelegramDetectInput = TelegramDetectInput()):
    """Discover recent Telegram chats/chat_ids from getUpdates."""
    res = telegram_notifier.get_service().detect_recent_chats(body.bot_token)
    return {**res, "timestamp": datetime.now().isoformat()}


@app.post("/api/telegram/test")
def telegram_send_test():
    """Send an immediate verification ping to the configured Telegram chat."""
    res = telegram_notifier.get_service().send_test_alert()
    return {**res, "timestamp": datetime.now().isoformat()}


@app.post("/api/telegram/webhook")
def telegram_webhook(update: Dict[str, Any]):
    """Receive incoming Telegram Bot webhook updates when exposed over HTTPS (e.g. Cloudflare Tunnel)."""
    reply = telegram_notifier.get_service().handle_update(
        update,
        fleet_provider=lambda: get_pipeline().get_fleet_status(),
    )
    return {"ok": True, "replied": reply is not None}


@app.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    set_ws_loop(asyncio.get_running_loop())
    await websocket.accept()
    register_ws_client(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            if data.strip().lower() == "ping":
                await websocket.send_text('{"type": "pong"}')
    except WebSocketDisconnect:
        pass
    finally:
        unregister_ws_client(websocket)


def main():
    import uvicorn

    uvicorn.run("src.server:app", host=API_HOST, port=API_PORT, reload=False)


if __name__ == "__main__":
    main()

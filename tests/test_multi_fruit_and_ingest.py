import json
import pandas as pd
import pytest

from src import ai_engine
from src.pipeline import IngestionHub, set_pipeline
from src.produce_profiles import PRODUCE_PROFILES, SUPPORTED_FRUITS, get_profile, normalize_fruit_type
from src.sensor_reader import StreamParser, build_dataframe, parse_json_packet, parse_line


@pytest.fixture(autouse=True)
def isolated_calibrations(tmp_path, monkeypatch):
    cal_file = tmp_path / "calibrations.json"
    monkeypatch.setattr(ai_engine, "CALIBRATIONS_PATH", cal_file)
    monkeypatch.setattr(ai_engine, "_CALIBRATIONS", {})
    monkeypatch.setattr(ai_engine, "_CALIBRATIONS_LOADED", True)
    ai_engine.reset_trackers()
    yield
    ai_engine.reset_trackers()


def test_produce_profiles_cover_exactly_three_entities():
    assert SUPPORTED_FRUITS == ("banana", "tomato", "egg")
    assert set(PRODUCE_PROFILES) == set(SUPPORTED_FRUITS)
    for fruit in SUPPORTED_FRUITS:
        prof = get_profile(fruit)
        assert prof.key == fruit
        assert prof.max_shelf_days > 0
        assert prof.ripening_ratio_thresh < prof.spoiled_ratio_thresh
    assert normalize_fruit_type("Tomatoes") == "tomato"
    assert normalize_fruit_type("EGGS") == "egg"
    # removed entities fall back to the default and are flagged unsupported
    assert normalize_fruit_type("mango") == "banana"
    from src.produce_profiles import is_supported_entity
    assert not is_supported_entity("strawberry")
    assert is_supported_entity("Eggs") and is_supported_entity(None)
    assert normalize_fruit_type("unknown_item") == "banana"


def test_clean_air_baseline_calibration_prevents_false_spoilage():
    # High raw baseline like real COM5 MQ-3 (~2383 ADC) should classify as FRESH once calibrated
    ai_engine.set_node_calibration("COM5-BOX1", baseline_mq3=2383.0, baseline_mq135=1950.0, fruit_type="banana", persist=False)

    clean = ai_engine.predict_sample({
        "node_id": "COM5-BOX1",
        "specimen_id": "BANANA-COM5",
        "fruit_type": "banana",
        "gas_raw": 2383,
        "gas_mq135": 1950,
        "temperature_c": 27.0,
        "humidity_percent": 55.0,
    })
    assert clean["calibrated"] is True
    assert abs(clean["gas_mq3_norm"] - 1.0) < 0.05
    assert clean["label"] == "FRESH"

    spoiled = ai_engine.predict_sample({
        "node_id": "COM5-BOX1",
        "specimen_id": "BANANA-COM5",
        "fruit_type": "banana",
        "gas_raw": 3900,
        "gas_mq135": 3900,
        "temperature_c": 29.0,
        "humidity_percent": 68.0,
    })
    # With 2383*2.6 > 4095, check realistic mid-baseline sensor (1000 baseline -> 2800 spoiled)
    ai_engine.set_node_calibration("BOX-2", baseline_mq3=1000.0, baseline_mq135=950.0, fruit_type="tomato", persist=False)
    tomato_spoil = ai_engine.predict_sample({
        "node_id": "BOX-2",
        "specimen_id": "TOMATO-02",
        "fruit_type": "tomato",
        "gas_raw": 2600,
        "gas_mq135": 2550,
        "temperature_c": 28.0,
        "humidity_percent": 75.0,
    })
    assert tomato_spoil["label"] == "SPOILED"
    assert spoiled["risk_score"] > clean["risk_score"]


def test_per_specimen_isolation_and_no_double_counting_on_refresh():
    df_box1 = pd.DataFrame([
        {"timestamp": "2026-11-29 10:00:00", "specimen_id": "BOX-1-BANANA", "fruit_type": "banana", "gas_raw": 470, "gas_mq135": 450, "temperature_c": 25.0, "humidity_percent": 60.0, "shock_g": 1.0},
        {"timestamp": "2026-11-29 10:00:02", "specimen_id": "BOX-1-BANANA", "fruit_type": "banana", "gas_raw": 480, "gas_mq135": 455, "temperature_c": 25.1, "humidity_percent": 60.2, "shock_g": 3.4},
    ])
    df_box2 = pd.DataFrame([
        {"timestamp": "2026-11-29 10:00:00", "specimen_id": "BOX-2-EGG", "fruit_type": "egg", "gas_raw": 440, "gas_mq135": 430, "temperature_c": 22.0, "humidity_percent": 60.0, "shock_g": 1.0},
    ])

    # Call analyze_dataframe multiple times like Streamlit 2s rerun
    for _ in range(5):
        res1 = ai_engine.analyze_dataframe(df_box1, specimen_id="BOX-1-BANANA")
    res2 = ai_engine.analyze_dataframe(df_box2, specimen_id="BOX-2-EGG")

    assert res1["transit"]["severe_drops"] == 1
    assert res2["transit"]["severe_drops"] == 0


def test_dual_box_json_and_12_field_csv_parsing():
    json_line = json.dumps({
        "box_id": "BOX-2",
        "fruit_type": "egg",
        "gas_raw": 710,
        "gas_mq135": 680,
        "temperature_c": 28.4,
        "humidity_percent": 64.5,
        "accel_x": 0.04,
        "accel_y": -0.02,
        "accel_z": 0.99,
        "gyro_x": 1.25,
        "gyro_y": -0.80,
        "gyro_z": 0.12,
        "shock_g": 1.01,
        "pitch_deg": -2.3,
        "roll_deg": -1.1,
        "vbat_v": 7.9,
        "battery_pct": 75.0,
        "conn_type": "sim_4g_lte",
    })
    parsed = parse_json_packet(json_line)
    assert parsed is not None
    assert parsed["node_id"] == "BOX-2"
    assert parsed["fruit_type"] == "egg"
    assert parsed["gas_mq135"] == 680
    assert parsed["gyro_x"] == 1.25
    assert parsed["battery_pct"] == 75.0

    # Single-box minimal USB kit JSON (omitting MQ-135 & VBAT)
    single_box = parse_json_packet(json.dumps({
        "node_id": "BOX-1",
        "fruit_type": "banana",
        "gas_raw": 520,
        "temperature_c": 24.1,
        "humidity_percent": 68.0,
        "accel_x": 0.01,
        "accel_y": -0.01,
        "accel_z": 1.00,
        "shock_g": 1.00,
        "pitch_deg": 0.0,
        "roll_deg": 0.0,
        "conn_type": "usb_serial",
    }))
    assert single_box is not None
    assert "gas_mq135" not in single_box
    assert "vbat_v" not in single_box

    csv12 = "BOX-1,tomato,520,610,26.1,68.0,0.01,0.02,1.00,1.00,0.5,1.1"
    p12 = parse_line(csv12)
    assert p12 is not None
    assert p12["node_id"] == "BOX-1"
    assert p12["fruit_type"] == "tomato"
    assert p12["gas_mq135"] == 610

    parser = StreamParser()
    assert parser.feed(json_line)["node_id"] == "BOX-2"

    df = build_dataframe(
        [{"timestamp": "2026-11-29 12:00:00", "gas_raw": 500, "gas_mq135": 540, "temperature_c": 26.0, "humidity_percent": 62.0}],
        specimen_id="EGG-01",
        label="FRESH",
        fruit_type="egg",
    )
    assert df["spoilage_label"].iloc[0] == "FRESH"
    assert df["fruit_type"].iloc[0] == "egg"
    assert df["gas_mq135"].iloc[0] == 540


def test_dual_box_ingest_fleet_calibration_and_commands():
    from fastapi.testclient import TestClient
    from src.server import app

    hub = IngestionHub(mongo_uri="mongodb://invalid_test_host:9999/")
    set_pipeline(hub)
    with TestClient(app) as client:

        # Batch ingest simulating 1 ESP32 + 1 SIM uploading Box 1 + Box 2 (including gyro_x/y/z + legacy box_id)
        batch_payload = {
            "readings": [
                {
                    "node_id": "BOX-1",
                    "fruit_type": "banana",
                    "gas_raw": 490,
                    "gas_mq135": 460,
                    "temperature_c": 26.2,
                    "humidity_percent": 61.0,
                    "gyro_x": 0.45,
                    "gyro_y": -0.32,
                    "gyro_z": 0.11,
                    "battery_pct": 88.0,
                    "vbat_v": 8.16,
                    "conn_type": "sim_4g_lte",
                },
                {
                    "box_id": "BOX-2",
                    "fruit_type": "tomato",
                    "gas_raw": 475,
                    "gas_mq135": 520,
                    "temperature_c": 25.9,
                    "humidity_percent": 63.0,
                    "battery_pct": 88.0,
                    "vbat_v": 8.16,
                    "conn_type": "sim_4g_lte",
                },
            ]
        }
        r_batch = client.post("/api/ingest/batch", json=batch_payload)
        assert r_batch.status_code == 200
        assert r_batch.json()["accepted"] == 2

        r_fleet = client.get("/api/fleet")
        assert r_fleet.status_code == 200
        nodes = {n["node_id"]: n for n in r_fleet.json()["nodes"]}
        assert "BOX-1" in nodes and "BOX-2" in nodes
        assert nodes["BOX-1"]["fruit_type"] == "banana"
        assert nodes["BOX-2"]["fruit_type"] == "tomato"

        # Calibrate BOX-1 and assign fruit to BOX-2
        r_cal = client.post("/api/nodes/BOX-1/calibrate", json={"baseline_mq3": 2380.0, "baseline_mq135": 1950.0, "fruit_type": "tomato"})
        assert r_cal.status_code == 200
        assert r_cal.json()["calibration"]["baseline_mq3"] == 2380.0

        r_fr = client.post("/api/nodes/BOX-2/fruit", json={"fruit_type": "egg"})
        assert r_fr.status_code == 200
        assert r_fr.json()["fruit_type"] == "egg"

        # Queue actuator command and verify single ingest returns it
        r_cmd = client.post("/api/nodes/BOX-1/command", json={"command": "RESET_TRIP"})
        assert r_cmd.status_code == 200

        r_single = client.post("/api/ingest", json={
            "node_id": "BOX-1",
            "gas_raw": 2380,
            "gas_mq135": 1950,
            "temperature_c": 26.5,
            "humidity_percent": 58.0,
        })
        assert r_single.status_code == 200
        assert r_single.json()["prediction"]["label"] == "FRESH"
        assert "RESET_TRIP" in r_single.json()["commands"]

        # Verify /ws/live ping/pong and live ingest broadcast
        with client.websocket_connect("/ws/live") as ws:
            ws.send_text("ping")
            assert json.loads(ws.receive_text())["type"] == "pong"
            r_live = client.post("/api/ingest", json={
                "node_id": "BOX-2",
                "gas_raw": 510,
                "gas_mq135": 540,
                "temperature_c": 25.0,
                "humidity_percent": 60.0,
            })
            assert r_live.status_code == 200
            msg = json.loads(ws.receive_text())
            assert msg["type"] == "reading"
            assert msg["node_id"] == "BOX-2"


def test_egg_and_iot_hardware_ingest():
    from fastapi.testclient import TestClient
    from src.server import app
    from src.produce_profiles import ACTIVE_COMMODITIES, get_profile, normalize_fruit_type

    assert "egg" in ACTIVE_COMMODITIES
    assert "banana" in ACTIVE_COMMODITIES
    assert "tomato" in ACTIVE_COMMODITIES

    egg_prof = get_profile("egg")
    assert egg_prof.key == "egg"
    assert egg_prof.mq135_sensitivity > egg_prof.mq3_sensitivity
    assert normalize_fruit_type("eggs") == "egg"
    assert normalize_fruit_type("veggie") == "tomato"

    client = TestClient(app)
    resp = client.post("/api/ingest", json={
        "node_id": "BOX-2",
        "fruit_type": "egg",
        "gas_raw": 320,
        "gas_mq135": 650,
        "temperature_c": 12.0,
        "humidity_percent": 72.0,
        "weight_g": 58.4,
        "color_r": 120,
        "color_g": 95,
        "color_b": 60,
        "color_c": 280,
        "lux": 150.0,
        "vibration_count": 2,
        "vibration_alert": False,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["fruit_type"] == "egg"
    assert data["node_id"] == "BOX-2"

    from src.pipeline import get_pipeline
    stored = get_pipeline().recent_readings[-1]
    assert stored["weight_g"] == 58.4
    assert (stored["color_r"], stored["color_g"], stored["color_b"], stored["color_c"]) == (120, 95, 60, 280)
    assert stored["lux"] == 150.0
    assert stored["vibration_count"] == 2
    assert stored["vibration_alert"] is False


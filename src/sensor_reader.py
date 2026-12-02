"""Read ESP32 serial lines (CSV, JSON, or multi-line) into validator-ready dicts & DataFrames.

Supported serial formats:
- 3-field CSV:  gas_raw,temperature_c,humidity_percent
- 4-field CSV:  timestamp_ms,gas_raw,temperature_c,humidity_percent
- 7-field CSV:  gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g
- 9-field CSV:  gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g,pitch_deg,roll_deg
- 10-field CSV: timestamp_ms,gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,gyro_x,gyro_y,gyro_z
- 12-field CSV: box_id,fruit_type,gas_raw,gas_mq135,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g,pitch_deg,roll_deg
- JSON line:    {"box_id":"BOX-1","fruit_type":"banana","gas_raw":480,"gas_mq135":510,...}
- Multi-line:   MQ-3 Sensor Value: ..., Temperature: ..., Humidity: ...

Nothing here invents data: unreadable lines are skipped, never guessed.
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from typing import Any, Callable, Optional

import pandas as pd

SOURCE_LABEL = "esp32_mq3"
ADC_MAX = 4095


def _imu_metrics_from_xyz(raw_ax: float, raw_ay: float, raw_az: float) -> dict[str, float]:
    """Convert raw accel vector (g or m/s^2) into g's, shock_g, pitch_deg, roll_deg."""
    mag = math.sqrt(raw_ax**2 + raw_ay**2 + raw_az**2)
    if mag > 4.0:
        ax, ay, az = raw_ax / 9.80665, raw_ay / 9.80665, raw_az / 9.80665
        shock = mag / 9.80665
    else:
        ax, ay, az = raw_ax, raw_ay, raw_az
        shock = mag
    pitch = math.atan2(-ax, math.sqrt(ay**2 + az**2)) * 180.0 / math.pi
    roll = math.atan2(ay, az) * 180.0 / math.pi
    return {
        "accel_x": round(ax, 2),
        "accel_y": round(ay, 2),
        "accel_z": round(az, 2),
        "shock_g": round(shock, 2),
        "pitch_deg": round(pitch, 1),
        "roll_deg": round(roll, 1),
    }


def _valid_core_readings(gas: float, temp: float, hum: float) -> bool:
    return (
        all(math.isfinite(v) for v in (gas, temp, hum))
        and 0 <= gas <= ADC_MAX
        and -40.0 <= temp <= 80.0
        and 0 <= hum <= 100
    )


def parse_json_packet(line: str) -> Optional[dict[str, Any]]:
    """Parse a JSON-encoded dual-box or cellular telemetry packet."""
    text = line.strip()
    if not text.startswith("{"):
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    try:
        gas = float(payload.get("gas_raw", payload.get("mq3", payload.get("gas_mq3"))))
        temp = float(payload.get("temperature_c", payload.get("temp_c", payload.get("temp"))))
        hum = float(payload.get("humidity_percent", payload.get("humidity", payload.get("hum"))))
    except (TypeError, ValueError):
        return None

    if not _valid_core_readings(gas, temp, hum):
        return None

    data: dict[str, Any] = {
        "gas_raw": int(round(gas)),
        "temperature_c": round(temp, 2),
        "humidity_percent": round(hum, 2),
    }

    if payload.get("gas_mq135") is not None or payload.get("mq135") is not None:
        try:
            mq135 = float(payload.get("gas_mq135", payload.get("mq135")))
            if math.isfinite(mq135) and 0 <= mq135 <= ADC_MAX:
                data["gas_mq135"] = int(round(mq135))
        except (TypeError, ValueError):
            pass

    for str_key, aliases in (
        ("node_id", ("node_id", "box_id")),
        ("specimen_id", ("specimen_id",)),
        ("fruit_type", ("fruit_type", "fruit")),
        ("conn_type", ("conn_type", "connection")),
    ):
        for alias in aliases:
            if payload.get(alias):
                data[str_key] = str(payload[alias]).strip()
                break

    for num_key, aliases in (
        ("tvoc_ppb", ("tvoc_ppb", "tvoc")),
        ("eco2_ppm", ("eco2_ppm", "eco2")),
        ("battery_pct", ("battery_pct",)),
        ("vbat_v", ("vbat_v",)),
        ("rssi_dbm", ("rssi_dbm",)),
        ("gas_mq3_b", ("gas_mq3_b",)),
        ("lux", ("lux",)),
        ("color_r", ("color_r",)),
        ("color_g", ("color_g",)),
        ("color_b", ("color_b",)),
        ("color_c", ("color_c",)),
        ("weight_g", ("weight_g",)),
        ("vibration_count", ("vibration_count",)),
    ):
        for alias in aliases:
            if payload.get(alias) is not None:
                try:
                    val = float(payload[alias])
                    if math.isfinite(val):
                        data[num_key] = round(val, 2)
                except (TypeError, ValueError):
                    pass
                break

    if all(payload.get(k) is not None for k in ("accel_x", "accel_y", "accel_z")):
        try:
            imu = _imu_metrics_from_xyz(
                float(payload["accel_x"]),
                float(payload["accel_y"]),
                float(payload["accel_z"]),
            )
            data.update(imu)
            if payload.get("shock_g") is not None and math.isfinite(float(payload["shock_g"])):
                data["shock_g"] = round(float(payload["shock_g"]), 2)
            if payload.get("pitch_deg") is not None and math.isfinite(float(payload["pitch_deg"])):
                data["pitch_deg"] = round(float(payload["pitch_deg"]), 1)
            if payload.get("roll_deg") is not None and math.isfinite(float(payload["roll_deg"])):
                data["roll_deg"] = round(float(payload["roll_deg"]), 1)
        except (TypeError, ValueError):
            pass

    for gkey in ("gyro_x", "gyro_y", "gyro_z"):
        if payload.get(gkey) is not None:
            try:
                gval = float(payload[gkey])
                if math.isfinite(gval):
                    data[gkey] = round(gval, 3)
            except (TypeError, ValueError):
                pass

    return data


def parse_line(line: str) -> Optional[dict[str, Any]]:
    """Return dict with sensor readings or None if the line is not a reading.

    Supports:
    - JSON line packets (``{"box_id":..., "gas_raw":...}``)
    - 3-field standard: gas_raw,temperature_c,humidity_percent
    - 4-field timestamped: timestamp_ms,gas_raw,temperature_c,humidity_percent
    - 7-field IMU: gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g
    - 9-field IMU with tilt: gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g,pitch_deg,roll_deg
    - 10-field IMU timestamped: timestamp_ms,gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,gyro_x,gyro_y,gyro_z
    - 12-field dual-box: box_id,fruit_type,gas_raw,gas_mq135,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g,pitch_deg,roll_deg
    """
    stripped = line.strip()
    if not stripped:
        return None
    if stripped.startswith("{"):
        return parse_json_packet(stripped)

    parts = stripped.split(",")
    if len(parts) not in (3, 4, 7, 9, 10, 12):
        return None

    if len(parts) == 12:
        try:
            box_id = parts[0].strip()
            fruit_type = parts[1].strip().lower()
            gas = float(parts[2])
            mq135 = float(parts[3])
            temp = float(parts[4])
            hum = float(parts[5])
            ax, ay, az = float(parts[6]), float(parts[7]), float(parts[8])
            shock = float(parts[9])
            pitch, roll = float(parts[10]), float(parts[11])
        except ValueError:
            return None
        if not _valid_core_readings(gas, temp, hum) or not (0 <= mq135 <= ADC_MAX):
            return None
        data: dict[str, Any] = {
            "node_id": box_id,
            "fruit_type": fruit_type,
            "gas_raw": int(round(gas)),
            "gas_mq135": int(round(mq135)),
            "temperature_c": temp,
            "humidity_percent": hum,
        }
        if all(math.isfinite(v) for v in (ax, ay, az, shock, pitch, roll)):
            data.update({
                "accel_x": ax,
                "accel_y": ay,
                "accel_z": az,
                "shock_g": shock,
                "pitch_deg": pitch,
                "roll_deg": roll,
            })
        return data

    # Handle 10-field (timestamp_ms,gas,temp,hum,ax,ay,az,gx,gy,gz) and 4-field (timestamp_ms,gas,temp,hum)
    if len(parts) in (4, 10):
        try:
            gas, temp, hum = float(parts[1]), float(parts[2]), float(parts[3])
        except ValueError:
            return None
        if not _valid_core_readings(gas, temp, hum):
            return None

        data = {"gas_raw": int(round(gas)), "temperature_c": temp, "humidity_percent": hum}
        if len(parts) == 10:
            try:
                raw_ax, raw_ay, raw_az = float(parts[4]), float(parts[5]), float(parts[6])
                gx, gy, gz = float(parts[7]), float(parts[8]), float(parts[9])
                data.update(_imu_metrics_from_xyz(raw_ax, raw_ay, raw_az))
                data.update({
                    "gyro_x": round(gx, 3),
                    "gyro_y": round(gy, 3),
                    "gyro_z": round(gz, 3),
                })
            except ValueError:
                pass
        return data

    try:
        gas, temp, hum = float(parts[0]), float(parts[1]), float(parts[2])
    except ValueError:
        return None
    if not _valid_core_readings(gas, temp, hum):
        return None

    data = {"gas_raw": int(round(gas)), "temperature_c": temp, "humidity_percent": hum}
    if len(parts) >= 7:
        try:
            ax, ay, az, shock = float(parts[3]), float(parts[4]), float(parts[5]), float(parts[6])
            if all(math.isfinite(v) for v in (ax, ay, az, shock)):
                data.update({"accel_x": ax, "accel_y": ay, "accel_z": az, "shock_g": shock})
        except ValueError:
            pass
    if len(parts) == 9:
        try:
            pitch, roll = float(parts[7]), float(parts[8])
            if all(math.isfinite(v) for v in (pitch, roll)):
                data.update({"pitch_deg": pitch, "roll_deg": roll})
        except ValueError:
            pass
    return data


class StreamParser:
    """Stateful stream parser that processes both CSV and multi-line formatted serial streams."""

    def __init__(self) -> None:
        self._buffer: dict[str, float | int] = {}

    def feed(self, line: str) -> Optional[dict]:
        # 1. Try single-line CSV format first
        direct = parse_line(line)
        if direct is not None:
            return direct

        # 2. Key-value multi-line stream pattern matching
        mq_m = re.search(r"MQ[-_ ]?3(?:.*?Value)?\s*[:=]\s*(\d+)", line, re.IGNORECASE)
        if mq_m:
            self._buffer["gas_raw"] = int(mq_m.group(1))

        t_m = re.search(r"Temp(?:erature)?\s*[:=]\s*([0-9.]+)", line, re.IGNORECASE)
        if t_m:
            self._buffer["temperature_c"] = float(t_m.group(1))

        h_m = re.search(r"Hum(?:idity)?\s*[:=]\s*([0-9.]+)", line, re.IGNORECASE)
        if h_m:
            self._buffer["humidity_percent"] = float(h_m.group(1))

        shock_m = re.search(r"(?:Shock|Impact|Accel(?:eration)?)\s*[:=]\s*([0-9.]+)", line, re.IGNORECASE)
        if shock_m:
            self._buffer["shock_g"] = float(shock_m.group(1))

        if "gas_raw" in self._buffer and "temperature_c" in self._buffer and "humidity_percent" in self._buffer:
            g = self._buffer["gas_raw"]
            t = self._buffer["temperature_c"]
            h = self._buffer["humidity_percent"]
            shock = self._buffer.get("shock_g")
            self._buffer.clear()
            if 0 <= g <= ADC_MAX and 0 <= h <= 100 and math.isfinite(t):
                row = {"gas_raw": int(g), "temperature_c": t, "humidity_percent": h}
                if shock is not None and math.isfinite(shock):
                    row["shock_g"] = float(shock)
                return row
        return None


def list_ports() -> list[str]:
    from serial.tools import list_ports as lp
    return [f"{p.device}  ({p.description})" for p in lp.comports()]


def read_samples(port: str, baud: int = 115200, seconds: float = 600, on_sample: Optional[Callable] = None) -> list[dict]:
    """Collect readings for ``seconds`` (Ctrl+C stops early and keeps what was read)."""
    import serial  # pyserial, imported lazily so tests need no hardware

    parser = StreamParser()
    samples: list[dict] = []
    end = datetime.now().timestamp() + seconds
    try:
        with serial.Serial(port, baud, timeout=3) as ser:
            ser.reset_input_buffer()
            while datetime.now().timestamp() < end:
                row = parser.feed(ser.readline().decode("utf-8", errors="ignore"))
                if row:
                    row["timestamp"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    samples.append(row)
                    if on_sample:
                        on_sample(row, len(samples))
    except KeyboardInterrupt:
        pass
    return samples


def build_dataframe(
    samples: list[dict],
    specimen_id: str,
    label: Optional[str] = None,
    fruit_type: Optional[str] = None,
) -> pd.DataFrame:
    """Samples -> DataFrame using the validator's column names. Label is only added if YOU give one."""
    df = pd.DataFrame(samples)
    if df.empty:
        return df
    stamp = pd.to_datetime(df["timestamp"]).dt.strftime("%Y%m%d%H%M%S")
    df["sample_id"] = [f"{specimen_id}-{s}-{i:04d}" for i, s in enumerate(stamp)]
    df["specimen_id"] = specimen_id
    df["source"] = SOURCE_LABEL
    if fruit_type and "fruit_type" not in df.columns:
        df["fruit_type"] = fruit_type
    if label:
        df["spoilage_label"] = str(label).strip()
    cols = ["timestamp", "sample_id", "specimen_id", "gas_raw", "temperature_c", "humidity_percent", "source"]
    for extra in [
        "fruit_type",
        "node_id",
        "gas_mq135",
        "tvoc_ppb",
        "eco2_ppm",
        "accel_x",
        "accel_y",
        "accel_z",
        "shock_g",
        "pitch_deg",
        "roll_deg",
        "gyro_x",
        "gyro_y",
        "gyro_z",
        "battery_pct",
        "vbat_v",
        "rssi_dbm",
        "conn_type",
    ]:
        if extra in df.columns:
            cols.append(extra)
    if "spoilage_label" in df.columns:
        cols.append("spoilage_label")
    return df[cols]

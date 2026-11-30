# FreshGuard ESP32 Firmware Guide

FreshGuard includes two Arduino sketches for ESP32:

1. **`firmware/esp32_dual_box_sim/esp32_dual_box_sim.ino`** *(Recommended — Current Flagship Firmware)*
   - Modular configuration tab in `user_config.h`: runs **today** on your single-box bench kit (`ENABLE_BOX1 = true`, `ENABLE_BOX2 = false`), and scales seamlessly when your teammate finalizes & wires **Box 2**, **MQ-135**, **2S VBAT monitoring**, **Wi-Fi HTTP**, **A7670C / SIM800L cellular**, or **IRLZ44N MOSFET heater duty-cycling**.
   - Universal 6-axis IMU driver (`MPU-6050` + clones with `WHO_AM_I = 0x70/0x72/0x98`) reading **both** `0x68` (Box 1 `AD0=GND`) and `0x69` (Box 2 `AD0=3.3V`) at 50 Hz, with NVS flash persistence for **`LEVEL:ZERO`** flat mounting calibration and per-box fruit assignments (`FRUIT:BOX-1=mango`, `FRUIT:BOX-2=strawberry`).
   - Non-blocking MOSFET heater preheat (`45s` warm-up every `10 min` without ever halting 50 Hz drop/shock detection).
   - Emits strict `JSON-lines` (`node_id`, `fruit_type`, `gas_raw`, optional `gas_mq135`, `temperature_c`, `humidity_percent`, 6-axis `accel`/`gyro`/`shock_g`/`pitch_deg`/`roll_deg`, optional `vbat_v`/`battery_pct`, `conn_type`) directly compatible with `ingest.py`, `src/pipeline.py`, and FastAPI `/api/ingest/batch`.

2. **`firmware/esp32_sensor/esp32_sensor.ino`** *(Legacy CSV-only 1-Box Sketch)*
   - Emits 9-field CSV over USB Serial (`gas_raw,temperature_c,humidity_percent,accel_x,accel_y,accel_z,shock_g,pitch_deg,roll_deg`) for basic single-box testing.

---

## Quick Arduino IDE Setup

1. Install **ESP32 by Espressif Systems** in Arduino IDE **Boards Manager**.
2. Install these 3 libraries from **Library Manager**:
   - **DHT sensor library** (by Adafruit)
   - **Adafruit Unified Sensor**
   - **Adafruit MPU6050** *(also automatically drives clone `0x70` IMUs via Direct-I²C fallback)*
3. Open `FreshGuard/firmware/esp32_dual_box_sim/esp32_dual_box_sim.ino` (`user_config.h` opens as the second tab).
4. In **`user_config.h`**:
   - For your current single-box bench kit (`MQ-3` on `GPIO34`, `DHT22` on `GPIO4`, IMU on `SDA=21 / SCL=22`), leave the defaults as-is and click **Upload** (`ESP32 Dev Module`, `115200` baud).
   - Once Box 2 / extra sensors are finalized and wired, flip `ENABLE_BOX2`, `HAS_BOX1_MQ135`, `HAS_BOX2_MQ135`, or `HAS_VBAT_DIVIDER` to `true`.
5. Open **Serial Monitor** at `115200` baud (`Newline`) and run useful commands:
   - `DIAG` or `HW:CHECK` — prints detected I²C IMUs (`WHO_AM_I`), ADCs, DHT22 & NVS state
   - `LEVEL:ZERO` — zeroes `pitch_deg` and `roll_deg` when the box rests flat and saves to flash
   - `FRUIT:BOX-1=strawberry` / `FRUIT:BOX-2=mango` — changes crop type persistently without re-flashing
   - `ALERT:ON`, `MUTE`, `ALERT:OFF`, `RESET_TRIP`, `SAMPLE:NOW`

> Detailed dual-box battery, voltage divider, MOSFET, SIM module, and 8-wire umbilical schematics are documented in [POWER_AND_WIRING.md](POWER_AND_WIRING.md).

# FreshGuard

Multi-produce freshness monitoring, spoilage prediction, and transit-handling telemetry for **Banana**, **Tomato**, and **Egg** storage crates (Engineering Lab, Semester 3).

FreshGuard monitors three separate produce compartments inside a single ESP32-powered crate (`BOX-1`). Each compartment tracks its own volatile gas profile alongside shared ambient temperature, relative humidity, and physical impact/tilt readings. Live telemetry streams over Wi-Fi (or USB serial) to a local Python backend that runs per-compartment spoilage scoring, persists data to MongoDB and Supabase, and feeds both a live public web dashboard and a local Streamlit console.

---

## Monitored Compartments

| Compartment | Primary Gas Sensor | Secondary / Physical Sensing | What It Tracks |
| :--- | :--- | :--- | :--- |
| **Banana** | MQ-3 #1 (`gas_raw`, GPIO34) | TCS34725 colour sensor (I2C) | Ethanol and ester surge during ripening and fermentation, plus peel pigmentation |
| **Tomato** | MQ-3 #2 (`gas_mq3_b`, GPIO35) | Shared MPU-6050 impact sensing | VOC rise during ripening and bruise-accelerated spoilage |
| **Egg** | MQ-135 (`gas_mq135`, GPIO32) | HX711 load cell (DT 18 / SCK 19) | H2S and ammonia off-gassing, moisture weight loss, and shell shock events |

All three compartments share:
- **DHT22 (GPIO4):** Ambient crate temperature and relative humidity.
- **MPU-6050 (I2C SDA 21 / SCL 22):** Live g-force shock, drop detection, tilt (pitch/roll), and road vibration RMS.

---

## System Architecture

1. **Edge Node (ESP32):** Reads MQ-3 #1, MQ-3 #2, MQ-135, DHT22, TCS34725, HX711, and MPU-6050 on `firmware/esp32_dual_box_sim/`, then posts JSON batches over Wi-Fi HTTP every 2 seconds (or streams over USB serial).
2. **Ingestion and AI Pipeline (`src/pipeline.py`, `src/ai_engine.py`, `src/server.py`):** FastAPI accepts telemetry batches, scores Banana, Tomato, and Egg compartments independently (combining the v3 multi-produce scikit-learn bundle with calibrated per-compartment MQ spoilage thresholds and transit bruise penalties), and broadcasts live updates over WebSockets.
3. **Storage (`MongoDB` + `src/supabase_client.py`):** Stores readings locally in MongoDB and syncs them asynchronously to Supabase PostgreSQL (`readings` and `nodes` tables, including per-compartment `compartments` JSONB scores).
4. **Dashboards and Alerts:**
   - **Public Web App (`web/`):** Lightweight static frontend (Home plus `/banana`, `/tomato`, and `/egg` views) reading live readings directly from Supabase.
   - **Local Control Console (`app.py`):** Streamlit interface with fleet cards, multi-produce telemetry charts, physics simulator, calibration controls, Telegram alert settings, and crate CAD export.
   - **Telegram Alerts (`src/telegram_notifier.py`):** Optional push notifications on spoilage transitions, severe crate drops, tilt hazards, and low battery.

---

## Hardware Wiring (`BOX-1`)

Active firmware lives in `firmware/esp32_dual_box_sim/`.

| Sensor | Compartment | ESP32 Pin(s) | Notes |
| :--- | :--- | :--- | :--- |
| MQ-3 #1 | Banana | GPIO34 | 5V heater supply; AO through 10k/10k divider to keep ADC within 0-3.3V |
| MQ-3 #2 | Tomato | GPIO35 | 5V heater supply; AO through voltage divider |
| MQ-135 | Egg | GPIO32 | 5V heater supply; AO through voltage divider |
| TCS34725 | Banana | SDA 21 / SCL 22 (I2C `0x29`) | Peel RGB colour sensing |
| HX711 | Egg | DT 18 / SCK 19 | Load cell amplifier for egg weight tracking |
| DHT22 | Shared | GPIO4 | 4.7k pull-up resistor to VCC |
| MPU-6050 | Shared | SDA 21 / SCL 22 (`0x68`), INT 25 | Supports genuine and `0x70` clone IMUs |
| Status LED | Shared | GPIO2 | Onboard indicator |

Wi-Fi credentials are kept out of version control. Before flashing, create `firmware/esp32_dual_box_sim/secrets.h`:

```c
#pragma once
#define FG_WIFI_SSID "your-hotspot-name"
#define FG_WIFI_PASS "your-hotspot-password"
```

Useful serial monitor commands (115200 baud): `DIAG`, `LEVEL:ZERO`, `MQ:ZERO`, `MQ:RESET`, `HX:RAW`, `HX:TARE`, `HX:CAL=<grams>`.

---

## Project Layout

```text
FreshGuard/
├── app.py                              # Streamlit dashboard (live fleet, simulator, CAD viewer)
├── start.py                            # Unified launcher (FastAPI, Streamlit, Caddy, cloudflared)
├── requirements.txt                    # Python dependencies
├── pyproject.toml                      # Project and pytest configuration
├── .env.example                        # Environment variable template
├── src/
│   ├── ai_engine.py                    # Multi-produce v3 classifier, shelf-life regressor, transit & trend trackers
│   ├── pipeline.py                     # IngestionHub, per-compartment MQ scoring, MongoDB/Supabase sync, WS broadcast
│   ├── server.py                       # FastAPI REST & WebSocket server (/api/ingest, /api/fleet, /api/nodes/*)
│   ├── produce_profiles.py             # Biochemical, thermal (Q10), and shock profiles for banana, tomato, egg
│   ├── supabase_client.py              # Async PostgREST sync and cloud read fallback
│   ├── telegram_notifier.py            # Spoilage, drop-shock, and tilt alert notifier
│   ├── simulator.py                    # Multi-crate ripening, transit shock, and cellular outage simulator
│   ├── sensor_reader.py                # Serial CSV and JSON packet parser
│   ├── data_manager.py                 # Atomic CSV persistence and dataset provenance
│   ├── data_validator.py               # Schema and physical range checks
│   ├── gemini_advisor.py               # Optional Gemini-assisted assessment helper
│   ├── predictor.py                    # Dataframe prediction wrapper
│   └── ui_*.py                         # Streamlit theme, artwork, and reusable dashboard components
├── web/                                # Static multi-page web dashboard (Home, Banana, Tomato, Egg)
│   ├── index.src.html
│   ├── entity.src.html
│   ├── common.js
│   ├── art.js
│   ├── spore_watch.css
│   └── build.js
├── firmware/
│   └── esp32_dual_box_sim/             # Active 3-compartment ESP32 firmware
├── models/
│   ├── model.joblib                    # Trained v3 multi-produce model bundle
│   └── calibrations.json               # Per-compartment clean-air baselines
├── cad/                                # Parametric crate enclosure generator (dielines / STL)
├── scripts/                            # Data collection, MongoDB seeding, model training, PDF wiring guide
├── data/                               # Demo, external, raw, and processed datasets
└── tests/                              # Automated pytest suite
```

---

## Quick Start

### 1. Install Dependencies

Requires Python 3.10+.

```bash
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your local values (MongoDB URI, Supabase URL/key, optional Cloudflare tunnel token, Telegram credentials, or Gemini API key). Never commit `.env`.

### 2. Run the Full Pipeline

Wi-Fi HTTP ingestion mode (recommended when ESP32 posts over Wi-Fi/tunnel, avoiding duplicate serial reads):

```bash
python start.py --no-ingest
```

USB serial ingestion mode (when ESP32 is connected directly over USB):

```bash
python start.py --port COM5
```

`start.py` launches:
- FastAPI backend on port `8000`
- Streamlit dashboard on port `5000`
- Local reverse proxy (Caddy) and optional Cloudflare tunnel (`cloudflared`) if configured in `.env`

### 3. Standalone Streamlit Demo Mode

To explore the dashboard without hardware or MongoDB running:

```bash
streamlit run app.py
```

The UI falls back to Supabase cloud readings if configured, or to the built-in Banana/Tomato/Egg physics simulator.

### 4. Static Web Frontend (`web/`)

The static dashboard reads Supabase directly using the public anon key. To build and preview locally:

```bash
cd web
SUPABASE_URL="https://<project>.supabase.co" SUPABASE_ANON_KEY="<anon-key>" node build.js
python -m http.server 8091 -d dist
```

---

## Spoilage Scoring and ML Pipeline

Each incoming reading is scored independently for **Banana**, **Tomato**, and **Egg** into three states (`FRESH`, `RIPENING`, `SPOILED`) along with a 0-100 risk index, remaining shelf life, biological freshness score, handling integrity score, and composite transit score:

- **Trained Model (`models/model.joblib`, v3):** Random Forest classifier and shelf-life regressor using normalized MQ-3/MQ-135 ratios, cross-gas ratio, temperature, humidity, cumulative bruise load, and produce type. Retrain via `scripts/train_multi_fruit_model.py`.
- **Per-Compartment MQ Thresholds (`src/pipeline.py`):** Calibrated ADC stage bands for `BOX-1` prevent clean-air thermal drift or cross-sensor differences from causing false spoilage alerts:
  - **Banana (`gas_raw`):** `0-650` FRESH, `651-850` RIPENING, `>850` SPOILED
  - **Tomato (`gas_mq3_b`):** `0-700` FRESH, `701-850` RIPENING, `>850` SPOILED
  - **Egg (`gas_mq135`):** `0-750` FRESH, `751-1000` RIPENING, `>1000` SPOILED
- **Transit Impact Penalty (`src/ai_engine.py`):** Severe drop impacts and sustained rough-road vibration reduce estimated remaining shelf life according to each commodity's bruising sensitivity (`egg > tomato > banana`).

---

## CLI Utilities

- **Seed demo telemetry into MongoDB:** `python scripts/load_to_mongo.py data/demo/demo_5day_3bananas.csv`
- **Capture labeled ESP32 sensor runs:** `python scripts/collect_data.py --port COM5 --specimen BANANA-001 --minutes 30 --label ripe`
- **Run multi-produce physics simulation:** `python scripts/run_simulation.py`
- **Retrain multi-produce v3 model:** `python scripts/train_multi_fruit_model.py`
- **Generate crate CAD outputs:** `python cad/generate_crate_cad.py`

---

## Testing

If `.env` contains live Supabase credentials, override `SUPABASE_URL` before running tests so test fixtures do not write to your live database:

```powershell
$env:SUPABASE_URL="http://127.0.0.1:9"
$env:SUPABASE_KEY=""
python -m pytest tests/ -q
```

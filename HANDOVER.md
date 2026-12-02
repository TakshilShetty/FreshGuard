# FreshGuard — Handoff for the next agent

**Last updated:** 2026-12-03 · **Repo:** `TakshilShetty/FreshGuard` (branch `main`, **public** — never commit secrets)

FreshGuard is an EL-SEM-3 IoT produce-spoilage monitor. **One ESP32 box (`BOX-1`) holds three compartments: Banana, Tomato and Egg.** It streams sensor JSON to a laptop pipeline, which runs AI scoring and writes to MongoDB and Supabase. A static Vercel site and a Streamlit dashboard display the results. Telegram alerts are optional.

---

## 1. Current state (all verified working on 2026-12-03)

| Piece | State |
|---|---|
| **ESP32 → internet** | ✅ ESP32 joins the phone hotspot and HTTPS-POSTs batches every 2 s to `https://freshguard.xqv91.shop/api/ingest/batch`. The Cloudflare tunnel forwards these to the laptop's FastAPI. Supabase rows show `conn_type = wifi_http`. |
| **Laptop pipeline** | ✅ Run as `python start.py --no-ingest`, which uses Wi-Fi only (no USB serial, so readings aren't duplicated). It starts FastAPI :8000, Streamlit :5000, Caddy :8085 and `cloudflared`. The tunnel token comes from `.env`. |
| **Per-compartment AI** | ✅ `src/pipeline.py::_score_compartments` scores banana (`gas_raw`), tomato (`gas_mq3_b`) and egg (`gas_mq135`, scaled into the MQ-3 slot) separately, and stores them in the Supabase `readings.compartments` jsonb column. High-sensitivity delta scoring (`_apply_delta_spoilage`: `<+25` = `FRESH`, `+25..54` = `RIPENING`, `+55+` = `SPOILED`) + adaptive clean-air drift tracking (`IngestionHub._track_clean_baseline`, freezes on spikes). |
| **Sensor couplings (demo)** | ✅ `src/pipeline.py`: `_mq135_coupled_egg_weight` drops Egg `weight_g` (~60 g → ~56.5 g ripening → ~52.5–45 g spoiled) because HX711 hardware is offline; `_mq3_coupled_banana_color` maps Banana peel RGB (`color_r/g/b/c`) from greenish yellow (`FRESH`) → yellowish brown (`RIPENING`) → brownish → black (`SPOILED`). |
| **Public website** | ✅ https://freshguard-abcdef-6474.vercel.app: Home plus `/banana`, `/tomato` and `/egg`. Source is in `web/`. The home summary shows all 3 compartments' AI scores. |
| **Supabase** | ✅ Project ref `setjpzhbdsvfyjxirzmc` (Mumbai). Table `readings` now also has the columns `gas_mq3_b`, `shock_g`, `pitch_deg`, `roll_deg` and `compartments`. `supabase_client._has_column()` auto-probes for each column. |
| **SIM800L (cellular)** | ❌ **Abandoned for now** (user decision). The module answers AT, has signal 17–20 and 4.08 V supply, but **detects no SIM card** with either a Vodafone or an Airtel SIM (`AT+CSMINS?` → `0,0`). This is a faulty SIM holder on the board. Fix by reflowing the holder or replacing the board (an A7670C 4G module is recommended; the firmware supports it via `SIM_IS_A7670C`). |

**Laptop must stay ON** running `start.py`. The ESP32 posts to the laptop through the tunnel. Website viewers need no special network, because the site reads Supabase directly.

---

## 2. Hardware (`firmware/esp32_dual_box_sim/` is the active firmware)

| Sensor | Compartment | ESP32 pin(s) | JSON / DB column |
|---|---|---|---|
| MQ-3 #1 | Banana | GPIO34 (via 10k/10k divider) | `gas_raw` |
| TCS34725 colour | Banana | I²C SDA 21 / SCL 22 (0x29) | `color_r/g/b/c`, `lux` |
| MQ-3 #2 | Tomato | GPIO35 (via divider) | `gas_mq3_b` |
| MQ-135 | Egg | GPIO32 (via divider) | `gas_mq135` |
| HX711 load cell | Egg | DT 18 / SCK 19 | `weight_g` |
| DHT22 | shared | GPIO4 (4.7k pull-up) | `temperature_c`, `humidity_percent` |
| MPU-6050 (clone, WHO_AM_I 0x70) | shared vibration/tilt | I²C 21/22 (0x68), INT GPIO25 | `shock_g`, `pitch_deg`, `roll_deg`, `accel_*`, `gyro_*` |
| SIM800L | — | RX 26 / TX 27 | (broken, see above) |
| LED | — | GPIO2 | — |

**Serial commands (115200 baud):**
- `DIAG`: shows Wi-Fi status and MQ gains.
- `LEVEL:ZERO`
- `MQ:ZERO` / `MQ:RESET`: MQ-3 clean-air gain. Currently **RESET, i.e. raw values**; the user asked for raw.
- `HX:RAW`, `HX:TARE`, `HX:CAL=<grams>`
- `SIM:STATUS`, `SIM:AT=<cmd>`
- `FRUIT:BOX-1=<fruit>`

### Wi-Fi credentials (not in git)
`user_config.h` includes `secrets.h` if it exists; otherwise it uses placeholders. `secrets.h` is gitignored. **After cloning, create it** before flashing:
```c
// firmware/esp32_dual_box_sim/secrets.h
#pragma once
#define FG_WIFI_SSID "<hotspot name>"
#define FG_WIFI_PASS "<hotspot password>"
```
Ask the user for the values; don't commit them. Other upload settings live in `user_config.h`: `ENABLE_WIFI_UPLOAD true` and `FG_INGEST_URL` = the tunnel URL. The firmware uses `WiFiClientSecure::setInsecure()`, i.e. TLS without cert pinning.

### Build and flash (ESP32 core 4.0.0, arduino-cli)
```bash
cd firmware/esp32_dual_box_sim
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir <tmp>/fwbuild .
arduino-cli upload -p COM5 --fqbn esp32:esp32:esp32 --input-dir <tmp>/fwbuild .
```
COM5 must be free. `start.py --port COM5` holds the port, so stop it first; `--no-ingest` mode doesn't hold it. Use `PYTHONIOENCODING=utf-8` when printing serial output on Windows.

### Hardware to-dos for the user
- **MQ-3 #1 (GPIO34):** reads unstable (530 → 3900). Check its divider and GND wiring.
- **DHT22:** intermittent NaN reads. A NaN skips the whole sample. Check the GPIO4 wire and the pull-up.
- **HX711:** uncalibrated. Run `HX:RAW`, then `HX:TARE` (empty), then `HX:CAL=<known grams>`.
- **SIM800L:** see §1.

---

## 3. Running the laptop side

```powershell
cd FreshGuard
python start.py --no-ingest        # Wi-Fi mode (current). Use --port COM5 instead for USB-serial mode, but not both at once (duplicates)
```
- **Kill:**
  ```powershell
  Get-CimInstance Win32_Process | ? { $_.CommandLine -match 'start\.py' } | % { taskkill /PID $_.ProcessId /T /F }
  ```
  `cloudflared` children sometimes survive. If you restart many times, check `Get-Process cloudflared`.
- **`.env` (gitignored, local only):** `MONGO_URI`, `SUPABASE_URL`, `SUPABASE_KEY`, `CLOUDFLARE_TUNNEL_TOKEN`, `TELEGRAM_*`, `FRESHGUARD_PROXY_PORT=8085`, plus the optional `GEMINI_API_KEY` used by `src/gemini_advisor.py`. Copy `.env.example` and ask the user for the values. **Never print or commit them.**
- **Ports:** port 8080 is taken by another app on this PC; Caddy uses 8085.
- **Tunnel ingress** (configured remotely in Cloudflare):
  - `freshguard.xqv91.shop/api/*`, `/docs*`, `/openapi.json` and `/ws/*` → `127.0.0.1:8000`
  - everything else → `127.0.0.1:5000`
- **Tests:** `python -m pytest tests/ -q`. ⚠️ With `.env` Supabase credentials present, tests can write to the **live** database. Blank them first, e.g. `$env:SUPABASE_URL="http://127.0.0.1:9"`, or just run the relevant test file.

---

## 4. Website (`web/`, static, no framework)

- **Files:**
  - `common.js`: shared helpers, `FR` fruit profiles, `comp()`, `renderAssess()`, `renderAssessAll()`.
  - `index.src.html`: home page.
  - `entity.src.html`: template rendered into `banana.html`, `tomato.html` and `egg.html`.
  - `art.js`: SVG fruit art.
  - `spore_watch.css`
  - `build.js`: writes `dist/` and replaces `__SUPABASE_URL__` / `__SUPABASE_ANON_KEY__`.
- **Data:** the pages read `readings` directly from Supabase with the **anon** key (public by design; RLS allows read).
- **Deploy:**
  ```bash
  cd web && vercel --prod --yes
  ```
  - Vercel builds remotely with `SUPABASE_URL` and `SUPABASE_ANON_KEY` set in the Vercel project env. On a fresh clone, run `vercel link` to project `freshguard` in team scope `abcdef-6474` (the one in the URL).
  - ⚠️ **Do NOT use the other Vercel account on this PC (`sadine27`).** It belongs to an unrelated client site.
- **Local build:** set the 2 env vars, then `node build.js && python -m http.server 8091 -d dist`.

---

## 5. Constraints (from the user, carried over)

1. Never commit or print secrets: `.env`, `secrets.h`, `models/telegram_config.json`, tunnel token, bot token. The repo is public.
2. On Cloudflare, only touch `xqv91.shop` / `freshguard.xqv91.shop`, never any other zone on that account.
3. Six fake `BOX-2` test rows exist in Supabase `readings`. **Don't delete them without the user's explicit OK.**
4. Keep MQ-3 values raw (no `MQ:ZERO`) unless the user asks for calibration again.
5. SW-420 vibration sensor support (DO → GPIO13) was offered but **not** requested. Don't add it unless asked.
6. The user prefers short, direct answers and fast action.

---

## 6. Known gaps / suggested improvements for next agent

### High-priority / Hardware & Accuracy
- **Real HX711 & TCS34725 calibration (replace demo couplings when hardware is fixed):**
  - Currently `_mq135_coupled_egg_weight()` and `_mq3_coupled_banana_color()` in `src/pipeline.py` synthesize Egg `weight_g` moisture loss and Banana peel colour progression directly from MQ deltas because HX711 returned `x` (`GPIO 18/19` or `E+/E-/A+/A-` bridge fault) and the TCS34725 sits inside a dim box. Once HX711 is wired/calibrated (`HX:RAW`, `HX:TARE`, `HX:CAL=<g>`) and the TCS34725 has consistent LED illumination against the peel, add a flag/check so real physical measurements replace the synthesized values.
- **Persistent auto-calibrations & per-compartment baseline button in UI:**
  - `IngestionHub._track_clean_baseline()` tracks slow heater/room drift in memory while freezing above `+20` ADC, and seeds from `models/calibrations.json` (`BOX-1`: `365.0`, `BOX-1-tomato`: `445.0`, `BOX-1-egg`: `375.0`). Adding a single "Zero clean air now" endpoint/UI button (that averages the last ~5 clean frames and persists all 3 keys `BOX-1`, `BOX-1-tomato`, `BOX-1-egg`) would make room-to-room transport one-click reliable.
- **Cold-boot heater warm-up guard on ESP32:**
  - Raw MQ sensors read low (`~120–250`) for ~2–5 min after power-on before stabilizing (`~320–580`). Adding a warm-up stabilization indicator (`warmup_s` or EMA rate check) avoids false alerts during the first minutes after battery/hotspot switch-on.
- **Stabilize hardware wiring (`MQ-3 #1` & `DHT22`):**
  - `MQ-3 #1 (GPIO34)` occasionally fluctuates rapidly; `DHT22 (GPIO4)` occasionally returns `NaN` (which skips an entire ESP32 emit). Falling back to last-valid temp/RH for 1–2 cycles or logging an explicit sensor flag keeps telemetry uninterrupted.

### Website & Model Improvements
- **Website (`web/`):** Verify `https://freshguard-abcdef-6474.vercel.app/banana` has no `Light · TCS` tile (if stale, redeploy `cd web && vercel --prod --yes` under `abcdef-6474`). Also consider showing live weight-loss %, peel colour stage label ("Greenish Yellow", "Yellowish Brown", "Brownish", "Black"), and Telegram alert status on the entity pages.
- **Model retraining (`scripts/train_multi_fruit_model.py`):** `models/model.joblib` (v3) was not natively trained on `egg` (`fruit_code=5`), `weight_g`, `color_*`, or `gas_mq135`. Collecting real labeled chamber runs for Banana, Tomato, and Egg and retraining v4 will let the ML model use all sensors natively without relying on MQ-delta overrides.
- **`handling_integrity_score` calibration (`ai_engine.py`):** Reads low (`0–10`) when `BOX-1` sits tilted on a table (`pitch ~ -28°`, `roll ~ -38°`) because `TransitTracker` penalizes tilt from `0°` rather than relative to mounted orientation (`LEVEL:ZERO`).
- **Supabase `alerts` table:** Exists in Supabase (`setjpzhbdsvfyjxirzmc`) but is not yet populated by `src/supabase_client.py`.
- **Security (public API auth):** `https://freshguard.xqv91.shop/api/*` (ingest, node commands, simulation) is currently unauthenticated via the tunnel. Require a shared-secret header (e.g. `X-FG-Key` in `.env` + `secrets.h`) or Cloudflare Access service tokens before leaving live long-term.
- **24/7 cloud ingest (no laptop needed):** Currently depends on `start.py --no-ingest` running on the laptop. Either deploy FastAPI to Railway/Fly/Cloud Run or ingest straight from ESP32 to a Supabase Edge Function / Cloudflare Worker.
- **Other firmware & CAD:** Active firmware is `firmware/esp32_dual_box_sim/`; older/diag sketches live in `esp32_freshguard_iot/`, `esp32_sensor/`, `fg_phase2_diag*/`, `fg_sim_scan/`. `cad/` holds dual-box crate dielines/STL (Streamlit tab 3).

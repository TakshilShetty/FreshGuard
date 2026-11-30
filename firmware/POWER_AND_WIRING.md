# FreshGuard Dual-Box Hardware, Power & Cellular SIM Wiring Guide

This design monitors **2 physical `11" × 6" × 5"` fruit boxes** using **1 shared ESP32 + 1 shared SIM module + 1 shared 2S 18650 battery pack** (no second microcontroller or I²C multiplexer required).

---

## 1. Shopping List (Budget Parts)

| Qty | Component | Approx Cost (INR) | Role |
| :---: | :--- | :---: | :--- |
| 1 | ESP32 DevKit v1 (already owned) | ₹400 | Central MCU (ADC1 + Dual I²C + UART2 + Wi-Fi) |
| 2 | MQ-3 Gas Sensor Module (1 owned + 1 new) | ₹150 | Ethanol / fermentation alcohol VOCs (Box 1 & Box 2) |
| 2 | **MQ-135** Gas Sensor Module | ₹300 | Broad VOC / CO₂ / NH₃ decay gases (Box 1 & Box 2) |
| 2 | DHT22 Temp & Humidity (1 owned + 1 new) | ₹200 | Temperature & humidity compensation (Box 1 & Box 2) |
| 2 | MPU-6050 6-axis IMU (1 owned + 1 new) | ₹130 | Shock/drop & crate tilt (`0x68` + `0x69`) |
| 1 | **A7670C 4G LTE** breakout *(or SIM800L 2G)* + SMA antenna | ₹400–1,100 | Off-grid cellular upload when Wi-Fi/USB is absent |
| 2 | 18650 Li-ion Cells (≥ 2500 mAh, ≥ 5A discharge) + 2S Holder | ₹450 | Shared 7.4V battery pack |
| 1 | 2S 10A BMS + 8.4V charger *(or 2S USB-C boost-charger)* | ₹120 | Safe Li-ion protection & charging |
| 2 | **LM2596** (or MP1584) DC-DC Buck Modules | ₹140 | Buck #1 → `5.0V` (ESP32+MQs); Buck #2 → `4.0V` (SIM) |
| 1 | `1000µF 10V/16V` low-ESR electrolytic cap + `0.1µF` ceramic | ₹20 | Absorbs `2A` cellular TX bursts so ESP32 never browns out |
| 1 | `IRLZ44N` logic-level N-MOSFET *(optional for multi-day battery)* | ₹30 | Switches MQ heater ground from `GPIO27` |
| — | `10kΩ`, `20kΩ`, `33kΩ`, `100kΩ`, `4.7kΩ` resistors + 8-wire Cat5/JST cable | ₹80 | Voltage dividers & Box 1 ↔ Box 2 umbilical |

---

## 2. Power Architecture (`2S 18650` + Dual Buck + `1000µF` Cap)

```text
[2S 18650 Pack 7.4V] --> [2S 10A BMS]
                              |
            +-----------------+-----------------+
            |                                   |
            v                                   v
   [Buck #1: set 5.0V]                 [Buck #2: set 4.0V]
            |                                   |
            +--> ESP32 VIN                      +--> [1000uF || 0.1uF caps] --> SIM VCC
            +--> 4x MQ Sensor VCC (5V)
                 (MQ GND optionally switched via IRLZ44N MOSFET on GPIO27)
```

> **Why not power everything off one TP4056 1S board?**  
> Four MQ heaters draw ~600 mA continuously (`150 mA` each) and a SIM module pulls `~2.0 A` TX spikes. Cheap `TP4056` protection MOSFETs (`DW01A`) trip around `1.5–2.3 A`, resetting the ESP32. Two `LM2596` bucks on a `2S` pack handle `2–3 A` peaks effortlessly.

### Battery Life Estimate (`2S 2600 mAh` ≈ `19.2 Wh`)
- **Continuous Mode (Bench / Short Demo):** `~600 mA @ 5V + ~150 mA ESP/SIM avg ≈ 3.75 W` → **~4.5–5 hours**.
- **Duty-Cycled Transit Mode (`USE_HEATER_DUTY_CYCLE = true`):** Heaters ON 45s every 10 min (`7.5%` duty) + modem wake upload → **~28–36 hours**.

---

## 3. Complete ESP32 Pinout & Voltage Dividers

### Analog Voltage Dividers (`MQ AO 5V → ESP32 ADC1 Max 3.3V`)
For **each** of the 4 MQ sensors (`MQ-3` & `MQ-135` in Box 1 & Box 2):
```text
MQ_AO (0–5V) ──[ 10kΩ ]──┬──> ESP32 ADC1 GPIO
                         │
                     [ 20kΩ ]
                         │
                        GND
```
*(Scale factor `20 / (10 + 20) = 0.667`, so `5.0V → 3.33V` safe for ESP32 ADC1).*

### Battery Voltage Divider (`2S 8.4V → GPIO36`)
```text
VBAT+ (6.0–8.4V) ──[ 100kΩ ]──┬──> GPIO36 (ADC1_CH0)
                              │
                          [ 33kΩ ]
                              │
                             GND
```
*(`8.4V × 33 / 133 = 2.08V` — safe inside ESP32 ADC linear range).*

### ESP32 Pin Table
| ESP32 Pin | Target | Direction |
| :--- | :--- | :--- |
| `GPIO34` | Box 1 `MQ-3` (post-divider) | Analog In |
| `GPIO35` | Box 1 `MQ-135` (post-divider) | Analog In |
| `GPIO32` | Box 2 `MQ-3` (via umbilical, post-divider) | Analog In |
| `GPIO33` | Box 2 `MQ-135` (via umbilical, post-divider) | Analog In |
| `GPIO36` | `VBAT` divider | Analog In |
| `GPIO4` | Box 1 `DHT22` Data (`4.7kΩ–10kΩ` to `3.3V`) | Digital I/O |
| `GPIO14` | Box 2 `DHT22` Data (via umbilical, `4.7kΩ` to `3.3V`) | Digital I/O |
| `GPIO21` / `GPIO22` | Shared I²C `SDA` / `SCL` (`4.7kΩ` pull-ups to `3.3V`) | I²C Bus |
| `GPIO16` / `GPIO17` | SIM `TX` → `RX2 (16)`, SIM `RX` ← `TX2 (17)` | UART2 (`115200`/`9600`) |
| `GPIO25` | SIM `PWRKEY` | Digital Out |
| `GPIO27` | MQ Heater MOSFET Gate (`IRLZ44N`) | Digital Out |
| `GPIO2` / `GPIO26` | Warning LED / Alert Buzzer | Digital Out |

### Dual MPU-6050 Without Any I²C Multiplexer
- **Box 1 MPU-6050:** Tie `AD0` pin to **`GND`** → I²C Address **`0x68`**.
- **Box 2 MPU-6050:** Tie `AD0` pin to **`3.3V`** → I²C Address **`0x69`**.

---

## 4. 8-Wire Umbilical Cable (Box 1 ↔ Box 2, keep ≤ 0.6 m)
You can use an Ethernet **Cat5e/Cat6 cable** with RJ45 breakout boards or an 8-pin JST-XH harness:
1. `5V` (switched MQ heater rail from Box 1)
2. `3.3V` (clean logic rail for Box 2 DHT22 + MPU-6050)
3. `GND` (common ground)
4. `SDA` (`GPIO21`)
5. `SCL` (`GPIO22`)
6. `BOX2_MQ3_AO` (`→ GPIO32`)
7. `BOX2_MQ135_AO` (`→ GPIO33`)
8. `BOX2_DHT22_DATA` (`→ GPIO14`)

---

## 5. Exposing Your Local Backend for Cellular SIM Upload
Because a cellular SIM module reaches the public internet rather than `localhost`:
1. Start the FreshGuard server locally: `python start.py`
2. Expose port `8000` (or Caddy port `80`) using Cloudflare Quick Tunnel or ngrok:
   ```bash
   cloudflared tunnel --url http://localhost:8000
   ```
3. Paste the generated HTTPS/HTTP host into `INGEST_HOST` inside `firmware/esp32_dual_box_sim/esp32_dual_box_sim.ino`.

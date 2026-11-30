# FreshGuard Dual-Box IoT Hardware & Wiring Guide
### Custom Hardware Suite: Banana Compartment + Egg Compartment + Shared Transit Rig

This guide provides the complete electrical schematic, pinout assignments, resistor sizing, power architecture, and firmware instructions for the FreshGuard two-compartment smart crate.

---

## 1. Verified Component Bill of Materials (BOM)

| Component | Qty | Target Role | Placement |
| :--- | :---: | :--- | :--- |
| **ESP32 DevKit V1** | 1 | Master MCU (Dual ADC1, I²C, UART2, Wi-Fi) | Electronics bay (center/partition) |
| **MQ-3 Gas Sensor** | 1 | Alcohol & fermentation ethanol off-gas | **Box 1 (Banana)** |
| **TCS34725 Color Sensor** | 1 | RGB + Clear peel yellowness & browning index | **Box 1 (Banana)**, facing fruit |
| **MQ-135 Gas Sensor** | 1 | Hydrogen Sulfide ($H_2S$) & Ammonia ($NH_3$) decay | **Box 2 (Egg)** |
| **Load Cell + HX711** | 1 | Egg weight tracking (moisture loss & crack detect) | **Box 2 (Egg)**, under egg cradle |
| **DHT11 / DHT22** | 1 | Ambient crate microclimate (Temp + Humidity) | Shared partition vent |
| **Vibration Sensor (SW-420)**| 1 | Shock & drop impact counter (transit handling) | Central crate chassis |
| **SIM800L GSM Module** | 1 | Cellular GPRS off-grid telemetry (Airtel SIM) | Electronics bay with external antenna |
| **LM2596 Buck Converter** | 1 | Steps down 5V to **3.9V–4.0V** for SIM800L | Between Power Bank and SIM800L |
| **Resistors** | 6 | Voltage dividers & pull-ups | Distributed on breadboard/perfboard |
| **Airtel SIM Card** | 1 | Data connection (`airtelgprs.com`) | Inserted into SIM800L holder |
| **10,000 mAh Power Bank** | 1 | Shared 5.0V power source | Dedicated power compartment |
| **Two-Compartment Box** | 1 | Corrugated crate (11" × 6" × 5" dual dieline) | Physical packaging |

---

## 2. Power Architecture & The LM2596 Buck Converter Rule

> [!CAUTION]
> **DO NOT CONNECT SIM800L DIRECTLY TO 5V OR TO ESP32 3.3V!**
> - **Connecting to 5.0V directly** will fry the SIM800L baseband processor (absolute maximum rating is `4.4V`).
> - **Connecting to ESP32 3.3V pin** will cause instant brownout resets because SIM800L pulls **up to 2.0A peak current** during GSM network registration bursts, while the ESP32 onboard regulator can only output `500mA–800mA`.

### Power Flow Diagram:
```text
[10,000 mAh Power Bank (5.0V USB)]
          │
          ├───> ESP32 "VIN" / "5V" Pin
          ├───> MQ-3 VCC (5.0V internal heater)
          ├───> MQ-135 VCC (5.0V internal heater)
          │
          └───> [LM2596 Buck Converter IN+]
                    │
                    ▼ (Adjust brass screw to exactly 3.9V - 4.0V)
                [LM2596 OUT+] ───> SIM800L "VCC" / "NET"
                [LM2596 OUT-] ───> SIM800L "GND"
                                        │
                                        └───> Common GND with ESP32 & Power Bank
```

### Multimeter Calibration Step for LM2596:
1. Connect Power Bank `+5V` and `GND` to LM2596 `IN+` and `IN-`.
2. **Leave SIM800L disconnected for now**.
3. Put your multimeter probes across LM2596 `OUT+` and `OUT-` in DC Voltage mode.
4. Using a small flathead screwdriver, turn the brass trimpot screw counter-clockwise until the meter reads **precisely 3.95V – 4.00V**.
5. Disconnect power, then wire the calibrated output to SIM800L `VCC`.

---

## 3. Allocation of the 6 Resistors

Your kit includes 6 resistors. Here is their designated assignment:

| Resistors | Values | Purpose | Wiring |
| :--- | :--- | :--- | :--- |
| **Resistors 1 & 2** | $10\text{ k}\Omega$ + $20\text{ k}\Omega$ (or two $10\text{ k}\Omega$) | **MQ-3 Voltage Divider** | MQ-3 `AO` (5V max) $\to$ R1 $\to$ ESP32 **GPIO34** $\to$ R2 $\to$ GND (safely caps analog signal at $\le 3.3\text{V}$) |
| **Resistors 3 & 4** | $10\text{ k}\Omega$ + $20\text{ k}\Omega$ (or two $10\text{ k}\Omega$) | **MQ-135 Voltage Divider** | MQ-135 `AO` (5V max) $\to$ R3 $\to$ ESP32 **GPIO35** $\to$ R4 $\to$ GND (safely caps analog signal at $\le 3.3\text{V}$) |
| **Resistor 5** | $4.7\text{ k}\Omega$ to $10\text{ k}\Omega$ | **DHT Data Pull-Up** | Connected between DHT `DATA` pin and ESP32 `3.3V` rail |
| **Resistor 6** | $1\text{ k}\Omega$ to $2.2\text{ k}\Omega$ | **SIM800L RX Protection** | Placed in series between ESP32 **GPIO17** (TX2) and SIM800L `RXD` pin |

---

## 4. Complete Master Pinout Table

All analog sensor pins use **ADC1** (`GPIO34`, `GPIO35`), which means **analog readings never fail or freeze when Wi-Fi or Bluetooth is active**.

| Module / Sensor | Module Pin | ESP32 Pin / Rail | Description |
| :--- | :--- | :--- | :--- |
| **MQ-3 (Banana)** | `VCC` | 5.0V Rail | Power for internal tin-dioxide heater |
| | `GND` | Common GND | Ground |
| | `AO` (Analog Out) | **GPIO34** (ADC1_CH6) | Alcohol/ethanol vapor off-gas (via voltage divider) |
| **TCS34725 (Banana)** | `VIN` | **3.3V** Rail | 3.3V logic & sensor power |
| | `GND` | Common GND | Ground |
| | `SDA` | **GPIO21** | Hardware I²C Data |
| | `SCL` | **GPIO22** | Hardware I²C Clock |
| | `LED` | 3.3V or leave open | Onboard white LED illuminates peel |
| **MQ-135 (Egg)** | `VCC` | 5.0V Rail | Power for internal tin-dioxide heater |
| | `GND` | Common GND | Ground |
| | `AO` (Analog Out) | **GPIO35** (ADC1_CH7) | Ammonia / $H_2S$ decay gas (via voltage divider) |
| **HX711 (Egg Weight)**| `VCC` | **3.3V** (or 5.0V) | Power for 24-bit ADC amplifier |
| | `GND` | Common GND | Ground |
| | `DT` (Data) | **GPIO18** | Digital serial data stream |
| | `SCK` (Clock) | **GPIO19** | Clock pulses from ESP32 |
| **Load Cell (4 wires)**| Red / Black / White / Green | HX711 `E+`, `E-`, `A-`, `A+` | Strain gauge Wheatstone bridge |
| **DHT11 / DHT22** | `VCC` | **3.3V** Rail | Power |
| | `GND` | Common GND | Ground |
| | `DATA` | **GPIO4** (with pull-up) | 1-wire digital temperature & humidity |
| **SW-420 Vibration** | `VCC` | **3.3V** Rail | Power |
| | `GND` | Common GND | Ground |
| | `DO` (Digital Out)| **GPIO23** | Hardware interrupt detects transit shocks |
| **SIM800L Cellular** | `VCC` | LM2596 `OUT+` (**4.0V**) | High-current burst power |
| | `GND` | LM2596 `OUT-` & ESP32 GND | Common Ground |
| | `TXD` | **GPIO16** (RX2) | Hardware UART2 receive |
| | `RXD` | **GPIO17** (TX2 via 1kΩ) | Hardware UART2 transmit |
| | `RST` | **GPIO25** (optional) | Hardware reset line |
| **Onboard Blue LED** | Integrated | **GPIO2** | Activity heartbeat & upload pulse |

---

## 5. Arduino IDE Setup & Library Checklist

Open **Arduino IDE** $\to$ **Tools** $\to$ **Manage Libraries...** and ensure the following libraries are installed:

1. **DHT sensor library** (by Adafruit) + **Adafruit Unified Sensor**
2. **Adafruit TCS34725** (by Adafruit)
3. **HX711 Arduino Library** (by Bogdan Necula)

*(Note: The firmware includes graceful fallbacks: if a sensor library is not yet installed or a sensor is temporarily unplugged on the bench, the firmware will continue running and streaming data without hanging).*

---

## 6. How the Telemetry Works

Every sample cycle (`SAMPLE_INTERVAL_SEC` in `user_config.h`, default `15s`), the ESP32 sends two JSON payloads to `https://freshguard.xqv91.shop/api/ingest`:

### Box 1 (Banana) Payload:
```json
{
  "node_id": "BOX-1",
  "fruit_type": "banana",
  "gas_raw": 420,
  "gas_mq135": 410,
  "temperature_c": 24.5,
  "humidity_percent": 68.0,
  "color_r": 180,
  "color_g": 220,
  "color_b": 45,
  "color_c": 445,
  "lux": 310.0,
  "vibration_count": 0,
  "conn_type": "Cellular-Airtel"
}
```

### Box 2 (Egg) Payload:
```json
{
  "node_id": "BOX-2",
  "fruit_type": "egg",
  "gas_raw": 150,
  "gas_mq135": 580,
  "temperature_c": 24.5,
  "humidity_percent": 68.0,
  "weight_g": 59.2,
  "vibration_count": 0,
  "conn_type": "Cellular-Airtel"
}
```

---

## 7. Step-by-Step Bench Testing Procedure

1. **Phase 1: USB Bench Test (Zero SIM or Wi-Fi needed)**:
   - Connect the ESP32 to your PC via micro-USB.
   - Open Arduino IDE, select board `ESP32 Dev Module` and the correct COM port.
   - Open **Serial Monitor** at **115200 baud**.
   - You will see the live startup diagnostic banner, followed by JSON telemetry frames printed every 15 seconds.
2. **Phase 2: Wi-Fi Verification**:
   - In `user_config.h`, set `WIFI_SSID` and `WIFI_PASSWORD` to your phone hotspot or home Wi-Fi.
   - Observe the serial monitor: it will connect to Wi-Fi and upload payloads directly to `https://freshguard.xqv91.shop/api/ingest`.
3. **Phase 3: Off-Grid Cellular Test with Airtel SIM**:
   - Power down, insert the Airtel SIM card into the SIM800L holder (ensure gold contacts face the board and the notched corner aligns with the silkscreen).
   - Turn on the 10,000 mAh Power Bank.
   - Observe the SIM800L LED:
     * Fast blink (every 1s): Searching for Airtel network.
     * Slow blink (every 3s): Locked onto Airtel cellular network!
   - Telemetry will now upload over the cellular data network from anywhere on the road!

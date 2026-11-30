#ifndef FG_USER_CONFIG_H
#define FG_USER_CONFIG_H

// ==============================================================================
// FreshGuard IoT Hardware & Network Configuration
// Custom Dual-Compartment Crate (Box 1: Banana | Box 2: Egg)
// ==============================================================================

// ---------------- 1. Hardware Pinout Map (ESP32 DevKit V1) ----------------
// Box 1 (Banana) Sensors
#define PIN_MQ3_AO           34    // MQ-3 Alcohol/Ethanol Analog Out (via voltage divider) [ADC1_CH6]
#define PIN_TCS_SDA          21    // TCS34725 RGB Color Sensor I2C SDA
#define PIN_TCS_SCL          22    // TCS34725 RGB Color Sensor I2C SCL

// Box 2 (Egg) Sensors
#define PIN_MQ135_AO         35    // MQ-135 H2S/Ammonia/CO2 Analog Out (via voltage divider) [ADC1_CH7]
#define PIN_HX711_DT         18    // HX711 Load Cell 24-bit ADC Data
#define PIN_HX711_SCK        19    // HX711 Load Cell Clock

// Shared Environmental & Transit Sensors
#define PIN_DHT_DATA          4    // DHT11 / DHT22 Temp & Humidity Data (with 4.7k-10k pull-up)
#define DHT_TYPE          DHT22    // Change to DHT11 if using blue DHT11 module
#define PIN_VIBRATION        23    // SW-420 Digital Vibration Switch (Interrupt pin)

// SIM800L Cellular GSM/GPRS Modem
#define PIN_SIM_RX2          16    // ESP32 RX2 <- SIM800L TXD
#define PIN_SIM_TX2          17    // ESP32 TX2 -> SIM800L RXD (via 1k resistor or direct)
#define PIN_SIM_RST          25    // SIM800L RST / Reset pin (optional, -1 if unused)

// Status & Actuators
#define PIN_LED_STATUS        2    // Onboard blue LED (blinks on sensor sample & upload)

// ---------------- 2. Cellular GPRS & Wi-Fi Configuration ----------------
// Airtel India GPRS APN settings
#define SIM_APN             "airtelgprs.com"
#define SIM_USER            ""
#define SIM_PASS            ""

// Bench Testing Wi-Fi Hotspot (Fallback if Wi-Fi available)
#define WIFI_SSID           "Your_WiFi_Name"
#define WIFI_PASSWORD       "Your_WiFi_Password"
#define USE_WIFI_FALLBACK   true   // Attempts Wi-Fi first; if no Wi-Fi, uses SIM800L GPRS

// Ingestion Server Target
// Custom domain Cloudflare Tunnel endpoint:
#define SERVER_INGEST_URL   "https://freshguard.xqv91.shop/api/ingest"
// Fallback local IP for direct lab testing:
#define SERVER_LOCAL_URL    "http://192.168.1.100:8000/api/ingest"

// ---------------- 3. Calibration & Operational Parameters ----------------
#define SAMPLE_INTERVAL_SEC 15     // Sample & upload interval in seconds (e.g. 15-60s)
#define HX711_CAL_FACTOR    -450.0 // Load cell calibration factor (adjust during tare/weight test)
#define MQ_WARMUP_MS        20000  // MQ sensor heater initial pre-heat time on boot (20s)

#endif // FG_USER_CONFIG_H

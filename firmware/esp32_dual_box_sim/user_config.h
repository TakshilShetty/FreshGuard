#pragma once
/*
 * FreshGuard ESP32 Configuration Tab
 * ==================================
 * Flip ONLY what you actually have wired right now so unconnected ADC pins
 * never emit phantom noise or fake Box-2 temperatures.
 *
 * Step 1 (Today - single crate kit on USB):
 *   Leave ENABLE_BOX2 = false, HAS_BOX1_MQ135 = false, HAS_VBAT_DIVIDER = false.
 *
 * Step 2 (When Box 2 + MQ-135 + 2S Battery + SIM are wired):
 *   Change the flags below to true and re-upload.
 */

// ---------------- Hardware Presence Switches ----------------
#ifndef ENABLE_BOX1
#define ENABLE_BOX1            true   // Master box (ESP32 side)
#endif
#ifndef ENABLE_BOX2
#define ENABLE_BOX2            false  // Set true when 8-wire umbilical to Box 2 is connected
#endif
#ifndef HAS_BOX1_MQ135
#define HAS_BOX1_MQ135         false  // Set true when MQ-135 is wired to GPIO35 (via 10k/20k divider)
#endif
#ifndef HAS_BOX2_MQ135
#define HAS_BOX2_MQ135         false  // Set true when Box 2 MQ-135 is wired to GPIO33
#endif
#ifndef HAS_VBAT_DIVIDER
#define HAS_VBAT_DIVIDER       false  // Set true when 2S Li-ion 100k/33k divider is wired to GPIO36
#endif

// ---------------- Default Crop Per Box (overridable via Serial & saved in NVS flash) ---
// Valid fruits: "banana", "mango", "tomato", "apple", "strawberry"
#ifndef DEFAULT_BOX1_FRUIT
#define DEFAULT_BOX1_FRUIT     "banana"
#endif
#ifndef DEFAULT_BOX2_FRUIT
#define DEFAULT_BOX2_FRUIT     "mango"
#endif

// ---------------- Transport & Battery Mode ----------------
#ifndef ENABLE_WIFI_UPLOAD
#define ENABLE_WIFI_UPLOAD     false  // Set true to HTTP POST JSON batches to /api/ingest/batch
#endif
#ifndef ENABLE_CELLULAR_UPLOAD
#define ENABLE_CELLULAR_UPLOAD false  // Set true when A7670C (4G) or SIM800L (2G) is wired to UART2
#endif
#ifndef SIM_IS_A7670C
#define SIM_IS_A7670C          true   // true = A7670C LTE @ 115200 | false = SIM800L 2G @ 9600
#endif
#ifndef USE_HEATER_DUTY_CYCLE
#define USE_HEATER_DUTY_CYCLE  false  // false = 2s live demo | true = non-blocking 45s warm every 10 min
#endif

// Wi-Fi & Server Credentials
#define FG_WIFI_SSID           "YOUR_WIFI_SSID"
#define FG_WIFI_PASS           "YOUR_WIFI_PASS"
#define FG_INGEST_URL          "http://192.168.1.100:8000/api/ingest/batch"
#define FG_CELLULAR_APN        "airtelgprs.com" // e.g. airtelgprs.com, jionet, internet

// ---------------- Timing & Alert Thresholds ----------------
#define CONTINUOUS_INTERVAL_MS 2000UL    // Emit every 2 seconds in continuous USB/Wi-Fi mode
#define DUTY_CYCLE_PERIOD_MS   600000UL  // 10 minutes between wake samples in battery transit mode
#define DUTY_PREHEAT_MS        45000UL   // Non-blocking heater stabilization preheat (45s)
#define SHOCK_ALERT_THRESHOLD_G 2.5f     // Immediate hardware LED/buzzer alert on hard drop

// ---------------- ESP32 GPIO Pin Map ----------------
// Strictly ADC1 inputs (GPIO32-39) so Wi-Fi & UART2 never conflict with analog reads
#define BOX1_MQ3_PIN           34
#define BOX1_MQ135_PIN         35
#define BOX2_MQ3_PIN           32
#define BOX2_MQ135_PIN         33
#define VBAT_ADC_PIN           36

#define BOX1_DHT_PIN           4
#define BOX2_DHT_PIN           14
#define DHT_TYPE               DHT22     // Change to DHT11 only if using a blue DHT11

#define I2C_SDA_PIN            21
#define I2C_SCL_PIN            22
#define BOX1_IMU_ADDR          0x68      // Box 1 MPU-6050 AD0 -> GND
#define BOX2_IMU_ADDR          0x69      // Box 2 MPU-6050 AD0 -> 3.3V

#define SIM_RX_PIN             16        // ESP32 RX2 <- SIM TX
#define SIM_TX_PIN             17        // ESP32 TX2 -> SIM RX
#define SIM_PWRKEY_PIN         25
#define MQ_GATE_PIN            27        // IRLZ44N MOSFET gate switching MQ heater ground

#define LED_PIN                2         // Onboard blue LED
#define BUZZER_PIN             26        // Active buzzer (note: legacy esp32_sensor used GPIO13)

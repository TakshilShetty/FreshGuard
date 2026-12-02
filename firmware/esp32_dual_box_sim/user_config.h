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
#define HAS_BOX1_MQ135         true   // Set true when MQ-135 is wired to GPIO32 (via 10k/10k divider)
#endif
#ifndef HAS_BOX1_MQ3B
#define HAS_BOX1_MQ3B          true   // 2nd MQ-3 (tomato compartment) on GPIO35
#endif
#define BOX1_MQ3B_PIN          35
#ifndef HAS_HX711
#define HAS_HX711              true   // HX711 DT=GPIO18 SCK=GPIO19 (3V3). Weight only emitted when the chip returns a real value
#endif
#ifndef HX711_SCALE
#define HX711_SCALE            420.0f // default counts/gram; real value set at runtime by "HX:CAL=<grams>" (saved in NVS)
#endif
#define HX711_DT_PIN           18
#define HX711_SCK_PIN          19
#ifndef HAS_TCS34725
#define HAS_TCS34725           true   // TCS34725-family colour sensor on I2C 0x29 (verified present 2026-12-02)
#endif
#ifndef HAS_BOX2_MQ135
#define HAS_BOX2_MQ135         false  // Set true when Box 2 MQ-135 is wired to GPIO33
#endif
#ifndef HAS_VBAT_DIVIDER
#define HAS_VBAT_DIVIDER       false  // Set true when 2S Li-ion 100k/33k divider is wired to GPIO36
#endif

// ---------------- Default Crop Per Box (overridable via Serial & saved in NVS flash) ---
// Valid entities: "banana", "tomato", "egg"
#ifndef DEFAULT_BOX1_FRUIT
#define DEFAULT_BOX1_FRUIT     "banana"
#endif
#ifndef DEFAULT_BOX2_FRUIT
#define DEFAULT_BOX2_FRUIT     "egg"
#endif

// ---------------- Transport & Battery Mode ----------------
#ifndef ENABLE_WIFI_UPLOAD
#define ENABLE_WIFI_UPLOAD     true   // HTTPS POST JSON batches to /api/ingest/batch via phone hotspot
#endif
#ifndef ENABLE_CELLULAR_UPLOAD
#define ENABLE_CELLULAR_UPLOAD false  // Set true when A7670C (4G) or SIM800L (2G) is wired to UART2
#endif
#ifndef SIM_IS_A7670C
#define SIM_IS_A7670C          false  // true = A7670C LTE @ 115200 | false = SIM800L 2G @ 9600
#endif
#ifndef USE_HEATER_DUTY_CYCLE
#define USE_HEATER_DUTY_CYCLE  false  // false = 2s live demo | true = non-blocking 45s warm every 10 min
#endif

// Wi-Fi & Server Credentials
#if __has_include("secrets.h")
#include "secrets.h"            // real hotspot creds, kept out of shared files
#else
#define FG_WIFI_SSID           "YOUR_WIFI_SSID"
#define FG_WIFI_PASS           "YOUR_WIFI_PASS"
#endif
#define FG_INGEST_URL          "https://freshguard.xqv91.shop/api/ingest/batch"  // Cloudflare tunnel -> laptop start.py
#define FG_CELLULAR_APN        "www"            // Vi (Vodafone Idea). Airtel = airtelgprs.com

// ---------------- Timing & Alert Thresholds ----------------
#define CONTINUOUS_INTERVAL_MS 2000UL    // Emit every 2 seconds in continuous USB/Wi-Fi mode
#define DUTY_CYCLE_PERIOD_MS   600000UL  // 10 minutes between wake samples in battery transit mode
#define DUTY_PREHEAT_MS        45000UL   // Non-blocking heater stabilization preheat (45s)
#define SHOCK_ALERT_THRESHOLD_G 2.5f     // Immediate hardware LED/buzzer alert on hard drop
#define MQ_CLEAN_AIR_ADC       600       // MQ:ZERO scales each MQ-3 so clean air (no produce) reads this
#define MQ3_ZERO_OFFSET        1200      // Fixed ADC offset subtracted from MQ-3 #1 (2201 - 1200 = 1001 ADC)

// ---------------- ESP32 GPIO Pin Map ----------------
// Strictly ADC1 inputs (GPIO32-39) so Wi-Fi & UART2 never conflict with analog reads
#define BOX1_MQ3_PIN           34
#define BOX1_MQ135_PIN         32        // per Pin-by-Pin guide: MQ-135 AO on GPIO32 (GPIO35 = MQ-3 #2 tomato)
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

// Per Pin-by-Pin guide: SIM800L TXD -> GPIO26, RXD <- GPIO27 (10k/20k divider), RST not connected.
// GPIO25 is MPU INT. No buzzer / heater MOSFET in this build: -1 = pin unused (never driven).
#define HAS_SIM800L            true      // status probe only (AT/CPIN/CSQ/CREG every 30 s, "SIM:STATUS")
#define SIM_RX_PIN             26        // ESP32 RX <- SIM TXD
#define SIM_TX_PIN             27        // ESP32 TX -> SIM RXD (via divider)
#define SIM_PWRKEY_PIN         -1
#define MQ_GATE_PIN            -1        // IRLZ44N heater gate (not fitted)

#define LED_PIN                2         // Onboard blue LED
#define BUZZER_PIN             -1        // Active buzzer (not fitted; GPIO26 is SIM TXD now)

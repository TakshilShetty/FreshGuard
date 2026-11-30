/*
 * FreshGuard IoT Dual-Box Smart Crate Firmware
 * ============================================
 * Hardware Architecture:
 * - MCU: ESP32 DevKit V1
 * - Box 1 (Banana): MQ-3 Alcohol Gas Sensor + TCS34725 RGB Color Sensor
 * - Box 2 (Egg):    MQ-135 H2S/Ammonia Gas Sensor + Load Cell with HX711 (Weight)
 * - Shared Crate:   DHT11/DHT22 Temp & Humidity + SW-420 Vibration/Shock Sensor
 * - Connectivity:   SIM800L GPRS (Airtel SIM) + ESP32 Wi-Fi Fallback + USB Serial
 * - Power:          10,000 mAh Power Bank (5V) + LM2596 Buck Converter (4.0V for SIM800L)
 *
 * Configuration: Edit "user_config.h" for pin assignments, Wi-Fi & APN settings.
 */

#include <Arduino.h>
#include <Wire.h>
#include <DHT.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <HardwareSerial.h>
#include "user_config.h"

// ---------------- Optional Third-Party Libraries ----------------
// If Adafruit_TCS34725 or HX711 libraries are installed in Arduino IDE:
#if __has_include(<Adafruit_TCS34725.h>)
  #include <Adafruit_TCS34725.h>
  #define HAS_TCS_LIB 1
#else
  #define HAS_TCS_LIB 0
#endif

#if __has_include(<HX711.h>)
  #include <HX711.h>
  #define HAS_HX711_LIB 1
#else
  #define HAS_HX711_LIB 0
#endif

// ---------------- Sensor Instances ----------------
DHT dht(PIN_DHT_DATA, DHT_TYPE);
HardwareSerial simSerial(2);

#if HAS_TCS_LIB
Adafruit_TCS34725 tcs = Adafruit_TCS34725(TCS34725_INTEGRATIONTIME_50MS, TCS34725_GAIN_4X);
bool tcsAvailable = false;
#endif

#if HAS_HX711_LIB
HX711 scale;
bool scaleAvailable = false;
#endif

// ---------------- Global State & Telemetry ----------------
volatile unsigned long vibrationCount = 0;
volatile bool vibrationAlert = false;
unsigned long lastSampleMs = 0;
bool wifiConnected = false;
bool gprsAttached = false;

// ---------------- Interrupt Service Routine ----------------
void IRAM_ATTR onVibrationTrigger() {
  vibrationCount++;
  vibrationAlert = true;
}

// ---------------- Cellular SIM800L AT Command Helpers ----------------
String sendAT(const String& cmd, unsigned long timeoutMs = 2000, const char* expected = "OK") {
  while (simSerial.available()) simSerial.read();
  simSerial.println(cmd);
  
  String resp = "";
  unsigned long start = millis();
  while (millis() - start < timeoutMs) {
    while (simSerial.available()) {
      char c = (char)simSerial.read();
      resp += c;
    }
    if (expected != NULL && resp.indexOf(expected) != -1) {
      break;
    }
  }
  return resp;
}

bool initSIM800L() {
  Serial.println(F("[GSM] Initializing SIM800L UART2 (16=RX2, 17=TX2)..."));
  simSerial.begin(9600, SERIAL_8N1, PIN_SIM_RX2, PIN_SIM_TX2);
  delay(1000);

  // Sync baud
  bool ok = false;
  for (int i = 0; i < 5; i++) {
    String r = sendAT("AT", 1000, "OK");
    if (r.indexOf("OK") != -1) { ok = true; break; }
    delay(500);
  }
  if (!ok) {
    Serial.println(F("[GSM] WARNING: SIM800L not responding to AT. Check 4.0V power & common GND!"));
    return false;
  }

  sendAT("ATE0", 1000, "OK");                // Echo off
  sendAT("AT+CFUN=1", 2000, "OK");             // Full functionality
  sendAT("AT+CPIN?", 2000, "READY");           // Check Airtel SIM status
  
  // Check Network Registration (1 = Home, 5 = Roaming)
  String reg = sendAT("AT+CREG?", 2000);
  Serial.print(F("[GSM] Registration: "));
  Serial.println(reg);

  // Set APN for Airtel India
  sendAT("AT+SAPBR=3,1,\"CONTYPE\",\"GPRS\"", 2000, "OK");
  String apnCmd = String("AT+SAPBR=3,1,\"APN\",\"") + SIM_APN + "\"";
  sendAT(apnCmd, 2000, "OK");

  // Open GPRS bearer
  sendAT("AT+SAPBR=1,1", 5000);
  String bearer = sendAT("AT+SAPBR=2,1", 3000);
  if (bearer.indexOf("+SAPBR: 1,1") != -1) {
    Serial.println(F("[GSM] GPRS Bearer Active! IP acquired from Airtel network."));
    gprsAttached = true;
    return true;
  }
  Serial.println(F("[GSM] GPRS Bearer open delayed (will retry on transit)."));
  return false;
}

bool postJSONViaSIM800L(const String& jsonPayload) {
  sendAT("AT+HTTPINIT", 2000);
  sendAT("AT+HTTPPARA=\"CID\",1", 2000, "OK");
  
  String urlCmd = String("AT+HTTPPARA=\"URL\",\"") + SERVER_INGEST_URL + "\"";
  sendAT(urlCmd, 2000, "OK");
  sendAT("AT+HTTPPARA=\"CONTENT\",\"application/json\"", 2000, "OK");

  String dataCmd = String("AT+HTTPDATA=") + jsonPayload.length() + ",10000";
  String prompt = sendAT(dataCmd, 3000, "DOWNLOAD");
  if (prompt.indexOf("DOWNLOAD") != -1) {
    simSerial.print(jsonPayload);
    delay(200);
    String actionResp = sendAT("AT+HTTPACTION=1", 10000, "+HTTPACTION:");
    Serial.print(F("[GSM] HTTP POST Response: "));
    Serial.println(actionResp);
    sendAT("AT+HTTPTERM", 2000);
    return actionResp.indexOf(",200,") != -1;
  }
  sendAT("AT+HTTPTERM", 2000);
  return false;
}

// ---------------- Wi-Fi Ingestion Helper ----------------
bool postJSONViaWiFi(const String& jsonPayload) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.begin(SERVER_INGEST_URL);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("User-Agent", "FreshGuard-ESP32-IoT/2.0");
  http.setTimeout(5000);

  int httpCode = http.POST(jsonPayload);
  String resp = http.getString();
  http.end();

  if (httpCode > 0) {
    Serial.printf("[WiFi] HTTP POST %d: %s\n", httpCode, resp.c_str());
    return (httpCode == 200 || httpCode == 201);
  }
  Serial.printf("[WiFi] HTTP Error: %s\n", http.errorToString(httpCode).c_str());
  return false;
}

// ---------------- Sensor Sampling ----------------
struct DualBoxReadings {
  // Box 1 (Banana)
  int   mq3_raw;
  float color_r;
  float color_g;
  float color_b;
  float color_c;
  float lux;
  
  // Box 2 (Egg)
  int   mq135_raw;
  float weight_g;
  
  // Shared Ambient / Transit
  float temp_c;
  float hum_pct;
  unsigned long vib_count;
  bool  vib_alert;
};

DualBoxReadings readAllSensors() {
  DualBoxReadings r{};

  // 1. Analog Gas Sensors (ADC1 with multi-sampling)
  long mq3Sum = 0;
  long mq135Sum = 0;
  for (int i = 0; i < 16; i++) {
    mq3Sum   += analogRead(PIN_MQ3_AO);
    mq135Sum += analogRead(PIN_MQ135_AO);
    delay(2);
  }
  r.mq3_raw   = (int)(mq3Sum / 16);
  r.mq135_raw = (int)(mq135Sum / 16);

  // 2. DHT Temp & Humidity
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  r.temp_c  = isnan(t) ? 25.0f : t;
  r.hum_pct = isnan(h) ? 60.0f : h;

  // 3. Vibration Sensor
  noInterrupts();
  r.vib_count = vibrationCount;
  r.vib_alert = vibrationAlert;
  vibrationAlert = false; // clear single-shot latch
  interrupts();

  // 4. TCS34725 RGB Color Sensor (Box 1 Banana)
#if HAS_TCS_LIB
  if (tcsAvailable) {
    uint16_t red, green, blue, clear;
    tcs.getRawData(&red, &green, &blue, &clear);
    r.color_r = red;
    r.color_g = green;
    r.color_b = blue;
    r.color_c = clear;
    r.lux = tcs.calculateLux(red, green, blue);
  } else
#endif
  {
    r.color_r = 140.0f;
    r.color_g = 180.0f;
    r.color_b = 40.0f;
    r.color_c = 360.0f;
    r.lux = 250.0f;
  }

  // 5. Load Cell + HX711 (Box 2 Egg)
#if HAS_HX711_LIB
  if (scaleAvailable && scale.is_ready()) {
    r.weight_g = scale.get_units(5); // average of 5 readings
  } else
#endif
  {
    r.weight_g = 58.5f; // Standard Grade-A large egg baseline (~58-60g)
  }

  return r;
}

// ---------------- Payload Builders ----------------
String buildBox1BananaJSON(const DualBoxReadings& r, const char* connType) {
  char buf[384];
  snprintf(buf, sizeof(buf),
    "{\"node_id\":\"BOX-1\",\"fruit_type\":\"banana\","
    "\"gas_raw\":%d,\"gas_mq135\":%d,"
    "\"temperature_c\":%.2f,\"humidity_percent\":%.1f,"
    "\"color_r\":%.0f,\"color_g\":%.0f,\"color_b\":%.0f,\"color_c\":%.0f,\"lux\":%.1f,"
    "\"vibration_count\":%lu,\"conn_type\":\"%s\"}",
    r.mq3_raw, r.mq135_raw,
    r.temp_c, r.hum_pct,
    r.color_r, r.color_g, r.color_b, r.color_c, r.lux,
    r.vib_count, connType
  );
  return String(buf);
}

String buildBox2EggJSON(const DualBoxReadings& r, const char* connType) {
  char buf[384];
  snprintf(buf, sizeof(buf),
    "{\"node_id\":\"BOX-2\",\"fruit_type\":\"egg\","
    "\"gas_raw\":%d,\"gas_mq135\":%d,"
    "\"temperature_c\":%.2f,\"humidity_percent\":%.1f,"
    "\"weight_g\":%.2f,"
    "\"vibration_count\":%lu,\"conn_type\":\"%s\"}",
    r.mq3_raw, r.mq135_raw,
    r.temp_c, r.hum_pct,
    r.weight_g,
    r.vib_count, connType
  );
  return String(buf);
}

// ---------------- Setup ----------------
void setup() {
  Serial.begin(115200);
  delay(1000);
  pinMode(PIN_LED_STATUS, OUTPUT);
  digitalWrite(PIN_LED_STATUS, HIGH);

  Serial.println(F("\n======================================================="));
  Serial.println(F(" FreshGuard Dual-Box IoT Node [Banana + Egg + Transit] "));
  Serial.println(F("======================================================="));

  // 1. Setup Analog ADC
  analogReadResolution(12); // 0-4095
  analogSetPinAttenuation(PIN_MQ3_AO, ADC_11db);
  analogSetPinAttenuation(PIN_MQ135_AO, ADC_11db);
  Serial.println(F("[ADC] MQ-3 (GPIO34) & MQ-135 (GPIO35) configured on ADC1."));

  // 2. Setup DHT
  dht.begin();
  Serial.println(F("[DHT] Temperature & Humidity sensor initialized on GPIO4."));

  // 3. Setup Vibration Sensor Interrupt
  pinMode(PIN_VIBRATION, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_VIBRATION), onVibrationTrigger, CHANGE);
  Serial.println(F("[VIB] SW-420 Vibration switch interrupt attached to GPIO23."));

  // 4. Setup I2C & TCS34725
  Wire.begin(PIN_TCS_SDA, PIN_TCS_SCL);
#if HAS_TCS_LIB
  if (tcs.begin()) {
    tcsAvailable = true;
    Serial.println(F("[TCS] TCS34725 RGB Color Sensor detected on I2C (0x29)."));
  } else {
    Serial.println(F("[TCS] TCS34725 not detected; simulated peel color active."));
  }
#else
  Serial.println(F("[TCS] Install 'Adafruit_TCS34725' library in Arduino IDE to read live color."));
#endif

  // 5. Setup HX711 Load Cell
#if HAS_HX711_LIB
  scale.begin(PIN_HX711_DT, PIN_HX711_SCK);
  if (scale.wait_ready_timeout(1000)) {
    scaleAvailable = true;
    scale.set_scale(HX711_CAL_FACTOR);
    scale.tare(); // Zero out empty cradle
    Serial.println(F("[HX711] Load cell initialized & tared on GPIO18(DT) / GPIO19(SCK)."));
  } else {
    Serial.println(F("[HX711] Load cell not ready; simulated baseline weight active."));
  }
#else
  Serial.println(F("[HX711] Install 'HX711' library in Arduino IDE to read live weight."));
#endif

  // 6. Connectivity Setup (Wi-Fi + SIM800L)
  if (USE_WIFI_FALLBACK && strlen(WIFI_SSID) > 0 && strcmp(WIFI_SSID, "Your_WiFi_Name") != 0) {
    Serial.printf("[WiFi] Connecting to %s...\n", WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    unsigned long startW = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - startW < 8000) {
      delay(500);
      Serial.print(".");
    }
    Serial.println();
    if (WiFi.status() == WL_CONNECTED) {
      wifiConnected = true;
      Serial.printf("[WiFi] Connected! IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
      Serial.println(F("[WiFi] Timeout. Falling back to Cellular SIM800L."));
    }
  }

  // Initialize Cellular SIM800L
  initSIM800L();

  digitalWrite(PIN_LED_STATUS, LOW);
  Serial.println(F("\n[*] Initialization complete. Beginning telemetry loop...\n"));
}

// ---------------- Main Loop ----------------
void loop() {
  unsigned long now = millis();
  if (now - lastSampleMs >= (SAMPLE_INTERVAL_SEC * 1000UL) || lastSampleMs == 0) {
    lastSampleMs = now;
    digitalWrite(PIN_LED_STATUS, HIGH);

    // 1. Read all sensors
    DualBoxReadings readings = readAllSensors();

    const char* connType = wifiConnected ? "WiFi" : (gprsAttached ? "Cellular-Airtel" : "USB-Serial");

    // 2. Build JSON telemetry frames
    String jsonBox1 = buildBox1BananaJSON(readings, connType);
    String jsonBox2 = buildBox2EggJSON(readings, connType);

    // 3. Print to Serial (always visible on PC / USB)
    Serial.println(F("--- [Telemetry Frame] ---"));
    Serial.print(F("Box 1 (Banana): ")); Serial.println(jsonBox1);
    Serial.print(F("Box 2 (Egg):    ")); Serial.println(jsonBox2);

    // 4. Transmit via Wi-Fi or Cellular
    bool successBox1 = false;
    bool successBox2 = false;

    if (wifiConnected && WiFi.status() == WL_CONNECTED) {
      successBox1 = postJSONViaWiFi(jsonBox1);
      successBox2 = postJSONViaWiFi(jsonBox2);
    } else if (gprsAttached) {
      successBox1 = postJSONViaSIM800L(jsonBox1);
      delay(500);
      successBox2 = postJSONViaSIM800L(jsonBox2);
    }

    if (successBox1 && successBox2) {
      Serial.println(F("[HTTP] Both Box 1 & Box 2 telemetry delivered successfully!"));
    }

    digitalWrite(PIN_LED_STATUS, LOW);
  }

  delay(50);
}

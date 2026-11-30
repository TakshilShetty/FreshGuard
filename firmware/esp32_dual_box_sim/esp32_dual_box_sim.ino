/*
 * FreshGuard Modular Single/Dual-Box ESP32 + Cellular SIM + 2S Battery Firmware
 * ==============================================================================
 * Supports BOTH:
 *   1) Your current single-box bench kit (BOX-1: MQ-3 + DHT22 + MPU-6050/Clone 0x68/0x70)
 *   2) Full 2-Box hardware (BOX-1 + BOX-2 via 8-wire umbilical, MQ-135, dual IMUs 0x68/0x69,
 *      shared 2S 18650 VBAT monitor, IRLZ44N MOSFET heater gating, Wi-Fi & A7670C/SIM800L)
 *
 * Edit sensor wiring switches in the "user_config.h" tab!
 * Unwired sensors / disabled Box 2 are strictly omitted (no phantom floating ADC noise).
 *
 * Serial Commands (115200 baud, newline terminated):
 *   HW:CHECK / DIAG / STATUS   -> Print live hardware, IMU & NVS diagnostic report
 *   LEVEL:ZERO                 -> Zero pitch/roll offsets for flat crate floor mounting
 *   LEVEL:RESET                -> Clear saved pitch/roll leveling offsets
 *   FRUIT:BOX-1=banana         -> Assign crop (banana|mango|tomato|apple|strawberry) & save
 *   FRUIT:BOX-2=mango          -> Assign crop to Box 2 & save in NVS flash
 *   SAMPLE:NOW                 -> Trigger immediate measurement (or begin 45s heater warm-up)
 *   ALERT:ON / ALERT:OFF / MUTE-> Control buzzer & warning LED
 *   RESET_TRIP                 -> Reset interval peak shock & alert latch
 */

#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include <Wire.h>
#include <DHT.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>

#include "user_config.h"
#include "fg_types.h"

// ---------------- MPU-6050 / Clone I2C Registers ----------------
#define MPU_REG_PWR_MGMT_1   0x6B
#define MPU_REG_CONFIG       0x1A
#define MPU_REG_GYRO_CONFIG  0x1B
#define MPU_REG_ACCEL_CONFIG 0x1C
#define MPU_REG_ACCEL_XOUT_H 0x3B
#define MPU_REG_WHO_AM_I     0x75

static const float RAD_TO_DEG_F = 57.2957795f;
static const int   RING_CAP = 32;
static const int   MAX_HTTP_BATCH = 8;
static const int   JSON_BUF_CAP = 640;

DHT dht1(BOX1_DHT_PIN, DHT_TYPE);
DHT dht2(BOX2_DHT_PIN, DHT_TYPE);
HardwareSerial simSerial(2);
Preferences prefs;

BoxImu imu1{};
BoxImu imu2{};

char box1Fruit[16] = DEFAULT_BOX1_FRUIT;
char box2Fruit[16] = DEFAULT_BOX2_FRUIT;

// Fixed-size ring buffer (zero dynamic heap fragmentation)
char offlineRing[RING_CAP][JSON_BUF_CAP];
int ringHead = 0;
int ringCount = 0;

HeaterState heaterState = USE_HEATER_DUTY_CYCLE ? H_WARMING : H_CONTINUOUS;
unsigned long lastSampleMs = 0;
unsigned long heaterPhaseStartMs = 0;
unsigned long lastWifiAttemptMs = 0;
bool sampleNowRequested = false;

bool alertActive = false;
bool buzzerMuted = false;
unsigned long lastAlertBeepMs = 0;

// ---------------- Helpers ----------------
bool is_valid_fruit(const char* name) {
  return strcmp(name, "banana") == 0 ||
         strcmp(name, "mango") == 0 ||
         strcmp(name, "tomato") == 0 ||
         strcmp(name, "apple") == 0 ||
         strcmp(name, "strawberry") == 0;
}

void copy_fruit_safe(char* dst, size_t cap, const char* src, const char* fallback) {
  if (src && is_valid_fruit(src)) {
    strncpy(dst, src, cap - 1);
  } else {
    strncpy(dst, fallback, cap - 1);
  }
  dst[cap - 1] = '\0';
}

uint8_t i2c_read_reg(uint8_t addr, uint8_t reg) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return 0xFF;
  if (Wire.requestFrom((uint8_t)addr, (size_t)1) == 1) return Wire.read();
  return 0xFF;
}

bool i2c_write_reg(uint8_t addr, uint8_t reg, uint8_t val) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

// ---------------- Universal IMU Driver (Genuine + 0x70/0x72/0x98 Clones) ----------------
void init_imu(BoxImu &imu, const char* tag) {
  imu.ax = 0.0f; imu.ay = 0.0f; imu.az = 1.0f;
  imu.gx = 0.0f; imu.gy = 0.0f; imu.gz = 0.0f;
  imu.shock_g = 1.0f; imu.peak_shock_g = 1.0f;
  imu.raw_pitch_deg = 0.0f; imu.raw_roll_deg = 0.0f;
  imu.pitch_deg = 0.0f; imu.roll_deg = 0.0f;
  imu.mode = IMU_NONE;

  Wire.beginTransmission(imu.addr);
  if (Wire.endTransmission() != 0) {
    Serial.printf("# [%s] IMU not detected at 0x%02X\n", tag, imu.addr);
    return;
  }

  imu.who_am_i = i2c_read_reg(imu.addr, MPU_REG_WHO_AM_I);
  Serial.printf("# [%s] I2C 0x%02X | WHO_AM_I=0x%02X\n", tag, imu.addr, imu.who_am_i);

  if (imu.who_am_i == 0x68 && imu.dev.begin(imu.addr)) {
    imu.dev.setAccelerometerRange(MPU6050_RANGE_8_G);
    imu.dev.setGyroRange(MPU6050_RANGE_500_DEG);
    imu.dev.setFilterBandwidth(MPU6050_BAND_21_HZ);
    imu.mode = IMU_ADAFRUIT;
    Serial.printf("# [%s] IMU ready via Adafruit driver @ 0x%02X\n", tag, imu.addr);
    return;
  }

  // Direct register wake-up for clone / remarked MPU-6050 / MPU-6500 variants (e.g. 0x70)
  i2c_write_reg(imu.addr, MPU_REG_PWR_MGMT_1, 0x00);
  delay(10);
  i2c_write_reg(imu.addr, MPU_REG_ACCEL_CONFIG, 0x10); // +/-8g   -> 4096 LSB/g
  i2c_write_reg(imu.addr, MPU_REG_GYRO_CONFIG,  0x08); // +/-500dps -> 65.5 LSB/dps
  i2c_write_reg(imu.addr, MPU_REG_CONFIG,       0x03); // ~42Hz DLPF
  delay(10);

  Wire.beginTransmission(imu.addr);
  Wire.write(MPU_REG_ACCEL_XOUT_H);
  if (Wire.endTransmission(false) == 0 && Wire.requestFrom((uint8_t)imu.addr, (size_t)14) == 14) {
    for (int i = 0; i < 14; i++) (void)Wire.read();
    imu.mode = IMU_RAW_CLONE;
    Serial.printf("# [%s] IMU ready via Direct-I2C 6-axis driver @ 0x%02X\n", tag, imu.addr);
  } else {
    Serial.printf("# [%s] IMU init failed @ 0x%02X\n", tag, imu.addr);
  }
}

void poll_imu(BoxImu &imu) {
  if (imu.mode == IMU_NONE) return;

  float ax = imu.ax, ay = imu.ay, az = imu.az;
  float gx = imu.gx, gy = imu.gy, gz = imu.gz;

  if (imu.mode == IMU_ADAFRUIT) {
    sensors_event_t a, g, t;
    imu.dev.getEvent(&a, &g, &t);
    ax = a.acceleration.x / 9.80665f;
    ay = a.acceleration.y / 9.80665f;
    az = a.acceleration.z / 9.80665f;
    gx = g.gyro.x * RAD_TO_DEG_F;
    gy = g.gyro.y * RAD_TO_DEG_F;
    gz = g.gyro.z * RAD_TO_DEG_F;
  } else {
    Wire.beginTransmission(imu.addr);
    Wire.write(MPU_REG_ACCEL_XOUT_H);
    if (Wire.endTransmission(false) != 0 || Wire.requestFrom((uint8_t)imu.addr, (size_t)14) != 14) {
      return;
    }
    uint8_t raw[14];
    for (int i = 0; i < 14; i++) raw[i] = Wire.read();

    int16_t rax = (int16_t)((raw[0] << 8) | raw[1]);
    int16_t ray = (int16_t)((raw[2] << 8) | raw[3]);
    int16_t raz = (int16_t)((raw[4] << 8) | raw[5]);
    // bytes 6..7 = IMU die temperature (unused)
    int16_t rgx = (int16_t)((raw[8] << 8) | raw[9]);
    int16_t rgy = (int16_t)((raw[10] << 8) | raw[11]);
    int16_t rgz = (int16_t)((raw[12] << 8) | raw[13]);

    ax = (float)rax / 4096.0f;
    ay = (float)ray / 4096.0f;
    az = (float)raz / 4096.0f;
    gx = (float)rgx / 65.5f;
    gy = (float)rgy / 65.5f;
    gz = (float)rgz / 65.5f;
  }

  imu.ax = ax; imu.ay = ay; imu.az = az;
  imu.gx = gx; imu.gy = gy; imu.gz = gz;
  imu.shock_g = sqrtf(ax * ax + ay * ay + az * az);
  if (imu.shock_g > imu.peak_shock_g) imu.peak_shock_g = imu.shock_g;
  if (imu.shock_g >= SHOCK_ALERT_THRESHOLD_G) {
    alertActive = true;
  }

  imu.raw_pitch_deg = atan2f(-ax, sqrtf(ay * ay + az * az)) * RAD_TO_DEG_F;
  imu.raw_roll_deg  = atan2f(ay, az) * RAD_TO_DEG_F;
  imu.pitch_deg = imu.raw_pitch_deg - imu.pitch_zero_deg;
  imu.roll_deg  = imu.raw_roll_deg  - imu.roll_zero_deg;
  if (fabsf(imu.pitch_deg) < 0.05f) imu.pitch_deg = 0.0f;
  if (fabsf(imu.roll_deg) < 0.05f) imu.roll_deg = 0.0f;
}

// ---------------- Analog & Power Helpers ----------------
int read_adc_avg(int pin, int samples = 16) {
  long total = 0;
  for (int i = 0; i < samples; i++) {
    total += analogRead(pin);
    delay(2);
  }
  return (int)(total / samples);
}

bool read_battery(float &vbat_v, float &pct) {
  if (!HAS_VBAT_DIVIDER) return false;
  int raw = read_adc_avg(VBAT_ADC_PIN, 8);
  float v_adc = (raw / 4095.0f) * 3.3f;
  vbat_v = v_adc * (133.0f / 33.0f); // 100k / 33k divider for 2S 8.4V Li-ion pack
  if (vbat_v < 2.0f) return false;
  pct = constrain((vbat_v - 6.4f) / (8.4f - 6.4f) * 100.0f, 0.0f, 100.0f);
  return true;
}

// ---------------- Safe Bounded JSON Formatter ----------------
void append_fmt(char* dst, size_t cap, int &pos, const char* fmt, ...) {
  if (pos < 0 || (size_t)pos >= cap - 1) return;
  va_list args;
  va_start(args, fmt);
  int n = vsnprintf(dst + pos, cap - (size_t)pos, fmt, args);
  va_end(args);
  if (n > 0) {
    pos += ((size_t)pos + (size_t)n < cap) ? n : (int)(cap - 1 - (size_t)pos);
  }
}

void format_reading_json(const BoxReading &r, const char* conn, char* out, size_t cap) {
  int pos = 0;
  out[0] = '\0';
  append_fmt(
    out, cap, pos,
    "{\"node_id\":\"%s\",\"fruit_type\":\"%s\",\"gas_raw\":%d,"
    "\"temperature_c\":%.1f,\"humidity_percent\":%.1f",
    r.node_id, r.fruit, r.gas_mq3, r.temp_c, r.hum_pct
  );
  if (r.has_mq135) {
    append_fmt(out, cap, pos, ",\"gas_mq135\":%d", r.gas_mq135);
  }
  if (r.has_imu) {
    append_fmt(
      out, cap, pos,
      ",\"accel_x\":%.2f,\"accel_y\":%.2f,\"accel_z\":%.2f,"
      "\"gyro_x\":%.2f,\"gyro_y\":%.2f,\"gyro_z\":%.2f,"
      "\"shock_g\":%.2f,\"pitch_deg\":%.1f,\"roll_deg\":%.1f",
      r.ax, r.ay, r.az, r.gx, r.gy, r.gz, r.shock_g, r.pitch_deg, r.roll_deg
    );
  }
  if (r.has_vbat) {
    append_fmt(out, cap, pos, ",\"vbat_v\":%.2f,\"battery_pct\":%.1f", r.vbat_v, r.battery_pct);
  }
  if (r.has_rssi) {
    append_fmt(out, cap, pos, ",\"rssi_dbm\":%d", r.rssi_dbm);
  }
  append_fmt(out, cap, pos, ",\"conn_type\":\"%s\"}", conn);
}

// ---------------- Offline Ring Buffer & Uploads ----------------
void ring_push(const char* jsonLine) {
  int idx = (ringHead + ringCount) % RING_CAP;
  if (ringCount == RING_CAP) {
    ringHead = (ringHead + 1) % RING_CAP;
  } else {
    ringCount++;
  }
  strncpy(offlineRing[idx], jsonLine, JSON_BUF_CAP - 1);
  offlineRing[idx][JSON_BUF_CAP - 1] = '\0';
}

void ring_pop_n(int n) {
  if (n >= ringCount) {
    ringHead = 0;
    ringCount = 0;
  } else if (n > 0) {
    ringHead = (ringHead + n) % RING_CAP;
    ringCount -= n;
  }
}

String build_batch_slice(int &sliceCount) {
  sliceCount = (ringCount < MAX_HTTP_BATCH) ? ringCount : MAX_HTTP_BATCH;
  String out = "{\"readings\":[";
  out.reserve(sliceCount * 320 + 24);
  for (int i = 0; i < sliceCount; i++) {
    int idx = (ringHead + i) % RING_CAP;
    if (i > 0) out += ",";
    out += offlineRing[idx];
  }
  out += "]}";
  return out;
}

void apply_remote_commands(const String &body) {
  if (body.indexOf("ALERT:ON") >= 0) alertActive = true;
  if (body.indexOf("ALERT:OFF") >= 0) { alertActive = false; buzzerMuted = false; }
  if (body.indexOf("RESET_TRIP") >= 0) {
    imu1.peak_shock_g = 1.0f;
    imu2.peak_shock_g = 1.0f;
    alertActive = false;
  }
}

bool upload_slice_via_wifi(const String &payload) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setTimeout(3500);
  if (!http.begin(FG_INGEST_URL)) return false;
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(payload);
  if (code >= 200 && code < 300) {
    apply_remote_commands(http.getString());
    http.end();
    return true;
  }
  http.end();
  return false;
}

bool sim_at(const String &cmd, const char* expect, unsigned long timeout_ms = 2000) {
  while (simSerial.available()) simSerial.read();
  simSerial.println(cmd);
  unsigned long start = millis();
  String resp = "";
  while (millis() - start < timeout_ms) {
    while (simSerial.available()) resp += (char)simSerial.read();
    if (resp.indexOf(expect) >= 0) return true;
    delay(10);
  }
  return false;
}

bool upload_slice_via_sim(const String &payload) {
  if (!sim_at("AT", "OK", 1000)) return false;
  char httpDataCmd[48];
  snprintf(httpDataCmd, sizeof(httpDataCmd), "AT+HTTPDATA=%u,5000", (unsigned)payload.length());
  if (SIM_IS_A7670C) {
    sim_at("AT+HTTPTERM", "OK", 400);
    if (!sim_at("AT+HTTPINIT", "OK", 2000)) return false;
    sim_at(String("AT+HTTPPARA=\"URL\",\"") + FG_INGEST_URL + "\"", "OK", 1500);
    sim_at("AT+HTTPPARA=\"CONTENT\",\"application/json\"", "OK", 1500);
    if (!sim_at(httpDataCmd, "DOWNLOAD", 2000)) return false;
    simSerial.print(payload);
    delay(150);
    bool ok = sim_at("AT+HTTPACTION=1", "+HTTPACTION: 1,20", 8000);
    sim_at("AT+HTTPTERM", "OK", 400);
    return ok;
  } else {
    sim_at("AT+SAPBR=3,1,\"CONTYPE\",\"GPRS\"", "OK", 1000);
    sim_at(String("AT+SAPBR=3,1,\"APN\",\"") + FG_CELLULAR_APN + "\"", "OK", 1000);
    sim_at("AT+SAPBR=1,1", "OK", 3000);
    sim_at("AT+HTTPTERM", "OK", 400);
    if (!sim_at("AT+HTTPINIT", "OK", 1500)) return false;
    sim_at("AT+HTTPPARA=\"CID\",1", "OK", 1000);
    sim_at(String("AT+HTTPPARA=\"URL\",\"") + FG_INGEST_URL + "\"", "OK", 1000);
    sim_at("AT+HTTPPARA=\"CONTENT\",\"application/json\"", "OK", 1000);
    if (!sim_at(httpDataCmd, "DOWNLOAD", 2000)) return false;
    simSerial.print(payload);
    delay(150);
    bool ok = sim_at("AT+HTTPACTION=1", "+HTTPACTION: 1,20", 8000);
    sim_at("AT+HTTPTERM", "OK", 400);
    return ok;
  }
}

void flush_uploads() {
  if (!(ENABLE_WIFI_UPLOAD || ENABLE_CELLULAR_UPLOAD)) return;
  int attempts = 0;
  while (ringCount > 0 && attempts < 4) {
    attempts++;
    int count = 0;
    String batch = build_batch_slice(count);
    bool ok = false;
    if (ENABLE_WIFI_UPLOAD) ok = upload_slice_via_wifi(batch);
    if (!ok && ENABLE_CELLULAR_UPLOAD) ok = upload_slice_via_sim(batch);
    if (ok) {
      ring_pop_n(count);
    } else {
      break;
    }
  }
}

// ---------------- Persistence & Diagnostics ----------------
void load_preferences() {
  prefs.begin("fg_cfg", true);
  String f1 = prefs.getString("fruit1", DEFAULT_BOX1_FRUIT);
  String f2 = prefs.getString("fruit2", DEFAULT_BOX2_FRUIT);
  copy_fruit_safe(box1Fruit, sizeof(box1Fruit), f1.c_str(), DEFAULT_BOX1_FRUIT);
  copy_fruit_safe(box2Fruit, sizeof(box2Fruit), f2.c_str(), DEFAULT_BOX2_FRUIT);
  imu1.pitch_zero_deg = prefs.getFloat("p_off1", 0.0f);
  imu1.roll_zero_deg  = prefs.getFloat("r_off1", 0.0f);
  imu2.pitch_zero_deg = prefs.getFloat("p_off2", 0.0f);
  imu2.roll_zero_deg  = prefs.getFloat("r_off2", 0.0f);
  prefs.end();
}

void save_preferences() {
  prefs.begin("fg_cfg", false);
  prefs.putString("fruit1", box1Fruit);
  prefs.putString("fruit2", box2Fruit);
  prefs.putFloat("p_off1", imu1.pitch_zero_deg);
  prefs.putFloat("r_off1", imu1.roll_zero_deg);
  prefs.putFloat("p_off2", imu2.pitch_zero_deg);
  prefs.putFloat("r_off2", imu2.roll_zero_deg);
  prefs.end();
}

void print_diagnostics() {
  Serial.println("\n# ============ FRESHGUARD ESP32 DIAGNOSTIC ============");
  Serial.printf("# Mode: %s | Heater Duty Cycle: %s | Ring Buffer: %d/%d\n",
                ENABLE_BOX2 ? "DUAL-BOX" : "SINGLE-BOX (BOX-1)",
                USE_HEATER_DUTY_CYCLE ? "ON (45s/10m)" : "CONTINUOUS (2s)",
                ringCount, RING_CAP);
  if (ENABLE_BOX1) {
    Serial.printf("# BOX-1: fruit=%s | MQ3=%d | MQ135=%s | IMU=0x%02X(mode=%d,WHO=0x%02X) pitch=%.1f roll=%.1f\n",
                  box1Fruit, analogRead(BOX1_MQ3_PIN),
                  HAS_BOX1_MQ135 ? String(analogRead(BOX1_MQ135_PIN)).c_str() : "OFF",
                  imu1.addr, (int)imu1.mode, imu1.who_am_i, imu1.pitch_deg, imu1.roll_deg);
  }
  if (ENABLE_BOX2) {
    Serial.printf("# BOX-2: fruit=%s | MQ3=%d | MQ135=%s | IMU=0x%02X(mode=%d,WHO=0x%02X) pitch=%.1f roll=%.1f\n",
                  box2Fruit, analogRead(BOX2_MQ3_PIN),
                  HAS_BOX2_MQ135 ? String(analogRead(BOX2_MQ135_PIN)).c_str() : "OFF",
                  imu2.addr, (int)imu2.mode, imu2.who_am_i, imu2.pitch_deg, imu2.roll_deg);
  }
  float vb = 0.0f, bp = 0.0f;
  if (read_battery(vb, bp)) {
    Serial.printf("# Battery: %.2fV (%.0f%%)\n", vb, bp);
  } else {
    Serial.println("# Battery: USB Powered (VBAT divider disabled/absent)");
  }
  if (ENABLE_WIFI_UPLOAD) {
    Serial.printf("# Wi-Fi: %s (RSSI=%d dBm)\n",
                  WiFi.status() == WL_CONNECTED ? "CONNECTED" : "DISCONNECTED",
                  WiFi.status() == WL_CONNECTED ? WiFi.RSSI() : 0);
  }
  Serial.println("# =====================================================\n");
}

void process_serial_commands() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;

  if (cmd == "ALERT:ON") {
    alertActive = true;
    buzzerMuted = false;
  } else if (cmd == "ALERT:OFF") {
    alertActive = false;
    buzzerMuted = false;
  } else if (cmd == "MUTE") {
    buzzerMuted = true;
  } else if (cmd == "RESET_TRIP") {
    imu1.peak_shock_g = 1.0f;
    imu2.peak_shock_g = 1.0f;
    alertActive = false;
    buzzerMuted = false;
    Serial.println("# Trip peak shock and alerts cleared.");
  } else if (cmd == "LEVEL:ZERO") {
    if (imu1.mode != IMU_NONE) {
      imu1.pitch_zero_deg = imu1.raw_pitch_deg;
      imu1.roll_zero_deg  = imu1.raw_roll_deg;
    }
    if (imu2.mode != IMU_NONE) {
      imu2.pitch_zero_deg = imu2.raw_pitch_deg;
      imu2.roll_zero_deg  = imu2.raw_roll_deg;
    }
    save_preferences();
    Serial.printf("# Crate level zeroed & saved -> BOX1(%.1f,%.1f) BOX2(%.1f,%.1f)\n",
                  imu1.pitch_zero_deg, imu1.roll_zero_deg, imu2.pitch_zero_deg, imu2.roll_zero_deg);
  } else if (cmd == "LEVEL:RESET") {
    imu1.pitch_zero_deg = 0.0f; imu1.roll_zero_deg = 0.0f;
    imu2.pitch_zero_deg = 0.0f; imu2.roll_zero_deg = 0.0f;
    save_preferences();
    Serial.println("# Leveling offsets reset to 0.0 deg.");
  } else if (cmd.startsWith("FRUIT:BOX-1=")) {
    String val = cmd.substring(12);
    val.trim();
    val.toLowerCase();
    if (is_valid_fruit(val.c_str())) {
      copy_fruit_safe(box1Fruit, sizeof(box1Fruit), val.c_str(), DEFAULT_BOX1_FRUIT);
      save_preferences();
      Serial.printf("# BOX-1 produce set to '%s' (saved to NVS).\n", box1Fruit);
    } else {
      Serial.println("# Invalid fruit. Use: banana, mango, tomato, apple, strawberry");
    }
  } else if (cmd.startsWith("FRUIT:BOX-2=")) {
    String val = cmd.substring(12);
    val.trim();
    val.toLowerCase();
    if (is_valid_fruit(val.c_str())) {
      copy_fruit_safe(box2Fruit, sizeof(box2Fruit), val.c_str(), DEFAULT_BOX2_FRUIT);
      save_preferences();
      Serial.printf("# BOX-2 produce set to '%s' (saved to NVS).\n", box2Fruit);
    } else {
      Serial.println("# Invalid fruit. Use: banana, mango, tomato, apple, strawberry");
    }
  } else if (cmd == "SAMPLE:NOW") {
    sampleNowRequested = true;
    if (USE_HEATER_DUTY_CYCLE && heaterState == H_SLEEP) {
      digitalWrite(MQ_GATE_PIN, HIGH);
      heaterState = H_WARMING;
      heaterPhaseStartMs = millis();
      Serial.println("# Heater waking for 45s preheat before requested sample...");
    }
  } else if (cmd == "HW:CHECK" || cmd == "DIAG" || cmd == "STATUS") {
    print_diagnostics();
  }
}

void update_alerts(unsigned long now) {
  if (!alertActive) {
    digitalWrite(LED_PIN, LOW);
    digitalWrite(BUZZER_PIN, LOW);
    return;
  }
  digitalWrite(LED_PIN, ((now / 400UL) % 2 == 0) ? HIGH : LOW);
  if (buzzerMuted) {
    digitalWrite(BUZZER_PIN, LOW);
    return;
  }
  unsigned long phase = (now - lastAlertBeepMs) % 2000UL;
  digitalWrite(BUZZER_PIN, (phase < 180UL) ? HIGH : LOW);
}

// ---------------- Box Sampling & Emission ----------------
void sample_and_emit_box(
  const char* node_id,
  const char* fruit,
  int mq3_pin,
  int mq135_pin,
  bool has_mq135,
  DHT &dht,
  BoxImu &imu,
  const char* conn,
  bool has_vbat,
  float vbat_v,
  float bat_pct,
  bool has_rssi,
  int rssi_dbm
) {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) {
    Serial.printf("# [%s WARN] DHT22 read failed (NaN) — check data pin & 4.7k pull-up; skipping emit.\n", node_id);
    return;
  }

  BoxReading r;
  r.node_id = node_id;
  copy_fruit_safe(r.fruit, sizeof(r.fruit), fruit, DEFAULT_BOX1_FRUIT);
  r.has_mq135 = has_mq135;
  r.gas_mq3 = read_adc_avg(mq3_pin, 16);
  r.gas_mq135 = has_mq135 ? read_adc_avg(mq135_pin, 16) : 0;
  r.temp_c = t;
  r.hum_pct = h;
  r.has_imu = (imu.mode != IMU_NONE);
  r.ax = imu.ax; r.ay = imu.ay; r.az = imu.az;
  r.gx = imu.gx; r.gy = imu.gy; r.gz = imu.gz;
  r.shock_g = imu.peak_shock_g;
  r.pitch_deg = imu.pitch_deg;
  r.roll_deg = imu.roll_deg;
  r.has_vbat = has_vbat;
  r.vbat_v = vbat_v;
  r.battery_pct = bat_pct;
  r.has_rssi = has_rssi;
  r.rssi_dbm = rssi_dbm;

  char jsonLine[JSON_BUF_CAP];
  format_reading_json(r, conn, jsonLine, sizeof(jsonLine));
  Serial.println(jsonLine);

  if (ENABLE_WIFI_UPLOAD || ENABLE_CELLULAR_UPLOAD) {
    ring_push(jsonLine);
  }
  imu.peak_shock_g = 1.0f;
}

void emit_all_active_boxes() {
  float vbat_v = 0.0f, bat_pct = 0.0f;
  bool has_vbat = read_battery(vbat_v, bat_pct);
  bool wifi_ok = (ENABLE_WIFI_UPLOAD && WiFi.status() == WL_CONNECTED);
  int rssi_dbm = wifi_ok ? (int)WiFi.RSSI() : 0;
  const char* conn = (ENABLE_CELLULAR_UPLOAD && !wifi_ok) ? "sim_4g_lte" : (wifi_ok ? "wifi_http" : "usb_serial");

  if (ENABLE_BOX1) {
    sample_and_emit_box(
      "BOX-1", box1Fruit, BOX1_MQ3_PIN, BOX1_MQ135_PIN, HAS_BOX1_MQ135,
      dht1, imu1, conn, has_vbat, vbat_v, bat_pct, wifi_ok, rssi_dbm
    );
  }
  if (ENABLE_BOX2) {
    sample_and_emit_box(
      "BOX-2", box2Fruit, BOX2_MQ3_PIN, BOX2_MQ135_PIN, HAS_BOX2_MQ135,
      dht2, imu2, conn, has_vbat, vbat_v, bat_pct, wifi_ok, rssi_dbm
    );
  }
  flush_uploads();
}

// ---------------- Arduino Setup & Non-Blocking Loop ----------------
void setup() {
  Serial.begin(115200);
  analogReadResolution(12);

  pinMode(LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(MQ_GATE_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(MQ_GATE_PIN, HIGH); // Always preheat at boot

  load_preferences();

  if (ENABLE_BOX1) dht1.begin();
  if (ENABLE_BOX2) dht2.begin();

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(100000); // 100kHz reliable across Box-1 <-> Box-2 umbilical

  imu1.addr = BOX1_IMU_ADDR;
  imu2.addr = BOX2_IMU_ADDR;
  if (ENABLE_BOX1) init_imu(imu1, "BOX-1");
  if (ENABLE_BOX2) init_imu(imu2, "BOX-2");

  if (ENABLE_WIFI_UPLOAD) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(FG_WIFI_SSID, FG_WIFI_PASS);
    lastWifiAttemptMs = millis();
  }
  if (ENABLE_CELLULAR_UPLOAD) {
    pinMode(SIM_PWRKEY_PIN, OUTPUT);
    digitalWrite(SIM_PWRKEY_PIN, LOW);
    delay(1200);
    digitalWrite(SIM_PWRKEY_PIN, HIGH);
    simSerial.begin(SIM_IS_A7670C ? 115200 : 9600, SERIAL_8N1, SIM_RX_PIN, SIM_TX_PIN);
  }

  heaterPhaseStartMs = millis();
  lastSampleMs = millis();
  delay(400);
  print_diagnostics();
  Serial.println("# FreshGuard Firmware Ready (JSON-Lines @ 115200 baud)");
}

void loop() {
  unsigned long now = millis();

  process_serial_commands();
  if (ENABLE_BOX1) poll_imu(imu1);
  if (ENABLE_BOX2) poll_imu(imu2);
  update_alerts(now);

  // Non-blocking Wi-Fi reconnect
  if (ENABLE_WIFI_UPLOAD && WiFi.status() != WL_CONNECTED && (now - lastWifiAttemptMs >= 15000UL)) {
    lastWifiAttemptMs = now;
    WiFi.disconnect();
    WiFi.begin(FG_WIFI_SSID, FG_WIFI_PASS);
  }

  if (!USE_HEATER_DUTY_CYCLE) {
    if (sampleNowRequested || (now - lastSampleMs >= CONTINUOUS_INTERVAL_MS)) {
      sampleNowRequested = false;
      lastSampleMs = now;
      emit_all_active_boxes();
    }
  } else {
    // Non-blocking battery transit state machine: IMU & Serial never stall during 45s warm-up
    unsigned long sleepMs = (DUTY_CYCLE_PERIOD_MS > DUTY_PREHEAT_MS)
                              ? (DUTY_CYCLE_PERIOD_MS - DUTY_PREHEAT_MS)
                              : 60000UL;
    if (heaterState == H_SLEEP && (now - heaterPhaseStartMs >= sleepMs)) {
      digitalWrite(MQ_GATE_PIN, HIGH);
      heaterState = H_WARMING;
      heaterPhaseStartMs = now;
      Serial.println("# [DUTY] MOSFET ON — 45s MQ heater preheat started.");
    } else if (heaterState == H_WARMING && (now - heaterPhaseStartMs >= DUTY_PREHEAT_MS)) {
      sampleNowRequested = false;
      emit_all_active_boxes();
      digitalWrite(MQ_GATE_PIN, LOW);
      heaterState = H_SLEEP;
      heaterPhaseStartMs = now;
      Serial.println("# [DUTY] Sample emitted — MOSFET OFF for battery sleep.");
    }
  }

  delay(20); // ~50Hz IMU capture cadence
}

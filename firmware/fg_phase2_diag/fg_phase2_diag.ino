// FreshGuard phase-2 bring-up probe. No libraries needed.
// Prints one "#DIAG ..." line every 2 s so you can see which sensors actually answer.
// Pins follow firmware/esp32_freshguard_iot/user_config.h (+ MPU on I2C 0x68).
#include <Wire.h>

#define MQ3_PIN 34
#define MQ135_PIN 35
#define HX_DT 18
#define HX_SCK 19
#define SW420_PIN 23
#define SIM_RX 16   // ESP32 RX2 <- SIM TXD
#define SIM_TX 17   // ESP32 TX2 -> SIM RXD
#define SIM_RST 25

static String atCmd(const char* cmd, uint32_t waitMs = 400) {
  while (Serial2.available()) Serial2.read();
  Serial2.print(cmd); Serial2.print("\r\n");
  String r; uint32_t t = millis();
  while (millis() - t < waitMs) while (Serial2.available()) r += (char)Serial2.read();
  r.replace("\r", " "); r.replace("\n", " "); r.trim();
  return r;
}

static bool hxRead(long &out) {                 // 24-bit, gain 128 (ch A)
  uint32_t t = millis();
  while (digitalRead(HX_DT)) if (millis() - t > 600) return false;   // not ready = not wired / no power
  long v = 0;
  noInterrupts();
  for (int i = 0; i < 24; i++) {
    digitalWrite(HX_SCK, HIGH); delayMicroseconds(2);
    v = (v << 1) | digitalRead(HX_DT);
    digitalWrite(HX_SCK, LOW); delayMicroseconds(2);
  }
  digitalWrite(HX_SCK, HIGH); delayMicroseconds(2); digitalWrite(HX_SCK, LOW);
  interrupts();
  if (v & 0x800000) v |= 0xFF000000;
  out = v; return true;
}

static int i2cReg(uint8_t addr, uint8_t reg) {
  Wire.beginTransmission(addr); Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return -1;
  if (Wire.requestFrom((int)addr, 1) != 1) return -1;
  return Wire.read();
}

void setup() {
  Serial.begin(115200);
  pinMode(HX_DT, INPUT); pinMode(HX_SCK, OUTPUT); digitalWrite(HX_SCK, LOW);
  pinMode(SW420_PIN, INPUT);
  pinMode(SIM_RST, OUTPUT); digitalWrite(SIM_RST, HIGH);
  Wire.begin(21, 22); Wire.setClock(100000);
  Serial2.begin(9600, SERIAL_8N1, SIM_RX, SIM_TX);
  delay(1500);
  Serial.println("# FreshGuard phase-2 diagnostic");

  // Pull tests: a floating (unconnected) pin follows the pull; a driven pin does not.
  const int pins[] = {4, 5, 12, 13, 14, 15, 16, 17, 18, 19, 23, 25, 26, 27, 32, 33};
  for (int k = 0; k < (int)(sizeof(pins) / sizeof(pins[0])); k++) {
    pinMode(pins[k], INPUT_PULLUP);   delay(20); int up = digitalRead(pins[k]);
    pinMode(pins[k], INPUT_PULLDOWN); delay(20); int dn = digitalRead(pins[k]);
    pinMode(pins[k], INPUT);
    Serial.printf("#PULL gpio%d with_pullup=%d with_pulldown=%d  -> %s\n", pins[k], up, dn,
                  (up == 1 && dn == 0) ? "FLOATING (nothing driving it)" : (up == dn ? "DRIVEN (stuck)" : "?"));
  }

  pinMode(HX_SCK, OUTPUT); digitalWrite(HX_SCK, LOW); pinMode(SIM_RST, OUTPUT); digitalWrite(SIM_RST, HIGH);

  // SIM800L: try both wire orientations and common bauds, ESP32 TX2 may be on the wrong header pin.
  const int rxp[2] = {SIM_RX, SIM_TX}, txp[2] = {SIM_TX, SIM_RX};
  const long bauds[3] = {9600, 115200, 57600};
  for (int o = 0; o < 2; o++) for (int b = 0; b < 3; b++) {
    Serial2.end(); Serial2.begin(bauds[b], SERIAL_8N1, rxp[o], txp[o]); delay(100);
    String r; for (int i = 0; i < 3 && r.indexOf("OK") < 0; i++) r = atCmd("AT", 300);
    Serial.printf("#SIMSCAN rx=%d tx=%d baud=%ld -> %s\n", rxp[o], txp[o], bauds[b], r.length() ? r.c_str() : "(silence)");
  }
  // Brute-force: unknown wiring. Outputs only on FLOATING pins (never drive a pin something else holds).
  const int F[] = {12, 13, 14, 15, 16, 17, 18, 19, 23, 27, 33};
  const int I[] = {5, 12, 13, 14, 15, 16, 17, 18, 19, 23, 25, 26, 27, 32, 33};
  Serial.println("#SCAN SIM800L (9600 baud) over all RX/TX pin pairs ...");
  bool simFound = false;
  for (int a : I) for (int b : F) {
    if (a == b) continue;
    Serial2.end(); Serial2.begin(9600, SERIAL_8N1, a, b);
    String r = atCmd("AT", 200); if (r.indexOf("OK") < 0) r = atCmd("AT", 200);
    if (r.length()) { Serial.printf("#SCAN SIM800L reply on rx=%d tx=%d -> [%s]\n", a, b, r.c_str()); simFound = true; }
  }
  if (!simFound) Serial.println("#SCAN SIM800L no reply on any pin pair (module unpowered or not connected)");
  Serial2.end();
  Serial.println("#SCAN HX711: DT must read ready(low) then go high after 25 clocks ...");
  bool hxFound = false;
  for (int dt : I) for (int sck : F) {
    if (dt == sck) continue;
    pinMode(dt, INPUT); pinMode(sck, OUTPUT); digitalWrite(sck, LOW); delay(2);
    uint32_t t = millis(); while (digitalRead(dt) && millis() - t < 120) {}
    if (digitalRead(dt)) { pinMode(sck, INPUT); continue; }          // never ready
    long v = 0; for (int i = 0; i < 24; i++) { digitalWrite(sck, HIGH); delayMicroseconds(2); v = (v << 1) | digitalRead(dt); digitalWrite(sck, LOW); delayMicroseconds(2); }
    digitalWrite(sck, HIGH); delayMicroseconds(2); digitalWrite(sck, LOW); delayMicroseconds(5);
    if (digitalRead(dt)) { if (v & 0x800000) v |= 0xFF000000; Serial.printf("#SCAN HX711 candidate DT=%d SCK=%d raw=%ld\n", dt, sck, v); hxFound = true; }
    pinMode(sck, INPUT);
  }
  if (!hxFound) Serial.println("#SCAN HX711 not found on any pin pair (unpowered or not connected)");
  pinMode(HX_DT, INPUT); pinMode(HX_SCK, OUTPUT); digitalWrite(HX_SCK, LOW);
  Serial2.begin(9600, SERIAL_8N1, SIM_RX, SIM_TX);
}

void loop() {
  // I2C scan
  String devs;
  for (uint8_t a = 1; a < 127; a++) { Wire.beginTransmission(a); if (Wire.endTransmission() == 0) { char b[8]; sprintf(b, "0x%02X ", a); devs += b; } }
  int tcsId = i2cReg(0x29, 0x92);    // TCS34725 ID: 0x44 (or 0x4D)
  int mpuId = i2cReg(0x68, 0x75);    // WHO_AM_I
  Serial.printf("#DIAG i2c=[%s] tcs_id=0x%02X mpu_who=0x%02X\n", devs.c_str(), tcsId & 0xFF, mpuId & 0xFF);

  // analog gas
  Serial.printf("#DIAG mq3=%d mq135=%d\n", analogRead(MQ3_PIN), analogRead(MQ135_PIN));

  // HX711
  long w; bool ok = hxRead(w);
  Serial.printf("#DIAG hx711=%s raw=%ld dt_idle=%d\n", ok ? "READY" : "NO_RESPONSE", ok ? w : 0L, digitalRead(HX_DT));

  // SW-420: level + edges over 200 ms
  int lvl = digitalRead(SW420_PIN), edges = 0, prev = lvl;
  for (int i = 0; i < 200; i++) { int c = digitalRead(SW420_PIN); if (c != prev) { edges++; prev = c; } delay(1); }
  Serial.printf("#DIAG sw420_level=%d edges_200ms=%d\n", lvl, edges);

  // SIM800L
  String at = atCmd("AT");
  if (at.indexOf("OK") >= 0) {
    Serial.printf("#DIAG sim=OK cpin=[%s] csq=[%s] creg=[%s]\n", atCmd("AT+CPIN?").c_str(), atCmd("AT+CSQ").c_str(), atCmd("AT+CREG?").c_str());
  } else {
    Serial.printf("#DIAG sim=NO_RESPONSE raw=[%s]\n", at.c_str());
  }
  Serial.println("#DIAG ---");
  delay(1200);
}

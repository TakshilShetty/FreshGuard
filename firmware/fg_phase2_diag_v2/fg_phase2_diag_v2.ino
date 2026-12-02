// FreshGuard phase-2 probe v2 - pins from "ESP32 Pin-by-Pin Wiring Guide.md". No libraries.
#include <Wire.h>
#define MQ3A 34      // MQ-3 #1 banana
#define MQ3B 35      // MQ-3 #2 tomato
#define MQ135 32     // MQ-135 egg
#define HX_DT 18
#define HX_SCK 19
#define SIM_RX 26    // ESP32 RX  <- SIM TXD
#define SIM_TX 27    // ESP32 TX  -> SIM RXD
#define SW420 23     // old PDF only

static String atCmd(const char* c, uint32_t w = 500) {
  while (Serial2.available()) Serial2.read();
  Serial2.print(c); Serial2.print("\r\n");
  String r; uint32_t t = millis();
  while (millis() - t < w) while (Serial2.available()) r += (char)Serial2.read();
  r.replace("\r", " "); r.replace("\n", " "); r.trim(); return r;
}
static int i2cReg(uint8_t a, uint8_t reg) {
  Wire.beginTransmission(a); Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return -1;
  if (Wire.requestFrom((int)a, 1) != 1) return -1;
  return Wire.read();
}
static bool hxRead(long &o) {
  uint32_t t = millis(); while (digitalRead(HX_DT)) if (millis() - t > 600) return false;
  long v = 0; noInterrupts();
  for (int i = 0; i < 24; i++) { digitalWrite(HX_SCK, HIGH); delayMicroseconds(2); v = (v << 1) | digitalRead(HX_DT); digitalWrite(HX_SCK, LOW); delayMicroseconds(2); }
  digitalWrite(HX_SCK, HIGH); delayMicroseconds(2); digitalWrite(HX_SCK, LOW); interrupts();
  if (v & 0x800000) v |= 0xFF000000; o = v; return true;
}
void setup() {
  Serial.begin(115200);
  pinMode(HX_DT, INPUT); pinMode(HX_SCK, OUTPUT); digitalWrite(HX_SCK, LOW);
  pinMode(SW420, INPUT);
  pinMode(25, INPUT);                    // MPU INT: input only
  Wire.begin(21, 22); Wire.setClock(100000);
  Serial2.begin(9600, SERIAL_8N1, SIM_RX, SIM_TX);
  delay(1500);
  Serial.println("# FreshGuard phase-2 diagnostic v2 (guide pins)");
  // idle level of SIM TXD line (GPIO26): a powered SIM800L idles HIGH (~2.8V)
  pinMode(SIM_RX, INPUT_PULLDOWN); delay(20); int d = digitalRead(SIM_RX);
  pinMode(SIM_RX, INPUT_PULLUP);   delay(20); int u = digitalRead(SIM_RX);
  Serial.printf("#PULL gpio26(SIM TXD) pulldown=%d pullup=%d  (powered module: 1/1; unpowered/floating: 0/1; shorted low: 0/0)\n", d, u);
  Serial2.begin(9600, SERIAL_8N1, SIM_RX, SIM_TX);
}
void loop() {
  String devs; for (uint8_t a = 1; a < 127; a++) { Wire.beginTransmission(a); if (!Wire.endTransmission()) { char b[8]; sprintf(b, "0x%02X ", a); devs += b; } }
  Serial.printf("#DIAG i2c=[%s] tcs_id=0x%02X mpu_who=0x%02X\n", devs.c_str(), i2cReg(0x29, 0x92) & 0xFF, i2cReg(0x68, 0x75) & 0xFF);
  Serial.printf("#DIAG mq3_banana(34)=%d mq3_tomato(35)=%d mq135_egg(32)=%d  adc33=%d vp36=%d vn39=%d\n",
    analogRead(MQ3A), analogRead(MQ3B), analogRead(MQ135), analogRead(33), analogRead(36), analogRead(39));
  long w; bool ok = hxRead(w);
  Serial.printf("#DIAG hx711=%s raw=%ld dt_idle=%d\n", ok ? "READY" : "NO_RESPONSE", ok ? w : 0L, digitalRead(HX_DT));
  Serial.printf("#DIAG mpu_int(25)=%d sw420(23)=%d\n", digitalRead(25), digitalRead(SW420));
  String at = atCmd("AT");
  if (at.indexOf("OK") >= 0) Serial.printf("#DIAG sim=OK cpin=[%s] csq=[%s] creg=[%s]\n", atCmd("AT+CPIN?").c_str(), atCmd("AT+CSQ").c_str(), atCmd("AT+CREG?").c_str());
  else Serial.printf("#DIAG sim=NO_RESPONSE raw=[%s] txd_level=%d\n", at.c_str(), digitalRead(SIM_RX));
  Serial.println("#DIAG ---");
  delay(1000);
}

// SIM800L link scan: pin pairs among {16,17,26,27} x bauds. Prints replies.
static String at(const char* c, uint32_t w) {
  while (Serial2.available()) Serial2.read();
  Serial2.print(c); Serial2.print("\r\n");
  String r; uint32_t t = millis();
  while (millis() - t < w) while (Serial2.available()) { char ch = Serial2.read(); r += (isprint(ch) ? ch : '.'); }
  return r;
}
void setup() { Serial.begin(115200); delay(1500); Serial.println("# SIM scan"); }
void loop() {
  const int P[4] = {26, 27, 16, 17}; const long B[5] = {9600, 115200, 57600, 19200, 38400};
  bool any = false;
  for (int a = 0; a < 4; a++) for (int b = 0; b < 4; b++) { if (a == b) continue;
    for (int k = 0; k < 5; k++) {
      Serial2.end(); Serial2.begin(B[k], SERIAL_8N1, P[a], P[b]); delay(60);
      String r; for (int i = 0; i < 4; i++) { r = at("AT", 250); if (r.length()) break; }
      if (r.length()) { Serial.printf("#SCAN rx=%d tx=%d baud=%ld -> [%s]\n", P[a], P[b], B[k], r.c_str()); any = true; }
    } }
  Serial.println(any ? "#SCAN done (replies above)" : "#SCAN done: no reply on any combo");
  Serial2.end(); delay(1000);
}

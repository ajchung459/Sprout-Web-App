// Burst-mode M1/M0 + P1/P2/P3 control for SMC regulator on pin 3.

const int REG_PWM = 3;          

// default burst (used for M1 and P3)
const int    DEFAULT_PWM      = 50;
const unsigned long DEFAULT_BURST_MS = 700;

bool bursting = false;
unsigned long burstStart = 0;
unsigned long burstDurationMs = DEFAULT_BURST_MS;
int burstPwm = 0;

void setup() {
  pinMode(REG_PWM, OUTPUT);
  analogWrite(REG_PWM, 0);
  Serial.begin(9600);
  Serial.println("BOOT: robot burst mode ready for M1/M0/P1/P2/P3");
}

void handleLine(String line) {
  line.trim();
  if (!line.length()) return;

  String u = line;
  u.toUpperCase();

  if (u == "M1") {
    bursting        = true;
    burstStart      = millis();
    burstDurationMs = DEFAULT_BURST_MS;  // 700 ms
    burstPwm        = DEFAULT_PWM;       // 50
    analogWrite(REG_PWM, burstPwm);
    Serial.println("M1: motion burst");

  } else if (u == "M0") {
    bursting = false;
    analogWrite(REG_PWM, 0);
    Serial.println("M0: valve OFF");

  } else if (u == "P1") {          // pose 1: hands up
    bursting        = true;
    burstStart      = millis();
    burstDurationMs = 400;   // shorter
    burstPwm        = 80;    // not as strong
    analogWrite(REG_PWM, burstPwm);
    Serial.println("POSE P1: gentle short puff");

  } else if (u == "P2") {          // pose 2: wave left
    bursting        = true;
    burstStart      = millis();
    burstDurationMs = 900;   // longer
    burstPwm        = 40;   // stronger than P1
    analogWrite(REG_PWM, burstPwm);
    Serial.println("POSE P2: medium expansion puff");

  } else if (u == "P3") {          // pose 3: wave right
    bursting        = true;
    burstStart      = millis();
    burstDurationMs = 300;  // 700 ms
    burstPwm        = 40;                // medium strength
    analogWrite(REG_PWM, burstPwm);
    Serial.println("POSE P3: medium puff");

  } else {
    Serial.print("UNKNOWN CMD: ");
    Serial.println(line);
  }
}

void loop() {
  static String buf;

  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (buf.length()) {
        handleLine(buf);
        buf = "";
      }
    } else {
      buf += c;
      if (buf.length() > 64) buf = "";  
    }
  }

  // ---- bursting timeout logic ----
  if (bursting) {
    unsigned long now = millis();
    if (now - burstStart >= burstDurationMs) {
      bursting = false;
      analogWrite(REG_PWM, 0);
      Serial.println("VALVE: BURST DONE (auto OFF)");
    }
  }
}

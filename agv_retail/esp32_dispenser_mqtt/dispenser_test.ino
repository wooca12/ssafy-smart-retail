// 디스펜서 스테이션 ESP32 펌웨어 (개발용 시험판)
// 보드: ESP32 Dev Module (ESP-32S 38핀)
// 모터: 28BYJ-48 + ULN2003 ×2
//   모터1(디스펜서1): IN1~4 = P25, P26, P27, P14
//   모터2(디스펜서2): IN1~4 = P23, P22, P21, P19  (12/14 배치 변경 — 운영 펌웨어와 같게)
//
// 시리얼 모니터: 115200 baud, 줄 끝 = "Newline"
// 명령:
//   DISPENSE 1     모터1을 1바퀴(2048스텝) 돌리고 "DONE 1" 응답
//   STEP 2 -512    모터2를 512스텝 거꾸로 (부호로 방향)
//   SPEED 3000     스텝 간격(µs). 작을수록 빠름, 클수록 힘이 셈 (기본 2500)
//   PING           "PONG" 응답 (연결 확인)

const int PINS[2][4] = {
  {25, 26, 27, 14},   // 모터1
  {23, 22, 21, 19}    // 모터2
};

// 풀스텝 2상 여자: 두 코일을 동시에 켜서 토크가 가장 큼
const uint8_t PHASE[4][4] = {
  {1, 1, 0, 0},
  {0, 1, 1, 0},
  {0, 0, 1, 1},
  {1, 0, 0, 1}
};

const long STEPS_PER_REV = 2048;   // 28BYJ-48 풀스텝 기준 1바퀴
unsigned long stepDelayUs = 2500;  // 2500 미만은 탈조 위험
int phaseIdx[2] = {0, 0};

void release(int m) {               // 코일 끄기 (발열·전류 절약)
  for (int i = 0; i < 4; i++) digitalWrite(PINS[m][i], LOW);
}

void applyPhase(int m) {
  for (int i = 0; i < 4; i++) digitalWrite(PINS[m][i], PHASE[phaseIdx[m]][i]);
}

void stepMotor(int m, long steps) {
  int dir = steps >= 0 ? 1 : -1;
  long n = labs(steps);
  for (long s = 0; s < n; s++) {
    phaseIdx[m] = (phaseIdx[m] + dir + 4) % 4;
    applyPhase(m);
    delayMicroseconds(stepDelayUs);
    if ((s & 0x3F) == 0) yield();   // 워치독 리셋 방지
  }
  release(m);
}

void setup() {
  Serial.begin(115200);
  for (int m = 0; m < 2; m++) {
    for (int i = 0; i < 4; i++) pinMode(PINS[m][i], OUTPUT);
    release(m);
  }
  delay(200);
  Serial.println("READY");
}

void loop() {
  if (!Serial.available()) return;
  String line = Serial.readStringUntil('\n');
  line.trim();
  line.toUpperCase();
  if (line.length() == 0) return;

  int sp = line.indexOf(' ');
  String cmd = sp < 0 ? line : line.substring(0, sp);
  String arg = sp < 0 ? "" : line.substring(sp + 1);
  arg.trim();

  if (cmd == "PING") {
    Serial.println("PONG");

  } else if (cmd == "DISPENSE") {
    int n = arg.toInt();
    if (n < 1 || n > 2) { Serial.println("ERR BAD_ID"); return; }
    stepMotor(n - 1, STEPS_PER_REV);
    Serial.print("DONE "); Serial.println(n);

  } else if (cmd == "STEP") {
    int sp2 = arg.indexOf(' ');
    int n = arg.substring(0, sp2).toInt();
    long steps = sp2 < 0 ? 0 : arg.substring(sp2 + 1).toInt();
    if (n < 1 || n > 2 || steps == 0) { Serial.println("ERR BAD_ARG"); return; }
    stepMotor(n - 1, steps);
    Serial.print("DONE "); Serial.println(n);

  } else if (cmd == "SPEED") {
    long us = arg.toInt();
    if (us < 2000 || us > 20000) { Serial.println("ERR RANGE_2000_20000"); return; }
    stepDelayUs = us;
    Serial.print("SPEED "); Serial.println(stepDelayUs);

  } else {
    Serial.println("ERR UNKNOWN");
  }
}

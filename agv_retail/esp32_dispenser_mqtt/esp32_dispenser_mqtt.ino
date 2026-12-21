// 디스펜서 스테이션 ESP32 펌웨어 — Wi-Fi MQTT 버전
// 보드: ESP32 Dev Module (ESP-32S 38핀)
// 라이브러리: EspMQTTClientFork (라이브러리 매니저에서 "espmqttclient" 검색, 강의 Day2와 같은 것)
//
// 토픽 (12/16 retail/* 규격으로 변경 — 예전 station/cmd·event·esp 는 더 이상 쓰지 않음)
//   구독  retail/esp32-st/cmd     "DISPENSE 1 [id]"  모터1 1바퀴 배출 (1~3)
//                                 "STEP 2 -512 [id]" 모터2 512스텝 역회전 (원위치 맞출 때)
//                                 "SPEED 3000"       스텝 간격(µs)
//                                 "PING"
//   발행  retail/esp32-st/event   "DONE 1 [id]" / "ERR BUSY 1 [id]" / "PONG" ...  (파이와 주고받는 내부 명령이라 텍스트 유지)
//         retail/esp32-st/status  {"device_id":"esp32-st","state":"online","ip":"..."} (접속 시, retained)
//                                 {"device_id":"esp32-st","state":"offline"} (끊기면 브로커가 대신 발행 = LWT)
//
// 시리얼 모니터(115200, Newline)에서도 같은 명령을 칠 수 있다 (디버깅용).

#include "EspMQTTClient.h"

// ====== 현장 환경에 맞게 수정 ======
EspMQTTClient client(      // Wi-Fi·Broker 접속 정보로 MQTT 클라이언트 생성
  "핫스팟이름",             // 접속할 Wi-Fi 이름
  "비밀번호",            // Wi-Fi 비밀번호
  "192.168.219.53",        // MQTT Broker server ip
  "MQTTUsername",          // Can be omitted if not needed (필요 없으면 생략 가능)
  "MQTTPassword",          // Can be omitted if not needed (필요 없으면 생략 가능)
  "esp32-st",              // Client name that uniquely identify your device (ESP32 두 대면 서로 다르게)
  1883                     // The MQTT port, default to 1883. this line can be omitted (MQTT 포트, 기본값 1883)
);
// ==================================

const char* T_CMD    = "retail/esp32-st/cmd";
const char* T_EVENT  = "retail/esp32-st/event";
const char* T_STATUS = "retail/esp32-st/status";
const char* STATUS_OFFLINE = "{\"device_id\":\"esp32-st\",\"state\":\"offline\"}";

const int NUM_MOTORS = 3;
const int PINS[NUM_MOTORS][4] = {
  // 12/14 배치 변경: 디스펜서1(주황 칸)은 멀리 → ESP32 왼쪽 핀, 디스펜서2·3은 붙어 있음 → 오른쪽 핀 (선 교차 없음)
  {25, 26, 27, 14},   // 모터1 → ULN2003 #1 IN1~4 (디스펜서1, 상품 A) — 왼쪽 P25·P26·P27·P14, 긴 배선
  {23, 22, 21, 19},   // 모터2 → ULN2003 #2 IN1~4 (디스펜서2, 상품 B) — 오른쪽 위 P23·P22·P21·P19
  {18, 17, 16,  4}    // 모터3 → ULN2003 #3 IN1~4 (디스펜서3, 상품 C) — 오른쪽 아래 P18·P17·P16·P4
};
const uint8_t PHASE[4][4] = {{1,1,0,0},{0,1,1,0},{0,0,1,1},{1,0,0,1}};  // 풀스텝 2상
const long STEPS_PER_REV = 2048;
unsigned long stepDelayUs = 2500;
int phaseIdx[NUM_MOTORS] = {0, 0, 0};

// MQTT 콜백 안에서 모터를 돌리면 client.loop()가 멈추므로, 명령은 큐에 넣고 loop()에서 실행
volatile bool pending = false;
String pendingCmd;
bool busy = false;

void release(int m) { for (int i = 0; i < 4; i++) digitalWrite(PINS[m][i], LOW); }

void stepMotor(int m, long steps) {
  int dir = steps >= 0 ? 1 : -1;
  long n = labs(steps);
  for (long s = 0; s < n; s++) {
    phaseIdx[m] = (phaseIdx[m] + dir + 4) % 4;
    for (int i = 0; i < 4; i++) digitalWrite(PINS[m][i], PHASE[phaseIdx[m]][i]);
    delayMicroseconds(stepDelayUs);
    if ((s & 0x3F) == 0) yield();
  }
  release(m);
}

void reply(const String& msg) {
  Serial.println(msg);
  if (client.isConnected()) client.publish(T_EVENT, msg);
}

// 공백으로 나눈 i번째 단어
String tok(const String& s, int i) {
  int start = 0;
  for (int k = 0; k < i; k++) {
    start = s.indexOf(' ', start);
    if (start < 0) return "";
    while (start < (int)s.length() && s[start] == ' ') start++;
  }
  int end = s.indexOf(' ', start);
  return end < 0 ? s.substring(start) : s.substring(start, end);
}

void handle(String line) {
  line.trim();
  line.toUpperCase();
  if (line.length() == 0) return;
  String cmd = tok(line, 0);

  if (cmd == "PING") { reply("PONG"); return; }

  if (cmd == "SPEED") {
    long us = tok(line, 1).toInt();
    if (us < 2000 || us > 20000) { reply("ERR RANGE_2000_20000"); return; }
    stepDelayUs = us;
    reply("SPEED " + String(stepDelayUs));
    return;
  }

  if (cmd == "DISPENSE" || cmd == "STEP") {
    int n = tok(line, 1).toInt();
    long steps = STEPS_PER_REV;
    String id = tok(line, 2);
    if (cmd == "STEP") { steps = tok(line, 2).toInt(); id = tok(line, 3); }
    String tail = String(n) + (id.length() ? " " + id : "");
    if (n < 1 || n > NUM_MOTORS || steps == 0) { reply("ERR BAD_ARG " + tail); return; }
    busy = true;
    stepMotor(n - 1, steps);
    busy = false;
    reply("DONE " + tail);
    return;
  }

  reply("ERR UNKNOWN " + cmd);
}

void onConnectionEstablished() {
  client.subscribe(T_CMD, [](const String& payload) {
    if (busy || pending) { reply("ERR BUSY " + payload); return; }
    pendingCmd = payload;
    pending = true;
  });
  client.publish(T_STATUS, "{\"device_id\":\"esp32-st\",\"state\":\"online\",\"ip\":\"" + WiFi.localIP().toString() + "\"}", true);
}

void setup() {
  Serial.begin(115200);
  for (int m = 0; m < NUM_MOTORS; m++) {
    for (int i = 0; i < 4; i++) pinMode(PINS[m][i], OUTPUT);
    release(m);
  }
  client.enableDebuggingMessages();                          // 시리얼에 Wi-Fi·MQTT 접속 과정 표시
  client.enableLastWillMessage(T_STATUS, STATUS_OFFLINE, true);
  Serial.println("READY");
}

void loop() {
  client.loop();
  if (pending) {
    String c = pendingCmd;
    pending = false;
    handle(c);
  }
  if (Serial.available()) handle(Serial.readStringUntil('\n'));
}

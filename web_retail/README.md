# 스마트 리테일 웹 (손님 모바일 웹 + 관리자 웹) — Firestore 연결판

Firebase 프로젝트 **1개**, Firestore **1개**를 두 웹이 같이 씁니다.

| 주소 | 화면 | 로그인 |
|---|---|---|
| `/` | 손님 모바일 웹 (닉네임 → 홈 → QR 스캔 → 담기 → 장바구니 → 주문 상태 → 수령 QR) | 익명 로그인 + 닉네임(최대 8자) |
| `/admin/` | 관리자 웹 (관제 맵 · 주문·로그 · 통계 · 재고·상품) | 이메일 계정 + `admins/{uid}` 등록 |

웹은 Firestore 하고만 이야기합니다. AGV·디스펜서·픽업대(MQTT)와 잇는 건 PC 서버(`server/`)가 합니다.

```
손님 웹 ─┐                    ┌─ server/order_sim.py (지금: 장비 없이 시뮬레이션, --mqtt 면 픽업대 파이와 실제 연동)
          ├─ Firestore (1개) ─┤
관리자 웹 ┘                    └─ (다음 단계) 실제 주문 서버: MQTT 브로커 192.168.0.31 ↔ AGV·디스펜서·픽업대
```

## 폴더

```
retail_web/
├─ public/                     ← Firebase Hosting 에 올라가는 웹
│  ├─ index.html               손님 웹
│  ├─ admin/index.html         관리자 웹
│  ├─ css/shop.css · admin.css
│  ├─ js/config.js             ★ firebaseConfig 붙여 넣는 곳
│  ├─ js/common.js             구역·단계·상태 이름, 맵 좌표, 형식 함수
│  ├─ js/data/firestore-api.js Firestore 읽기·쓰기 (모든 DB 코드는 여기만)
│  ├─ js/data/mock-api.js      데모 모드용 가짜 데이터 (같은 함수 이름)
│  ├─ js/shop/*.js             손님 화면 (main · views · cart · scanner)
│  ├─ js/admin/*.js            관리자 화면 (main · dashboard · map · orders · stats · stock)
│  └─ vendor/                  qrcode.js(MIT) · html5-qrcode(Apache-2.0)
├─ firestore.rules             보안 규칙 (손님/관리자/서버 권한 나눔)
├─ firestore.indexes.json      복합 인덱스 4개
├─ firebase.json · .firebaserc Hosting·에뮬레이터 설정
└─ server/
   ├─ seed.py                  처음 데이터 넣기 + 관리자 등록 + 시험 기록 지우기
   ├─ order_sim.py             주문 서버 시뮬레이터
   ├─ common.py                키 연결·상품 기본값(가격표와 같음)
   └─ requirements.txt
```

---

## 0. 먼저 화면만 보기 (Firebase 없이, 1분)

`config.js` 가 `YOUR_API_KEY` 그대로면 **데모 모드**(가짜 데이터)로 열립니다.

```bash
cd retail_web/public
python -m http.server 8000
```
- 손님: http://localhost:8000/  (휴대폰 크기로 보려면 개발자 도구 F12 → 기기 툴바)
- 관리자: http://localhost:8000/admin/  (아무 값이나 넣고 로그인)

데모 모드는 탭마다 따로 돌아서 손님 탭에서 주문해도 관리자 탭엔 안 보입니다. 진짜 연동은 아래 1~5.

## 1. Firebase 프로젝트 만들기 (강의자료 PJT02 7~38쪽과 같음)

1. https://console.firebase.google.com → 프로젝트 추가 (Analytics 꺼도 됨)
2. **Firestore Database** → 데이터베이스 만들기 → 위치 `asia-northeast3 (서울)` → **테스트 모드**로 시작
3. **Authentication** → 시작하기 → 로그인 방법에서 **익명** 사용 설정, **이메일/비밀번호** 사용 설정
4. Authentication → 사용자 → **사용자 추가** (관리자 이메일·비밀번호) → 만든 사용자의 **UID** 복사해 두기
5. 프로젝트 설정(톱니) → 일반 → 내 앱 → **웹 앱 추가(</>)** → 나오는 `firebaseConfig` 값을
   `public/js/config.js` 의 `firebaseConfig` 에 그대로 붙여 넣기
6. 프로젝트 설정 → **서비스 계정** → "새 비공개 키 생성" → 받은 JSON을 `server/serviceAccount.json` 으로 저장
   ⚠️ 이 파일은 DB 전체를 바꿀 수 있는 열쇠예요. 깃에 올리지 마세요 (`.gitignore` 에 이미 넣어 둠).
   웹의 `firebaseConfig` 는 공개돼도 괜찮습니다 (보호는 보안 규칙이 함).

## 2. 처음 데이터 넣기

```bash
cd retail_web/server
python -m venv .venv
.venv\Scripts\activate            # Windows (맥·리눅스: source .venv/bin/activate)
pip install -r requirements.txt
python seed.py --admin-uid <1-4에서 복사한 UID>
```
상품 A/B/C(가격표와 같은 값, 재고 5) · `settings/store` · 장치 7개 · 주문 번호 카운터 · 관리자가 만들어집니다.

## 3. 보안 규칙·인덱스 올리기 + 웹 배포

```bash
npm install -g firebase-tools
firebase login
cd retail_web
firebase use --add                 # 만든 프로젝트 선택 (.firebaserc 의 YOUR_PROJECT_ID 가 바뀜)
firebase deploy --only firestore:rules,firestore:indexes
firebase deploy --only hosting     # → https://<프로젝트>.web.app  (손님)  /admin/ (관리자)
```
- 규칙을 올리면 테스트 모드가 끝나고 `firestore.rules` 대로만 읽고 쓸 수 있습니다.
- 인덱스는 만들어지는 데 몇 분 걸려요. 그 사이 콘솔(F12)에 "requires an index" 가 뜨면 잠시 뒤 새로고침.
- 배포 없이 내 PC에서 볼 땐 `public` 에서 `python -m http.server 8000` 그대로 써도 됩니다.

## 4. 주문 시뮬레이터 켜기 (장비 없이 처음부터 끝까지)

```bash
cd retail_web/server
python order_sim.py
```
손님 웹에서 주문하면: 주문 번호 `ORD-0001` 부여·재고 예약 → AGV가 맵 위로 움직이고(관리자 관제 화면)
→ 디스펜서마다 배출(재고 −1) → 픽업대 → 손님 화면에 **"우비님, 준비됐어요! 1번 픽업대"** + 수령 QR → 20초 뒤 자동 수령.

| 옵션 | 뜻 |
|---|---|
| `--hold-disp 2` | 디스펜서 2에서 검수 불일치 → 주문 HOLD. 관리자 웹 주문·로그 → **HOLD 재개** 로 이어짐 |
| `--speed 90` | 가짜 AGV 속도 mm/s (기본 120) |
| `--pickup-after 0` | 자동 수령 끔 (수령 대기 시간 지나면 EXPIRED) |
| `--mqtt 192.168.0.31` | 픽업대 파이와 실제 연동: `retail/order/<번호>/status` retained 발행, 파이의 `EMPTY_OK` 로 수령 완료 |

관리자 웹의 **정지·재개·홈** 버튼도 시뮬레이터가 받아 처리합니다 (`commands` 문서 → DONE/REJECTED).
시험 기록 지우기: `python seed.py --clear-orders --stock 5` (주문 번호도 ORD-0001부터 다시).

## 5. 휴대폰으로 손님 웹 열기

- QR 스캔(카메라)은 **https** 또는 localhost 에서만 됩니다 → `firebase deploy --only hosting` 주소(https)로 여세요.
- 같은 PC·같은 브라우저에서 손님 웹과 관리자 웹을 같이 열어도 로그인은 서로 따로 저장됩니다.

## (선택) Firebase 에뮬레이터로 내 PC에서만 시험

콘솔 설정 없이 규칙까지 시험할 수 있습니다 (Java 필요).
```bash
cd retail_web
firebase emulators:start --only firestore,auth --project demo-retail
# 다른 창
cd retail_web/server
set FIRESTORE_EMULATOR_HOST=127.0.0.1:8080     # 맥·리눅스: export FIRESTORE_EMULATOR_HOST=127.0.0.1:8080
python seed.py --admin-uid <에뮬레이터 UI(http://127.0.0.1:4000/auth)에서 만든 사용자 UID>
python order_sim.py
# 또 다른 창
cd retail_web/public && python -m http.server 8000
```
웹 주소 끝에 `?emu` 를 붙여 엽니다: http://localhost:8000/?emu · http://localhost:8000/admin/?emu

---

## Firestore 구조 (사이트 15번과 같음)

| 컬렉션 | 누가 쓰나 | 내용 |
|---|---|---|
| `products/{A,B,C}` | 관리자·서버 | brand, name, vol, price, sale_price, stock, reserved, max_stock(5), disp_no, enabled, color, desc |
| `settings/store` | 관리자 | receipt_timeout_s(600), max_qty_per_item(2), max_items_per_order(3), pickup_no(1), disp_enabled |
| `users/{uid}` | 손님 본인 | nickname (최대 8자, PIN 없음) |
| `orders/{자동ID}` | 손님(PAID 만들기) → 서버 | uid, nickname, items[{sku,qty,price}], total, status, step_no, order_no, pickup_no, agv_id, error_code, created_at, ready_at, expires_at, picked_at |
| `orders/{id}/secret/qr` | 서버 | qr_text `RETAIL\|ORD-0001\|토큰`, token (본인·관리자만 읽기) |
| `orders/{id}/units/{n}` | 서버 | sku, disp_no, state(WAIT/DROP_OK/FAIL) |
| `stock_logs` | 관리자·서버 | sku, before, after, delta, reason(REFILL/ADMIN_SET/ADMIN_ADD/DROP_OK), by, ts |
| `devices/{id}` | 서버 | state, last_seen, ip / agv-1: work_state, zone, to_zone, pos_s, speed, pos_ts, order_id, step_no |
| `events` | 서버 | ts, recv_ts, device_id, order_id, step_no, type, cmd, cmd_id, zone, target, servo_err, sku |
| `errors` | 서버 (관리자는 ack만) | ts, device_id, code, action, detail, order_id, step_no, ack |
| `commands` | 관리자 → 서버 | target, cmd(STOP/RESUME/GOTO/ORDER_RESUME), target_zone, order_id, status(PENDING→SENT→DONE/REJECTED) |
| `admins/{uid}` | seed.py | 문서가 있으면 관리자 |
| `counters/orders` | 서버 | next (주문 번호) |

주문 상태: `PAID → ACCEPTED → PICKING (↔ HOLD) → READY → PICKED_UP` / `FAILED` / `EXPIRED`
재고: 접수 때 `reserved +1`, 배출 성공(DROP_OK) 때 `stock −1 · reserved −1`. 손님에게 보이는 남은 수량 = stock − reserved.

# 픽업대 화면 (web/) — 디자인 교체용 규격

core/web_api.py는 이 폴더의 파일을 그대로 보내고, 화면에 필요한 값은 API로만 준다.
디자인을 바꿀 때는 **이 폴더 파일만** 고치면 된다(파이썬 코드 수정 불필요). 파일을 바꾼 뒤 브라우저 새로고침(F5)으로 바로 반영된다.

| 주소 | 파일 | 용도 |
|---|---|---|
| `http://localhost:8080/` | `kiosk.html` + `kiosk.css` + `kiosk.js` | 7인치 LCD 키오스크 (손님용, Chromium `--kiosk`) |
| `http://<픽업대IP>:8080/setup` | `setup.html` + `setup.css` + `setup.js` | 설정 (직원용: 웹캠 확인 · AI 학습 · 기준 사진) |
| `/web/<파일>` | 이 폴더 안 아무 파일 | 이미지·글꼴 등 추가 파일 (`/web/logo.png` 처럼) |

## 화면 조건
- LCD 800×480 가로, 터치. 인터넷 없이도 떠야 하므로 **외부 CDN(구글 폰트·라이브러리 링크) 쓰지 말 것** — 필요하면 파일을 이 폴더에 넣고 `/web/...`로 부른다.
- 글꼴은 파이에 깔린 `Noto Sans CJK KR` / `NanumGothic`.

## API (kiosk.js가 쓰는 것)
`GET /state` — 0.5초마다 불러서 화면을 갱신한다.
```json
{
  "stage": "IDLE",             // IDLE(대기: 항상 QR을 읽음) · WAIT_RECEIPT · CHECKING · DONE_EMPTY · ALERT   (12/17: WAIT_QR 없어짐)
  "sub": "5-1",                // 공정 단계 번호 (평가 항목: 단계 표시)
  "order_id": "ORD-0003",
  "pickup_no": 1,              // 이 픽업대 번호 (고정)
  "nick": "우비 님",            // 닉네임 — QR 인증 뒤(WAIT_RECEIPT~)부터, 그 전엔 ""
  "big": "1번 픽업대",          // 크게 보일 것: IDLE "QR" / WAIT_RECEIPT·CHECKING "N번 픽업대" / ✓ / !
  "m1": "12번 고객님, 주문 QR을 찍어 주세요",   // 안내 문구 큰 줄 (core/config.py LCD_MSG)
  "m2": "휴대폰의 주문 QR을 아래 카메라에 보여 주세요",
  "remain_s": 512,             // WAIT_RECEIPT: 미수령 마감까지 남은 초 (IDLE에서는 null) / CHECKING(수령 확인 후): 오류까지 남은 검사 시간 (없으면 null)
  "check_mode": null,          // CHECKING일 때 "receipt"(수령 확인 → 빌 때까지 반복 검사) 또는 "timeout"(미수령 → 한 번 검사)
  "flash": "주문하신 상품을 준비하고 있습니다", "flash_sub": "잠시만 기다려 주세요", "flash_kind": "info",   // 가운데 팝업 카드 굵은 문구·보조 문구 (3초, 없으면 ""), kind = error(빨강) / info(파랑)
  "check": {"empty": true, "method": "ai", "p_items": 0.07},   // 마지막 빈 바구니 검사 결과 (없으면 null)
  "qr_verified": true
}
```
`POST /confirm` — [수령 확인] 버튼. `stage`가 `WAIT_RECEIPT`일 때만 보이게 한다.

단계별 화면 (안내 문구는 `m1`·`m2`로 오므로 그대로 쓰거나, `stage`를 보고 화면에서 직접 바꿔도 됨)

| stage | 손님에게 | 버튼 |
|---|---|---|
| IDLE | "주문 QR을 카메라에 보여 주세요" (번호 없음) — QR 결과는 팝업으로: 준비 중(파랑) · 알 수 없는 QR(빨강) · 다른 분 이용 중(파랑) · 이미 수령(파랑) · 다른 픽업대(파랑) | 없음 |
| WAIT_RECEIPT | 닉네임 + 큰 "N번 픽업대" + "N번 픽업대에서 상품을 수령해 주세요" | **수령 확인** |
| CHECKING | check_mode "receipt": "상품을 모두 꺼내 주세요 · 바구니가 비면 자동으로 완료돼요" (약 1초마다 AI 검사, 빈 바구니 3번 연속이면 완료, 60초 지나도 남으면 ALERT) / "timeout": 바구니 확인 중 | 없음 |
| DONE_EMPTY | 감사 인사 (qr_verified false면 "직원이 확인합니다") | 없음 |
| ALERT | 직원 호출 안내 (빨강) | 없음 |

## 설정 화면 API (setup.js)
`GET /cam/basket.jpg` · `/cam/qr.jpg` · `/cam/diff.jpg` (웹캠 사진) · `GET /ai/status` ·
`POST /ai/add?label=empty|items&n=5` · `POST /ai/train` · `POST /ai/reset` · `POST /calib` · `POST /check`

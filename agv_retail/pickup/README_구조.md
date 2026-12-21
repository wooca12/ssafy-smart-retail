# 픽업대 폴더 구조 (12/17 역할별로 나눔)

실행은 그대로: `python3 pickup.py` (옵션 동일, 브로커 기본 192.168.0.31)

| 폴더/파일 | 내용 |
|---|---|
| pickup.py | 실행 파일 — 옵션 + 시작·종료 |
| core/config.py | 옵션 보관·폴더 경로·오류 코드·LCD 문구·로그 |
| core/state.py | 현재 단계(S)·상태 파일 저장/복원 |
| core/mqtt_io.py | MQTT 송수신·status·끊김 때 재전송 |
| core/stage.py | 단계 바뀔 때 OLED 표시 + 저장 + status |
| core/cams.py | 웹캠 2대 열기·재연결 |
| core/qr.py | QR 읽기·해석·주문 상태별 안내 |
| core/orders.py | 주문 상태 토픽(retail/order/+/status) 기억 · 상품 도착(READY) 처리 |
| core/basket_check.py | 빈 바구니 검사 (AI + 차이 비율 대체) + QR 전 감시 |
| core/basket_ai.py | AI 학습·판정 |
| core/oled.py | OLED 드라이버 (단독 시험: `python3 core/oled.py --frame`) |
| core/flow.py | 수령 단계 흐름 (QR→수령 확인→검사→완료/오류) |
| core/commands.py | MQTT 명령 해석 |
| core/web_api.py | 웹서버 (/state·/confirm·/ai/*) |
| web/ | 화면 (kiosk·setup·README) |
| models/ | basket_backbone.onnx |
| data/ | 실행 중 생기는 것 (basket_data/ · pickup_state.json · ref_empty.png) — 초기화는 이 폴더 비우기 |
| tools/ | make_qr.py (`python3 tools/make_qr.py`), qr/ 이미지, make_emoji.py |
| assets/emoji/ | OLED 이모티콘 그림 10개 (png) |

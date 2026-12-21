#!/usr/bin/env python3
"""픽업대 노드 (픽업대 파이, Raspberry Pi 5) — 웹캠1 빈 바구니 · 웹캠2 주문 QR · LCD 키오스크 · OLED 닉네임

12/17 방식: 손님에게 번호를 주지 않는 고정 키오스크. 화면은 항상 "주문 QR을 카메라에 보여 주세요".
QR을 찍으면 서버가 올려 둔 주문 상태(retail/order/<주문>/status)를 보고 준비 중/준비 완료/알 수 없음을 안내한다.

토픽 (retail/* 규격 — 기획 사이트 13번, 장치 ID = pi-pickup. 브로커 = 스테이션 파이 192.168.0.31)
   받기  retail/order/<주문번호>/status   (서버가 retained 로 발행, 파이는 retail/order/+/status 구독)
           {"state":"PREPARING"}                                  준비 중 → 손님이 찍으면 파란 팝업 "상품을 준비하고 있습니다"
           {"state":"READY","nickname":"우비","pickup_no":1}       준비 완료 — pickup_no 가 --pickup-no 와 같으면 이 픽업대
                                                                  (선택 "token":"x7k2" 있으면 QR 토큰과 같아야 함, "step_no"·"cmd_id")
           {"state":"PICKED_UP"}                                  수령 완료    ·  빈 메시지(retained 삭제) = 목록에서 뺌
         retail/pi-pickup/cmd     텍스트(mosquitto_pub 시험용) 또는 JSON(주문 서버용)
           CONFIRM                  수령 확인 버튼과 같음 (LCD 버튼 대신 시험용)
           QR ORD1                  QR을 읽은 것으로 처리 (--nocam 시험용)
           CHECK_EMPTY              지금 빈 바구니 검사 (대기 중이면 수령 마감 후 검사, 아니면 결과만 보고)
           VISION_CHECK             지금 바로 det640.onnx 로 웹캠1 검사 → event VISION_RESULT {empty, items(개수), counts, boxes, ms, req_id}
                                    JSON {"cmd":"VISION_CHECK","req_id":"abc"} 도 가능 (req_id 는 응답에 그대로). 마지막 검사 사진 = data/last_vision.jpg
           CALIB                    지금 화면을 '빈 바구니 기준'으로 저장 (AI가 학습 전일 때 쓰는 대체 방식)
           AI_ADD EMPTY 5           AI 학습 사진 추가: 빈 바구니 5장 (AI_ADD ITEMS 5 = 상품 있는 바구니)
           AI_TRAIN                 AI 분류기 학습 (몇 초) → event AI_TRAINED (교차 검증 정확도)
           AI_STATUS                AI 학습 상태 보고
           SET_TIMEOUT 60           미수령 시간(초) 변경 — 관리 웹에서 조절
           CLEAR                    처음 상태로 (직원이 바구니 회수 후)
           STATUS                   상태 다시 발행
           SIM_ITEMS 2              --nocam 시험용: 바구니에 상품이 2개 남은 것으로
   보내기 retail/pi-pickup/event   {"type":"ORDER_READY"|"QR_SCANNED"|"QR_VERIFIED"|"RECEIPT_CONFIRMED"|"TIMEOUT"|"EMPTY_OK"|
                                     "CHECK_RESULT"|"VISION_RESULT"|"CLEARED"|"RESUMED"|"CALIBRATED"|"AI_TRAINED"|"AI_STATUS", "sub_no":0~4, ...}
                                   QR_SCANNED result = NOT_READY(준비 중) · PICKED_UP · OTHER_PICKUP · BUSY(다른 분 이용 중)
         retail/pi-pickup/error   {"code":"E-PK-...", "detail", "action"}   (QR_UNKNOWN = 알 수 없는 QR)
         retail/pi-pickup/status  {"state":"online", "stage":"IDLE", "order_id", "sub_no", ...} (retained + LWT)

수령 단계 (sub_no — 서버가 준 step_no 와 함께 "5-2" 처럼 표시)
   0 IDLE          대기 — 항상 QR을 읽는다. LCD "주문 QR을 카메라에 보여 주세요", OLED "PICKUP 1 / -- / SCAN QR".
                   상품이 도착(READY, 이 픽업대 번호)하면 그 주문이 "QR 기다리는 주문"이 되고 미수령 시간(기본 10분)이 시작된다.
   2 WAIT_RECEIPT  QR 일치 → LCD 닉네임 + "N번 픽업대" + 수령 안내 + [수령 확인] 버튼, OLED 닉네임
   3 CHECKING      [수령 확인] → OLED에 닉네임 + 랜덤 이모티콘. 그때부터 웹캠1로 약 1초마다 계속 검사.
                   빈 바구니가 연속 3번 나오면 검사를 멈추고 정상 수령(4 DONE_EMPTY).
                   --check-timeout(기본 60초) 지나도 물체가 남아 있으면 오류(4 ALERT, E-PK-ITEMS_LEFT).
                   미수령 시간(기본 10분)이 지난 경우는 한 번만 검사.
                   (기본 = AI 비전: YOLOv8n-cls 사전 학습 백본 + 현장 사진으로 학습한 분류기, basket_ai.py.
                    AI 학습 전이면 기준 사진 차이 비율로 자동 대체)
   4 DONE_EMPTY    비었음 → EMPTY_OK (관리자: 빈 바구니 회수)
     ALERT         남음   → E-PK-ITEMS_LEFT (QR 인증 후 일부 미수령) / E-PK-NOT_PICKED_UP (QR 없이 미수령)
   예전 1 WAIT_QR 단계는 없어짐(대기에서 항상 QR을 읽음).
   상태는 data/pickup_state.json 에 저장 → 프로그램·파이가 다시 켜지면 같은 단계부터 이어감(RESUMED).
   브로커가 끊긴 동안 생긴 메시지는 모아 뒀다가 다시 연결되면 순서대로 보냄.

폴더 구조 (12/17 역할별로 나눔 — 실행 명령은 그대로 python3 pickup.py):
   pickup.py   이 파일 (옵션 + 시작·종료)      core/    기능 모듈 (mqtt_io · orders(주문 상태) · cams · qr · basket_check · basket_ai · oled ·
   web/        화면 (kiosk · setup)                     flow(단계 흐름) · commands · web_api · state · stage · config)
   models/     basket_backbone.onnx            data/    실행 중 생기는 것 (basket_data/ · pickup_state.json · ref_empty.png)
   tools/      make_qr.py · qr/ 이미지 · make_emoji.py     assets/emoji/  OLED 이모티콘 그림 10개

실행:  python3 pickup.py                       # 웹캠 2대 자동(by-path 순서: 첫째 = 바구니, 둘째 = QR), OLED SPI
       python3 pickup.py --swap                # 웹캠1·2가 바뀌어 잡히면
       python3 pickup.py --nocam --oled none   # 장치 없이 흐름만 (QR·검사 결과는 명령으로)
       python3 pickup.py --timeout 60          # 시연용 미수령 1분
       python3 pickup.py --broker localhost    # PC에서 시험
AI 비전 준비 (처음 한 번, 12/17):
       pip install onnxruntime                 # (venv 안에서) 없으면 OpenCV cv2.dnn 으로 자동 대체
       models/basket_backbone.onnx 가 있어야 한다 (YOLOv8n-cls 사전 학습 백본, 5.8MB)
       http://<픽업대IP>:8080/setup → '빈 바구니 사진 +5' 2~3번 · '상품 있는 사진 +5' 2~3번 → 'AI 학습'
       (MQTT로는 AI_ADD EMPTY 5 · AI_ADD ITEMS 5 · AI_TRAIN) — 학습은 파이에서 몇 초, 재시작해도 data/basket_data/에 남음
화면:  web/ 폴더 (kiosk.html·css·js = LCD 키오스크, setup.html·js = 설정) — core/web_api.py 는 파일 전달 + /state·/confirm API 만
LCD:   chromium --kiosk http://localhost:8080      설정 화면(카메라·기준 저장): http://<픽업대IP>:8080/setup
"""
import os, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # core/ 를 어디서 실행해도 찾게

import argparse

ap = argparse.ArgumentParser()
ap.add_argument("--broker", default="192.168.0.31", help="MQTT 브로커 = 스테이션 파이")
ap.add_argument("--port", type=int, default=8080, help="LCD 키오스크 웹 포트")
ap.add_argument("--pickup-no", type=int, default=1, help="이 픽업대 번호 (고정, 기본 1) — 주문 상태의 pickup_no 와 같으면 이 픽업대 주문")
ap.add_argument("--timeout", type=int, default=600, help="미수령 시간(초), 기본 10분 — 상품이 이 픽업대에 도착(READY)한 때부터")
ap.add_argument("--nocam", action="store_true", help="웹캠 없이 (QR·검사 결과는 QR / SIM_ITEMS 명령으로)")
ap.add_argument("--cam-basket", default="auto", help="웹캠1(빈 바구니): auto, /dev/v4l/by-path/…, 또는 번호")
ap.add_argument("--cam-qr", default="auto", help="웹캠2(QR): auto, /dev/v4l/by-path/…, 또는 번호")
ap.add_argument("--swap", action="store_true", help="auto 일 때 웹캠1·2 바꾸기")
ap.add_argument("--oled", default="spi", choices=["spi", "i2c", "none"])
ap.add_argument("--oled-yoff", type=int, default=0, help="OLED 표시 시작 줄 보정 (oled.py --frame 으로 확인한 값)")
ap.add_argument("--roi", default="", help="바구니 안쪽만 비교: x,y,w,h (웹캠1 640x480 기준). 빈 값 = 화면 전체")
ap.add_argument("--diff", type=int, default=35, help="밝기 차이 문턱(0~255) — 이보다 많이 변한 픽셀을 '변화'로")
ap.add_argument("--empty-ratio", type=float, default=0.010, help="변화 비율이 이 값보다 작으면 '비었음'")
ap.add_argument("--min-blob", type=int, default=400, help="상품 하나로 셀 최소 면적(픽셀, 640x480 기준)")
ap.add_argument("--guard-ratio", type=float, default=0.03, help="QR 전 바구니 변화 감지 문턱 (0 = 끔)")
ap.add_argument("--guard-sec", type=float, default=4.0, help="QR 전 변화가 이만큼 계속되면 TAKEN_BEFORE_QR")
ap.add_argument("--check-interval", type=float, default=5.0, help="수령 확인 후 빈 바구니 검사 주기(초)")
ap.add_argument("--empty-confirm", type=int, default=12, help="빈 바구니 판정이 연속 몇 번 나와야 정상 수령으로 확정")
ap.add_argument("--check-timeout", type=int, default=70, help="수령 확인 후 이 시간(초)이 지나도 물체가 남아 있으면 오류")
ap.add_argument("--detector", default="ai", choices=["ai", "diff", "yolo", "det"],
                help="빈 바구니 판정: ai = AI 비전(기본, 학습 전이면 diff로 대체) / diff = 기준 사진 비교 / yolo = YOLO 검출 모델 / det = 단일 클래스 product 검출(det640.onnx, 12/18)")
ap.add_argument("--ai-model", default="basket_backbone.onnx", help="AI 비전 백본 — models/ 폴더 안 파일 이름 (YOLOv8n-cls 특징 추출 ONNX)")
ap.add_argument("--ai-data", default="basket_data", help="AI 학습 사진 폴더 — data/ 안 이름 (empty/ · items/)")
ap.add_argument("--det-model", default="det640.onnx", help="VISION_CHECK · --detector det 모델 — models/ 안 (단일 클래스 product YOLO11n ONNX)")
ap.add_argument("--det-imgsz", type=int, default=640, help="검출 입력 크기 (모델을 학습한 크기와 같게)")
ap.add_argument("--det-conf", type=float, default=0.7, help="검출 점수 문턱 (val 로 고른 값)")
ap.add_argument("--det-threads", type=int, default=4, help="onnxruntime 스레드 수")
ap.add_argument("--model", default="best.pt", help="--detector yolo 일 때 모델 파일 (models/ 안)")
ap.add_argument("--state-file", default="pickup_state.json", help="상태 파일 (data/ 안)")
ap.add_argument("--web-dir", default="web", help="키오스크·설정 화면 파일 폴더 (pickup.py 옆 기준)")
ap.add_argument("--ref-file", default="ref_empty.png", help="빈 바구니 기준 사진 (data/ 안)")


# 옵션을 먼저 core.config 에 넣은 뒤에 나머지 core 모듈을 불러온다 (모듈들이 옵션·경로를 import 때 쓴다)
from core import config
config.init(ap.parse_args())
args = config.args

from core.config import SUB_NO, log
from core import mqtt_io
from core.state import S, load_state
from core.stage import show_oled, oled
from core.cams import open_cams
from core.basket_check import ai, load_ref, guard_reset
from core.flow import worker
from core.commands import handle_cmd
from core.orders import on_order_status
from core.mqtt_io import event
from core.state import remain_s
from core.state import cams
from core.web_api import serve


def main():
    resumed = load_state()
    if S["stage"] not in SUB_NO:                  # 예전 WAIT_QR(1) 등 → 대기로
        S["stage"] = "IDLE"
    S["pickup_no"] = args.pickup_no
    if S["stage"] in ("IDLE", "DONE_EMPTY"):
        S["timeout_s"] = args.timeout             # 진행 중 주문이 없으면 실행 옵션 값을 씀
    open_cams()
    load_ref()
    from core import basket_det
    basket_det.warmup()                       # det640.onnx 가 models/ 에 있으면 미리 올려 둠 (VISION_CHECK 첫 요청이 느리지 않게)
    if args.detector == "ai":
        if ai.load() and ai.ready():
            st = ai.status()
            log(f"AI 비전 사용 · 학습 사진 빈 {st['empty']} / 상품 {st['items']} · 교차 검증 {st.get('cv_acc')}")
        else:
            log("AI 비전 학습 전 → /setup 에서 사진 추가 후 'AI 학습' (그동안 기준 사진 비교로 대체)")
    mqtt_io.on_cmd["fn"] = handle_cmd
    mqtt_io.on_order["fn"] = on_order_status
    mqtt_io.start()
    show_oled()
    if resumed and (S["stage"] != "IDLE" or S.get("order_id")):
        log("이전 상태에서 이어감:", S["stage"], S.get("order_id"))
        if S["stage"] == "IDLE":
            guard_reset()                         # 감시 기준 사진은 다시 찍음
        event("RESUMED", remain_s=remain_s(), qr_verified=S["qr_verified"])
    threading.Thread(target=worker, daemon=True).start()
    srv = serve()
    log(f"픽업대 시작 · 브로커 {args.broker} · LCD http://localhost:{args.port} · 설정 /setup · 미수령 {S['timeout_s']}초")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        log("종료 중… (offline 상태 보내고 웹캠·브로커 정리)")
        mqtt_io.stop(S["stage"])
        for c in cams.values():                   # 웹캠 스레드를 먼저 멈추고 놓아 줌
            c.close()
        oled.close()
        log("종료 완료")
        os._exit(0)                               # OpenCV 내부 스레드 정리 중 Aborted 나는 것 방지


if __name__ == "__main__":
    main()

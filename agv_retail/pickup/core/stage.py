"""단계 바뀔 때 공통 처리 — OLED 표시 + 상태 파일 저장 + status 발행"""
import threading

from core.config import args, log
from core.state import S, save_state, hw
from core.mqtt_io import status

from core.oled import OLED, NullOLED

oled_lock = threading.Lock()
if args.oled == "none":
    oled = NullOLED()
else:
    try:
        oled = OLED(args.oled, yoff=args.oled_yoff)
        log("OLED 연결:", args.oled)
    except Exception as e:
        log("OLED 열기 실패 → 로그로만 표시:", e)
        oled = NullOLED()

hw["oled"] = oled


def show_oled():
    st, no = S["stage"], S.get("pickup_no")
    name = S.get("nickname") or ""          # OLED에는 손님 번호 없이 닉네임만 (12/17)
    em = S.get("emoji")                      # [수령 확인] 때 뽑은 이모티콘 — 닉네임 뒤에 붙음
    screen = {
        "IDLE":         (f"PICKUP {no}", "--", "SCAN QR"),
        "WAIT_RECEIPT": ("PICKUP OK", name or "OK", "TAKE ITEMS"),
        "CHECKING":     (f"PICKUP {no}", name or "..", "TAKE ALL ITEMS" if S.get("check_mode") == "receipt" else "CHECKING",
                         em if S.get("check_mode") == "receipt" else None),
        "DONE_EMPTY":   ("THANK YOU", name or "OK", "BASKET EMPTY", em) if S.get("qr_verified")
                        else ("CHECK STAFF", name or "!", "NO QR · EMPTY"),
        "ALERT":        ("CALL STAFF", name or "!", "ITEMS LEFT"),
    }[st]
    try:
        with oled_lock:
            oled.show(*screen)
    except Exception as e:
        log("OLED 표시 오류:", e)


def set_stage(stage):
    S["stage"] = stage
    save_state()
    show_oled()
    status()


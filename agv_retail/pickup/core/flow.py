"""수령 단계 흐름 — (주문 상태 READY 도착) → QR → 수령 확인 → 빈 바구니 검사 → 완료/오류, 그리고 0.2초 작업 루프"""
import time, traceback

from core.config import args, log
from core.state import S, ui, lock
from core.config import EMOJIS
from core.mqtt_io import event, error
from core.stage import set_stage
from core.cams import cams
import random

from core.qr import read_qr, handle_qr, qr_seen
from core.basket_check import check_empty, guard_reset, guard_tick, nodetect


def do_receipt(by):
    with lock:
        if S["stage"] != "WAIT_RECEIPT":
            return False
        S["emoji"] = random.choice(EMOJIS)            # 이 주문의 OLED 이모티콘 (완료까지 유지)
        start_check("receipt")
        event("RECEIPT_CONFIRMED", by=by, check_timeout_s=args.check_timeout)
        set_stage("CHECKING")
        return True


def start_check(mode):
    """mode = receipt(수령 확인 → 빌 때까지 반복 검사) / timeout(미수령 → 한 번 검사)"""
    now = time.time()
    S.update(stage="CHECKING", check_mode=mode, check_start=now, empty_streak=0, checks=0,
             check_deadline=now + args.check_timeout if mode == "receipt" else None)


def do_timeout(by="timer"):
    with lock:
        if not (S["stage"] == "WAIT_RECEIPT" or (S["stage"] == "IDLE" and S.get("order_id"))):
            return
        start_check("timeout")
        event("TIMEOUT", by=by, qr_verified=S["qr_verified"], timeout_s=S["timeout_s"])
        set_stage("CHECKING")


def safe_check():
    """check_empty() 를 부르되, 예외가 나면 같은 오류를 1초마다 반복하지 않고 한 번 알린 뒤 직원 확인(ALERT)으로 넘김"""
    try:
        return check_empty()
    except Exception as e:
        log("빈 바구니 검사 예외:\n" + traceback.format_exc())
        error("CHECK_FAIL", f"{type(e).__name__}: {e}")
        return None


def run_check():
    """CHECKING 단계에서 실행 (작업 스레드)"""
    if S.get("check_mode") == "receipt":
        return run_check_loop()
    r = safe_check()                     # 미수령 시간 초과 → 한 번만 검사
    with lock:
        if S["stage"] != "CHECKING":
            return
        if r is None:                    # 판정 불가 → 직원 확인으로 넘김
            S["last_check"] = None
            set_stage("ALERT")
            return
        S["last_check"] = r
        ui["check"] = r
        if r["empty"]:
            finish_empty(r)
        else:
            finish_items(r)


def run_check_loop():
    """수령 확인 후: 빈 바구니가 연속 --empty-confirm 번 나오면 정상 수령, --check-timeout 지나면 오류"""
    t0 = time.time()
    nodetect["v"] = False
    r = safe_check()
    with lock:
        if S["stage"] != "CHECKING" or S.get("check_mode") != "receipt":
            return
        S["checks"] = S.get("checks", 0) + 1
        if r is not None:
            S["last_check"] = r
            ui["check"] = r
            S["empty_streak"] = S.get("empty_streak", 0) + 1 if r["empty"] else 0
        if r is not None and S["empty_streak"] >= args.empty_confirm:
            return finish_empty(r)
        # (12/17 변경) 판정 불가여도 바로 ALERT 하지 않고 --check-timeout 까지 계속 검사
        if S.get("check_deadline") and time.time() >= S["check_deadline"]:
            if r is None:
                S["last_check"] = None
                error("ITEMS_LEFT", f"수령 확인 후 {args.check_timeout}초 동안 빈 바구니를 확인하지 못함 (판정 불가)")
                return set_stage("ALERT")
            return finish_items(r)
    time.sleep(max(0.0, args.check_interval - (time.time() - t0)))


def finish_empty(r):
    """lock 안에서 호출"""
    took = round(time.time() - S["check_start"], 1) if S.get("check_start") else None
    S["stage"] = "DONE_EMPTY"
    event("EMPTY_OK", **r, qr_verified=S["qr_verified"], checks=S.get("checks"), took_s=took,
          notify="admin", action="빈 바구니 회수 (직원)")
    if not S["qr_verified"]:             # 비었는데 QR 인증은 없었음
        error("TAKEN_BEFORE_QR", "QR 인증 없이 바구니가 비었음")
    set_stage("DONE_EMPTY")


def finish_items(r):
    """lock 안에서 호출"""
    S["stage"] = "ALERT"
    if S["qr_verified"]:
        error("ITEMS_LEFT", f"수령 확인 후 {args.check_timeout}초 지나도 상품 약 {r['items']}개 남음", **r)
    else:
        error("NOT_PICKED_UP", f"QR 인증 없이 {S['timeout_s']}초 지남 · 상품 약 {r['items']}개", **r)
    set_stage("ALERT")


def do_clear():
    with lock:
        S.update(order_id=None, pickup_no=args.pickup_no, nickname="", token=None, emoji=None, step_no=None, cmd_id=None,
                 ready_ts=None, deadline=None, qr_verified=False, last_check=None, stage="IDLE",
                 check_mode=None, check_start=None, check_deadline=None, empty_streak=0, checks=0)
        ui["check"] = None
        guard_reset()
        qr_seen.update(text=None, until=0)
        event("CLEARED")
        set_stage("IDLE")


def worker():
    """0.2초마다: 미수령 시간 · QR 읽기(항상) · QR 전 감시 · 바구니 검사
    예외가 나면 traceback 을 한 번만 찍고, 검사 단계에서 3번 연속 실패하면 직원 확인(ALERT)으로 넘겨 반복을 끊는다."""
    last_qr = 0
    fails, last_tb = 0, None
    while True:
        try:
            st = S["stage"]
            if st in ("IDLE", "WAIT_RECEIPT") and S["deadline"] and time.time() > S["deadline"]:
                do_timeout()
            elif st == "CHECKING":
                run_check()
            else:
                if not args.nocam and time.time() - last_qr > 0.2:     # 대기·수령·완료 중에도 QR을 읽음 (다른 손님 안내용)
                    last_qr = time.time()
                    f = cams["qr"].get() if "qr" in cams else None
                    if f is not None:
                        try:
                            texts = read_qr(f)
                        except Exception:                              # QR 해석 실패는 이번 프레임만 건너뜀
                            texts = []
                        for t in texts:
                            handle_qr(t)
                if st == "IDLE" and S.get("order_id"):
                    guard_tick()                                       # 상품이 도착했는데 QR 전에 바구니가 바뀌는지
            fails = 0
        except Exception as e:
            tb = traceback.format_exc()
            fails += 1
            if tb != last_tb:                                          # 같은 오류는 한 번만 자세히
                last_tb = tb
                log("worker 오류:", repr(e) + "\n" + tb)
            if fails >= 3 and S["stage"] == "CHECKING":
                with lock:
                    if S["stage"] == "CHECKING":
                        error("CHECK_FAIL", f"{type(e).__name__}: {e}")
                        set_stage("ALERT")
                fails = 0
            time.sleep(1)
        time.sleep(0.2)


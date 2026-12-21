"""MQTT 명령 해석 (retail/pi-pickup/cmd) — 텍스트·JSON → 단계 함수"""
import json, threading

from core.state import S, ui, sim, lock, save_state
from core.mqtt_io import event, error, status
from core.config import log
from core.flow import do_receipt, do_timeout, do_clear
from core.qr import handle_qr
from core.basket_check import ai, ai_add, ai_train, calibrate, check_empty
from core import basket_det


def bad_request(text):
    error("BAD_REQUEST", text[:200])


def handle_cmd(text):
    t = text.strip()
    if t.startswith("{"):
        try:
            j = json.loads(t)
        except ValueError:
            return bad_request(t)
        cmd = str(j.get("cmd", "")).upper()
        if cmd == "SET_TIMEOUT":
            return set_timeout(j.get("sec"))
        if cmd == "QR":
            return handle_qr(str(j.get("text", "")), "cmd")
        if cmd == "SIM_ITEMS":
            sim["items"] = int(j.get("n", 0))
            return log("SIM_ITEMS", sim["items"])
        if cmd == "VISION_CHECK":  # {"cmd":"VISION_CHECK","req_id":"abc"} — req_id 는 응답에 그대로 돌려줌
            return vision_check(j.get("req_id"))
        if cmd == "AI_ADD":        # {"cmd":"AI_ADD","label":"empty","n":5}
            return simple_cmd(cmd, f"AI_ADD {str(j.get('label', '')).upper()} {int(j.get('n', 1))}")
        return simple_cmd(cmd, t)
    parts = t.split()
    if not parts:
        return bad_request(t)
    cmd = parts[0].upper()
    try:
        if cmd == "QR":
            return handle_qr(t[2:].strip(), "cmd")
        if cmd == "SET_TIMEOUT":
            return set_timeout(parts[1] if len(parts) > 1 else None)
        if cmd == "SIM_ITEMS":
            sim["items"] = int(parts[1])
            return log("SIM_ITEMS", sim["items"])
    except (ValueError, IndexError):
        return bad_request(t)
    return simple_cmd(cmd, t)


def simple_cmd(cmd, raw):
    if cmd == "CONFIRM":
        if not do_receipt("cmd"):
            log("CONFIRM 무시 (지금 단계:", S["stage"], ")")
    elif cmd == "CHECK_EMPTY":
        if S["stage"] == "WAIT_RECEIPT" or (S["stage"] == "IDLE" and S.get("order_id")):
            do_timeout(by="cmd")                 # 수령 마감 후 검사
        else:
            r = check_empty()
            if r is not None:
                ui["check"] = r
                event("CHECK_RESULT", **r)
    elif cmd == "AI_ADD":
        parts = raw.split()
        label = {"EMPTY": "empty", "ITEMS": "items"}.get(parts[1].upper() if len(parts) > 1 else "", None)
        if not label:
            return bad_request(raw)
        n = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 1
        threading.Thread(target=lambda: event("AI_STATUS", detail=ai_add(label, n)[1], **ai.status()),
                         daemon=True).start()
    elif cmd == "VISION_CHECK":
        vision_check(None)
    elif cmd == "AI_TRAIN":
        threading.Thread(target=ai_train, daemon=True).start()
    elif cmd == "AI_STATUS":
        event("AI_STATUS", **ai.status())
    elif cmd == "CALIB":
        ok, info = calibrate()
        event("CALIBRATED", ok=ok, detail=info) if ok else error("CAM_FAIL", info, cam="basket")
    elif cmd == "CLEAR":
        do_clear()
    elif cmd == "STATUS":
        status()
    else:
        bad_request(raw)


def vision_check(req_id):
    """요청이 오면 지금 바로 det640.onnx 로 웹캠1 검사 → event VISION_RESULT (단계·수령 흐름과 상관없이 결과만 보고)"""
    r = basket_det.run()
    if r is not None:
        event("VISION_RESULT", req_id=req_id, **r)


def set_timeout(sec):
    try:
        sec = int(sec)
        assert 10 <= sec <= 3600
    except (TypeError, ValueError, AssertionError):
        return bad_request(f"SET_TIMEOUT {sec} (10~3600초)")
    with lock:
        if S["deadline"] and S["ready_ts"] and S["stage"] in ("IDLE", "WAIT_RECEIPT"):
            S["deadline"] = S["ready_ts"] + sec          # 진행 중인 주문에도 바로 적용
        S["timeout_s"] = sec
        save_state()
        event("TIMEOUT_SET", timeout_s=sec)
        status()

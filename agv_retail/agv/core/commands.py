"""명령 해석 — cmd 토픽 JSON 검사, 중복 cmd_id 무시, 7종 명령 연결(STOP/RESUME 은 바로, 나머지는 executor 로)"""
import json, os

from core import mqtt_io
from core.config import CMD_ID_FILE, log, topic
from core.executor import Cmd

VALID = ("GOTO", "PICK_BASKET", "PREPARE_RECEIVE", "FINISH_RECEIVE", "PLACE_BASKET", "STOP", "RESUME")
seen = []                                   # 최근 받은 cmd_id (QoS1 재전송 중복 방지)
hooks = {"executor": None, "sim": None}


def _load():
    try:
        with open(CMD_ID_FILE) as f:
            seen.extend(json.load(f))
    except Exception:
        pass


def _remember(cid):
    seen.append(cid)
    del seen[:-500]
    try:
        with open(CMD_ID_FILE, "w") as f:
            json.dump(seen, f)
    except Exception:
        pass


def handle(text):
    try:
        d = json.loads(text)
        assert isinstance(d, dict)
    except Exception:
        log("명령 JSON 아님 — 무시")
        return mqtt_io.event(None, "CMD_REJECTED")
    cid = d.get("cmd_id")
    order, step = d.get("order_id"), d.get("step_no")
    if isinstance(cid, bool) or not isinstance(cid, int):
        log("cmd_id 없음/형식 오류")
        return mqtt_io.event(None, "CMD_REJECTED", order, step)
    if cid in seen:
        log("중복 cmd_id %d — 다시 실행하지 않음" % cid)
        return
    _remember(cid)
    name, target = d.get("cmd"), d.get("target")
    if name not in VALID or (name == "GOTO" and (isinstance(target, bool) or target not in (0, 1, 2, 3, 4, 5))):
        return mqtt_io.event(cid, "CMD_REJECTED", order, step)
    ex = hooks["executor"]

    def announce():                         # 처리 시작·완료를 순서대로 알림 (STOP·RESUME)
        mqtt_io.event(cid, "CMD_START", order, step)
        mqtt_io.event(cid, "CMD_DONE", order, step)

    if name == "STOP":
        ok = ex.stop_cmd(announce)
    elif name == "RESUME":
        ok = ex.resume_cmd(announce)
    else:
        ok = ex.accept(Cmd(cid, name, target, order, step))
    if not ok:
        mqtt_io.event(cid, "CMD_REJECTED", order, step)     # 이유 필드 없음 — 직전 status 로 판단


def loop():
    """받은 메시지를 순서대로 처리 (브로커 스레드를 막지 않음)"""
    _load()
    while True:
        t, text = mqtt_io.inbox.get()
        try:
            if t == topic("sim") and hooks["sim"]:
                hooks["sim"](text)
            else:
                handle(text)
        except Exception as e:
            log("명령 처리 중 예외", repr(e))

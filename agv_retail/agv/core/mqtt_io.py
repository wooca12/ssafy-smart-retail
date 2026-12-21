"""MQTT 송수신 — 공통 필드(ts·device_id·seq) 발행, LWT, status heartbeat,
끊긴 동안 outbox 에 모았다가 재접속 때 status → outbox → RESUMED 순서로 전송 (픽업대 방식과 같음)"""
import json, threading, time, queue

import paho.mqtt.client as mqtt

from core import config
from core.config import DEV, topic, log, now_ms
from core.state import S, lock, ctx_fields, _on_change

try:                                   # paho 2.x
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=DEV)
except AttributeError:                 # paho 1.x (Jetson Nano 파이썬 3.6)
    cli = mqtt.Client(client_id=DEV)

mq = {"connected": False, "first": True, "stopping": False}
outbox = []
seq = {"n": 0}
pub_lock = threading.RLock()
inbox = queue.Queue()                  # 받은 메시지 (topic, text) — commands.py 의 처리 스레드가 꺼냄
OUTBOX_KINDS = ("event", "error")      # telemetry(QoS0)·status(retain)는 쌓지 않음


def _build(kind, body):
    seq["n"] += 1
    msg = {"ts": now_ms(), "device_id": DEV, "seq": seq["n"]}
    msg.update(body)
    return json.dumps(msg, ensure_ascii=False)


def publish_json(kind, body, qos=1, retain=False):
    """공통 필드를 붙여 발행. 끊겨 있으면 event·error 는 outbox 에 보관"""
    with pub_lock:
        text = _build(kind, body)
        if kind != "telemetry":
            log("→", topic(kind), text)
        if mq["connected"]:
            r = cli.publish(topic(kind), text, qos=qos, retain=retain)
            if r.rc == mqtt.MQTT_ERR_SUCCESS:
                return
        if kind in OUTBOX_KINDS:
            outbox.append((topic(kind), text, qos))
            del outbox[:-config.OUTBOX_MAX]          # 오래된 것부터 버림


def event(cmd_id, typ, order_id=None, step_no=None, **extra):
    body = {"cmd_id": cmd_id, "type": typ}
    body.update(_order(order_id, step_no))
    body.update(extra)
    publish_json("event", body)


def error(code, cmd_id=None, order_id=None, step_no=None, servo_id=None, detail=None):
    body = {"cmd_id": cmd_id, "code": "E-AGV-" + code}
    body.update(_order(order_id, step_no))
    if servo_id is not None:
        body["servo_id"] = servo_id
    if detail:
        body["detail"] = detail
    publish_json("error", body)


def telemetry(cmd_id, order_id, step_no, l, r):
    if not mq["connected"]:
        return                                        # QoS0 는 쌓지 않음
    body = {"cmd_id": cmd_id}
    body.update(_order(order_id, step_no))
    body.update({"speed_cmd_l": round(l, 3), "speed_cmd_r": round(r, 3)})
    publish_json("telemetry", body, qos=0)


def _order(order_id, step_no):
    d = {}
    if order_id is not None:
        d["order_id"] = order_id
    if step_no is not None:
        d["step_no"] = step_no
    return d


def status():
    """현재 상태 발행 (retain). 상태가 바뀔 때·5초마다·재접속 때"""
    with lock:
        body = {"state": "online", "work_state": S["work_state"], "cmd_id": S["cmd_id"]}
        body.update(ctx_fields())
        body["zone"] = S["zone"]
    publish_json("status", body, retain=True)


_on_change["fn"] = status


def _raw_publish(kind, body, qos=1, retain=False):
    """on_connect 안에서 쓰는 즉시 발행 (연결 플래그와 무관하게 보냄)"""
    text = _build(kind, body)
    log("→", topic(kind), text)
    cli.publish(topic(kind), text, qos=qos, retain=retain)


def on_connect(c, userdata, flags, rc, props=None):
    if rc != 0:
        log("브로커 연결 실패", rc)
        return
    log("브로커 연결", config.DEV)
    c.subscribe(topic("cmd"), qos=1)
    for t in mq.get("extra_subs", []):
        c.subscribe(t, qos=1)
    with pub_lock:
        # ① status online(retain)
        with lock:
            body = {"state": "online", "work_state": S["work_state"], "cmd_id": S["cmd_id"]}
            body.update(ctx_fields())
            body["zone"] = S["zone"]
        _raw_publish("status", body, retain=True)
        # ② outbox 재전송 (원래 ts·seq 유지)
        pending = list(outbox)
        outbox.clear()
        if pending:
            log("끊긴 동안 쌓인 메시지 %d개 전송" % len(pending))
        for t, text, q in pending:
            c.publish(t, text, qos=q)
        # ③ RESUMED 1회 (처음 연결이 아니라 다시 연결된 경우만)
        if not mq["first"]:
            with lock:
                ev = {"cmd_id": S["cmd_id"], "type": "RESUMED"}
                ev.update(ctx_fields())
                ev["zone"] = S["zone"]
                ev["work_state"] = S["work_state"]
            _raw_publish("event", ev)
        mq["first"] = False
        mq["connected"] = True


def on_disconnect(c, userdata, *a):
    mq["connected"] = False
    if mq["stopping"]:
        log("브로커 연결 닫음 (프로그램 종료)")
        return
    log("브로커 끊김 — 자동 재연결, event·error 는 모아 둠")


def on_message(c, userdata, msg):
    if mq.get("reject_retained_cmd") and msg.topic == topic("cmd") and msg.retain:
        log("실주행 모드: retained 명령 무시")
        return
    text = msg.payload.decode("utf-8", "ignore")
    log("←", msg.topic, text)
    inbox.put((msg.topic, text))


def _heartbeat():
    while not mq["stopping"]:
        time.sleep(config.STATUS_PERIOD)
        if mq["connected"]:
            status()


def start(broker, port=config.DEFAULT_PORT, user=None, password=None):
    """브로커에 연결 시작 (끊겨도 자동 재연결)"""
    cli.on_connect = on_connect
    cli.on_disconnect = on_disconnect
    cli.on_message = on_message
    if user:
        cli.username_pw_set(user, password)
    cli.will_set(topic("status"), json.dumps({"device_id": DEV, "state": "offline"}), qos=1, retain=True)
    cli.reconnect_delay_set(1, 10)
    cli.connect_async(broker, port, keepalive=config.KEEPALIVE)
    cli.loop_start()
    threading.Thread(target=_heartbeat, daemon=True).start()


def stop():
    """정상 종료: offline 발행 후 연결 닫기"""
    mq["stopping"] = True
    try:
        info = cli.publish(topic("status"), json.dumps({"device_id": DEV, "state": "offline"}), qos=1, retain=True)
        info.wait_for_publish(2)
        cli.disconnect()
        cli.loop_stop()
    except Exception:
        pass

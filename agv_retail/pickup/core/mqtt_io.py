"""MQTT 송수신 — 발행(event·error·status), 명령 수신, 끊긴 동안 outbox 에 모았다가 재연결 때 재전송"""
import json, threading, time

import paho.mqtt.client as mqtt

from core.config import args, DEV, ERRORS, topic, log, now_ms
from core.state import S, ctx_fields, remain_s, cams, hw

cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=DEV)
mq = {"connected": False}
outbox = []
seq = {"n": 0}
pub_lock = threading.Lock()


def _send(t, payload, qos, retain):
    if mq["connected"]:
        r = cli.publish(t, payload, qos=qos, retain=retain)
        if r.rc == mqtt.MQTT_ERR_SUCCESS:
            return
    if not retain:                         # status(retain)는 재연결 때 최신 값으로 다시 보냄
        outbox.append((t, payload, qos))
        del outbox[:-300]


def publish_json(kind, body, retain=False):
    with pub_lock:
        seq["n"] += 1
        msg = {"ts": now_ms(), "device_id": DEV, "seq": seq["n"], **body}
        text = json.dumps(msg, ensure_ascii=False)
        log("→", topic(kind), text)
        _send(topic(kind), text, 1, retain)

on_cmd = {"fn": None}                      # 명령 처리 함수 — pickup.py 가 handle_cmd 를 넣음
on_order = {"fn": None}                    # 주문 상태 처리 함수 — pickup.py 가 on_order_status 를 넣음


def event(typ, **extra):
    publish_json("event", {**ctx_fields(), "type": typ, **extra})


def error(name, detail="", **extra):
    action = ERRORS.get(name, "관리자 확인")
    if isinstance(action, (tuple, list)):          # 예전 형식 ("fault", "대응") 도 읽음 — severity 는 더 이상 보내지 않음
        action = action[-1]
    publish_json("error", {**ctx_fields(), "code": f"E-PK-{name}",
                           "detail": detail, "action": action, **extra})


def status():
    body = {"state": "online", **ctx_fields(), "qr_verified": S["qr_verified"], "timeout_s": S["timeout_s"],
            "remain_s": remain_s(), "cams": {k: c.ok for k, c in cams.items()} if cams else None,
            "oled": hw["oled"].mode if hw["oled"] else None}
    publish_json("status", body, retain=True)


def on_connect(c, userdata, flags, rc, props=None):
    log("브로커 연결", rc)
    if rc != 0:
        return
    mq["connected"] = True
    c.subscribe(topic("cmd"), qos=1)
    c.subscribe("retail/order/+/status", qos=1)    # 주문 상태 (서버가 retained 로 올림) — 재접속하면 현재 값이 바로 옴
    status()                                     # 지금 단계 (재연결 후 서버가 이어갈 기준)
    with pub_lock:
        pending = list(outbox)
        outbox.clear()
    if pending:
        log(f"끊긴 동안 쌓인 메시지 {len(pending)}개 전송")
    for t, p, q in pending:
        c.publish(t, p, qos=q)


def on_disconnect(c, userdata, flags, rc, props=None):
    mq["connected"] = False
    if mq.get("stopping"):                       # Ctrl+C 로 일부러 끈 경우
        log("브로커 연결 닫음 (프로그램 종료)")
        return
    log("브로커 끊김", rc, "— 자동 재연결, 메시지는 모아 둠")


def on_message(c, userdata, msg):
    text = msg.payload.decode("utf-8", "ignore")
    log("←", msg.topic, text)
    parts = msg.topic.split("/")
    if len(parts) == 4 and parts[:2] == ["retail", "order"] and parts[3] == "status":
        return threading.Thread(target=on_order["fn"], args=(parts[2], text), daemon=True).start()
    threading.Thread(target=on_cmd["fn"], args=(text,), daemon=True).start()


def start(broker=None):
    """브로커에 연결 시작 (끊겨도 자동 재연결)"""
    cli.on_connect = on_connect
    cli.on_disconnect = on_disconnect
    cli.on_message = on_message
    cli.will_set(topic("status"), json.dumps({"device_id": DEV, "state": "offline"}), qos=1, retain=True)
    cli.reconnect_delay_set(1, 10)
    cli.connect_async(broker or args.broker, 1883, keepalive=15)
    cli.loop_start()


def stop(stage):
    """종료: offline 상태를 보내고 브로커 연결을 닫음"""
    mq["stopping"] = True
    try:
        cli.publish(topic("status"), json.dumps({"ts": now_ms(), "device_id": DEV, "state": "offline",
                                                 "stage": stage}), qos=1, retain=True)
        time.sleep(0.5)
        cli.disconnect()
        cli.loop_stop()
    except Exception:
        pass


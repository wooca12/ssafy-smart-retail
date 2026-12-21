#!/usr/bin/env python3
"""디스펜서 스테이션 노드 (라즈베리파이 5) — 디스펜서 1·2·3 바코드 검수 + 배출 요청

한 건 처리 순서 (디스펜서 n, 디스펜서끼리는 동시에, 모터는 차례로)
  1. 요청 받기    retail/pi-station/cmd  "SCAN n 주문ID" 또는 JSON
  2. ESP32 확인   offline이면 조명·카메라를 켜지 않고 바로 E-DSP-ESP_OFFLINE
  3. 바코드 스캔  조명n ON → 카메라n으로 맨 아래 상품 읽기 → 조명n OFF
                  못 읽음 = E-DSP-NO_BARCODE, 다른 상품 = E-DSP-SCAN_MISMATCH, 맞으면 SCAN_OK
  4. 배출         retail/esp32-st/cmd "DISPENSE n <id>" → retail/esp32-st/event "DONE n <id>" 기다림
                  20초 안에 없음 = E-DSP-ESP_TIMEOUT, DONE이 아님 = E-DSP-ESP_ERROR
  5. 결과         retail/disp-n/event DROP_OK

토픽 (retail/{장치}/{종류}, 기획 사이트 13번)
  받기    retail/pi-station/cmd     "SCAN 1 ORD1" · "SCAN 1,2 ORD1" · "SCAN ALL ORD1" (텍스트, 시험용)
                                    {"cmd":"SCAN","disp":[1,2],"order_id":"ORD-0003","step_no":2,"cmd_id":41} (서버용)
          retail/esp32-st/event     "DONE n <id>"
          retail/esp32-st/status    {"state":"online"|"offline"} (retained, 끊기면 브로커가 LWT로 offline)
  보내기  retail/esp32-st/cmd       "DISPENSE n <id>"
          retail/disp-n/event       {"type":"SCAN_OK"|"DROP_OK", ...}
          retail/disp-n/error       {"code":"E-DSP-...", "severity", "detail", "action", ...}
          retail/disp-n/status      디스펜서 사용 가능 여부 = ESP32 상태를 따라감 (retained)
          retail/pi-station/status  스테이션 파이 켜짐·꺼짐 (retained + LWT)
          retail/pi-station/error   형식이 잘못된 요청 E-ST-BAD_REQUEST
  결과(event·error)에는 요청의 order_id·step_no·sub·cmd_id를 그대로 돌려준다.

실행
  python3 station.py                      # 디스펜서 1·2·3 (카메라1 = USB, 카메라2·3 = CSI, 조명1·2·3)
  python3 station.py --disp 1,2           # 일부만 담당 (나머지 카메라·조명은 다른 프로그램이 써도 됨)
  python3 station.py --nocam              # 카메라·조명 없이 배출만 (DROP_OK sku = "A?")
  python3 station.py --lens2 28 --lens3 26   # 카메라2·3 초점 (기본 = common.LENS_OF)
  python3 station.py --usbcam /dev/v4l/by-id/usb-…-video-index0
  python3 station.py --broker 192.168.219.53
카메라·조명 배정과 핀은 common.py
"""
import argparse
import json
import threading
import time
import uuid

import paho.mqtt.client as mqtt

from common import (DISPENSER_SKU, CAMERA_OF, DEFAULT_LENS, LENS_OF, USBCAM_DEV, Lights, parse_disps,
                    robust_decode, open_picam, open_usbcam, sku_of,
                    DEV_STATION, DEV_ESP, DEV_DISP, topic)

ESP_TIMEOUT_S = 20      # 모터 1바퀴 약 5초 + 여유
SCAN_TRIES = 20         # 바코드를 찾을 최대 프레임 수
SCAN_NEED = 2           # 같은 값이 이만큼 읽혀야 확정 (한 번 잘못 읽은 값으로 배출하지 않도록)

T_REQ = topic(DEV_STATION, "cmd")
T_PI_STATUS = topic(DEV_STATION, "status")
T_ESP_CMD = topic(DEV_ESP, "cmd")
T_ESP_EVENT = topic(DEV_ESP, "event")
T_ESP_STATUS = topic(DEV_ESP, "status")

# 오류 이름 → (심각도, 관리 웹에 보여 줄 대응) — 기획 사이트 13-4
ERRORS = {
    "ESP_OFFLINE":   ("fault", "배출 금지 · ESP32 전원·Wi-Fi 연결 확인 후 재요청 (online 되면 같은 단계부터)"),
    "NO_BARCODE":    ("warn",  "배출 금지 · 매거진에 상품이 있는지, 바코드 면 방향 확인 후 재요청"),
    "SCAN_MISMATCH": ("warn",  "배출 금지(HOLD) · 매거진 오적재 — 직원이 교정 후 재개"),
    "ESP_TIMEOUT":   ("fault", "추가 배출 금지 · 걸림·이중 배출 확인 후 수량 실측"),
    "ESP_ERROR":     ("fault", "ESP32 응답 오류 · 시리얼 로그 확인"),
    "BUSY":          ("warn",  "같은 디스펜서가 처리 중 · 끝난 뒤 재요청"),
    "DISABLED":      ("warn",  "이 station.py가 담당하지 않는 디스펜서 · --disp 설정 확인"),
}


class Rejected(Exception):
    """처리 중 배출을 멈춰야 할 때. name = ERRORS 키."""

    def __init__(self, name, detail=""):
        super().__init__(name)
        self.name, self.detail = name, detail


# ---------------- 설정 ----------------
ap = argparse.ArgumentParser()
ap.add_argument("--broker", default="localhost")
ap.add_argument("--disp", default="all", help="담당할 디스펜서: 1, 2, 3, 1,2, all (기본 all)")
ap.add_argument("--nocam", action="store_true", help="카메라·조명 없이 배출만")
ap.add_argument("--nolight", action="store_true", help="조명 없이 카메라만")
ap.add_argument("--lens", type=float, help="카메라2·3 공통 초점(디옵터 = 1/거리m). 생략하면 common.LENS_OF")
ap.add_argument("--lens2", type=float, help="카메라2(디스펜서2)만 다른 초점")
ap.add_argument("--lens3", type=float, help="카메라3(디스펜서3)만 다른 초점")
ap.add_argument("--usbcam", default=USBCAM_DEV, help="카메라1(USB) — auto(기본), 번호, 또는 경로")
args = ap.parse_args()

ACTIVE = parse_disps(args.disp, allowed=tuple(DISPENSER_SKU))
lights = Lights(ACTIVE, enabled=not args.nocam and not args.nolight)

cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=DEV_STATION)
esp_state = {"value": "unknown"}   # ESP32 상태 (retail/esp32-st/status 로 갱신)
busy = set()                       # 처리 중인 디스펜서
waiters = {}                       # DISPENSE id → (Event, [응답])
lock = threading.Lock()            # busy·waiters 보호
motor_lock = threading.Lock()      # ESP32는 모터를 한 번에 하나만 → DISPENSE 차례로
seq, seq_lock = {}, threading.Lock()
print_lock = threading.Lock()


# ---------------- 공통 ----------------
def log(*a):
    with print_lock:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def publish_json(device_id, kind, body, retain=False):
    """ts·device_id·seq를 붙여 retail/{device_id}/{kind} 로 발행."""
    with seq_lock:
        seq[device_id] = seq.get(device_id, 0) + 1
        msg = {"ts": int(time.time() * 1000), "device_id": device_id, "seq": seq[device_id], **body}
    text = json.dumps(msg, ensure_ascii=False)
    t = topic(device_id, kind)
    log("→", t, text)
    cli.publish(t, text, qos=1, retain=retain)


def ctx_fields(ctx):
    out = {"order_id": ctx.get("order_id") or "-"}
    out.update({k: ctx[k] for k in ("step_no", "sub", "cmd_id") if ctx.get(k) is not None})
    return out


def send_event(n, typ, ctx, **extra):
    publish_json(DEV_DISP[n], "event", {**ctx_fields(ctx), "type": typ, **extra})


def send_error(n, name, ctx, detail=""):
    sev, action = ERRORS[name]
    publish_json(DEV_DISP[n], "error", {**ctx_fields(ctx), "code": f"E-DSP-{name}",
                                         "severity": sev, "detail": detail, "action": action})


def send_disp_status(n, st):
    publish_json(DEV_DISP[n], "status", {"state": st, "sku": DISPENSER_SKU[n]}, retain=True)


# ---------------- 2. ESP32 확인 ----------------
def check_esp(when):
    if esp_state["value"] == "offline":
        raise Rejected("ESP_OFFLINE", f"esp32-st offline ({when})")


# ---------------- 3. 바코드 스캔 ----------------
def lens_for(n):
    per = {2: args.lens2, 3: args.lens3}.get(n)
    if per is not None:
        return per
    return args.lens if args.lens is not None else LENS_OF.get(n, DEFAULT_LENS)


def first_confirmed(frames):
    """프레임마다 바코드를 읽어 같은 값이 SCAN_NEED번 나오면 그 값('A'/'B'/'C'), 끝까지 없으면 None."""
    seen = {}
    for frame in frames:
        code = sku_of(robust_decode(frame)[0])
        if code:
            seen[code] = seen.get(code, 0) + 1
            if seen[code] >= SCAN_NEED:
                return code
    return None


def usb_frames(cap):
    for _ in range(SCAN_TRIES):
        ok, frame = cap.read()
        if ok:
            yield frame


def csi_frames(cam):
    time.sleep(0.6)                 # 자동 노출·초점 안정
    for _ in range(SCAN_TRIES):
        yield cam.capture_array()
        time.sleep(0.1)


def read_barcode(n):
    if CAMERA_OF[n] == "usb":       # 카메라1: USB, 수동 초점
        cap = open_usbcam(args.usbcam)
        try:
            return first_confirmed(usb_frames(cap))
        finally:
            cap.release()
    cam = open_picam(n, lens=lens_for(n))   # 카메라2·3: CSI, 초점 고정값
    try:
        return first_confirmed(csi_frames(cam))
    finally:
        cam.stop()
        cam.close()


def scan(n, ctx):
    """조명 켜고 바코드 확인. 맞으면 SCAN_OK 보내고 읽은 값 반환."""
    lights.on(n)
    try:
        code = read_barcode(n)
    except Exception as e:
        log(f"카메라{n} 오류:", e)
        code = None
    finally:
        lights.off(n)
    log(f"디스펜서{n} 카메라{n} 바코드:", code)
    if code is None:
        raise Rejected("NO_BARCODE", "바코드를 읽지 못함")
    if code != DISPENSER_SKU[n]:
        raise Rejected("SCAN_MISMATCH", f"read={code} expected={DISPENSER_SKU[n]}")
    send_event(n, "SCAN_OK", ctx, sku=code)
    return code


# ---------------- 4. 배출 ----------------
def dispense(n):
    """ESP32에 DISPENSE n 보내고 DONE을 기다림. (명령 id, 모터 시간 s) 반환."""
    with motor_lock:
        cid = uuid.uuid4().hex[:6].upper()
        done, box = threading.Event(), []
        with lock:
            waiters[cid] = (done, box)
        log("→", T_ESP_CMD, f"DISPENSE {n} {cid}")
        cli.publish(T_ESP_CMD, f"DISPENSE {n} {cid}", qos=1)
        t0 = time.time()
        got = done.wait(ESP_TIMEOUT_S)
        with lock:
            waiters.pop(cid, None)
    if not got:
        raise Rejected("ESP_TIMEOUT", f"{ESP_TIMEOUT_S}s 안에 DONE 없음 (esp_cmd={cid})")
    if not box[0].startswith("DONE"):
        raise Rejected("ESP_ERROR", box[0])
    return cid, round(time.time() - t0, 1)


# ---------------- 한 건 처리 (2 → 3 → 4 → 5) ----------------
def process(n, ctx):
    try:
        check_esp("요청 시점 — 스캔·배출 안 함")
        code = None if args.nocam else scan(n, ctx)
        check_esp("스캔 중 끊김")
        cid, motor_s = dispense(n)
        send_event(n, "DROP_OK", ctx, sku=code or DISPENSER_SKU[n] + "?", esp_cmd=cid, motor_s=motor_s)
    except Rejected as r:
        send_error(n, r.name, ctx, r.detail)
    finally:
        with lock:
            busy.discard(n)


def start(n, ctx):
    if n not in ACTIVE:
        return send_error(n, "DISABLED", ctx, f"담당 디스펜서 = {ACTIVE}")
    with lock:
        if n in busy:
            return send_error(n, "BUSY", ctx)
        busy.add(n)
    threading.Thread(target=process, args=(n, ctx), daemon=True).start()


# ---------------- 1. 요청 받기 ----------------
def parse_request(text):
    """"SCAN 1,2 ORD1" 또는 {"cmd":"SCAN","disp":[1,2],"order_id":...} → (디스펜서 목록, ctx)"""
    t = text.strip()
    if t.startswith("{"):
        req = json.loads(t)
        if str(req.get("cmd", "")).upper() != "SCAN":
            raise ValueError("cmd")
        d = req.get("disp", "all")
        d = ",".join(str(x) for x in d) if isinstance(d, list) else str(d)
        ctx = {k: req.get(k) for k in ("order_id", "step_no", "sub", "cmd_id")}
    else:
        parts = t.upper().split()
        if len(parts) < 2 or parts[0] != "SCAN":
            raise ValueError("format")
        d = parts[1]
        ctx = {"order_id": parts[2] if len(parts) > 2 else "-"}
    targets = ACTIVE if d.strip().lower() == "all" else parse_disps(d, allowed=tuple(DISPENSER_SKU))
    return targets, ctx


def on_request(text):
    try:
        targets, ctx = parse_request(text)
    except ValueError:              # json.JSONDecodeError 포함
        return publish_json(DEV_STATION, "error", {
            "code": "E-ST-BAD_REQUEST", "severity": "warn", "detail": text[:200],
            "action": "요청 형식 확인: SCAN 1 ORD1 또는 JSON"})
    for n in targets:
        start(n, dict(ctx))


def on_esp_status(text):
    try:
        st = json.loads(text).get("state", "unknown")
    except (ValueError, AttributeError):
        st = "unknown"
    if st != esp_state["value"]:
        esp_state["value"] = st
        log("ESP32 상태:", st)
        for n in ACTIVE:
            send_disp_status(n, "online" if st == "online" else "offline")


def on_esp_event(text):
    parts = text.split()             # "DONE n <id>"
    cid = parts[-1] if len(parts) >= 3 else None
    with lock:
        if cid in waiters:
            done, box = waiters.pop(cid)
            box.append(text)
            done.set()


# ---------------- MQTT ----------------
def on_connect(c, userdata, flags, rc, props=None):
    log("브로커 연결", rc)
    c.subscribe([(T_REQ, 1), (T_ESP_EVENT, 1), (T_ESP_STATUS, 1)])
    publish_json(DEV_STATION, "status", {"state": "online", "disp": ACTIVE, "camera": not args.nocam}, retain=True)


def on_message(c, userdata, msg):
    text = msg.payload.decode("utf-8", "ignore").strip()
    if msg.topic == T_ESP_STATUS:
        on_esp_status(text)
    elif msg.topic == T_ESP_EVENT:
        log("←", T_ESP_EVENT, text)
        on_esp_event(text)
    elif msg.topic == T_REQ:
        log("←", T_REQ, text)
        on_request(text)


def shutdown():
    """Ctrl+C 로 끝낼 때 offline을 남긴다 (정상 종료에는 LWT가 안 나감)."""
    try:
        cli.loop_start()
        for n in ACTIVE:
            send_disp_status(n, "offline")
        publish_json(DEV_STATION, "status", {"state": "offline"}, retain=True)
        time.sleep(0.5)
        cli.disconnect()
        cli.loop_stop()
    except Exception:
        pass
    lights.close()


def main():
    cli.on_connect = on_connect
    cli.on_message = on_message
    cli.will_set(T_PI_STATUS, json.dumps({"device_id": DEV_STATION, "state": "offline"}), qos=1, retain=True)
    cli.connect(args.broker, 1883, keepalive=30)
    log("스테이션 시작 · 담당 디스펜서", ACTIVE, "(카메라 없음)" if args.nocam else "(카메라 사용)")
    try:
        cli.loop_forever()
    finally:
        shutdown()


if __name__ == "__main__":
    main()


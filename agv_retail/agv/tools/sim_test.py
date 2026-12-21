#!/usr/bin/env python3
"""PC 모의 시험(R 시험용) — 서버 역할로 명령을 보내고 event·error·status·telemetry 순서를 확인한다.
  1) 브로커 실행 (예: mosquitto -p 1883)
  2) python3 agv.py --sim --broker 127.0.0.1 --goto-sec 2 --arm-speed-x 10
  3) python3 tools/sim_test.py --broker 127.0.0.1
끊김 시험(R-8)은 브로커를 잠깐 껐다 켜며 수동으로 확인한다."""
import argparse, json, threading, time
import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("--broker", default="127.0.0.1")
ap.add_argument("--port", type=int, default=1883)
a = ap.parse_args()

msgs, lock = [], threading.Lock()
try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except AttributeError:
    c = mqtt.Client()


def on_message(cl, u, m):
    d = json.loads(m.payload.decode())
    with lock:
        msgs.append((m.topic.split("/")[-1], d))


c.on_message = on_message
c.connect(a.broker, a.port)
c.subscribe("retail/agv-1/#", qos=1)
c.loop_start()
cid = [int(time.time()) % 100000 * 10]
fails = []


def send(cmd, target=None, step=1, dup=None, order="ORD-T"):
    if dup is None:
        cid[0] += 1
    d = {"ts": int(time.time() * 1000), "device_id": "server", "seq": 1, "cmd_id": dup or cid[0], "cmd": cmd}
    if target is not None:
        d["target"] = target
    if cmd not in ("STOP", "RESUME"):
        d["order_id"], d["step_no"] = order, step
    c.publish("retail/agv-1/cmd", json.dumps(d), qos=1)
    return d["cmd_id"]


def wait(kind, pred, timeout=30):
    t = time.time()
    while time.time() - t < timeout:
        with lock:
            for k, d in msgs:
                if k == kind and pred(d):
                    return d
        time.sleep(0.05)
    return None


def ev(i, typ, timeout=30):
    return wait("event", lambda d: d.get("cmd_id") == i and d.get("type") == typ, timeout)


def check(name, ok, info=""):
    print(("PASS " if ok else "FAIL ") + name, info)
    if not ok:
        fails.append(name)


def status(ws, timeout=10):
    return wait("status", lambda d: d.get("work_state") == ws, timeout)


time.sleep(1)
with lock:
    msgs.clear()

# R1 정상 흐름
i = send("GOTO", 0)
check("GOTO0 START(zone=출발)", ev(i, "CMD_START") is not None)
d = ev(i, "CMD_DONE")
check("GOTO0 DONE zone=0", d is not None and d.get("zone") == 0 and d.get("order_id") == "ORD-T" and d.get("step_no") == 1, d)
with lock:
    tel = [d for k, d in msgs if k == "telemetry" and d.get("cmd_id") == i]
check("telemetry 5Hz GOTO 중에만 (좌우 제어값)", len(tel) >= 3 and "speed_cmd_l" in tel[0] and "offset_px" not in tel[0], "%d개" % len(tel))
i = send("PICK_BASKET")
d = ev(i, "CMD_DONE")
check("PICK_BASKET DONE + servo_err[5]", d is not None and len(d.get("servo_err", [])) == 5, d and d.get("servo_err"))
for z in (1,):
    i = send("GOTO", z, 2)
    check("GOTO%d DONE" % z, ev(i, "CMD_DONE") is not None)
i = send("PREPARE_RECEIVE", None, 2)
check("PREPARE DONE", ev(i, "CMD_DONE") is not None)
s = status("WAITING")
check("PREPARE 뒤 status WAITING (cmd_id null, step 유지)", s is not None and s.get("cmd_id") is None and s.get("step_no") == 2, s)
i = send("FINISH_RECEIVE", None, 3)
check("FINISH DONE", ev(i, "CMD_DONE") is not None)
i = send("GOTO", 4, 4)
check("GOTO4 DONE", ev(i, "CMD_DONE") is not None)
i = send("PLACE_BASKET", None, 4)
check("PLACE DONE", ev(i, "CMD_DONE") is not None)
i = send("GOTO", 5, 5)
check("GOTO5(홈) DONE", ev(i, "CMD_DONE") is not None)

# R2 중복·거절
i = send("GOTO", 0)
ev(i, "CMD_START")
send("GOTO", 0, dup=i)
i2 = send("PLACE_BASKET")                       # 주행 중 / 조건 불일치
check("실행 중 다른 명령 REJECTED", ev(i2, "CMD_REJECTED") is not None)
ev(i, "CMD_DONE")
time.sleep(0.5)
with lock:
    n = len([1 for k, d in msgs if k == "event" and d.get("cmd_id") == i and d.get("type") == "CMD_START"])
check("같은 cmd_id 재전송은 다시 실행 안 함", n == 1, "START %d번" % n)
i = send("PREPARE_RECEIVE")
check("영역 조건 안 맞으면 REJECTED", ev(i, "CMD_REJECTED") is not None)

# R3 STOP / RESUME
i = send("GOTO", 5)
ev(i, "CMD_START")
time.sleep(0.5)
s1 = send("STOP")
check("STOP DONE", ev(s1, "CMD_DONE") is not None)
check("status PAUSED", status("PAUSED") is not None)
time.sleep(2.5)
check("PAUSED 중에는 GOTO 안 끝남", ev(i, "CMD_DONE", 0.2) is None)
r1 = send("RESUME")
check("RESUME DONE", ev(r1, "CMD_DONE") is not None)
check("멈췄던 GOTO 이어서 DONE", ev(i, "CMD_DONE") is not None)
r2 = send("RESUME")
check("멈춘 게 없을 때 RESUME REJECTED", ev(r2, "CMD_REJECTED") is not None)

# R4 카메라 지연(자동 해제)
i = send("GOTO", 0)
ev(i, "CMD_START")
time.sleep(0.4)
c.publish("retail/agv-1/sim", json.dumps({"camera_block_s": 2.5}), qos=1)
e = wait("error", lambda d: d.get("code") == "E-AGV-CAMERA_TIMEOUT" and d.get("cmd_id") == i)
check("E-AGV-CAMERA_TIMEOUT error", e is not None, e)
check("status FAULT", status("FAULT") is not None)
check("카메라 복구 후 자동으로 GOTO 끝남", ev(i, "CMD_DONE", 20) is not None)
with lock:
    n = len([1 for k, d in msgs if k == "error" and d.get("code") == "E-AGV-CAMERA_TIMEOUT" and d.get("cmd_id") == i])
check("같은 오류 1회만 보고", n == 1, n)

# R5 서보 오류 → 관리자 RESUME
i = send("PICK_BASKET")
ev(i, "CMD_START")
time.sleep(0.5)
c.publish("retail/agv-1/sim", json.dumps({"servo_fault": {"id": 4, "code": "SERVO_OVERLOAD"}}), qos=1)
e = wait("error", lambda d: d.get("code") == "E-AGV-SERVO_OVERLOAD" and d.get("cmd_id") == i)
check("E-AGV-SERVO_OVERLOAD + servo_id 4", e is not None and e.get("servo_id") == 4, e)
check("status FAULT", status("FAULT") is not None)
r1 = send("RESUME")
check("서보 아직 이상 → RESUME REJECTED", ev(r1, "CMD_REJECTED") is not None)
s1 = send("STOP")
check("FAULT 중 STOP 은 DONE", ev(s1, "CMD_DONE") is not None)
c.publish("retail/agv-1/sim", json.dumps({"servo_ok": True}), qos=1)
time.sleep(0.3)
r2 = send("RESUME")
check("서보 정상 → RESUME DONE", ev(r2, "CMD_DONE") is not None)
check("멈춘 PICK_BASKET 이어서 DONE", ev(i, "CMD_DONE", 40) is not None)

print("\n실패 %d건" % len(fails), fails)
raise SystemExit(1 if fails else 0)

#!/usr/bin/env python3
"""명령 보내기(서버 흉내) + 이벤트 구독. 예:
  python3 tools/send_cmd.py --broker 192.168.0.31 GOTO 0 --order ORD-0003 --step 1
  python3 tools/send_cmd.py PICK_BASKET
  python3 tools/send_cmd.py STOP        (cmd_id 는 시간 기반으로 자동 발급)
  python3 tools/send_cmd.py --watch     (agv-1 토픽 전부 보기)"""
import argparse, json, sys, time
import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("cmd", nargs="?")
ap.add_argument("target", nargs="?", type=int)
ap.add_argument("--broker", default="192.168.0.31")
ap.add_argument("--dev", default="agv-1")
ap.add_argument("--order")
ap.add_argument("--step", type=int)
ap.add_argument("--cmd-id", type=int)
ap.add_argument("--watch", action="store_true")
ap.add_argument("--wait", type=float, default=0, help="보낸 뒤 이 초 동안 응답을 봄")
a = ap.parse_args()

try:
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except AttributeError:
    c = mqtt.Client()
c.on_message = lambda c, u, m: print(time.strftime("%H:%M:%S"), m.topic.split("/")[-1], m.payload.decode())
c.connect(a.broker, 1883)
c.subscribe("retail/%s/#" % a.dev)
c.loop_start()
if a.cmd:
    d = {"ts": int(time.time() * 1000), "device_id": "server", "seq": 1,
         "cmd_id": a.cmd_id or int(time.time()) % 1000000, "cmd": a.cmd}
    if a.target is not None:
        d["target"] = a.target
    if a.order:
        d["order_id"] = a.order
    if a.step is not None:
        d["step_no"] = a.step
    c.publish("retail/%s/cmd" % a.dev, json.dumps(d), qos=1)
    print("보냄:", json.dumps(d, ensure_ascii=False))
try:
    time.sleep(3600 if a.watch else a.wait)
except KeyboardInterrupt:
    pass

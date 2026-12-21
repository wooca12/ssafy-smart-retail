"""시험용 조작 토픽 retail/agv-1/sim (--sim 일 때만 구독). 예:
  {"camera_block_s": 3}                              카메라 3초 가림 → CAMERA_TIMEOUT 후 자동 재개
  {"servo_fault": {"id": 4, "code": "SERVO_OVERLOAD"}}   서보 오류 넣기
  {"servo_ok": true}                                 서보 오류 해제(그 뒤 RESUME 하면 이어서 실행)"""
import json
from core.config import log


def handle(text, drive, bus):
    try:
        d = json.loads(text)
        if "camera_block_s" in d:
            drive.block_camera(float(d["camera_block_s"]))
        if "servo_fault" in d:
            bus.inject(int(d["servo_fault"]["id"]), d["servo_fault"].get("code", "SERVO_OVERLOAD"))
        if d.get("servo_ok"):
            bus.clear()
        log("sim 조작", d)
    except Exception as e:
        log("sim 조작 형식 오류", e)

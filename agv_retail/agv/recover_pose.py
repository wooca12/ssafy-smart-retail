#!/usr/bin/env python3
"""Local, supervised release then saved home posture. No MQTT or driving."""
import argparse
import fcntl
import json
from pathlib import Path
import signal
import threading
import time

ROOT = Path(__file__).resolve().parent
DEFAULT_HOME = "/workspace/final-pjt-1/arm-control/poses/B1_5번_v2.json"
OPEN_POSE = ROOT / "data/poses/B4_0번_v1.json"
DRIVE_POSES = ("B6-3_B6-4_0번_v6", "B10-3_123번_v2", "B17_4번_v1")
AXES = (1, 2, 3, 5)

def load(path):
    with path.open(encoding="utf-8") as f:
        d = json.load(f)
    goal = {int(k): v["position_ticks"] for k, v in d["servos"].items()}
    if set(goal) != set(range(1, 6)) or any(type(v) is not int or not 0 <= v <= 1023 for v in goal.values()):
        raise ValueError("Invalid saved posture: " + str(path))
    return goal

def confirm(prompt, token):
    if input(prompt + " [" + token + "]: ").strip() != token:
        raise RuntimeError("Cancelled; no further movement")

def close_to(actual, target, tolerance=47):
    return all(abs(actual[sid] - target[sid]) <= tolerance for sid in AXES)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--home-pose", default=DEFAULT_HOME)
    ap.add_argument("--serial-port", default="/dev/ttyTHS1")
    ap.add_argument("--road-dir", default="/workspace/final-pjt-1/road-following")
    ap.add_argument("--already-open", action="store_true",
                    help="Skip opening when gripper is already open")
    ap.add_argument("--execute", action="store_true", help="Without this, print plan only")
    a = ap.parse_args()
    home = Path(a.home_pose)
    if not home.is_file() and a.home_pose == DEFAULT_HOME:
        alternative = ROOT / "data/poses/B1_5번_v2.json"
        if alternative.is_file():
            home = alternative
    goal = load(home)
    opened = load(OPEN_POSE)[4]
    with (Path(a.road_dir) / "camera-reference-pose.json").open(encoding="utf-8") as f:
        reference = json.load(f)
    if len(reference) != 2 or any(type(t) is not int or not 0 <= t <= 1023 for t in reference):
        raise ValueError("Invalid camera reference")
    known = [load(ROOT / "data/poses" / (alias + ".json")) for alias in DRIVE_POSES] + [goal]
    print("Home:", home, goal)
    print("Gripper open:", opened, "from", OPEN_POSE)
    print("Drive reference:", reference)
    print("No chassis movement. No MQTT. No camera initialization.")
    if not a.execute:
        print("PLAN ONLY; use --execute for supervised recovery.")
        return
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *args: stop.set())
    signal.signal(signal.SIGTERM, lambda *args: stop.set())
    def gate():
        if stop.is_set():
            raise RuntimeError("Recovery cancelled")
        return 0.0
    with open("/tmp/jetank-agv-hardware.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        confirm("주문 서버와 AGV 및 다른 제어 프로그램을 종료했고 차체 정지 확인", "STOPPED")
        gate()
        from hw.servo_bus import SerialBus
        from hw.arm import Arm
        from jetbot import Robot
        wheels = Robot()
        bus = None
        arm = None
        try:
            wheels.stop()
            bus = SerialBus(a.serial_port)
            arm = Arm(bus)
            arm.speed_x = 0.5
            actual = arm._read(range(1, 6))
            print("Current:", actual)
            if not a.already_open:
                confirm("바구니를 받쳐 놓고 집게 열리는 경로가 비었는지 확인", "OPEN")
                gate()
                arm._ramp({4: opened}, 100, gate)
                time.sleep(1.0)
                gate()

            actual = arm._read(range(1, 6))
            print("Gripper target:", opened)
            print("Gripper actual:", actual[4])

            confirm("집게가 바구니를 제거할 수 있을 정도로 열렸는지 확인", "OPENED")
            gate()
            confirm("바구니를 완전히 제거했고 손과 장애물이 팔 이동 경로 밖에 있음", "REMOVED")
            gate()
            actual = arm._read(range(1, 6))
            while not any(close_to(actual, pose) for pose in known):
                gate()
                print("Current:", actual)
                print("Home target:", goal)
                print("Select axis toward home (20 ticks per step)")
                cmd = input("1=yaw, 2=shoulder, 3=elbow, 5=camera, q=quit: ").strip()

                if cmd == "q":
                    raise RuntimeError("Manual recovery cancelled")

                if cmd not in ("1", "2", "3", "5"):
                    continue

                sid = int(cmd)
                delta = max(-20, min(20, goal[sid] - actual[sid]))
                target = actual[sid] + delta

                print("Servo", sid, actual[sid], "->", target)

                if delta:
                    arm._ramp({sid: target}, 50, gate)

                time.sleep(0.3)
                actual = arm._read(range(1, 6))
            confirm("정면 주행 자세에서 대기 자세로 팔 이동 경로 확인", "HOME")
            gate()
            # Reuse original arm feedback, bounded retries, and slow interpolation.
            alias = "__recovery_home__"
            arm.poses[alias] = (goal, 100.0)
            arm.move_to(alias, gate)
            actual = arm._read(range(1, 6))
            print("Final actual:", actual, "target:", goal)
            if any(abs(actual[sid] - goal[sid]) > 47 for sid in range(1, 6)):
                raise RuntimeError("Home position not confirmed")
            if any(abs(actual[sid]-target) > 10 for sid,target in zip((1,5),reference)):
                raise RuntimeError("Home posture reached, but camera/yaw drive reference mismatch; inspect before driving")
            print("HOME POSE READY — physically relocate to zone 5 before a new order.")
        finally:
            try:
                wheels.stop()
            finally:
                if bus is not None:
                    bus.close()

if __name__ == "__main__":
    main()

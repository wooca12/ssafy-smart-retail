#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Supervised JETANK recovery using existing pose files. Python 3.6 compatible.
Default: plan only. --execute: one Enter if empty. --basket: one additional
Enter after opening to confirm basket removal. No driving, MQTT or camera start.
"""
import argparse
import fcntl
import json
import signal
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_HOME = "/workspace/final-pjt-1/arm-control/poses/B1_5번_v2.json"
POSES = ROOT / "data/poses"
OPEN_POSE = POSES / "B4_0번_v1.json"
AXES = (1, 2, 3, 5)
HOME = "__HOME__"
# Explicit recovery routes derived from the existing zone sequences.
# Similar geometries with different gripper positions share the same route.
ROUTES = {
    "B2_0번_v1": (HOME,),
    "B3-1_0번_v2": ("B2_0번_v1", HOME),
    "B4_0번_v1": ("B3-1_0번_v2", "B2_0번_v1", HOME),
    "B5_0번_v2": ("B3-1_0번_v2", "B2_0번_v1", HOME),
    "B6-1_0번_v1": ("B6-2_0번_v3", "B6-3_B6-4_0번_v6", HOME),
    "B6-2_0번_v3": ("B6-3_B6-4_0번_v6", HOME),
    "B6-3_B6-4_0번_v6": (HOME,),
    "B8_123번_v2": ("B6-3_B6-4_0번_v6", HOME),
    "B9-1_123번_v4": ("B8_123번_v2", "B10-3_123번_v2", HOME),
    "B9-1_2번_v1": ("B8_123번_v2", "B10-3_123번_v2", HOME),
    "B9-2_123번_v4": ("B9-1_123번_v4", "B8_123번_v2", "B10-3_123번_v2", HOME),
    "B9-2_2번_v1": ("B9-1_2번_v1", "B8_123번_v2", "B10-3_123번_v2", HOME),
    "B10-1_123번_v2": ("B8_123번_v2", "B10-3_123번_v2", HOME),
    "B10-1_2번_v1": ("B8_123번_v2", "B10-3_123번_v2", HOME),
    "B10-2_123번_v2": ("B10-3_123번_v2", HOME),
    "B10-3_123번_v2": (HOME,),
    "B12_4번_v1": ("B6-2_0번_v3", "B6-3_B6-4_0번_v6", HOME),
    "c13_4번": ("B12_4번_v1", "B6-2_0번_v3", "B6-3_B6-4_0번_v6", HOME),
    "c14_4번_v2": ("B12_4번_v1", "B6-2_0번_v3", "B6-3_B6-4_0번_v6", HOME),
    "B15_4번_v2": ("B16_4번_v1", "B17_4번_v1", HOME),
    "B16_4번_v1": ("B17_4번_v1", HOME),
    "B17_4번_v1": (HOME,),
    HOME: (HOME,),
}
# Only accept a starting pose close to a saved posture; unknown intermediate
# configurations are not safe to route blindly.
START_TOL = {1:47, 2:22, 3:22, 5:22}
WAYPOINT_TOL = {sid:14 for sid in AXES}
GRIP_TOL = 47


def load(path):
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    goal = {int(k):v["position_ticks"] for k,v in data["servos"].items()}
    if set(goal)!=set(range(1,6)) or any(type(t) is not int or not 0<=t<=1023 for t in goal.values()):
        raise ValueError("Invalid pose: "+str(path))
    return goal


def load_plan(home_path, road_dir):
    home = load(home_path)
    opened = load(OPEN_POSE)[4]
    with (Path(road_dir)/"camera-reference-pose.json").open(encoding="utf-8") as f:
        ref=json.load(f)
    if len(ref)!=2 or any(type(t) is not int or not 0<=t<=1023 for t in ref):
        raise ValueError("Invalid drive reference")
    if abs(home[1]-ref[0])>10 or abs(home[5]-ref[1])>10:
        raise ValueError("Saved home and drive reference differ by >10 ticks; inspect")
    poses={HOME:home}
    for name in ROUTES:
        if name!=HOME:
            path=POSES/(name+".json")
            if path.is_file():
                poses[name]=load(path)
    return poses, opened, ref


def choose_route(actual, poses):
    candidates=[]
    for name,target in poses.items():
        errors={sid:abs(actual[sid]-target[sid]) for sid in AXES}
        if all(errors[sid]<=START_TOL[sid] for sid in AXES) and all(p in poses for p in ROUTES[name]):
            score=sum((errors[sid]/float(START_TOL[sid]))**2 for sid in AXES)
            candidates.append((score,name))
    if not candidates:
        # B6-1 -> B6-2 is a known return-to-front transition. The old
        # recovery tool could rotate only yaw and stop halfway through it.
        # Permit this narrow corridor, not arbitrary interpolated poses.
        side="B6-1_0번_v1"
        front="B6-2_0번_v3"
        drive="B6-3_B6-4_0번_v6"
        if all(p in poses for p in (side,front,drive,HOME)):
            a,b=poses[side],poses[front]
            # Same folded shoulder/camera, elbow between the two saved poses,
            # and yaw within the original front-to-side movement range.
            within=all(min(a[sid],b[sid])-START_TOL[sid] <= actual[sid]
                       <= max(a[sid],b[sid])+START_TOL[sid] for sid in AXES)
            if within:
                return "B6-1 -> B6-2 intermediate return posture",(front,drive,HOME)
        return "Unknown posture - direct home recovery", (HOME,)
    candidates.sort(key=lambda item:item[0])
    best=candidates[0][1]
    return best,ROUTES[best]


def enter(prompt):
    if input(prompt+" [Enter = continue, Ctrl+C = cancel]: ").strip():
        raise RuntimeError("Cancelled")


def settle(arm, gate):
    before=arm._read(range(1,6))
    end=time.monotonic()+3.
    good=0
    while time.monotonic()<end:
        gate()
        time.sleep(.15)
        actual=arm._read(range(1,6))
        good=good+1 if all(abs(actual[sid]-before[sid])<=3 for sid in AXES) else 0
        if good>=2:
            return actual
        before=actual
    raise RuntimeError("Arm is still moving; no recovery")


def open_gripper(arm, opened, gate):
    print("OPEN GRIPPER ->",opened,flush=True)
    for attempt in range(2):
        gate()
        arm._ramp({4:opened},100,gate)
        until=time.monotonic()+1.
        while time.monotonic()<until:
            gate()
            actual=arm._read((4,))[4]
            if abs(actual-opened)<=GRIP_TOL:
                return
            time.sleep(.05)
    raise RuntimeError("Gripper open not confirmed")


def recover(arm,route,poses,opened,ref,gate,remove_basket=None,already_open=False):
    # Keep gripper open through the entire recovery path; restore original
    # home gripper angle only after the arm and camera have reached home.
    if not already_open:
        open_gripper(arm,opened,gate)
    elif abs(arm._read((4,))[4]-opened)>GRIP_TOL:
        raise RuntimeError("--already-open but gripper position not confirmed")
    if remove_basket is not None:
        remove_basket()
    def camera_to(target):
        for attempt in range(2):
            gate()
            arm._ramp({5: target}, 100, gate)
            deadline = time.monotonic() + 2.0
            settled = 0
            while time.monotonic() < deadline:
                gate()
                actual = arm._read((5,))[5]
                settled = settled + 1 if abs(actual-target) <= 10 else 0
                if settled >= 2:
                    return
                time.sleep(0.1)
        raise RuntimeError("Camera position not confirmed")

    camera_up = 559
    print("CAMERA UP ->", camera_up, flush=True)
    camera_to(camera_up)

    for i,name in enumerate(route):
        gate()
        goal=dict(poses[name])
        current=arm._read(range(1,6))
        if abs(current[4]-opened)>GRIP_TOL:
            raise RuntimeError("Gripper no longer open; refusing next waypoint")
        goal[4]=opened
        # On right-facing return waypoints keep measured yaw (including
        # zone-0 visual correction) until the saved route turns front.
        if name!=HOME and goal[1]>800 and abs(goal[1]-current[1])<=47:
            goal[1]=current[1]
        if name==HOME:
            goal[1] = ref[0]
        goal[5] = camera_up
        tag="__recover_{}_{}__".format(i,name)
        arm.poses[tag]=(goal,100.)
        tol=dict(WAYPOINT_TOL)
        if name==HOME:
            tol[1]=tol[5]=10
        print("RECOVERY STEP",i+1,"/",len(route),name,goal,flush=True)
        arm.move_to(tag,gate,tolerances=tol)
        actual=arm._read(range(1,6))
        if any(abs(actual[sid]-goal[sid])>tol[sid] for sid in AXES):
            raise RuntimeError("Recovery waypoint not reached")
    gate()
    # Close only when the confirmed arm is clear in the home posture.
    print("RESTORE HOME GRIPPER ->",poses[HOME][4],flush=True)
    arm._ramp({4:poses[HOME][4]},100,gate)
    gate()
    time.sleep(.3)
    actual=arm._read(range(1,6))
    if abs(actual[1]-ref[0]) > 10:
        raise RuntimeError("Yaw not confirmed")
    if any(abs(actual[sid]-poses[HOME][sid]) > 14 for sid in (2,3)):
        raise RuntimeError("Home arm posture not confirmed")
    if abs(actual[4]-poses[HOME][4]) > GRIP_TOL:
        raise RuntimeError("Home gripper posture not confirmed")

    print("CAMERA DOWN ->", ref[1], flush=True)
    camera_to(ref[1])
    actual = arm._read(range(1,6))

    if abs(actual[1]-ref[0])>10 or abs(actual[5]-ref[1])>10:
        raise RuntimeError("Drive reference mismatch after recovery")
    if any(abs(actual[sid]-poses[HOME][sid])>14 for sid in (2,3)):
        raise RuntimeError("Home arm posture not confirmed")
    if abs(actual[4]-poses[HOME][4])>GRIP_TOL:
        raise RuntimeError("Home gripper posture not confirmed")
    print("Final actual:",actual,"drive reference:",ref,flush=True)
    print("HOME POSE READY - physically place AGV at zone 5 before starting.",flush=True)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--home-pose",default=DEFAULT_HOME)
    ap.add_argument("--road-dir",default="/workspace/final-pjt-1/road-following")
    ap.add_argument("--serial-port",default="/dev/ttyTHS1")
    ap.add_argument("--execute",action="store_true")
    ap.add_argument("--basket",action="store_true",help="basket held: wait after opening for removal")
    ap.add_argument("--already-open",action="store_true")
    a=ap.parse_args()
    home=Path(a.home_pose)
    if not home.is_file() and a.home_pose==DEFAULT_HOME:
        alternative=POSES/"B1_5번_v2.json"
        if alternative.is_file(): home=alternative
    poses,opened,ref=load_plan(home,a.road_dir)
    print("Home:",home,poses[HOME],"Gripper open:",opened,"Drive reference:",ref)
    if not a.execute:
        print("PLAN ONLY; --execute for supervised recovery.")
        return

    stop=threading.Event()
    signal.signal(signal.SIGINT,signal.default_int_handler)
    signal.signal(signal.SIGTERM,lambda *args:stop.set())
    def gate():
        if stop.is_set():
            raise InterruptedError("Recovery cancelled")
        return 0.
    with open("/tmp/jetank-agv-hardware.lock","a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        from hw.servo_bus import SerialBus
        from hw.arm import Arm
        from jetbot import Robot
        wheels=Robot()
        bus=None
        arm=None
        movement_started=False
        try:
            wheels.stop()
            bus=SerialBus(a.serial_port)
            arm=Arm(bus)
            arm.speed_x=.5
            actual=settle(arm,gate)
            print("Current:",actual,flush=True)
            source,route=choose_route(actual,poses)
            print("Matched:",source,flush=True)
            print("Route: OPEN -> "+" -> ".join(route)+" -> HOME GRIPPER")
            if a.basket:
                prompt="다른 제어 프로그램/주문 서버 종료, 차체 정지, 바구니 받침 및 이동 경로 확보 확인"
            else:
                prompt="다른 제어 프로그램/주문 서버 종료, 차체 정지, 빈 집게(바구니 없음), 이동 경로/손 안전 확인"
            enter(prompt)
            gate()
            movement_started=True
            recover(arm,route,poses,opened,ref,gate,
                    (lambda:enter("바구니를 완전히 제거하고 팔 주변에서 손을 빼세요")) if a.basket else None,
                    a.already_open)
        except BaseException:
            if movement_started and arm is not None:
                arm._try_hold(range(1,6))
            raise
        finally:
            try:
                wheels.stop()
            finally:
                if bus is not None:
                    bus.close()


if __name__=="__main__":
    main()

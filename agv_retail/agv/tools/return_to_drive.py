#!/usr/bin/env python3
"""로봇팔을 주행 자세로 되돌리기 (중간에 끊겨 팔이 펴진 채 멈췄을 때).
  AGV 프로그램(agv.py)과 Jupyter 하드웨어 커널을 먼저 끄고 실행한다 (서보 포트를 같이 못 씀).
  python3 tools/return_to_drive.py              # 현재 서보 위치와 목표만 보여 줌(움직이지 않음)
  python3 tools/return_to_drive.py --go         # 확인(Enter) 후 천천히 이동
  python3 tools/return_to_drive.py --go --pose basket   # 바구니를 든 채 주행 자세
  python3 tools/return_to_drive.py --sim        # PC 시험(가짜 서보)
주행 자세 = 시나리오 끝 자세: 빈 상태 B17_4번_v1(PLACE_BASKET 마지막), 바구니 든 상태 B6-3_B6-4_0번_v6(PICK_BASKET 마지막).
이동은 한 번에 한 서보씩(카메라 5번 → 팔꿈치 3 → 어깨 2 → 좌우 1 → 집게 4)으로, 기본 속도는 자세 파일 속도(100 ticks/s)의 절반이다."""
import argparse, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hw.arm import Arm
from hw.servo_bus import ticks_to_deg

POSES = {"empty": "B17_4번_v1", "basket": "B6-3_B6-4_0번_v6"}
ORDER = [5, 3, 2, 1, 4]      # 카메라 → 팔꿈치 → 어깨 → 좌우 회전 → 집게 (집게는 마지막, 바구니를 놓치지 않게 목표가 현재와 같으면 안 움직임)

ap = argparse.ArgumentParser()
ap.add_argument("--pose", choices=list(POSES), default="empty")
ap.add_argument("--go", action="store_true", help="실제로 움직임 (없으면 위치만 출력)")
ap.add_argument("--yes", action="store_true", help="Enter 확인 생략")
ap.add_argument("--speed", type=float, default=0.5, help="자세 파일 속도에 곱할 배율 (기본 0.5)")
ap.add_argument("--route", choices=["direct", "pick-reverse"], default="direct",
                help="pick-reverse = PICK_BASKET 시나리오를 거꾸로(B3-1 → B2(카메라 정면 유지) → B17(들어 올리며 카메라 숙임))로, 팔을 몸 앞으로 안전하게 접어 주행 자세로. 이동마다 Enter 확인")
ap.add_argument("--ref-camera", action="store_true", help="마지막에 서보1=501·서보5=318(주행 기준 자세)로 맞춤 — agv.py 시작 검사용")
ap.add_argument("--sim", action="store_true")
ap.add_argument("--sim-start", help="모의 시작 위치 ticks 예: 861,105,190,530,555")
ap.add_argument("--serial-port", default="/dev/ttyTHS1")
a = ap.parse_args()

if a.sim:
    from hw.servo_bus import SimBus
    bus = SimBus()
    if a.sim_start:
        bus.pos = dict(zip(range(1, 6), [int(x) for x in a.sim_start.split(",")]))
else:
    from hw.servo_bus import SerialBus
    bus = SerialBus(a.serial_port)
arm = Arm(bus)
goal, speed = arm.pose(POSES[a.pose])
cur = {sid: bus.read_pos(sid) for sid in range(1, 6)}
print("서보  현재(도)  → 목표(도)   [%s = %s]" % (a.pose, POSES[a.pose]))
for sid in range(1, 6):
    print("  %d   %7.1f  → %7.1f" % (sid, ticks_to_deg(cur[sid]), ticks_to_deg(goal[sid])))
if not a.go:
    print("움직이지 않았음. 이동하려면 --go")
    raise SystemExit(0)
print("주변을 비우고 모터 전원 스위치에 손을 두세요. 팔·카메라가 몸체·바구니에 닿지 않는지 확인.")
if not a.yes:
    input("Enter = 이동 시작, Ctrl+C = 취소 ")
arm.target = dict(cur)
if a.route == "pick-reverse":
    arm.speed_x = a.speed
    # 정면으로 돌릴 때는 카메라를 숙이지 않고 정면(B3-1 의 카메라 값)에 두고, 팔을 들어 올리는 마지막 자세에서 숙인다
    g31, sp = arm.pose("B3-1_0번_v2")
    g2, _ = arm.pose("B2_0번_v1")
    g2 = dict(g2)
    g2[5] = g31[5]
    arm.poses["B2_카메라정면"] = (dict(g2, **{}), sp)
    for alias in ["B3-1_0번_v2", "B2_카메라정면", POSES["empty"]]:
        g, _ = arm.pose(alias)
        print("다음 자세:", alias, {k: round(ticks_to_deg(v), 1) for k, v in g.items()})
        if not a.yes:
            input("Enter = 이 자세로 이동, Ctrl+C = 중단 ")
        arm.move_to(alias, lambda: None)
        time.sleep(0.5)
    goal = arm.pose(POSES["empty"])[0]
    if a.ref_camera:
        goal = dict(goal)
        goal[1], goal[5] = 501, 318
    cur = dict(arm.target)
    print("자세 순서 완료. 마무리 이동:", {k: round(ticks_to_deg(v), 1) for k, v in goal.items()})
step = max(1.0, speed * a.speed * 0.05)
for sid in ORDER:
    g = goal[sid]
    if a.ref_camera and sid in (1, 5):
        g = 501 if sid == 1 else 318
    while abs(arm.target[sid] - g) > 0:
        nxt = g if abs(g - arm.target[sid]) <= step else arm.target[sid] + (step if g > arm.target[sid] else -step)
        bus.write_pos(sid, nxt)
        arm.target[sid] = nxt
        time.sleep(0.05)
    print("서보 %d 완료" % sid)
time.sleep(0.3)
errs = []
for sid in range(1, 6):
    try:
        errs.append(round(ticks_to_deg(bus.read_pos(sid)) - ticks_to_deg(goal[sid]), 1))
    except Exception:
        errs.append(None)
print("완료. 목표 대비 서보 오차(도):", errs)
bus.close()


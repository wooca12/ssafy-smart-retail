#!/usr/bin/env python3
"""바코드 조명(SMD RGB → 흰색) 시험 — 디스펜서1·2·3 각각 또는 함께

  python3 test_light.py                 # 조명1·2·3 함께: 흰색 → R → G → B → 흰색 (배선 확인)
  python3 test_light.py --disp 1        # 조명1만 (--disp 2, --disp 3, --disp 1,3 …)
  python3 test_light.py --on            # 흰색 계속 켜기 (Enter로 끔)
  python3 test_light.py --scan          # 카메라로 조명 끔 10회 / 켬 10회 인식 비교 (디스펜서1·2·3 차례로)
  python3 test_light.py --scan --disp 1 # 디스펜서1 (카메라1 = USB, 자동으로 찾음)

배정은 common.py: 조명1 = 물리 29·31·33 + GND 34 (디스펜서1·카메라1),
                  조명2 = 물리 11·13·15 + GND 9  (디스펜서2·카메라2),
                  조명3 = 물리 16·18·22 + GND 20 (디스펜서3·카메라3)
카메라(12/16 카메라2·3 포트 교체): 카메라1 = USB(디스펜서1, 멀리), 카메라2 = CSI CAM/DISP 1(디스펜서2), 카메라3 = CSI CAM/DISP 0(디스펜서3)
  python3 test_light.py --scan --disp 2 # 디스펜서2 (카메라2 = CAM/DISP 1 + 조명2)
  python3 test_light.py --scan --disp 3 # 디스펜서3 (카메라3 = CAM/DISP 0 + 조명3)
같은 디스펜서를 station.py / find_focus.py 가 쓰는 중이면 핀·카메라가 막힌다 (먼저 종료).
"""
import argparse, sys, time

from common import Lights, parse_disps, robust_decode, open_picam, open_usbcam, DEFAULT_LENS, LENS_OF, CAMERA_OF

ap = argparse.ArgumentParser()
ap.add_argument("--disp", default="all", help="1, 2, 3, 1,3, all (기본 all)")
ap.add_argument("--on", action="store_true", help="흰색 계속 켜기")
ap.add_argument("--scan", action="store_true", help="조명 끔/켬 바코드 인식 비교")
ap.add_argument("--lens", type=float, default=None, help="생략하면 common.LENS_OF (디스펜서별 실측값)")
ap.add_argument("--usbcam", default="auto", help="카메라1(USB): auto(기본) · 번호 · /dev/v4l/by-id/... 경로")
a = ap.parse_args()
disps = parse_disps(a.disp, allowed=(1, 2, 3))

lights = Lights(disps)
if not lights.leds:
    sys.exit("열 수 있는 조명이 없습니다.")
disps = [n for n in disps if lights.has(n)]

try:
    if a.on:
        for n in disps:
            lights.on(n, settle=0)
        input(f"조명 {', '.join(map(str, disps))} 흰색 켜짐. Enter = 끄기 ")

    elif not a.scan:
        for name, c in [("흰색", (1, 1, 1)), ("빨강", (1, 0, 0)), ("초록", (0, 1, 0)), ("파랑", (0, 0, 1)), ("흰색", (1, 1, 1))]:
            print(" ", name)
            for n in disps:
                lights.color(n, c)
            time.sleep(1.2)
        lights.off()
        print("순서대로 켜졌으면 배선 정상. 색이 바뀌어 나오면 R·G·B 선을 바로잡거나 common.py 의 LIGHT_PINS 순서를 수정.")

    else:
        for n in disps:
            print(f"--- 디스펜서{n} (카메라{n}{' · USB' if CAMERA_OF[n] == 'usb' else f' · CAM/DISP {CAMERA_OF[n]}'}) ---")
            try:
                if CAMERA_OF[n] == "usb":
                    cap = open_usbcam(a.usbcam)
                    grab = lambda: cap.read()[1]   # BGR, robust_decode가 흑백으로 바꿔 씀
                    close = cap.release
                else:
                    cam = open_picam(n, lens=a.lens if a.lens is not None else LENS_OF.get(n, DEFAULT_LENS))
                    grab = cam.capture_array
                    close = lambda: (cam.stop(), cam.close())
            except Exception as e:
                print(f"카메라{n} 열기 실패: {e}")
                continue
            try:
                for label, on in [("조명 끔", False), ("조명 켬", True)]:
                    lights.on(n, settle=0) if on else lights.off(n)
                    time.sleep(0.6)
                    ok, codes = 0, []
                    for _ in range(10):
                        frame = grab()
                        c, _ = robust_decode(frame) if frame is not None else (None, None)
                        ok += bool(c)
                        codes.append(c or "-")
                        time.sleep(0.2)
                    print(f"{label}: {ok}/10  {' '.join(codes)}")
            finally:
                lights.off(n)
                close()
finally:
    lights.close()


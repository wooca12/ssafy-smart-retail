#!/usr/bin/env python3
"""스테이션 공통 설정·도구 — station.py, find_focus.py, test_light.py 가 함께 쓴다.
핀·카메라 배정을 바꿀 때는 이 파일만 고치면 된다.

번호 규칙 (12/14 배치 변경) — 디스펜서 n = 상품 = 카메라 n = 조명 n = ESP32 모터 n
  디스펜서1 = 상품 A (주황 칸, 스테이션에서 멀리) = 카메라1: USB OV9726 수동 초점(긴 USB 연장선) = 조명1 (긴 점퍼)
  디스펜서2 = 상품 B (초록 칸, 파이 옆)          = 카메라2: 카메라 모듈 3, CAM/DISP 1 포트 = 조명2   (12/16 카메라2·3 교체)
  디스펜서3 = 상품 C (보라 칸, 디스펜서2와 붙음)  = 카메라3: 카메라 모듈 3, CAM/DISP 0 포트 = 조명3   (12/16 카메라2·3 교체)
  멀리 있는 디스펜서1만 USB(긴 선이 쉬움), 붙어 있는 2·3은 짧은 CSI 리본.
"""
import time

DISPENSER_SKU = {1: "A", 2: "B", 3: "C"}       # 디스펜서 → 상품 종류
CAMERA_OF = {1: "usb", 2: 1, 3: 0}             # 디스펜서 → 카메라: 1 = USB(OV9726), 2 = CAM/DISP 1, 3 = CAM/DISP 0 (12/16 카메라2·3 교체, 이전 2 = 0, 3 = 1)

# ---------------- MQTT 토픽 (12/16 retail/* 규격, 기획 사이트 13번) ----------------
#   retail/{device_id}/status     켜짐·꺼짐 JSON (retained, LWT)
#   retail/{device_id}/event      정상 이벤트 JSON
#   retail/{device_id}/error      오류 JSON
#   retail/{device_id}/cmd        명령 (텍스트 또는 JSON)
DEV_STATION = "pi-station"                       # 스테이션 파이 (station.py)
DEV_ESP = "esp32-st"                             # 디스펜서 ESP32 보드 (모터 3개)
DEV_DISP = {n: f"disp-{n}" for n in DISPENSER_SKU}   # 디스펜서별 장치 ID (관리 웹 카드 단위)


def topic(device_id, kind):
    """topic("disp-1", "event") → "retail/disp-1/event" """
    return f"retail/{device_id}/{kind}"

# CSI 포트 → libcamera Id에 들어 있는 I2C 주소 (파이 5). libcamera 목록 순서는 포트 순서와 다를 수 있어
# (12/15 실측: 목록 순서대로 열면 카메라2·3이 뒤바뀜) 번호 대신 이 주소로 찾는다.
CSI_PORT_ID = {0: "i2c@80000", 1: "i2c@88000"}   # CAM/DISP 0, CAM/DISP 1
# 12/16 실측으로 주소를 맞바꿈: 이전 {0: 88000, 1: 80000}으로 열면 디스펜서2 칸에 디스펜서3(C) 카메라가 나옴.
# 실물 배선 = CAM/DISP 0 → 디스펜서3 카메라, CAM/DISP 1 → 디스펜서2 카메라 (사이트 배선도와 같음)
CSI_SWAP = False   # 그래도 2·3이 바뀌어 보이면 True (배선은 그대로 두고 코드로만 교체)

# 바코드 조명: SMD RGB 모듈 R·G·B 모두 켜서 흰색. 파이 핀에 암-암 점퍼로 직접 연결. BCM 번호 (R, G, B)
LIGHT_PINS = {1: (5, 6, 13),      # 조명1 = 물리 29·31·33, GND 물리 34
              2: (23, 24, 25),    # 조명2 = 물리 16·18·22, GND 물리 20 (12/16 실물 확인: 디스펜서2·3 조명선이 바뀌어 있어 코드로 맞바꿈, 이전 11·13·15)
              3: (17, 27, 22)}    # 조명3 = 물리 11·13·15, GND 물리 9 (12/16 맞바꿈, 이전 16·18·22)
LIGHT_GND = {1: 34, 2: 20, 3: 9}
LIGHT_COMMON_ANODE = False        # 모듈 공통핀이 + (V)이면 True
# 물리 36·38·40(GPIO16·20·21)은 이 파이의 사운드카드 설정(googlevoicehat·I2S)이 점유 → 쓰지 않음

DEFAULT_LENS = 40.0               # 카메라 모듈 3 초점(디옵터 = 1/거리m). 12/08 실측 약 2.5~3cm (LENS_OF에 없는 카메라용)
LENS_OF = {2: 28.0, 3: 26.0}      # 디스펜서별 초점. 12/16 T4 focus_sweep 재실측(sweep_20261216_120016/): 디스펜서2(B) = 28(약 3.6cm, 선명도 456), 디스펜서3(C) = 26(약 3.9cm, 478). 주의: 그 sweep의 d2 폴더 = 디스펜서3(C) 카메라, d3 폴더 = 디스펜서2(B) 카메라(CSI 주소 뒤바뀐 상태로 찍음)
PHYS = {17: 11, 27: 13, 22: 15, 5: 29, 6: 31, 13: 33, 23: 16, 24: 18, 25: 22, 16: 36, 20: 38, 21: 40}


def parse_disps(text, allowed=(1, 2)):
    """'1' · '2' · '1,2' · 'all' → [1, 2]"""
    t = str(text).strip().lower()
    if t in ("all", "a", "both", "*"):
        return list(allowed)
    out = []
    for part in t.replace("+", ",").split(","):
        if part.strip().isdigit() and int(part) in allowed and int(part) not in out:
            out.append(int(part))
    if not out:
        raise ValueError(f"디스펜서 번호는 {', '.join(map(str, allowed))} 또는 all")
    return sorted(out)


def light_text(n):
    r, g, b = LIGHT_PINS[n]
    return (f"조명{n}: GND 물리 {LIGHT_GND[n]}, R 물리 {PHYS.get(r, '?')}(GPIO{r}), "
            f"G 물리 {PHYS.get(g, '?')}(GPIO{g}), B 물리 {PHYS.get(b, '?')}(GPIO{b})")


def busy_hint(pins):
    print("  → 다른 프로그램이나 설정이 이 핀을 쓰는 중입니다.")
    print("    1) ps aux | grep -E 'station|find_focus|test_light'   (같은 디스펜서를 쓰는 프로그램 종료)")
    print("    2) gpioinfo | grep -E '" + "|".join(f"GPIO{p}\\b" for p in pins) + "'   (consumer= 확인)")
    print("    3) grep -E '^dtoverlay|^dtparam' /boot/firmware/config.txt")


class Lights:
    """디스펜서별 흰색 조명. 선택한 디스펜서의 핀만 잡는다(다른 프로그램과 나눠 쓰기 가능).
    GPIO가 없거나 핀이 막히면 그 조명만 빠지고 나머지는 동작한다."""

    def __init__(self, disps, enabled=True, verbose=True):
        self.leds, self.lit = {}, {}
        if not enabled:
            return
        try:
            from gpiozero import RGBLED
        except Exception as e:
            print("조명 비활성화 (gpiozero 없음):", e)
            return
        for n in disps:
            if n not in LIGHT_PINS:
                continue
            try:
                # pwm=False: 단순 켜기/끄기 (PWM 깜빡임이 카메라에 줄무늬로 찍히는 것 방지)
                self.leds[n] = RGBLED(*LIGHT_PINS[n], active_high=not LIGHT_COMMON_ANODE, pwm=False)
                self.lit[n] = False
                if verbose:
                    print(light_text(n))
            except Exception as e:
                print(f"조명{n} 핀을 열 수 없음: {e}")
                if "busy" in str(e).lower():
                    busy_hint(LIGHT_PINS[n])

    def has(self, n):
        return n in self.leds

    def color(self, n, c):
        if n in self.leds:
            self.leds[n].color = c
            self.lit[n] = c != (0, 0, 0)

    def on(self, n, settle=0.15):
        if n in self.leds:
            self.color(n, (1, 1, 1))
            time.sleep(settle)        # 노출 안정화

    def off(self, n=None):
        for k in list(self.leds):
            if n is None or k == n:
                self.color(k, (0, 0, 0))

    def toggle(self, n):
        if n in self.leds:
            (self.off if self.lit[n] else self.on)(n)

    def close(self):
        pins = []
        for n, led in self.leds.items():
            pins += list(LIGHT_PINS[n])
            try:
                led.off()
                led.close()
            except Exception:
                pass
        self.leds.clear()
        # 12/16: close() 뒤 핀이 입력(떠 있음)으로 풀리면서 조명3 G(GPIO27)가 희미하게 켜지는 현상 →
        #        끝낼 때 출력 LOW로 고정해 둔다 (pinctrl 없으면 무시)
        if pins:
            import subprocess
            try:
                subprocess.run(["pinctrl", "set", ",".join(map(str, pins)), "op", "dl"],
                               check=False, capture_output=True, timeout=3)
            except Exception:
                pass


_decode = None


def robust_decode(arr):
    """여러 전처리로 Code128 바코드를 읽는다. (문자열, 방법) 또는 (None, None)"""
    global _decode
    import numpy as np
    from PIL import Image
    if _decode is None:
        from pyzbar.pyzbar import decode, ZBarSymbol
        _decode = lambda im: decode(im, symbols=[ZBarSymbol.CODE128])   # Code128만 (DataBar 경고·오인식 방지)
    a = np.asarray(arr)
    if a.ndim == 3:
        a = a[:, :, :3].mean(axis=2)
    g = Image.fromarray(a.astype("uint8"))
    tries = [("원본", g), ("1/2 축소", g.resize((g.width // 2, g.height // 2)))]
    m = float(np.asarray(g).mean())
    tries.append(("이진화", g.point(lambda v: 255 if v > m * 0.8 else 0)))
    tries.append(("이진화+축소", tries[-1][1].resize((g.width // 2, g.height // 2))))
    for name, im in tries:
        r = _decode(im)
        if r:
            return r[0].data.decode("utf-8", "ignore").strip().upper(), name
    # 12/19: 전체 화면에서 실패하면 구역을 나눠 읽는다. 포장지 도안은 바코드 위에 작은 글씨·상자 테두리가
    # 있고 바코드(Code128 한 글자)가 짧아, 화면 전체로는 zbar가 막대를 못 찾는다(바코드만 자르면 읽힘).
    W, H = g.size
    for w in (0.5, 0.65, 0.8):                  # 구역 크기(화면 대비)
        for h in (0.4, 0.55, 0.7):
            for fx in (0.0, 0.5, 1.0):          # 구역 위치(왼·가운데·오른)
                for fy in (0.0, 0.5, 1.0):      # 구역 위치(위·가운데·아래)
                    x0, y0 = int(fx * (1 - w) * W), int(fy * (1 - h) * H)
                    r = _decode(g.crop((x0, y0, x0 + int(w * W), y0 + int(h * H))))
                    if r:
                        return r[0].data.decode("utf-8", "ignore").strip().upper(), f"구역 {w:.2f}x{h:.2f} ({fx:g},{fy:g})"
    return None, None


def sku_of(code):
    """바코드 문자열 → 상품 종류. 12/15부터 라벨은 종류만(A·B·C).
    예전 일련번호 라벨(A-01)도 앞 글자로 읽어 같은 종류로 친다. 모르는 값은 그대로."""
    if not code:
        return None
    c = code.strip().upper().split("-")[0]
    return c if c in DISPENSER_SKU.values() else code.strip().upper()


def csi_index(k, verbose=True):
    """CSI 포트 k(0 = CAM/DISP 0, 1 = CAM/DISP 1)에 꽂힌 카메라의 libcamera 번호.
    - USB 카메라도 libcamera 목록에 잡히므로 USB는 뺀다(TS-14).
    - 목록 순서가 포트 순서와 다를 수 있어 Id의 I2C 주소(CSI_PORT_ID)로 찾는다(TS-15)."""
    from picamera2 import Picamera2
    info = Picamera2.global_camera_info()
    csi = [i for i, c in enumerate(info) if "usb" not in str(c.get("Id", "")).lower()
           and "uvc" not in str(c.get("Model", "")).lower()]
    if CSI_SWAP:
        k = 1 - k
    idx = next((i for i in csi if CSI_PORT_ID[k] in str(info[i].get("Id", ""))), None)
    if idx is None:                       # 주소로 못 찾으면 예전 방식(목록 순서)
        if k >= len(csi):
            found = ", ".join(f"{i}:{c.get('Model')}" for i, c in enumerate(info)) or "없음"
            raise RuntimeError(f"CSI 카메라 CAM/DISP {k}이 없습니다 — 인식된 카메라: {found}")
        idx = csi[k]
    if verbose:
        print(f"  CAM/DISP {k} → libcamera {idx}: {info[idx].get('Model')} ({info[idx].get('Id')})")
    return idx


def open_picam(n, lens=None, video=False):
    """디스펜서 n의 파이카메라를 열어 시작. lens=None이면 초점은 그대로(자동초점은 호출한 쪽에서)."""
    from picamera2 import Picamera2
    cam = Picamera2(csi_index(CAMERA_OF[n]))
    if video:
        cam.configure(cam.create_video_configuration(main={"size": (1280, 720)}))
    else:
        cam.configure(cam.create_still_configuration(main={"size": (1280, 720), "format": "RGB888"}))
    if not video:
        cam.start()
    if lens is not None:
        set_lens(cam, lens)
    return cam


def set_lens(cam, lens):
    from libcamera import controls
    try:
        cam.set_controls({"AfMode": controls.AfModeEnum.Manual, "LensPosition": float(lens)})
    except Exception:
        pass   # 초점 조절이 없는 카메라


# ---------------- 디스펜서1 USB 카메라 (카메라1) ----------------
# OV9726 1MP · 720p · 화각 70° · 2.8mm 수동 초점(렌즈를 손으로 돌려 맞춤) · UVC
# 파이 5는 CSI 카메라가 /dev/video0~ 를 많이 차지하므로 번호 대신 /dev/v4l/by-id/usb-…-video-index0 를 쓴다.
USBCAM_DEV = "auto"               # auto = by-id 에서 첫 USB 카메라 자동 선택
USBCAM_SIZE = (1280, 720)


def find_usbcam(dev="auto"):
    """'auto' → /dev/v4l/by-id/usb-*-video-index0 첫 번째. 숫자·경로를 주면 그대로."""
    if dev not in (None, "", "auto"):
        return int(dev) if str(dev).isdigit() else dev
    import glob
    found = sorted(glob.glob("/dev/v4l/by-id/usb-*-video-index0"))
    if not found:
        raise RuntimeError("USB 카메라 없음 (ls /dev/v4l/by-id/ · v4l2-ctl --list-devices 로 확인)")
    return found[0]


def open_usbcam(dev="auto"):
    """디스펜서1 USB 카메라(OpenCV V4L2)를 MJPG 1280x720으로 연다."""
    import cv2
    d = find_usbcam(dev)
    cap = cv2.VideoCapture(d, cv2.CAP_V4L2)
    if not cap.isOpened():
        raise RuntimeError(f"USB 카메라 {d} 열기 실패 (다른 프로그램이 쓰는 중인지 확인)")
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))   # 720p를 제 속도로
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, USBCAM_SIZE[0])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, USBCAM_SIZE[1])
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    for _ in range(8):          # 노출 안정화
        cap.read()
    return cap


def sharpness(frame):
    """초점 선명도(라플라시안 분산). 클수록 선명 — 수동 렌즈를 돌리며 최댓값을 찾는다."""
    import cv2
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


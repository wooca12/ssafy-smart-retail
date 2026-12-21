#!/usr/bin/env python3
"""카메라 초점 찾기 + 미리보기 + 조명 — 디스펜서1·2·3 각각 또는 함께

  python3 find_focus.py              # 디스펜서1·2·3 (연결된 것만): 웹 미리보기 (노트북 브라우저 http://파이IP:8000)
  python3 find_focus.py 1            # 디스펜서1만 (카메라1 = USB 수동 초점 + 조명1)
  python3 find_focus.py 2,3          # 디스펜서2·3 (카메라2·3 = CSI + 조명2·3)
  python3 find_focus.py 3 --window   # 카메라2·3 중 하나만, VNC 화면에 미리보기 창
  python3 find_focus.py all --nolight

번호(common.py, 12/14 배치 변경):
  디스펜서1 = 카메라1(USB, OV9726 2.8mm 수동 초점 — 멀리 있는 주황 칸이라 긴 USB 연장선) + 조명1
  디스펜서2 = 카메라2(CSI, CAM/DISP 1) + 조명2,  디스펜서3 = 카메라3(CSI, CAM/DISP 0) + 조명3 (12/16 교체)
조명은 시작하면 흰색으로 켜지고 종료하면 꺼진다.

카메라1(USB) 초점 맞추기: 렌즈를 손으로 천천히 돌리면서 브라우저 화면 왼쪽 위 'sharp' 숫자가 가장 커지는 곳에서 멈춘다.
  (바코드가 실제 설치 거리에 있어야 함. 맞춘 뒤 렌즈 고정 나사·글루로 고정)

터미널 조작 (선택한 디스펜서 전체 / 번호를 붙이면 그 디스펜서만)
  Enter           카메라2·3(CSI): 매크로 자동초점 / 카메라1(USB): 다시 인식  → 결과 출력
  38              CSI 카메라 수동 초점 38      2=38 / 3=35  해당 디스펜서만 (USB 카메라는 렌즈를 손으로)
  r               초점 그대로 다시 인식        r1 / r2 / r3
  l               조명 켬/끔 전환 후 인식      l1 / l2 / l3
  q               종료
"""
import argparse, io, threading, time
from http import server
from socketserver import ThreadingMixIn

from common import (Lights, parse_disps, robust_decode, open_picam, set_lens, open_usbcam,
                    sharpness, CAMERA_OF, USBCAM_DEV)

try:
    import pyzbar  # noqa: F401
    HAVE_ZBAR = True
except ImportError:
    HAVE_ZBAR = False

ap = argparse.ArgumentParser()
ap.add_argument("disp", nargs="?", default="all", help="1, 2, 3, 1,2, all (기본 all)")
ap.add_argument("--window", action="store_true", help="VNC 바탕화면에 미리보기 창 (CSI 카메라 하나일 때만)")
ap.add_argument("--port", type=int, default=8000)
ap.add_argument("--nolight", action="store_true", help="조명 켜지 않기")
ap.add_argument("--usbcam", default=USBCAM_DEV, help="카메라1(USB): auto(기본) · 번호 · /dev/v4l/by-id/... 경로")
args = ap.parse_args()
disps = parse_disps(args.disp, allowed=(1, 2, 3))
if args.window and (len(disps) > 1 or CAMERA_OF[disps[0]] == "usb"):
    print("창 모드는 CSI 카메라(디스펜서2·3) 하나만 가능 → 웹 미리보기로 실행합니다.")
    args.window = False

# ---------- 조명 ----------
lights = Lights(disps, enabled=not args.nolight)
for n in disps:
    lights.on(n, settle=0)


# ---------- 웹 미리보기 (MJPEG, 카메라별 스트림) ----------
class StreamOut(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.cond = threading.Condition()

    def write(self, buf):
        with self.cond:
            self.frame = buf
            self.cond.notify_all()


class UsbPreview:
    """USB 카메라(카메라1): 프레임을 계속 읽어 MJPEG로 내보내고, 선명도·바코드를 화면에 겹쳐 쓴다."""
    def __init__(self, cap, out):
        self.cap, self.out, self.last, self.run = cap, out, None, True
        self.info = ""
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        import cv2
        k = 0
        while self.run:
            ok, f = self.cap.read()
            if not ok:
                time.sleep(0.05)
                continue
            self.last = f
            k += 1
            if k % 5 == 0:                       # 선명도는 5프레임마다
                self.info = f"sharp {sharpness(f):.0f}"
            v = f.copy()
            cv2.putText(v, self.info, (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
            ok, jpg = cv2.imencode(".jpg", v, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if ok:
                self.out.write(jpg.tobytes())

    def close(self):
        self.run = False
        time.sleep(0.1)
        self.cap.release()


cams, outs, usb = {}, {}, None
for n in disps:
    outs[n] = StreamOut()
    try:
        if CAMERA_OF[n] == "usb":
            usb = UsbPreview(open_usbcam(args.usbcam), outs[n])
            cams[n] = usb
        else:
            cams[n] = open_picam(n, video=True)
    except Exception as e:
        print(f"카메라{n} 열기 실패: {e}")
        print("  → 연결 확인: rpicam-hello --list-cameras (카메라2·3) / v4l2-ctl --list-devices (카메라1 USB)"
              " · 다른 프로그램이 쓰는 중인지 확인")
        outs.pop(n)
if not cams:
    lights.close()
    raise SystemExit("열린 카메라가 없습니다.")
picams = {n: c for n, c in cams.items() if CAMERA_OF[n] != "usb"}

imgs = "".join(f'<div style="flex:1;min-width:300px"><p>디스펜서{n} · 카메라{n}'
               f'{" (USB · 수동 초점: sharp 숫자가 최대인 곳)" if CAMERA_OF[n] == "usb" else ""}</p>'
               f'<img src="stream{n}.mjpg" style="width:100%"></div>' for n in cams)
PAGE = f"""<html><head><meta charset="utf-8"><title>초점 미리보기</title></head>
<body style="margin:0;background:#111;color:#eee;font-family:sans-serif;text-align:center">
<p>초점·바코드 결과는 파이 터미널에 표시</p><div style="display:flex;gap:8px;flex-wrap:wrap">{imgs}</div></body></html>""".encode()


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE)
            return
        for n, out in outs.items():
            if self.path == f"/stream{n}.mjpg":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
                self.end_headers()
                try:
                    while True:
                        with out.cond:
                            out.cond.wait()
                            f = out.frame
                        self.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\n\r\n" + f + b"\r\n")
                except Exception:
                    pass
                return
        self.send_error(404)


class Srv(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if args.window:
    from picamera2 import Preview
    n = next(iter(picams))
    picams[n].start_preview(Preview.QTGL)
    picams[n].start()
else:
    from picamera2.encoders import MJPEGEncoder
    from picamera2.outputs import FileOutput
    for n, cam in picams.items():
        cam.start_recording(MJPEGEncoder(), FileOutput(outs[n]))
    threading.Thread(target=Srv(("", args.port), Handler).serve_forever, daemon=True).start()
    print(f"노트북 브라우저에서 http://<파이IP>:{args.port}  (파이IP는 hostname -I)")


def report(n, tag):
    from PIL import Image
    light = (" · light " + ("ON" if lights.lit[n] else "OFF")) if lights.has(n) else ""
    if CAMERA_OF[n] == "usb":
        for _ in range(20):                       # 첫 프레임 대기
            if usb.last is not None:
                break
            time.sleep(0.1)
        frame = usb.last
        if frame is None:
            print(f"[D{n} {tag}] 프레임 없음")
            return
        focus = f"sharp {sharpness(frame):.0f} (manual lens)"
        Image.fromarray(frame[:, :, ::-1]).save(f"last_disp{n}.jpg")      # BGR → RGB
    else:
        cam = cams[n]
        lp = cam.capture_metadata().get("LensPosition")
        frame = cam.capture_array("main")
        focus = f"LensPosition {lp:.2f} (≈{100 / lp:.1f}cm)" if lp else "LensPosition -"
        Image.fromarray(frame[:, :, :3][:, :, ::-1] if frame.ndim == 3 else frame).save(f"last_disp{n}.jpg")
    code = "-"
    if HAVE_ZBAR:
        c, how = robust_decode(frame)
        code = f"{c} ({how})" if c else "not found"
    print(f"[D{n} {tag}{light}] {focus} · barcode: {code} · saved last_disp{n}.jpg")


def autofocus(n):
    if CAMERA_OF[n] == "usb":
        return report(n, "re-read")
    from libcamera import controls
    cam = cams[n]
    cam.set_controls({"AfMode": controls.AfModeEnum.Auto, "AfRange": controls.AfRangeEnum.Macro})
    ok = cam.autofocus_cycle()
    time.sleep(0.2)
    report(n, "macro AF " + ("ok" if ok else "fail"))


def targets(suffix):
    """'' → 전체, '1' → [1]"""
    if suffix == "":
        return list(cams)
    if suffix.isdigit() and int(suffix) in cams:
        return [int(suffix)]
    print(f"디스펜서 번호는 {', '.join(map(str, cams))}")
    return []


time.sleep(1)
for n in cams:
    autofocus(n)
print("Enter = 자동초점(USB 카메라1은 다시 인식) / 38 = CSI 수동 / 2=38 = 디스펜서2만 / r(1) = 다시 인식 / l(1) = 조명 전환 / q = 종료")
try:
    while True:
        s = input("> ").strip().lower().replace(" ", "")
        if s == "q":
            break
        if s == "":
            for n in cams:
                autofocus(n)
        elif s[0] == "r":
            for n in targets(s[1:]):
                report(n, "re-read")
        elif s[0] == "l":
            for n in targets(s[1:]):
                if not lights.has(n):
                    print(f"조명{n} 없음 (--nolight 이거나 GPIO 오류)")
                    continue
                lights.toggle(n)
                time.sleep(0.3)                  # 노출 안정화
                report(n, "light toggle")
        else:
            who, _, val = s.rpartition("=")
            try:
                v = float(val)
            except ValueError:
                print("Enter, 숫자, 1=38, r, l, q 중 하나를 입력")
                continue
            ns = targets(who)
            if any(CAMERA_OF[n] == "usb" for n in ns):
                print("USB 카메라(디스펜서1)는 수동 렌즈 — 렌즈를 손으로 돌리며 sharp 값이 최대인 곳을 찾으세요.")
            ns = [n for n in ns if n in picams]
            for n in ns:
                set_lens(cams[n], v)
            time.sleep(0.5)
            for n in ns:
                report(n, f"manual {v}")
finally:
    lights.close()
    for n, cam in cams.items():
        try:
            if CAMERA_OF[n] == "usb":
                cam.close()
            elif args.window:
                cam.stop()
                cam.close()
            else:
                cam.stop_recording()
                cam.close()
        except Exception:
            pass


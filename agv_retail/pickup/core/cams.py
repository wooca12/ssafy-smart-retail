"""웹캠 2대 — 백그라운드로 최신 프레임 보관, 끊기면 2초마다 재연결 (USB 2대, by-path 순서)"""
import glob, threading, time

from core.config import args, log
from core.mqtt_io import error
from core.state import cams


def list_cams():
    found = sorted(p for p in glob.glob("/dev/v4l/by-path/*-video-index0") if "usb" in p)
    return found


class Cam:
    """백그라운드에서 계속 읽어 최신 프레임만 보관. 끊기면 2초마다 다시 연결."""

    def __init__(self, name, dev, size):
        self.name, self.dev, self.size = name, dev, size
        self.frame, self.ts, self.ok, self.reported = None, 0, False, False
        self.lock = threading.Lock()
        self.stop = False                      # 종료 때 True → 읽기 반복을 빠져나와 cap.release()
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def close(self):
        """끄기 전에 웹캠을 먼저 놓아 줌 (안 하면 'terminate called without an active exception / Aborted')."""
        self.stop = True
        self.th.join(timeout=2)

    def _open(self):
        import cv2
        d = int(self.dev) if str(self.dev).isdigit() else self.dev
        cap = cv2.VideoCapture(d, cv2.CAP_V4L2)
        if not cap.isOpened():
            return None
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.size[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.size[1])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _run(self):
        while not self.stop:
            cap = self._open() if self.dev else None
            if cap is None:
                self._fail(f"{self.name} 웹캠 열기 실패 ({self.dev})")
                time.sleep(2)
                continue
            log(f"웹캠 {self.name} 연결: {self.dev}")
            while not self.stop:
                ok, fr = cap.read()
                if not ok:
                    break
                with self.lock:
                    self.frame, self.ts, self.ok = fr, time.time(), True
                self.reported = False
            cap.release()
            if self.stop:
                break
            self._fail(f"{self.name} 웹캠 읽기 끊김 ({self.dev})")
            time.sleep(2)

    def _fail(self, msg):
        self.ok = False
        if not self.reported:                  # 같은 고장은 한 번만 보고
            self.reported = True
            log(msg)
            error("CAM_FAIL", msg, cam=self.name)

    def get(self, max_age=1.5):
        with self.lock:
            if self.frame is None or time.time() - self.ts > max_age:
                return None
            return self.frame.copy()



def open_cams():
    if args.nocam:
        return
    found = list_cams()
    log("USB 웹캠(by-path):", found or "없음")
    auto = list(reversed(found)) if args.swap else found
    b = args.cam_basket if args.cam_basket != "auto" else (auto[0] if len(auto) > 0 else None)
    q = args.cam_qr if args.cam_qr != "auto" else (auto[1] if len(auto) > 1 else None)
    cams["basket"] = Cam("basket", b, (640, 480))     # 웹캠1: 빈 바구니 (위쪽)
    cams["qr"] = Cam("qr", q, (1280, 720))            # 웹캠2: QR (앞쪽, 휴대폰 화면이 작아서 720p)

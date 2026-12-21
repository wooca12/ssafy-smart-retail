"""CSI reader: the same worker opens, reads, and releases VideoCapture."""
import threading

class ManagedCamera:
    PIPELINE = (
        "nvarguscamerasrc sensor-mode=3 ! "
        "video/x-raw(memory:NVMM), width=1640, height=1232, "
        "format=(string)NV12, framerate=(fraction)30/1 ! "
        "nvvidconv ! video/x-raw, width=(int)224, height=(int)224, "
        "format=(string)BGRx ! videoconvert ! "
        "appsink max-buffers=1 drop=true sync=false"
    )

    def __init__(self, cv2):
        self.cv2 = cv2
        self.quit = threading.Event()
        self.thread = None
        self.callback = None
        self.lock = threading.Lock()
        self.failure = None

    def observe(self, callback, names="value"):
        with self.lock:
            self.callback = callback

    def unobserve(self, callback, names="value"):
        with self.lock:
            self.callback = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError("Use a new camera instance")
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        cap = None
        try:
            cap = self.cv2.VideoCapture(self.PIPELINE, self.cv2.CAP_GSTREAMER)
            if not cap.isOpened():
                raise RuntimeError("VideoCapture open failed")
            while not self.quit.is_set():
                ok, frame = cap.read()
                if not ok:
                    if not self.quit.is_set():
                        raise RuntimeError("VideoCapture read failed")
                    break
                if self.quit.is_set():
                    break
                with self.lock:
                    cb = self.callback
                if cb is not None:
                    cb({"new": frame})
        except Exception as e:
            self.failure = repr(e)
            print("CAMERA READER FAILED", self.failure, flush=True)
        finally:
            if cap is not None:
                try:
                    cap.release()
                    print("CAMERA CAP RELEASED", flush=True)
                except Exception as e:
                    self.failure = "release failed: " + repr(e)

    def stop(self):
        self.quit.set()
        if self.thread is not None:
            self.thread.join(8.0)
            if self.thread.is_alive():
                raise RuntimeError("Camera worker did not exit; no retry; inspect Argus")
        if self.failure and self.failure.startswith("release failed:"):
            raise RuntimeError(self.failure)
        print("CAMERA WORKER STOPPED", flush=True)

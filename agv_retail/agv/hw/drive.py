"""주행 — GOTO 한 번을 '루프 한 바퀴씩(step)' 실행하는 인터페이스.
executor 가 루프를 돌리며 STOP·카메라 지연·telemetry 를 처리하므로, 여기서는 주행 제어만 한다.

  start(from_zone, target)  GOTO 시작 (출발 영역 마커에서 바로 멈추지 않게 처리)
  step() -> (done, left, right)  로드팔로잉·ArUco 판단 한 번 + 모터 적용. 적용한 좌우 제어값 반환
  stop()                    모터 정지 (STOP·오류·종료)
  frame_age() -> 초          마지막 카메라 프레임/처리 이후 경과 (단조 시계)
"""
import time


class DriveBase(object):
    def start(self, from_zone, target):
        raise NotImplementedError

    def step(self):
        raise NotImplementedError

    def stop(self):
        pass

    def frame_age(self):
        return 0.0

    def close(self):
        pass


class SimDrive(DriveBase):
    """PC 시험용 — seconds 초 뒤 도착. block_camera(sec) 로 카메라 지연을 흉내냄"""
    def __init__(self, seconds=3.0):
        self.seconds = seconds
        self.t0 = 0.0
        self.blocked_until = 0.0
        self.last_frame = time.monotonic()
        self.moving = False

    def block_camera(self, sec):
        self.blocked_until = time.monotonic() + sec

    def start(self, from_zone, target):
        self.t0, self.moving = time.monotonic(), True
        self.elapsed = 0.0
        self.last = time.monotonic()

    def step(self):
        now = time.monotonic()
        if now >= self.blocked_until:
            self.last_frame = now
        if not self.moving:
            return True, 0.0, 0.0
        self.elapsed += now - self.last
        self.last = now
        if self.elapsed >= self.seconds:
            self.moving = False
            return True, 0.0, 0.0
        return False, 0.22, 0.24

    def stop(self):
        self.last = time.monotonic()               # 멈춘 동안은 주행 시간으로 세지 않음

    def frame_age(self):
        if time.monotonic() >= self.blocked_until:
            self.last_frame = time.monotonic()
        return time.monotonic() - self.last_frame


# Keep the sim path independent of numpy, torch, cv2 and Jetson packages.
class DriveFault(RuntimeError):
    def __init__(self, code, detail):
        self.code, self.detail = code, detail
        super().__init__(detail)


class JetankDrive(DriveBase):
    """One GOTO at a time; independent watchdog. Live drive-only bench mode."""
    live = True

    def __init__(self, bus, road_dir, stop_file="v001.json", connected=None,
                 camera=None, wheels=None, predictor=None, detector=None, cancelled=None):
        import json
        import threading
        from pathlib import Path
        import numpy as np
        import cv2
        from hw import road_logic as logic
        self.np, self.cv2, self.logic = np, cv2, logic
        self.bus = bus
        self.connected = connected or (lambda: True)
        self.cancelled = cancelled or (lambda: False)
        self.lock = threading.RLock()
        self.closed = threading.Event()
        self.close_lock = threading.Lock()
        self.close_started = False
        self.frame_event = threading.Event()
        self.latest = None
        self.seq = 0
        self.used = 0
        self.generation = 0
        self.active = False
        self.output_at = None
        self.fault = None
        self.target = None
        self.last_output = (0., 0.)
        self.camera = None
        self.observing = False
        self.wheels = None
        self.watcher = None
        road = Path(road_dir)
        path = road / "aruco-stop-versions" / stop_file
        with path.open(encoding="utf-8") as f:
            positions = json.load(f)["positions"]
        self.positions = {int(k): float(v) for k, v in positions.items()}
        if set(self.positions) != set(range(6)) or not all(0 < v < 1 for v in self.positions.values()):
            raise ValueError("ArUco 0~5 정지값 오류")
        with (road / "camera-reference-pose.json").open(encoding="utf-8") as f:
            self.reference = json.load(f)
        if len(self.reference) != 2 or any(type(v) is not int or not 0 <= v <= 1023 for v in self.reference):
            raise ValueError("카메라 기준값 오류")
        model = road / "1209-best_steering_model_xy_drive_capture_v1.pth"
        self.stop_gate = logic.StationStop()
        try:
            self._check_reference()
            self.predict = predictor or logic.make_predictor(model)

            # AI warmup before camera initialization
            if predictor is None:
                print("AI warmup starting", flush=True)
                dummy = self.np.full(
                    (224, 224, 3),
                    127,
                    dtype=self.np.uint8
                )

                for i in range(3):
                    started = time.monotonic()

                    try:
                        self.predict(dummy)
                    except ValueError as e:
                        if not str(e).startswith("예측 좌표 범위 오류"):
                            raise

                    print(
                        "AI warmup", i + 1,
                        "%.3fs" % (time.monotonic() - started),
                        flush=True
                    )

                print("AI warmup complete", flush=True)
            self.detector = detector or logic.make_marker_detector(cv2)
            # MANAGED_CAMERA_V1
            if wheels is None:
                from jetbot import Robot
                wheels = Robot()
            self.wheels = wheels
            self.wheels.stop()
            if camera is not None:
                # Keep existing injection interface for offline tests.
                self.camera = camera
                self.camera.observe(self._on_frame, names="value")
                self.observing = True
                self._warmup(require_online=False)
            else:
                from hw.managed_camera import ManagedCamera
                for attempt in range(1, 4):
                    if self.cancelled():
                        raise DriveFault("DRIVE_ABORTED", "startup cancelled")
                    print("CAMERA START ATTEMPT", attempt, "/ 3", flush=True)
                    self.camera = ManagedCamera(cv2)
                    self.camera.observe(self._on_frame, names="value")
                    self.observing = True
                    self.camera.start()
                    try:
                        self._warmup(require_online=False)
                        print("CAMERA READY", flush=True)
                        break
                    except DriveFault as e:
                        if e.code != "CAMERA_TIMEOUT" or attempt == 3:
                            raise
                        print("CAMERA RETRY", e.detail, "seq", self.seq,
                              "frame_age", self.frame_age(), flush=True)
                        self.camera.unobserve(self._on_frame, names="value")
                        self.observing = False
                        # If read/release hangs, stop raises. Never start another reader.
                        self.camera.stop()
                        self.camera = None
                        with self.lock:
                            self.latest = None
                            self.used = self.seq
                            self.frame_event.clear()
                        for _ in range(10):
                            if self.cancelled():
                                raise DriveFault("DRIVE_ABORTED", "startup cancelled")
                            time.sleep(.1)
            self.watcher = threading.Thread(target=self._watchdog, daemon=True)
            self.watcher.start()
            print("JETANK READY", "stop", str(path), "camera", self.reference, flush=True)
        except BaseException:
            self.close()
            raise

    def _check_reference(self):
        ids = tuple(range(1, 6))
        # RECOVERY_SETTLE_V1: same 3-tick tolerance, bounded retry
        deadline = time.monotonic() + 3.0
        stable = 0
        before = {sid: self.bus.read_pos(sid) for sid in ids}
        while True:
            if self.closed.is_set():
                raise DriveFault("DRIVE_ABORTED", "drive closed")
            time.sleep(.15)
            after = {sid: self.bus.read_pos(sid) for sid in ids}
            if any(type(v) is not int or not 0 <= v <= 1023
                   for v in list(before.values()) + list(after.values())):
                raise DriveFault("DRIVE_REFERENCE", "invalid servo readback")
            delta = {sid: abs(before[sid] - after[sid]) for sid in ids}
            print("SERVO SETTLE", "position", after, "delta", delta, flush=True)
            stable = stable + 1 if all(v <= 3 for v in delta.values()) else 0
            if time.monotonic() <= deadline and stable >= 2:
                break
            if time.monotonic() >= deadline:
                raise DriveFault("DRIVE_REFERENCE", "servo still moving: {}".format(delta))
            before = after
        if any(abs(after[sid] - target) > 10 for sid, target in zip((1,5), self.reference)):
            raise DriveFault("DRIVE_REFERENCE", "camera/yaw mismatch: actual {} expected {}".format(
                [after[1], after[5]], self.reference))

    def _on_frame(self, change):
        frame = change.get("new")
        if not isinstance(frame, self.np.ndarray) or frame.shape != (224, 224, 3) or frame.dtype != self.np.uint8 or not self.np.any(frame):
            return
        received = time.monotonic()
        with self.lock:
            if self.closed.is_set():
                return
            self.seq += 1
            self.latest = (self.seq, received, frame.copy())
            self.frame_event.set()

    def _zero_locked(self):
        if self.wheels is not None:
            self.wheels.stop()
        self.last_output = (0., 0.)
        self.output_at = None

    def _fault_locked(self, code, detail):
        if self.fault is None:
            self.fault = DriveFault(code, detail)
        self.active = False
        self.generation += 1
        try:
            self._zero_locked()
        except Exception as e:
            self.fault = DriveFault("DRIVE_STOP_FAIL", "{}; {}".format(detail, e))
            print("차체 정지 실패 — 물리 전원 차단 필요", repr(e), flush=True)

    def abort(self, code="DRIVE_ABORTED", detail="operator STOP"):
        with self.lock:
            self._fault_locked(code, detail)
            self.frame_event.set()

    def _check_fault_locked(self, require_online=True):
        if self.fault is not None:
            raise self.fault
        if self.closed.is_set():
            raise DriveFault("DRIVE_ABORTED", "drive closed")
        if require_online and not self.connected():
            self._fault_locked("DRIVE_LINK_LOST", "MQTT disconnected")
            raise self.fault

    def _watchdog(self):
        while not self.closed.wait(.05):
            with self.lock:
                if self.active:
                    if not self.connected():
                        self._fault_locked("DRIVE_LINK_LOST", "MQTT disconnected")
                    elif self.output_at is not None and time.monotonic() - self.output_at >= 1.0:
                        self._fault_locked("CAMERA_TIMEOUT", "no fresh motor command for 1s")

    def _next_frame(self, deadline, require_online=True):
        while True:
            with self.lock:
                self._check_fault_locked(require_online)
                if not require_online and self.cancelled():
                    raise DriveFault("DRIVE_ABORTED", "startup cancelled")
                failure = getattr(self.camera, "failure", None)
                if failure:
                    raise DriveFault("CAMERA_TIMEOUT", "camera reader: " + failure)
                frame = self.latest
                if frame is not None and frame[0] != self.used and time.monotonic() - frame[1] < .8:
                    self.used = frame[0]
                    return frame
                self.frame_event.clear()
            if time.monotonic() >= deadline:
                raise DriveFault("CAMERA_TIMEOUT", "fresh camera frame timeout")
            self.frame_event.wait(.03)

    def _analyze(self, frame):
        _, received, bgr = frame
        corners, ids, _ = self.detector(self.cv2.cvtColor(bgr, self.cv2.COLOR_BGR2GRAY))
        markers = self.logic.marker_positions(corners, ids, bgr.shape[0])
        x, y = self.predict(bgr)
        return markers, x, y, received

    def _warmup(self, require_online=True):
        deadline = time.monotonic() + 35.
        consecutive = 0
        markers = {}
        while consecutive < 3:
            frame = self._next_frame(deadline, require_online)
            markers, _, _, received = self._analyze(frame)
            with self.lock:
                self._check_fault_locked(require_online)
            consecutive = consecutive + 1 if time.monotonic() - received < .8 else 0
            if time.monotonic() >= deadline:
                raise DriveFault("CAMERA_TIMEOUT", "inference warmup timeout")
        return markers

    def start(self, from_zone, target):
        with self.lock:
            self._check_fault_locked()
            self._zero_locked()
            self.generation += 1
            generation = self.generation
        if from_zone not in self.positions or target not in self.positions or from_zone == target:
            raise DriveFault("DRIVE_REFERENCE", "known distinct origin and target required")
        self._check_reference()
        markers = self._warmup()
        with self.lock:
            self._check_fault_locked()
            if generation != self.generation:
                raise DriveFault("DRIVE_ABORTED", "start cancelled")
            self.target = target
            self.stop_gate = self.logic.StationStop()
            self.stop_gate.depart(markers, self.positions)
            # Ignore origin until it has left the frame, including when below its stop line.
            if from_zone in markers:
                self.stop_gate.blocked[from_zone] = 0
            self.active = True
            self.output_at = time.monotonic()

    def step(self):
        with self.lock:
            self._check_fault_locked()
            if not self.active:
                raise DriveFault("DRIVE_ABORTED", "inactive drive")
            generation = self.generation
        frame = self._next_frame(time.monotonic() + .9)
        # Marker detection first; never run slow inference past the confirmed stop.
        seq, received, bgr = frame
        corners, ids, _ = self.detector(self.cv2.cvtColor(bgr, self.cv2.COLOR_BGR2GRAY))
        markers = self.logic.marker_positions(corners, ids, bgr.shape[0])
        with self.lock:
            self._check_fault_locked()
            if generation != self.generation or not self.active:
                raise DriveFault("DRIVE_ABORTED", "stale generation")
            if time.monotonic() - received >= 1.:
                raise DriveFault("CAMERA_TIMEOUT", "marker processing delayed")
            arrived = self.stop_gate.detect(markers, {self.target: self.positions[self.target]})
            if arrived:
                self._zero_locked()
                self.active = False
                self.generation += 1
                sid, center, reason = arrived
                if reason != "저장한 정지 위치 도달":
                    raise DriveFault("DRIVE_MARKER_LOST", "target marker lost near stop line")
                print("ArUco STOP", sid, "center", center, "threshold", self.positions[sid], flush=True)
                return True, 0., 0.
        x, y = self.predict(bgr)
        l, r = self.logic.steering(x, y)
        with self.lock:
            self._check_fault_locked()
            if generation != self.generation or not self.active:
                raise DriveFault("DRIVE_ABORTED", "stale inference")
            if time.monotonic() - received >= 1.:
                raise DriveFault("CAMERA_TIMEOUT", "inference delayed")
            self.wheels.left_motor.value = l
            self.wheels.right_motor.value = r
            self.last_output = (l, r)
            self.output_at = received
            return False, l, r

    def frame_age(self):
        with self.lock:
            return float("inf") if self.latest is None else time.monotonic() - self.latest[1]

    def stop(self):
        with self.lock:
            self.generation += 1
            self.active = False
            self._zero_locked()

    def close(self):
        # RECOVERY_CLOSE_V1: block new motion/callbacks before teardown
        with self.close_lock:
            if self.close_started:
                return
            self.close_started = True
            self.closed.set()
            self.frame_event.set()
            errors = []
            def cleanup(label, fn):
                try:
                    fn()
                    print("CLEANUP OK", label, flush=True)
                except BaseException as e:
                    errors.append((label, repr(e)))
                    print("CLEANUP FAILED", label, repr(e), flush=True)
            cleanup("wheels.stop", self.stop)
            if self.watcher is not None:
                cleanup("watchdog.join", lambda: self.watcher.join(2.0))
                if self.watcher.is_alive():
                    errors.append(("watchdog", "still running"))
            if self.camera is not None:
                if self.observing:
                    cleanup("camera.unobserve", lambda: self.camera.unobserve(self._on_frame, names="value"))
                    self.observing = False
                cleanup("camera.stop", self.camera.stop)
                self.camera = None
            with self.lock:
                self.latest = None
            if errors:
                raise RuntimeError("Drive cleanup incomplete: {}".format(errors))
            print("JETANK CLOSED", flush=True)

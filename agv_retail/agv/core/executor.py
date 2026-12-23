"""명령 실행 — 한 번에 하나. GOTO(주행 루프)·팔 명령(자세 순서)을 돌리면서
STOP/RESUME(일시정지·재개), 카메라 지연(자동 해제), 서보 오류(관리자 RESUME 해제)를 처리한다."""
import queue, threading, time

from core import config, mqtt_io
from core.config import log
from core.state import S, set_state, lock as slock
from hw.servo_bus import ServoFault
from hw.arm import PoseIncomplete
from hw.drive import DriveFault

ARM_CMDS = ("PICK_BASKET", "PREPARE_RECEIVE", "FINISH_RECEIVE", "PLACE_BASKET")


class Cmd(object):
    def __init__(self, cmd_id, name, target=None, order_id=None, step_no=None):
        self.cmd_id, self.name, self.target = cmd_id, name, target
        self.order_id, self.step_no = order_id, step_no


class Abort(Exception):
    """프로그램 종료 중"""


class Failed(Exception):
    """명령을 더 이어 갈 수 없음 → CMD_FAILED"""


class Executor(object):
    def __init__(self, drive, arm, check_conditions=True, full_order=False):
        self.drive, self.arm, self.check_conditions = drive, arm, check_conditions
        self.cond = threading.Condition()
        self.halt = None            # None | "PAUSED" | "FAULT_SERVO"
        self.job = None             # 받아 둔/실행 중 명령
        self.run_ws = "IDLE"        # 정지 전 작업 상태(MOVING/WORKING)
        self.tel = None             # 최근 좌우 제어값 (telemetry 가 읽음)
        self.q = queue.Queue(1)
        self.stopping = False
        self.full_order = full_order
        self.order_phase = "START"
        self.full_order_id = None

    def _full_precheck(self, c, z, ws, hold):
        # Server chooses which dispensers to visit, but may not skip basket
        # pickup, prepare/finish, or placement. One active order at a time.
        if not mqtt_io.mq["connected"] or not isinstance(c.order_id, str) or not c.order_id:
            return False
        phase = self.order_phase
        if phase == "START":
            return ws == "IDLE" and z == 5 and not hold and c.name == "GOTO" and c.target == 0
        if c.order_id != self.full_order_id:
            return False
        if phase == "PICK":
            return ws == "IDLE" and z == 0 and not hold and c.name == "PICK_BASKET"
        if phase == "MOVE":
            return (ws == "IDLE" and hold and z in (0, 1, 2, 3)
                    and c.name == "GOTO" and c.target in (1, 2, 3, 4) and c.target > z
                    and not (z == 0 and c.target == 4))
        if phase == "PREPARE":
            return ws == "IDLE" and hold and z in (1, 2, 3) and c.name == "PREPARE_RECEIVE"
        if phase == "FINISH":
            return ws == "WAITING" and hold and z in (1, 2, 3) and c.name == "FINISH_RECEIVE"
        if phase == "PLACE":
            return ws == "IDLE" and hold and z == 4 and c.name == "PLACE_BASKET"
        if phase == "HOME":
            return ws == "IDLE" and not hold and z == 4 and c.name == "GOTO" and c.target == 5
        return False

    def _advance_full(self, c):
        if c.name == "GOTO":
            if c.target == 0:
                self.full_order_id, self.order_phase = c.order_id, "PICK"
            elif c.target in (1, 2, 3):
                self.order_phase = "PREPARE"
            elif c.target == 4:
                self.order_phase = "PLACE"
            elif c.target == 5:
                self.full_order_id, self.order_phase = None, "START"
        else:
            self.order_phase = {"PICK_BASKET": "MOVE", "PREPARE_RECEIVE": "FINISH",
                                "FINISH_RECEIVE": "MOVE", "PLACE_BASKET": "HOME"}[c.name]

    # ---------- 접수 ----------
    def _precheck(self, c):
        z, ws, hold = S["zone"], S["work_state"], S["holding"]
        if self.full_order:
            return self._full_precheck(c, z, ws, hold)
        if getattr(self.drive, "live", False):
            # Standalone bench test, not the automated order server.
            return (c.name == "GOTO" and ws == "IDLE" and z is not None
                    and c.target != z and c.order_id == "TEST")
        if c.name == "GOTO":
            return ws == "IDLE"
        if c.name == "FINISH_RECEIVE":
            return ws == "WAITING" and (z in (1, 2, 3) or not self.check_conditions)
        if ws != "IDLE":
            return False
        if not self.check_conditions:
            return True
        if c.name == "PICK_BASKET":
            return z == 0 and not hold
        if c.name == "PREPARE_RECEIVE":
            return z in (1, 2, 3) and hold
        if c.name == "PLACE_BASKET":
            return z == 4 and hold
        return False

    def accept(self, c):
        with self.cond:
            if self.stopping or self.job is not None or not self._precheck(c):
                return False
            self.job = c
        self.q.put(c)
        return True

    # ---------- STOP / RESUME ----------
    def stop_cmd(self, announce):
        with self.cond:
            ws = S["work_state"]
            if ws == "MOVING" and getattr(self.drive, "live", False):
                self.drive.abort("DRIVE_ABORTED", "operator STOP — manual reconciliation required")
                set_state("FAULT")
                announce()
                return True
            if ws in ("MOVING", "WORKING"):
                self.halt = "PAUSED"
                set_state("PAUSED")
                announce()
                return True
            if ws == "FAULT":               # FAULT 중 STOP 은 받되 FAULT 유지
                announce()
                return True
            return False

    def resume_cmd(self, announce):
        with self.cond:
            if self.full_order and not mqtt_io.mq["connected"]:
                return False
            if self.halt == "PAUSED":
                self.halt = None
                set_state(self.run_ws)
                announce()
                self.cond.notify_all()
                return True
            if self.halt == "FAULT_SERVO":
                try:
                    self.arm.check()        # 서보 통신·상태 다시 확인
                except Exception as e:
                    log("RESUME 거절 — 서보 아직 이상", e)
                    return False
                self.halt = None
                announce()                  # 상태(WORKING 복귀)는 멈춰 있던 실행 스레드가 되돌림
                self.cond.notify_all()
                return True
            return False                    # 카메라 FAULT 는 자동 해제라 RESUME 불필요

    def gate(self):
        """정지 중이면 풀릴 때까지 기다림. 기다린 시간(초) 반환"""
        with self.cond:
            if self.stopping:
                raise Abort()
            if self.full_order and self.run_ws == "WORKING" and not mqtt_io.mq["connected"]:
                raise DriveFault("DRIVE_LINK_LOST", "MQTT disconnected during arm work")
            if self.halt is None:
                return 0.0
            t = time.monotonic()
            self.drive.stop()
            if self.run_ws == "WORKING":
                self.arm.hold()
            while self.halt is not None and not self.stopping:
                self.cond.wait(0.2)
            if self.stopping:
                raise Abort()
            if self.full_order and self.run_ws == "WORKING" and not mqtt_io.mq["connected"]:
                raise DriveFault("DRIVE_LINK_LOST", "MQTT disconnected during arm pause")
            return time.monotonic() - t

    # ---------- 실행 ----------
    def run_forever(self):
        while not self.stopping:
            try:
                c = self.q.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                self._run(c)
            except Abort:
                return

    def _run(self, c):
        goto = c.name == "GOTO"
        self.run_ws = "MOVING" if goto else "WORKING"
        from_zone = S["zone"]
        set_state(self.run_ws, cmd_id=c.cmd_id, order_id=c.order_id, step_no=c.step_no)
        mqtt_io.event(c.cmd_id, "CMD_START", c.order_id, c.step_no, **({"zone": from_zone} if goto else {}))
        extra, ok, pose_fault, drive_fault = {}, True, False, False
        try:
            if goto:
                self._goto(c)
                set_state(zone=c.target, publish=False)
                extra["zone"] = c.target
            else:
                if self.full_order:
                    self.drive.stop()
                    self.gate()
                self._arm(c)
                extra["servo_err"] = self.guarded(self.arm.servo_err)
                if self.full_order:
                    self.gate()
                    # Strict existing drive reference, do not relax or automatically
                    # move the camera/yaw. A mismatch requires local inspection.
                    if c.name != "PREPARE_RECEIVE":
                        self.drive._check_reference()
        except Abort:
            raise
        except DriveFault as e:
            ok, drive_fault = False, True
            log("실주행 실패", e.code, e.detail)
            mqtt_io.error(e.code, c.cmd_id, c.order_id, c.step_no, detail=e.detail)
        except PoseIncomplete as e:
            ok, pose_fault = False, True
            log("자세 확인 실패 — 현장 점검 필요", e.detail)
            self.drive.stop()
            mqtt_io.error("POSE_INCOMPLETE", c.cmd_id, c.order_id, c.step_no, e.servo_id, e.detail)
        except Exception as e:
            ok = False
            log("명령 실패", c.cmd_id, c.name, repr(e))
            if goto and getattr(self.drive, "live", False):
                drive_fault = True
                mqtt_io.error("DRIVE_FAILED", c.cmd_id, c.order_id, c.step_no, detail=repr(e))
            elif self.full_order:
                # Unknown arm exceptions must not reopen admission in IDLE.
                pose_fault = True
        if not self.full_order:
            mqtt_io.event(c.cmd_id, "CMD_DONE" if ok else "CMD_FAILED", c.order_id, c.step_no, **(extra if ok else {}))
        if ok and c.name == "PICK_BASKET":
            set_state(holding=True, publish=False)
        if ok and c.name == "PLACE_BASKET":
            set_state(holding=False, publish=False)
        waiting = ok and c.name == "PREPARE_RECEIVE"        # 디스펜서 배출 대기
        with self.cond:
            self.job = None
            if self.full_order and ok:
                self._advance_full(c)
            if self.halt == "PAUSED":                           # 끝나는 순간 STOP 이 겹친 경우 — 그냥 마침
                self.halt = None
            if drive_fault:
                self.halt = "FAULT_DRIVE"
                set_state("FAULT", zone=None, cmd_id=c.cmd_id)
            elif pose_fault:
                self.halt = "FAULT_POSE"
                set_state("FAULT", cmd_id=c.cmd_id)
            elif waiting:
                set_state("WAITING", cmd_id=None)               # order_id·step_no 는 남겨 둠
            else:
                set_state("IDLE", cmd_id=None, order_id=None, step_no=None)
            if self.full_order:
                mqtt_io.event(c.cmd_id, "CMD_DONE" if ok else "CMD_FAILED", c.order_id, c.step_no, **(extra if ok else {}))

    def _goto(self, c):
        d = self.drive
        if getattr(d, "live", False):
            try:
                if self.stopping:
                    raise Abort()
                d.start(S["zone"], c.target)
                deadline = time.monotonic() + config.GOTO_TIMEOUT
                while True:
                    if self.stopping:
                        raise Abort()
                    if time.monotonic() > deadline:
                        d.abort("DRIVE_TIMEOUT", "GOTO time limit")
                        raise DriveFault("DRIVE_TIMEOUT", "GOTO time limit")
                    done, l, r = d.step()
                    self.tel = (l, r)
                    if done:
                        return
                    time.sleep(config.LOOP_DT)
            finally:
                self.tel = None
                d.stop()
        d.start(S["zone"], c.target)
        t0 = time.monotonic()
        try:
            while True:
                t0 += self.gate()
                if d.frame_age() > config.FRAME_TIMEOUT:
                    t0 += self._camera_wait(c)
                done, l, r = self.guarded(d.step)
                self.tel = (l, r)
                if done:
                    return
                if time.monotonic() - t0 > config.GOTO_TIMEOUT:
                    raise Failed("GOTO 시간 초과")
                time.sleep(config.LOOP_DT)
        finally:
            d.stop()
            self.tel = None

    def _camera_wait(self, c):
        """카메라 지연: 정지·FAULT 로 두고 프레임이 돌아오면 자동으로 같은 GOTO 계속. 기다린 시간 반환"""
        t = time.monotonic()
        self.drive.stop()
        self.tel = None
        mqtt_io.error("CAMERA_TIMEOUT", c.cmd_id, c.order_id, c.step_no)
        set_state("FAULT")
        while self.drive.frame_age() > config.FRAME_TIMEOUT:
            if self.stopping:
                raise Abort()
            time.sleep(0.1)
        set_state("MOVING")
        return time.monotonic() - t

    def _arm(self, c):
        steps = self.arm.steps_for(c.name, S["zone"])
        if c.name == "PICK_BASKET" and getattr(self.drive, "live", False):
            # Only real driving uses the camera. The pure simulator retains
            # exactly its existing command flow and does not import OpenCV.
            from hw import handle_alignment as h
            h.validate_sequence(steps)
            corrected = None
            for alias in steps:
                if alias == h.B3:
                    self.guarded(lambda: self.arm.move_to(alias, self.gate,
                        tolerances={sid: h.POSE_TOL for sid in (1,2,3,5)}))
                    corrected = self.guarded(lambda: h.align(self.arm,self.drive,self.gate))
                elif alias in h.HOLD_YAW:
                    if corrected is None:
                        raise h.AlignmentIncomplete("B4 blocked: alignment missing")
                    def run_corrected():
                        self.gate()
                        h.require_corrected_yaw(self.arm,corrected)
                        if alias == h.B4:
                            h.check_b3(self.arm)
                        self.arm.move_to(alias,self.gate,yaw_override=corrected,
                                         tolerances={1:h.HOLD_TOL})
                        h.require_corrected_yaw(self.arm,corrected)
                    self.guarded(run_corrected)
                else:
                    self.guarded(lambda a=alias: self.arm.move_to(a,self.gate))
                    if alias == h.RETURN_FRONT:
                        corrected = None
        elif getattr(self.drive, "live", False) and (
                (c.name in ("PREPARE_RECEIVE", "FINISH_RECEIVE") and S["zone"] in (1, 2, 3))
                or (c.name == "PLACE_BASKET" and S["zone"] == 4)):
            from hw import station_alignment
            station_alignment.execute(self,c,steps,S["zone"])
        else:
            for alias in steps:
                self.guarded(lambda a=alias: self.arm.move_to(a, self.gate))
        time.sleep(0.3)
        self.guarded(self.gate)

    def guarded(self, fn):
        """서보 오류가 나면 error 1회 + FAULT 로 멈추고 관리자 RESUME 을 기다렸다가 같은 동작을 다시 이어서 실행"""
        while True:
            try:
                return fn()
            except ServoFault as e:
                self._servo_fault(e)

    def _servo_fault(self, e):
        c = self.job
        self.drive.stop()
        self.tel = None
        mqtt_io.error(e.code.replace("E-AGV-", ""), c.cmd_id, c.order_id, c.step_no, e.servo_id, e.detail)
        with self.cond:
            self.halt = "FAULT_SERVO"
            set_state("FAULT")
            while self.halt is not None and not self.stopping:
                if self.full_order and not mqtt_io.mq["connected"]:
                    raise DriveFault("DRIVE_LINK_LOST", "MQTT disconnected during servo fault")
                self.cond.wait(0.2)
        if self.stopping:
            raise Abort()
        set_state(self.run_ws)

    def shutdown(self):
        with self.cond:
            self.stopping = True
            self.cond.notify_all()
        if getattr(self.drive, "live", False):
            self.drive.abort("DRIVE_ABORTED", "program shutdown")
        else:
            self.drive.stop()

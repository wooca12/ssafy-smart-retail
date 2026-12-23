"""Zone 0 only: port of the validated Jupyter pink-handle yaw alignment.
No new MQTT topics or error codes; all failures use existing PoseIncomplete/DriveFault.
"""
import time
from core.config import log
from hw.arm import PoseIncomplete
from hw.servo_bus import TICK_PER_DEG

B3 = "B3-1_0번_v2"
B4 = "B4_0번_v1"
HOLD_YAW = (B4, "B5_0번_v2", "B6-1_0번_v1")
RETURN_FRONT = "B6-2_0번_v3"
ZONE0_SEQUENCE = ("B2_0번_v1", B3) + HOLD_YAW + (RETURN_FRONT, "B6-3_B6-4_0번_v6")
HSV_LOW = (145, 55, 70)
HSV_HIGH = (179, 255, 255)
MIN_AREA = 170
X_MIN, X_MAX = 110, 118
STEP_DEG = 4.
SPEED = 180
TICK_TOL = 3
HOLD_TOL = int(2.0 * TICK_PER_DEG)
POSE_TOL = int(3*TICK_PER_DEG)
MAX_OFFSET = int(20*TICK_PER_DEG)
MAX_MOVES = 15
MAX_SECONDS = 120.
SETTLE = .15
FRAME_RETRY = 1.2
NO_PROGRESS_LIMIT = 3
MOVE_TIMEOUT = 2.5


class _Paused(Exception):
    pass


class AlignmentIncomplete(PoseIncomplete):
    def __init__(self, detail, servo_id=1):
        self.servo_id = servo_id
        self.detail = "B3-1 handle alignment: "+detail
        RuntimeError.__init__(self, self.detail)


def validate_sequence(steps):
    if tuple(steps) != ZONE0_SEQUENCE:
        raise AlignmentIncomplete("unexpected zone 0 scenario sequence")


def _select_pink_candidates(candidates):
    # candidate = (area, center_x, center_y, width, height)
    valid = sorted(
        (c for c in candidates
         if c[0] >= MIN_AREA and 15 <= c[2] <= 85
         and c[4] > 0 and 0.15 <= float(c[3])/c[4] <= 0.85),
        key=lambda c: c[0], reverse=True)
    if len(valid) > 1 and valid[0][0] >= 1.5 * valid[1][0]:
        return valid[:1]
    # Existing read_x requires exactly one candidate over 3 fresh frames.
    # Ambiguous similarly sized objects are never treated as a valid target.
    return valid


def candidate_centers(frame):
    import cv2
    import numpy as np
    if frame.shape != (224,224,3):
        raise AlignmentIncomplete("expected 224x224 BGR frame")
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv,np.array(HSV_LOW,np.uint8),np.array(HSV_HIGH,np.uint8))
    kernel = np.ones((3,3),np.uint8)
    mask = cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel)
    mask = cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel)
    contours = cv2.findContours(mask.copy(),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[-2]
    candidates = []
    for c in contours:
        area = cv2.contourArea(c)
        if area < 15:
            continue
        m = cv2.moments(c)
        if m["m00"]:
            _, _, w, h = cv2.boundingRect(c)
            candidates.append((round(area,2),round(m["m10"]/m["m00"],2),
                               round(m["m01"]/m["m00"],2),w,h))
    selected = _select_pink_candidates(candidates)
    from hw import live_view
    live_view.note("HSV",{"zone":0,"raw":candidates,"selected":selected,"format":"area,x,y,w,h"},mask)
    now = time.monotonic()
    if now - getattr(candidate_centers,"last_log",-1e9) >= 0.75:
        candidate_centers.last_log = now
        log("PINK FILTER area,x,y,w,h", "raw", sorted(candidates,reverse=True),
            "selected", selected)
    return [c[1] for c in selected]


def delta_for(x):
    return -STEP_DEG if x<X_MIN else STEP_DEG if x>X_MAX else 0.


def check_b3(arm):
    saved, _ = arm.pose(B3)
    actual = arm._read(range(1,6))
    for sid in (2,3,5):
        if abs(actual[sid]-saved[sid])>POSE_TOL:
            raise AlignmentIncomplete("B3-1 posture mismatch servo {} actual {} goal {}".format(
                sid,actual[sid],saved[sid]),sid)
    if abs(actual[1]-saved[1])>MAX_OFFSET:
        raise AlignmentIncomplete("yaw outside B3-1 +/-10 deg")
    return saved[1],actual


def read_x(drive, after, deadline, gate, detect=candidate_centers):
    xs = []
    limit = min(deadline,time.monotonic()+FRAME_RETRY)
    reason = "no stable pink candidate"
    while time.monotonic() < limit:
        if gate():
            xs = []
            after = time.monotonic()
        item = drive.arm_frame(after,limit,gate)
        if item is None:
            break
        stamp,frame = item
        after = stamp
        centers = detect(frame)
        if len(centers)!=1:
            xs = []
            reason = "pink candidates {}".format(len(centers))
            continue
        xs.append(centers[0])
        xs = xs[-3:]
        if len(xs)==3:
            if max(xs)-min(xs)<=4.:
                return sorted(xs)[1]
            reason = "unstable pink center"
    raise AlignmentIncomplete(reason)


def _wait(seconds, gate, drive, deadline):
    until = min(deadline,time.monotonic()+seconds)
    while time.monotonic()<until:
        if gate():
            return False
        drive.check_arm_camera()
        time.sleep(min(.025,max(0.,until-time.monotonic())))
    return True


def move_yaw(arm, drive, goal, gate, deadline):
    """Direct, bounded servo-1 movement; partial position is held and re-observed."""
    if gate():
        return
    drive.check_arm_camera()
    arm.bus.write_pos(1,goal)
    arm.target[1]=goal
    until = min(deadline,time.monotonic()+MOVE_TIMEOUT)
    settled=0
    try:
        while time.monotonic()<until:
            if gate():  # gate already held the measured pose during STOP
                return
            drive.check_arm_camera()
            current=arm._read((1,))[1]
            settled=settled+1 if abs(current-goal)<=TICK_TOL else 0
            if settled>=2:
                return
            time.sleep(.05)
        # Position may fall a few ticks short; retain the actual position and
        # allow vision to decide whether another correction is needed.
        arm.hold((1,))
        log("좌우보정 목표 미확정 · 실제 위치에서 재인식",goal)
    except Exception:
        arm._try_hold((1,))
        raise


def align(arm, drive, gate, detect=candidate_centers):
    drive.stop()
    gate()
    nominal,actual=check_b3(arm)
    deadline=[time.monotonic()+MAX_SECONDS]
    def active_gate():
        waited=gate()
        if waited:
            deadline[0]+=waited
            raise _Paused()
        return 0.
    moves=0
    no_progress=wrong_direction=0
    last_x=last_tick=None
    old_speed = arm.bus.read_speed(1)
    success=False
    try:
        arm.bus.write_speed(1,SPEED)
        after=time.monotonic()
        while True:
            try:
                active_gate()
                if time.monotonic()>=deadline[0]:
                    raise AlignmentIncomplete("30s time limit")
                x=read_x(drive,after,deadline[0],active_gate,detect)
                # If STOP overlapped the sample, active_gate raises _Paused.
                active_gate()
                current=arm._read((1,))[1]
                if abs(current-nominal)>MAX_OFFSET:
                    raise AlignmentIncomplete("yaw outside B3-1 +/-10 deg")
                delta=delta_for(x)
                log("좌우보정", "move",moves,"x",round(x,2),"yaw_tick",current,"delta_deg",delta)
                if not delta:
                    active_gate()
                    drive.check_arm_camera()
                    check_b3(arm)
                    # Stop any residual motion at the measured corrected angle.
                    arm.hold((1,))
                    held=arm.target[1]
                    if abs(held-nominal)>MAX_OFFSET or abs(held-current)>TICK_TOL:
                        raise AlignmentIncomplete("yaw changed during hold")
                    log("좌우보정 완료", "x",round(x,2), "yaw_tick",held)
                    success=True
                    return held
                if last_x is not None:
                    moved=current-last_tick
                    change=x-last_x
                    no_progress=no_progress+1 if moved==0 or abs(change)<.5 else 0
                    wrong_direction=wrong_direction+1 if moved*change>0 and abs(change)>2 else 0
                    if no_progress>=NO_PROGRESS_LIMIT:
                        raise AlignmentIncomplete("3 consecutive no-progress observations")
                    if wrong_direction>=2:
                        raise AlignmentIncomplete("2 consecutive unexpected directions")
                if moves>=MAX_MOVES:
                    raise AlignmentIncomplete("8 correction moves exceeded")
                goal=current+int(round(delta*TICK_PER_DEG))
                goal=min(nominal+MAX_OFFSET,max(nominal-MAX_OFFSET,goal))
                if not 0<=goal<=1023 or (goal-current)*delta<=0:
                    raise AlignmentIncomplete("yaw limit reached")
                last_x,last_tick=x,current
                moves+=1
                move_yaw(arm,drive,goal,active_gate,deadline[0])
                actual_tick=arm._read((1,))[1]
                if (actual_tick-current)*delta<0 or abs(actual_tick-nominal)>MAX_OFFSET:
                    raise AlignmentIncomplete("actual yaw direction or range invalid")
                _wait(SETTLE,active_gate,drive,deadline[0])
                after=time.monotonic()
            except _Paused:
                # The existing gate holds axes during STOP; discard all old X samples.
                check_b3(arm)
                after=time.monotonic()
                last_x=last_tick=None
                no_progress=wrong_direction=0
                log("좌우보정 RESUME · 새로운 영상으로 재인식")
    except Exception:
        arm._try_hold((1,))
        raise
    finally:
        # Do not change speed for later B4/B5/B6 or other zones.
        try:
            arm.bus.write_speed(1,old_speed)
        except Exception as restore_error:
            log("좌우보정 속도 복구 실패 — 현장 확인 필요", repr(restore_error))
            if success:
                raise


def require_corrected_yaw(arm, corrected):
    actual=arm._read((1,))[1]
    if abs(actual-corrected)>HOLD_TOL:
        raise AlignmentIncomplete("corrected yaw drift: {} vs {}".format(actual,corrected))

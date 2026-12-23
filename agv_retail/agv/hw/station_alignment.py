"""Real MQTT arm alignment for zones 1–4. Zone 0 remains unchanged."""
import time
from core.config import log
from hw.arm import PoseIncomplete
from hw.servo_bus import TICK_PER_DEG, TICK_CENTER
from hw import handle_alignment as h

# Same tested dispenser HSV, deadband and four-degree fixed correction.
SETTINGS = {
    1: ((5,100,80),(25,255,255),348,109,126),
    2: ((35,80,60),(85,255,255),348,109,126),
    3: ((125,70,60),(155,255,255),348,109,126),
    4: ((95,80,60),(124,255,255),292,110,116),
}
PICKUP = ("B12_4번_v1","c13_4번","c14_4번_v2","B15_4번_v2","B16_4번_v1","B17_4번_v1")
D_COMMON = ("B8_123번_v2","B9-1_123번_v4","B9-2_123번_v4",
            "B10-1_123번_v2","B10-2_123번_v2","B10-3_123번_v2")
D_TWO = ("B8_123번_v2","B9-1_2번_v1","B9-2_2번_v1",
         "B10-1_2번_v1","B10-2_123번_v2","B10-3_123번_v2")
STEP_DEG = 4.
MAX_MOVES = 15
MAX_SECONDS = 120.
FRAME_RETRY = 2.
TICK_TOL = 3
POSE_TOL = int(10*TICK_PER_DEG)
CAM_TOL = int(3*TICK_PER_DEG)
# Notebook's yaw bounds (±105 degrees), not a new offset bound.
YAW_LOW = int(round(TICK_CENTER-105*TICK_PER_DEG))
YAW_HIGH = int(round(TICK_CENTER+105*TICK_PER_DEG))
ZONE2_YAW = int(round(TICK_CENTER+90*TICK_PER_DEG))

class StationAlignmentIncomplete(PoseIncomplete):
    def __init__(self, zone, detail, servo_id=1):
        self.servo_id = servo_id
        self.detail = "zone {} HSV alignment: {}".format(zone,detail)
        RuntimeError.__init__(self,self.detail)

def expected(zone):
    return PICKUP if zone==4 else D_TWO if zone==2 else D_COMMON

def verify_sequence(arm,zone,cmd,steps):
    full=expected(zone)
    if tuple(arm.scenario(zone))!=full:
        raise StationAlignmentIncomplete(zone,"unexpected saved scenario")
    planned=full if zone==4 else full[:3] if cmd=="PREPARE_RECEIVE" else full[3:]
    if tuple(steps)!=planned:
        raise StationAlignmentIncomplete(zone,"unexpected command step sequence")
    if zone==4:
        yaw=[arm.pose(alias)[0][1] for alias in full]
        if len(set(yaw[:4]))!=1 or yaw[4]==yaw[0] or yaw[4]!=yaw[5]:
            raise StationAlignmentIncomplete(zone,"saved B12–B17 yaw changed; inspect poses")

def delta_for(zone,x):
    _,_,_,lo,hi=SETTINGS[zone]
    return -STEP_DEG if x<lo else STEP_DEG if x>hi else 0.

def check_yaw(zone,tick):
    if not (max(0,YAW_LOW)<=tick<=min(1023,YAW_HIGH)):
        raise StationAlignmentIncomplete(zone,"servo 1 travel limit; tick {}".format(tick))

def detect_centers(zone,frame):
    import cv2
    import numpy as np
    from hw import live_view
    if frame.shape!=(224,224,3):
        raise StationAlignmentIncomplete(zone,"expected 224x224 BGR frame")
    low,high,area,_,_=SETTINGS[zone]
    hsv=cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
    kernel=np.ones((3,3),np.uint8)
    def candidates(lo,hi):
        mask=cv2.inRange(hsv,np.array(lo,np.uint8),np.array(hi,np.uint8))
        mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,kernel)
        mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,kernel)
        found=[]
        for c in cv2.findContours(mask.copy(),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[-2]:
            a=cv2.contourArea(c)
            if a<15: continue
            m=cv2.moments(c)
            if m["m00"]:
                _,_,w,h=cv2.boundingRect(c)
                found.append((round(a,2),round(m["m10"]/m["m00"],2),
                              round(m["m01"]/m["m00"],2),w,h))
        return mask,found
    mask,raw=candidates(low,high)
    chosen=[c for c in raw if c[0]>=area]
    mode="normal"
    if zone==3 and not chosen:
        # Conservative secondary purple range and size for a single rectangular target.
        mask2,raw2=candidates((120,70,60),(160,255,255))
        plausible=[c for c in raw2 if c[0]>=240 and 20<=c[2]<=100
                   and c[4]>0 and .45<=float(c[3])/c[4]<=1.5
                   and c[0]>=.60*c[3]*c[4]]
        # Do not accept a smaller candidate if another large color region is present.
        if len(plausible)==1 and len([c for c in raw2 if c[0]>=240])==1:
            mask,raw,chosen=mask2,raw2,plausible
            mode="purple-fallback"
        elif len([c for c in raw2 if c[0]>=240])>1:
            mask,raw=mask2,raw2
            chosen=[c for c in raw2 if c[0]>=240]  # ambiguous: existing read_x refuses
            mode="ambiguous"
        else:
            mask,raw=mask2,raw2
            mode="purple-fallback-none"
    details={"zone":zone,"mode":mode,"raw":raw,"selected":chosen,"format":"area,x,y,w,h"}
    live_view.note("HSV",details,mask)
    now=time.monotonic()
    if now-getattr(detect_centers,"last_log",-1e9)>=.75:
        detect_centers.last_log=now
        log("HSV CANDIDATES",details)
    return [c[1] for c in chosen]


def read_x(zone,drive,after,deadline,gate,detect):
    xs=[]
    limit=min(deadline,time.monotonic()+FRAME_RETRY)
    reason="no fresh stable marker"
    while time.monotonic()<limit:
        gate()
        item=drive.arm_frame(after,limit,gate)
        if item is None:break
        stamp,frame=item
        if stamp<=after:continue
        after=stamp
        centers=detect(zone,frame)
        if len(centers)!=1:
            xs=[]
            reason="marker candidates {}".format(len(centers))
            continue
        xs.append(centers[0])
        xs=xs[-3:]
        if len(xs)==3:
            if max(xs)-min(xs)<=4:
                return sorted(xs)[1]
            reason="unstable center"
    raise StationAlignmentIncomplete(zone,reason)

def check_posture(arm,zone,alias):
    goal,_=arm.pose(alias)
    actual=arm._read(range(1,6))
    for sid in (2,3,5):
        tol=CAM_TOL if sid==5 else POSE_TOL
        if abs(actual[sid]-goal[sid])>tol:
            raise StationAlignmentIncomplete(zone,"{} posture mismatch servo {} target {} actual {}".format(
                alias,sid,goal[sid],actual[sid]),sid)
    check_yaw(zone,actual[1])
    return actual

def align(arm,drive,gate,zone,alias,detect=detect_centers):
    drive.stop()
    gate()
    check_posture(arm,zone,alias)
    deadline=[time.monotonic()+MAX_SECONDS]
    def active_gate():
        waited=gate()
        if waited:
            deadline[0]+=waited
            raise h._Paused()
        return 0.
    moved=0
    search_origin=arm._read((1,))[1]
    search_offsets=(4,8,4,0,-4,-8)
    search_index=0
    no_progress=wrong_direction=0
    last_x=last_tick=None
    old_speed=arm.bus.read_speed(1)
    success=False
    try:
        arm.bus.write_speed(1,h.SPEED)
        after=time.monotonic()
        while True:
            try:
                active_gate()
                if time.monotonic()>=deadline[0]:
                    raise StationAlignmentIncomplete(zone,"120s time limit")
                try:
                    x=read_x(zone,drive,after,deadline[0],active_gate,detect)
                except StationAlignmentIncomplete as exc:
                    # Only search for the purple marker when zero candidates were found.
                    # No chassis movement, no blind picking, same 4-degree motor steps.
                    if (zone!=3 or last_x is not None or not exc.detail.endswith("marker candidates 0")
                            or search_index>=len(search_offsets) or moved>=MAX_MOVES):
                        raise
                    check_posture(arm,zone,alias)
                    current=arm._read((1,))[1]
                    goal=search_origin+int(round(search_offsets[search_index]*TICK_PER_DEG))
                    search_index+=1
                    check_yaw(zone,goal)
                    # Never issue a larger jump if previous motion did not settle.
                    if abs(goal-current)>int(round(4*TICK_PER_DEG))+TICK_TOL:
                        raise StationAlignmentIncomplete(zone,"purple search pose did not settle")
                    moved+=1
                    log("HSV PURPLE SEARCH",search_index,"yaw_tick",current,"target",goal)
                    h.move_yaw(arm,drive,goal,active_gate,deadline[0])
                    check_posture(arm,zone,alias)
                    h._wait(h.SETTLE,active_gate,drive,deadline[0])
                    after=time.monotonic()
                    continue
                active_gate()
                current=arm._read((1,))[1]
                check_yaw(zone,current)
                delta=delta_for(zone,x)
                log("HSV 좌우보정", "zone",zone,"move",moved,"x",x,"yaw_tick",current,"delta_deg",delta)
                if delta==0:
                    active_gate()
                    drive.check_arm_camera()
                    check_posture(arm,zone,alias)
                    arm.hold((1,))
                    held=arm.target[1]
                    check_yaw(zone,held)
                    if abs(held-current)>TICK_TOL:
                        raise StationAlignmentIncomplete(zone,"yaw changed during hold")
                    success=True
                    log("HSV 좌우보정 완료", "zone",zone,"x",x,"yaw_tick",held)
                    return held
                if last_tick is not None:
                    dt=current-last_tick
                    dp=x-last_x
                    no_progress=no_progress+1 if dt==0 or abs(dp)<.5 else 0
                    wrong_direction=wrong_direction+1 if dt*dp>0 and abs(dp)>2 else 0
                    if no_progress>=3:
                        raise StationAlignmentIncomplete(zone,"3 consecutive no-progress observations")
                    if wrong_direction>=2:
                        raise StationAlignmentIncomplete(zone,"2 consecutive unexpected directions")
                if moved>=MAX_MOVES:
                    raise StationAlignmentIncomplete(zone,"15 correction moves exceeded")
                goal=current+int(round(delta*TICK_PER_DEG))
                check_yaw(zone,goal)
                last_x,last_tick=x,current
                moved+=1
                # Same bounded direct servo movement/re-observation as existing zone 0 adapter.
                h.move_yaw(arm,drive,goal,active_gate,deadline[0])
                actual=arm._read((1,))[1]
                if (actual-current)*delta<0:
                    raise StationAlignmentIncomplete(zone,"actual yaw direction invalid")
                check_yaw(zone,actual)
                h._wait(h.SETTLE,active_gate,drive,deadline[0])
                after=time.monotonic()
            except h._Paused:
                check_posture(arm,zone,alias)
                after=time.monotonic()
                last_x=last_tick=None
                no_progress=wrong_direction=0
                log("HSV 좌우보정 RESUME · 새 영상",zone)
    except Exception:
        arm._try_hold((1,))
        raise
    finally:
        try:
            arm.bus.write_speed(1,old_speed)
        except Exception as exc:
            log("좌우보정 속도 복구 실패",repr(exc))
            if success:raise

def execute(ex,c,steps,zone):
    """Preserve corrected yaw across separate MQTT PREPARE/FINISH commands."""
    arm=ex.arm
    verify_sequence(arm,zone,c.name,steps)
    def move(alias, yaw=None, tight=None):
        ex.guarded(lambda:arm.move_to(alias,ex.gate,yaw_override=yaw,tolerances=tight))
    def hold_move(alias,corrected):
        def action():
            ex.gate()
            actual=arm._read((1,))[1]
            if abs(actual-corrected)>h.HOLD_TOL:
                raise StationAlignmentIncomplete(zone,"corrected yaw drift before "+alias)
            arm.move_to(alias,ex.gate,yaw_override=corrected,tolerances={1:h.HOLD_TOL})
            if abs(arm._read((1,))[1]-corrected)>h.HOLD_TOL:
                raise StationAlignmentIncomplete(zone,"corrected yaw drift after "+alias)
        ex.guarded(action)
    def align_at(alias):
        return ex.guarded(lambda:align(arm,ex.drive,ex.gate,zone,alias))
    if c.name=="PREPARE_RECEIVE":
        ex._station_alignment=None
        move(steps[0])
        move(steps[1],ZONE2_YAW if zone==2 else None,{5:CAM_TOL})
        corrected=align_at(steps[1])
        hold_move(steps[2],corrected)
        ex._station_alignment=(c.order_id,zone,corrected)
    elif c.name=="FINISH_RECEIVE":
        saved=getattr(ex,"_station_alignment",None)
        if saved is None or saved[:2]!=(c.order_id,zone):
            raise StationAlignmentIncomplete(zone,"PREPARE_RECEIVE corrected yaw missing")
        hold_move(steps[0],saved[2])
        move(steps[1])
        ex._station_alignment=None
        move(steps[2])
    elif c.name=="PLACE_BASKET":
        ex._station_alignment=None
        move(steps[0],None,{5:CAM_TOL})
        corrected=align_at(steps[0])
        for alias in steps[1:4]:
            hold_move(alias,corrected)
        for alias in steps[4:]:
            move(alias)
    else:
        raise StationAlignmentIncomplete(zone,"unexpected arm command")

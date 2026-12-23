"""Offline: real Arm + Executor, fake camera and bus, recorded MQTT events."""
import sys, types, unittest, threading, time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hw import handle_alignment as h
from hw.arm import Arm
from hw.drive import DriveFault, JetankDrive
from core.state import S,set_state

mqtt=types.ModuleType("core.mqtt_io")
mqtt.messages=[]
mqtt.mq={"connected":True}
mqtt.event=lambda *a,**k:mqtt.messages.append(("event",a,k))
mqtt.error=lambda *a,**k:mqtt.messages.append(("error",a,k))
sys.modules["core.mqtt_io"]=mqtt
from core.executor import Executor,Cmd,Abort

class Clock:
    def __init__(self): self.t=0.
    def monotonic(self): return self.t
    def sleep(self,dt): self.t+=max(dt,.00001)

class Bus:
    def __init__(self):
        self.pos={i:512 for i in range(1,6)}
        self.speed=100
        self.writes=[]
        self.speeds=[]
        self.jam=False
    def read_pos(self,sid): return self.pos[sid]
    def write_pos(self,sid,tick):
        self.writes.append((sid,tick))
        if not (self.jam and sid==1): self.pos[sid]=tick
    def read_speed(self,sid): return self.speed
    def write_speed(self,sid,speed):
        assert sid==1
        self.speed=speed
        self.speeds.append(speed)

class Drive:
    live=True
    def __init__(self,clock,bus):
        self.clock,self.bus=clock,bus
        self.invalid=False
        self.stale=False
        self.stopped=False
        self.frames=0
    def stop(self): self.stopped=True
    def check_arm_camera(self):
        assert self.stopped
        if self.stale: raise DriveFault("CAMERA_TIMEOUT","test")
    def arm_frame(self,after,deadline,gate):
        gate()
        self.check_arm_camera()
        self.clock.t=max(self.clock.t,after)+.04
        self.frames+=1
        if self.clock.t>=deadline: return None
        # Nominal yaw = 913; 4deg ≈19 ticks. Two moves: x=94,104,114.
        return self.clock.t, ([] if self.invalid else [94+(913-self.bus.pos[1])*(10/19.)])
    def _check_reference(self): pass

class Tests(unittest.TestCase):
    def setUp(self):
        self.clock=Clock(); self.bus=Bus(); self.arm=Arm(self.bus)
        self.drive=Drive(self.clock,self.bus)
        for module in ("hw.arm","hw.handle_alignment","core.executor"):
            p=patch(module+".time",self.clock); p.start(); self.addCleanup(p.stop)
        # Replace camera pixel detection only; exercise real alignment loop.
        original=h.align
        p=patch.object(h,"align",lambda arm,drive,gate:original(arm,drive,gate,detect=lambda frame:frame))
        p.start();self.addCleanup(p.stop)
        mqtt.messages[:]=[]
        set_state("IDLE",publish=False,zone=0,holding=False,cmd_id=None,order_id=None,step_no=None)
        self.ex=Executor(self.drive,self.arm,full_order=True)
        self.ex.order_phase="PICK";self.ex.full_order_id="TEST"
        self.cmd=Cmd(10001,"PICK_BASKET",order_id="TEST",step_no=2)
        self.calls=[]
        original_move=self.arm.move_to
        def log_move(alias,gate,**kw):
            self.calls.append((alias,kw.get("yaw_override")))
            return original_move(alias,gate,**kw)
        self.arm.move_to=log_move
    def run_pick(self): self.ex._run(self.cmd)
    def events(self,name): return [m for m in mqtt.messages if m[0]=="event" and m[1][1]==name]
    def test_correct_twice_and_keep_yaw(self):
        self.run_pick()
        self.assertEqual([a for a,_ in self.calls],list(h.ZONE0_SEQUENCE))
        self.assertEqual([yaw for _,yaw in self.calls[2:5]],[875]*3)
        self.assertEqual([yaw for _,yaw in self.calls[5:]],[None,None])
        self.assertEqual(self.bus.speeds,[180,100])
        self.assertTrue(S["holding"])
        self.assertEqual(len(self.events("CMD_DONE")),1)
        self.assertEqual(self.events("CMD_DONE")[0][2]["servo_err"],[0.]*5)
        self.assertEqual(self.arm.pose(h.B4)[0][1],913) # cached JSON unchanged
    def test_no_handle_blocks_b4(self):
        self.drive.invalid=True
        self.run_pick()
        self.assertEqual([a for a,_ in self.calls],list(h.ZONE0_SEQUENCE[:2]))
        self.assertEqual(self.bus.speed,100)
        self.assertFalse(S["holding"])
        self.assertEqual(S["work_state"],"FAULT")
        self.assertTrue(any(m[0]=="error" and m[1][0]=="POSE_INCOMPLETE" for m in mqtt.messages))
        self.assertEqual(len(self.events("CMD_FAILED")),1)
        self.assertFalse(self.events("CMD_DONE"))
    def test_camera_failure_blocks_b4(self):
        self.drive.stale=True
        self.run_pick()
        self.assertEqual(len(self.calls),2)
        self.assertTrue(any(m[0]=="error" and m[1][0]=="CAMERA_TIMEOUT" for m in mqtt.messages))
        self.assertFalse(S["holding"])
        self.assertFalse(self.events("CMD_DONE"))
        self.assertEqual(self.bus.speed,100)
    def test_pause_discards_samples_and_continues(self):
        self.arm.move_to(h.B3,lambda:0)
        count=[0]
        def gate():
            if self.drive.frames==1 and not count[0]:
                count[0]+=1
                self.clock.sleep(10)
                self.arm.hold()
                return 10.
            return 0.
        result=h.align(self.arm,self.drive,gate)
        self.assertEqual(result,875)
        self.assertEqual(count[0],1)
        self.assertEqual(self.bus.speed,100)
    def test_servo_jam_fails_closed(self):
        self.arm.move_to(h.B3,lambda:0)
        self.bus.jam=True
        with self.assertRaises(h.AlignmentIncomplete):
            h.align(self.arm,self.drive,lambda:0)
        self.assertEqual(self.bus.speed,100)
    def test_abort_propagates(self):
        self.arm.move_to(h.B3,lambda:0)
        def gate():
            if self.drive.frames>=3:
                raise Abort()
            return 0.
        with self.assertRaises(Abort):
            h.align(self.arm,self.drive,gate)
        self.assertEqual(self.bus.speed,100)
    def test_already_aligned(self):
        self.arm.move_to(h.B3,lambda:0)
        self.bus.pos[1]=875
        before=len(self.bus.writes)
        self.assertEqual(h.align(self.arm,self.drive,lambda:0),875)
        self.assertEqual(self.bus.writes[before:],[(1,875)])
    def test_shared_camera_does_not_consume_drive_cursor(self):
        d=JetankDrive.__new__(JetankDrive)
        d.lock=threading.RLock()
        d.closed=threading.Event()
        d.connected=lambda:True
        d.fault=None
        d.camera=None
        d.active=False
        d.last_output=(0.,0.)
        d.used=7
        d.frame_event=threading.Event()
        stamp=time.monotonic()
        d.latest=(8,stamp,"raw-frame")
        self.assertEqual(d.arm_frame(stamp-.01,stamp+.5,lambda:0),(stamp,"raw-frame"))
        self.assertEqual(d.used,7)
        d.active=True
        with self.assertRaises(DriveFault):
            d.arm_frame(stamp-.01,stamp+.5,lambda:0)

    def test_wrong_direction_and_range(self):
        self.assertEqual(h.delta_for(100),-4.)
        self.assertEqual(h.delta_for(114),0.)
        self.assertEqual(h.delta_for(123),4.)
        self.arm.move_to(h.B3,lambda:0)
        self.bus.pos[1]=913+h.MAX_OFFSET
        with self.assertRaises(h.AlignmentIncomplete):
            h.align(self.arm,self.drive,lambda:0)

if __name__=="__main__":
    unittest.main(verbosity=2)

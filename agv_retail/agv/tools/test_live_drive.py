# -*- coding: utf-8 -*-
"""Offline fake camera and motors; no CUDA, no MQTT, no movement."""
import json, sys, tempfile, threading, time, types, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
cv = types.ModuleType("cv2")
cv.COLOR_BGR2GRAY = 1
cv.cvtColor = lambda bgr, code: bgr[:,:,0]
cv.contourArea = lambda quad: 1000
sys.modules["cv2"] = cv
from hw.drive import JetankDrive, DriveFault
from hw.road_logic import steering

class Bus:
    def __init__(self, offset=0):
        self.offset = offset
    def read_pos(self, sid):
        return {1:501+self.offset, 5:318}.get(sid,512)
class Motor:
    value = 0.
class Wheels:
    def __init__(self):
        self.left_motor, self.right_motor = Motor(), Motor()
    def stop(self):
        self.left_motor.value = self.right_motor.value = 0.
class Camera:
    def __init__(self):
        self.done = threading.Event()
        self.value = 1
        self.cb = None
    def observe(self, cb, names):
        self.cb = cb
        def run():
            while not self.done.wait(.025):
                cb({"new":np.full((224,224,3), self.value, dtype=np.uint8)})
        self.t = threading.Thread(target=run, daemon=True)
        self.t.start()
    def unobserve(self, cb, names):
        self.done.set()
    def stop(self):
        self.done.set()
        self.t.join(.3)

def detect(gray):
    val = int(gray[0,0])
    if val == 1:
        return [], None, []
    sid = val - 2
    y = 140 if sid in (1,2) else 100
    return [np.array([[[0,y-5],[10,y-5],[10,y+5],[0,y+5]]], dtype=np.float32)], np.array([[sid]]), []

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        road = Path(self.tmp.name)
        (road/"aruco-stop-versions").mkdir()
        (road/"aruco-stop-versions/v001.json").write_text(json.dumps({"positions":{str(i):.6 for i in range(6)}}))
        (road/"camera-reference-pose.json").write_text("[501,318]")
        self.road = road
        self.w = Wheels()
        self.c = Camera()
        self.online = True
    def make(self, bus=None):
        d = JetankDrive(bus or Bus(), self.road, connected=lambda:self.online,
                      camera=self.c,wheels=self.w,predictor=lambda bgr:(0.,.3),detector=detect)
        self.addCleanup(d.close)
        return d
    def test_steering_bounds(self):
        self.assertEqual(steering(0.,0.3),(.15,.15))
        for x in (-1.,1.):
            l,r=steering(x,1.)
            self.assertTrue(0 <= l <= .30 and 0 <= r <= .30)
    def test_target_only_and_two_confirmations(self):
        d=self.make()
        self.assertEqual(self.w.left_motor.value,0.)
        d.start(5,1)
        self.c.value=4 # ID 2, not target
        time.sleep(.06)
        self.assertFalse(d.step()[0]);self.assertFalse(d.step()[0])
        self.c.value=3 # ID 1
        time.sleep(.06)
        self.assertFalse(d.step()[0])
        self.assertTrue(d.step()[0])
        self.assertEqual(self.w.left_motor.value,0.)
    def test_watchdog_stops(self):
        d=self.make();d.start(5,1);d.step()
        self.assertGreater(self.w.left_motor.value,0.)
        with d.lock:d.output_at=time.monotonic()-2
        time.sleep(.10)
        self.assertEqual(self.w.left_motor.value,0.)
        with self.assertRaises(DriveFault):d.step()
    def test_operator_abort_no_resume(self):
        d=self.make();d.start(5,1);d.step()
        d.abort()
        self.assertEqual(self.w.right_motor.value,0.)
        with self.assertRaises(DriveFault):d.step()
    def test_link_loss_stops(self):
        d=self.make();d.start(5,1);d.step()
        self.online=False
        time.sleep(.10)
        self.assertEqual(self.w.left_motor.value,0.)
        with self.assertRaises(DriveFault):d.step()
    def test_reference_mismatch(self):
        with self.assertRaises(DriveFault):self.make(Bus(offset=30))
        self.assertEqual(self.w.left_motor.value,0.)

if __name__ == "__main__":
    unittest.main(verbosity=2)

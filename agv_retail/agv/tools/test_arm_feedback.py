# -*- coding: utf-8 -*-
"""Offline tests only; no MQTT broker, no physical hardware."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hw.arm import Arm, PoseIncomplete, VERIFY_IDS
from hw.servo_bus import ServoFault

class Clock:
    def __init__(self):
        self.t = 0.
    def monotonic(self):
        return self.t
    def sleep(self, sec):
        self.t += sec

class Bus:
    def __init__(self, jam=(), recover=False):
        self.pos = {i:512 for i in range(1,6)}
        self.jam = set(jam)
        self.writes = []
        self.recover = recover
        self.fault = None
    def write_pos(self, sid, tick):
        self.writes.append((sid, tick))
        if self.fault == sid:
            raise ServoFault("SERVO_OVERLOAD", sid)
        if sid in self.jam:
            if self.recover and tick == self.pos[sid]:
                self.jam.remove(sid)
            return
        self.pos[sid] = tick
    def read_pos(self, sid):
        return self.pos[sid]

class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.p = patch("hw.arm.time", self.clock)
        self.p.start()
        self.addCleanup(self.p.stop)
        self.goal = {i:600 for i in range(1,6)}
    def arm(self, bus):
        arm = Arm(bus)
        arm.pose = lambda alias: (dict(self.goal), 100)
        return arm
    def test_success_and_final_errors(self):
        arm = self.arm(Bus())
        arm.move_to("test", lambda:0)
        self.assertEqual(arm.servo_err(), [0.]*5)
    def test_retry_only_missing_axis(self):
        bus = Bus(jam=(2,), recover=True)
        arm = self.arm(bus)
        arm.move_to("test", lambda:0)
        self.assertEqual(bus.pos[2], 600)
        # Each other axis sent target once; only #2 sent final goal twice.
        self.assertEqual(bus.writes.count((2,600)), 2)
        for sid in (1,3,4,5):
            self.assertEqual(bus.writes.count((sid,600)), 1)
    def test_stall_fails_no_false_success(self):
        bus = Bus(jam=(3,))
        arm = self.arm(bus)
        with self.assertRaises(PoseIncomplete) as ctx:
            arm.move_to("test", lambda:0)
        self.assertEqual(ctx.exception.servo_id, 3)
        self.assertEqual(bus.writes.count((3,600)), 4)
        self.assertIsNone(arm.last_goal)
    def test_gripper_contact_not_retried(self):
        bus = Bus(jam=(4,))
        arm = self.arm(bus)
        arm.move_to("test", lambda:0)
        self.assertEqual(bus.writes.count((4,600)), 1)
        self.assertNotEqual(arm.servo_err()[3], 0.)
    def test_overload_not_automatically_retried(self):
        bus = Bus()
        bus.fault = 4
        arm = self.arm(bus)
        with self.assertRaises(ServoFault):
            arm.move_to("test", lambda:0)
        self.assertEqual(len([w for w in bus.writes if w[0]==4]), 1)
    def test_final_drift_rejected(self):
        bus = Bus()
        arm = self.arm(bus)
        arm.move_to("test", lambda:0)
        bus.pos[5] = 500
        with self.assertRaises(PoseIncomplete):
            arm.servo_err()
    def test_all_saved_poses(self):
        # Team scenario aliases resolved and verified in the fake bus.
        arm = Arm(Bus())
        for zone in range(5):
            for alias in arm.scenario(zone):
                arm.move_to(alias, lambda:0)
                self.assertTrue(all(abs(arm.servo_err()[sid-1]) <= 10 for sid in VERIFY_IDS))
    def test_gate_abort_holds_axes_and_propagates(self):
        bus=Bus()
        arm=self.arm(bus)
        count=[0]
        def gate():
            count[0]+=1
            if count[0]>4:
                raise InterruptedError("test stop")
            return 0
        with self.assertRaises(InterruptedError):
            arm.move_to("test",gate)
        self.assertIsNone(arm.last_goal)
        self.assertTrue(all(bus.pos[sid]<600 for sid in VERIFY_IDS))

if __name__ == "__main__":
    unittest.main(verbosity=2)

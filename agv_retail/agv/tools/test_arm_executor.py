# -*- coding: utf-8 -*-
"""Real executor with recorded MQTT events (no broker or physical hardware)."""
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hw.arm import Arm, PoseIncomplete
from hw.drive import SimDrive
from hw.servo_bus import SimBus
from core.state import S, set_state

mqtt = types.ModuleType("core.mqtt_io")
mqtt.messages = []
mqtt.event = lambda *a, **k: mqtt.messages.append(("event", a, k))
mqtt.error = lambda *a, **k: mqtt.messages.append(("error", a, k))
sys.modules["core.mqtt_io"] = mqtt
from core.executor import Executor, Cmd

class ExecutorTest(unittest.TestCase):
    def setUp(self):
        mqtt.messages.clear()
        set_state("IDLE", publish=False, zone=0, holding=False, cmd_id=None, order_id=None, step_no=None)
        self.arm = Arm(SimBus())
        self.ex = Executor(SimDrive(), self.arm)
        self.cmd = Cmd(9991, "PICK_BASKET", order_id="TEST", step_no=2)

    def test_failed_pose_emits_error_and_blocks_next_steps(self):
        calls = []
        def fail(alias, gate):
            calls.append(alias)
            raise PoseIncomplete(alias, {2:600}, {2:500}, [2])
        self.arm.move_to = fail
        self.ex._run(self.cmd)
        self.assertEqual(len(calls), 1)
        self.assertEqual(S["work_state"], "FAULT")
        self.assertFalse(S["holding"])
        self.assertFalse(self.ex.accept(Cmd(9992, "GOTO", 1)))
        self.assertFalse(self.ex.resume_cmd(lambda:None))
        self.assertTrue(any(m[0]=="error" and m[1][0]=="POSE_INCOMPLETE" for m in mqtt.messages))
        self.assertTrue(any(m[0]=="event" and m[1][1]=="CMD_FAILED" for m in mqtt.messages))
        self.assertFalse(any(m[0]=="event" and m[1][1]=="CMD_DONE" for m in mqtt.messages))

    def test_success_keeps_mqtt_shape(self):
        self.arm.move_to = lambda *a: None
        self.arm.servo_err = lambda: [0.]*5
        with patch("core.executor.time.sleep", lambda x:None):
            self.ex._run(self.cmd)
        self.assertEqual(S["work_state"], "IDLE")
        self.assertTrue(S["holding"])
        done = [m for m in mqtt.messages if m[0]=="event" and m[1][1]=="CMD_DONE"]
        self.assertEqual(done[0][2]["servo_err"], [0.]*5)

if __name__ == "__main__":
    unittest.main(verbosity=2)

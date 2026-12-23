"""팔 동작 — data/poses 의 자세 JSON 을 순서대로 실행(시나리오). 노트북 자세 파일을 그대로 사용.
자세마다 speed_ticks_per_s 로 서보를 조금씩 움직이고, 중간에 gate() 로 STOP·오류 정지를 받는다."""
import json, math, os, time

from core.config import POSE_DIR, SCEN_DIR, RECEIVE_PREPARE_STEPS, SCENARIO, log
from hw.servo_bus import ticks_to_deg, TICK_PER_DEG, ServoFault

DT = 0.05
POSE_TOL_DEG = 10.0               # 기존 1218-4 노트북
GRIPPER_ID = 4                   # 물체 접촉 시 목표각 미도달 가능: 강제 재시도 금지
VERIFY_IDS = (1, 2, 3, 5)
MAX_ATTEMPTS = 4                 # 최초 1회 + 최대 3회
STALL_SECONDS = 3.0
SETTLED_READS = 2


class PoseIncomplete(RuntimeError):
    def __init__(self, alias, goal, actual, pending):
        self.servo_id = max(pending, key=lambda sid: abs(goal[sid] - actual[sid]))
        self.detail = "{}: ".format(alias) + "; ".join(
            "servo={} target={} actual={} error_deg={:+.1f}".format(
                sid, goal[sid], actual[sid], ticks_to_deg(actual[sid]) - ticks_to_deg(goal[sid]))
            for sid in pending)
        super().__init__(self.detail)


class Arm(object):
    def __init__(self, bus):
        self.bus = bus
        self.target = {}               # 마지막으로 명령한 서보 위치(ticks)
        self.poses = {}
        self.last_goal = None
        self.last_alias = None
        self.speed_x = 1.0             # 시험용 배속 (실장비는 1)

    # ---- 자세 파일 ----
    def pose(self, alias):
        if alias not in self.poses:
            with open(os.path.join(POSE_DIR, alias + ".json"), encoding="utf-8") as f:
                d = json.load(f)
            self.poses[alias] = ({int(k): v["position_ticks"] for k, v in d["servos"].items()},
                                 float(d.get("settings", {}).get("speed_ticks_per_s", 100)))
        return self.poses[alias]

    def scenario(self, station):
        with open(os.path.join(SCEN_DIR, SCENARIO[station] + ".json"), encoding="utf-8") as f:
            return json.load(f)["steps"]

    def steps_for(self, cmd, zone):
        """명령 → 자세 이름 목록 (명세 2장 '영역별 내부 동작')"""
        if cmd == "PICK_BASKET":
            return self.scenario(0)
        if cmd == "PLACE_BASKET":
            return self.scenario(4)
        steps = self.scenario(zone)               # 1·2·3번 영역 (2번은 전용 자세)
        n = RECEIVE_PREPARE_STEPS
        return steps[:n] if cmd == "PREPARE_RECEIVE" else steps[n:]

    # ---- 실행 ----
    def _read(self, ids):
        actual = {}
        for sid in ids:
            tick = self.bus.read_pos(sid)
            if type(tick) is not int or not 0 <= tick <= 1023:
                raise ServoFault("SERVO_COMM_FAIL", sid, "invalid position: {}".format(tick))
            actual[sid] = tick
        return actual

    def _pending(self, actual, goal, tolerances=None):
        tol = int(POSE_TOL_DEG * TICK_PER_DEG)
        return [sid for sid in VERIFY_IDS if abs(actual[sid] - goal[sid]) > (tolerances or {}).get(sid, tol)]

    def hold(self, ids=range(1, 6)):
        """Read actual position, then hold. Never resend the unconfirmed goal."""
        actual = self._read(ids)
        for sid, tick in actual.items():
            self.bus.write_pos(sid, tick)
            self.target[sid] = tick

    def _try_hold(self, ids):
        # Attempt each axis independently; log any failure instead of masking the original error.
        for sid in ids:
            try:
                self.hold((sid,))
            except Exception as exc:
                log("현재 위치 유지 실패 — 물리 정지 확인 필요", sid, repr(exc))

    def _ramp(self, commands, speed, gate):
        # Preserve the team's incremental target approach; resync from measured positions.
        cur = self._read(commands)
        self.target.update(cur)
        step = max(1, int(speed * self.speed_x * DT))
        while True:
            waited = gate()
            if waited:
                cur = self._read(commands)
                self.target.update(cur)
            done = True
            for sid, goal in commands.items():
                delta = goal - cur[sid]
                nxt = goal if abs(delta) <= step else cur[sid] + (step if delta > 0 else -step)
                if nxt != cur[sid]:
                    self.bus.write_pos(sid, nxt)
                    cur[sid] = nxt
                    self.target[sid] = nxt
                if nxt != goal:
                    done = False
            if done:
                return
            time.sleep(DT)

    def _verify(self, goal, gate, alias, attempt, tolerances=None):
        started = time.monotonic()
        actual = self._read(range(1, 6))
        best = {sid: abs(actual[sid] - goal[sid]) for sid in VERIFY_IDS}
        progressed = dict.fromkeys(VERIFY_IDS, started)
        deadline = started + min(35.0, 6.0 + max(best.values()) / 12.0)
        settled = 0
        while True:
            waited = gate()
            if waited:
                deadline += waited
                # Pause held the current position. Reissue only unconfirmed axes on next attempt.
                return self._read(range(1, 6)), False
            actual = self._read(range(1, 6))
            now = time.monotonic()
            pending = self._pending(actual, goal, tolerances)
            for sid in VERIFY_IDS:
                err = abs(actual[sid] - goal[sid])
                if err < best[sid] or sid not in pending:
                    best[sid], progressed[sid] = min(best[sid], err), now
            settled = settled + 1 if not pending else 0
            if settled >= SETTLED_READS:
                log("자세 도달 확인", alias, "attempt", attempt, "actual", actual)
                return actual, True
            if pending and (now >= deadline or any(now - progressed[sid] >= STALL_SECONDS for sid in pending)):
                return actual, False
            time.sleep(DT)

    def move_to(self, alias, gate, yaw_override=None, tolerances=None):
        saved_goal, speed = self.pose(alias)
        goal = dict(saved_goal)
        if yaw_override is not None:
            goal[1] = yaw_override
        if set(goal) != set(range(1, 6)) or any(type(v) is not int or not 0 <= v <= 1023 for v in goal.values()):
            raise ValueError("잘못된 자세 값: " + alias)
        if not (math.isfinite(speed) and speed > 0 and math.isfinite(self.speed_x) and self.speed_x > 0):
            raise ValueError("잘못된 속도")
        self.last_goal = None
        log("자세", alias)
        try:
            gate()
            actual = self._read(range(1, 6))
            for attempt in range(1, MAX_ATTEMPTS + 1):
                gate()
                # 4번 집게는 최초 1회만 기존 자세대로 명령.
                commands = goal if attempt == 1 else {sid: goal[sid] for sid in self._pending(actual, goal, tolerances)}
                log("자세 시도", alias, "{}/{}".format(attempt, MAX_ATTEMPTS), commands)
                if commands:
                    self._ramp(commands, speed, gate)
                actual, ok = self._verify(goal, gate, alias, attempt, tolerances)
                if ok:
                    self.last_goal, self.last_alias = dict(goal), alias
                    log("집게 위치(참고, 파지 확인 아님)", "target", goal[4], "actual", actual[4])
                    return
                pending = self._pending(actual, goal, tolerances)
                log("자세 미확정", alias, "actual", actual, "retry_axes", pending)
                if pending:
                    self.hold(pending)
            pending = self._pending(actual, goal, tolerances)
            # If not settled (e.g. pause interrupted the second sample) fail closed even if in tolerance.
            raise PoseIncomplete(alias, goal, actual, pending or list(VERIFY_IDS))
        except Exception:
            self._try_hold(VERIFY_IDS)
            raise

    def run(self, steps, gate):
        for alias in steps:
            self.move_to(alias, gate)
        time.sleep(0.3)                             # 자리 잡을 시간

    def servo_err(self):
        """기존 5개 순서의 배열: 실제 - 최종 저장 목표 각도."""
        if self.last_goal is None:
            raise RuntimeError("확정된 마지막 자세 없음")
        actual = self._read(range(1, 6))
        pending = self._pending(actual, self.last_goal)
        if pending:
            self._try_hold(VERIFY_IDS)
            raise PoseIncomplete(self.last_alias, self.last_goal, actual, pending)
        return [round((actual[sid] - self.last_goal[sid]) / TICK_PER_DEG, 1)
                for sid in range(1, 6)]

    def check(self):
        """RESUME 때 서보 통신·상태 재확인 — 이상 있으면 ServoFault"""
        for sid in range(1, 6):
            self.bus.read_pos(sid)

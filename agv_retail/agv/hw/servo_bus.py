"""서보 버스 — 실장비(SerialBus: scservo_sdk)와 시험용(SimBus).
오류는 ServoFault(code, servo_id, detail) 로 올림: SERVO_OVERLOAD(status & 32) · SERVO_COMM_FAIL(통신 결과 != 성공)"""
import random

ADDR_GOAL_POSITION = 42        # SCS 서보 레지스터 (Waveshare scservo_sdk 기준 — 실장비에서 노트북 값과 대조)
ADDR_PRESENT_POSITION = 56
ADDR_GOAL_SPEED = 46         # SCSCL goal speed low byte (46..47)
BAUD = 1000000
TICK_CENTER, TICK_PER_DEG = 512, 850.0 / 180.0     # 위치값 = 512 + (850/180) × 각도


def ticks_to_deg(t):
    return (t - TICK_CENTER) / TICK_PER_DEG


class ServoFault(Exception):
    def __init__(self, code, servo_id, detail=None):
        Exception.__init__(self, "%s servo=%s %s" % (code, servo_id, detail or ""))
        self.code, self.servo_id, self.detail = code, servo_id, detail


class SerialBus(object):
    def __init__(self, port="/dev/ttyTHS1"):
        from scservo_sdk import PortHandler, PacketHandler      # 실장비에만 있는 라이브러리
        self.ph = PortHandler(port)
        if not (self.ph.openPort() and self.ph.setBaudRate(BAUD)):
            raise RuntimeError("서보 포트를 열 수 없음: %s" % port)
        self.pk = PacketHandler(1)
        self.COMM_SUCCESS = 0

    def _chk(self, sid, comm, err):
        if comm != self.COMM_SUCCESS:
            raise ServoFault("SERVO_COMM_FAIL", sid, "comm=%s" % comm)
        if err & 32:
            raise ServoFault("SERVO_OVERLOAD", sid, "status=0x%02x" % err)

    def write_pos(self, sid, ticks):
        comm, err = self.pk.write2ByteTxRx(self.ph, sid, ADDR_GOAL_POSITION, int(ticks))
        self._chk(sid, comm, err)

    def read_speed(self, sid):
        val, comm, err = self.pk.read2ByteTxRx(self.ph, sid, ADDR_GOAL_SPEED)
        self._chk(sid, comm, err)
        return int(val)

    def write_speed(self, sid, speed):
        comm, err = self.pk.write2ByteTxRx(self.ph, sid, ADDR_GOAL_SPEED, int(speed))
        self._chk(sid, comm, err)

    def read_pos(self, sid):
        val, comm, err = self.pk.read2ByteTxRx(self.ph, sid, ADDR_PRESENT_POSITION)
        self._chk(sid, comm, err)
        return val

    def close(self):
        self.ph.closePort()


class SimBus(object):
    """PC에서 시험용. fault 를 넣으면 그 서보에 쓰기·읽기가 실패한다(clear 하면 정상)"""
    def __init__(self):
        self.pos = {i: 512 for i in range(1, 6)}
        self.fault = {}                      # servo_id → code
        self.rng = random.Random(1)

    def inject(self, servo_id, code):
        self.fault[servo_id] = code

    def clear(self):
        self.fault.clear()

    def _chk(self, sid):
        if sid in self.fault:
            raise ServoFault(self.fault[sid], sid, "sim")

    def write_pos(self, sid, ticks):
        self._chk(sid)
        self.pos[sid] = ticks

    def read_pos(self, sid):
        self._chk(sid)
        return int(self.pos[sid] + self.rng.randint(-6, 6))     # 실제 서보는 목표와 조금 다름

    def close(self):
        pass

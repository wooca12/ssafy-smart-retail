"""공통 설정 — 장치 ID·토픽·상수·로그. (파이썬 3.6 호환으로 작성)"""
import os, time, threading

DEV = "agv-1"                                  # AGV 장치 ID (명세: retail/agv-1/*)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
POSE_DIR = os.path.join(DATA_DIR, "poses")
SCEN_DIR = os.path.join(DATA_DIR, "scenarios")
CMD_ID_FILE = os.path.join(DATA_DIR, "cmd_ids.json")   # 받은 cmd_id 기억(재시작 후에도 중복 방지)

DEFAULT_BROKER = "192.168.0.31"                # 라즈베리1(스테이션·MQTT 브로커)
DEFAULT_PORT = 1883

# 영역 ID (명세 1장)
ZONE_NAME = {0: "바구니 보관소", 1: "디스펜서 1", 2: "디스펜서 2", 3: "디스펜서 3", 4: "고객 픽업대", 5: "대기 장소(홈)"}

# 상수
FRAME_TIMEOUT = 1.0          # 카메라 프레임 갱신 지연 한계(초) — 노트북 FRAME_TIMEOUT 과 같은 값
GOTO_TIMEOUT = 90.0          # GOTO 한 번의 제한(초). 정지·오류 대기 시간은 뺌
LOOP_DT = 0.05               # 주행 루프 주기(초)
TELEMETRY_HZ = 5.0           # GOTO 중 telemetry 주기
STATUS_PERIOD = 5.0          # status heartbeat 주기(초)
OUTBOX_MAX = 300             # 끊긴 동안 모아 두는 event·error 최대 개수
KEEPALIVE = 15

# 자세 시나리오: station_id → 파일 이름(data/scenarios/*.json 의 alias)
SCENARIO = {0: "1218-0번-v2", 1: "1218-1번-v1", 2: "1218-2번-v1", 3: "1218-3번-v1", 4: "1218-4번-집게각도조절-v2"}
RECEIVE_PREPARE_STEPS = 3    # 1~3번 영역 시나리오(6자세) 앞 3개 = PREPARE_RECEIVE, 뒤 3개 = FINISH_RECEIVE

# 오류 코드 → 로그용 설명 (MQTT에는 code·servo_id·detail 만 보냄. 대응 문구는 서버 대응표)
ERRORS = {
    "DRIVE_ABORTED": "실주행 STOP — 위치 확인 및 재초기화",
    "DRIVE_LINK_LOST": "MQTT 연결 끊김",
    "DRIVE_REFERENCE": "카메라/서보 기준 자세 확인 필요",
    "DRIVE_MARKER_LOST": "목표 마커 정지선 직전 소실",
    "DRIVE_TIMEOUT": "실주행 시간 초과",
    "DRIVE_STOP_FAIL": "차체 정지 실패",
    "DRIVE_FAILED": "실주행 오류",
    "POSE_INCOMPLETE": "목표 자세 미도달 — 현장 확인 및 안전한 재초기화",
    "CAMERA_TIMEOUT": "카메라 프레임·영상 처리 갱신 지연 (자동 해제)",
    "SERVO_OVERLOAD": "서보 과부하 (관리자 RESUME)",
    "SERVO_COMM_FAIL": "서보 통신 실패 (관리자 RESUME)",
}

_log_lock = threading.Lock()


def now_ms():
    return int(time.time() * 1000)


def topic(kind):
    return "retail/%s/%s" % (DEV, kind)


def log(*a):
    with _log_lock:
        print(time.strftime("%H:%M:%S"), *a, flush=True)

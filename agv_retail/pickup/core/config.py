"""공통 설정 — 실행 옵션(args)·폴더 경로·문구·로그. pickup.py 가 init() 으로 옵션을 넣은 뒤 다른 모듈을 불러온다."""
import argparse, os, threading, time

args = argparse.Namespace()                       # pickup.py 의 옵션이 init() 에서 여기로 복사됨

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # pickup/ (pickup.py 가 있는 폴더)
DATA_DIR = os.path.join(ROOT, "data")             # 실행 중 생기는 것 (학습 사진·상태·기준 사진)
MODEL_DIR = os.path.join(ROOT, "models")          # AI 모델 파일


def under(base, name):
    """옵션으로 받은 이름 → 경로. 절대경로면 그대로, 아니면 base 폴더 안"""
    return name if os.path.isabs(name) else os.path.join(base, name)


def init(ns):
    """pickup.py 가 옵션을 읽은 직후 한 번 부른다 (다른 core 모듈을 import 하기 전에)"""
    global STATE_FILE, REF_FILE, AI_MODEL, AI_DATA, YOLO_MODEL, WEB_DIR
    args.__dict__.update(vars(ns))
    os.makedirs(DATA_DIR, exist_ok=True)
    STATE_FILE = under(DATA_DIR, args.state_file)
    REF_FILE = under(DATA_DIR, args.ref_file)
    AI_DATA = under(DATA_DIR, args.ai_data)
    AI_MODEL = under(MODEL_DIR, args.ai_model)
    YOLO_MODEL = under(MODEL_DIR, args.model)
    WEB_DIR = under(ROOT, args.web_dir)


DEV = "pi-pickup"
EMOJIS = ["cat", "dog", "rabbit", "fox", "panda", "chick", "star", "heart", "clover", "frog"]   # assets/emoji/*.png


def topic(kind):
    return f"retail/{DEV}/{kind}"

# 12/17: 번호 없는 고정 키오스크 — 대기(IDLE)에서 항상 QR을 읽으므로 예전 WAIT_QR(1)은 없어짐
SUB_NO = {"IDLE": 0, "WAIT_RECEIPT": 2, "CHECKING": 3, "DONE_EMPTY": 4, "ALERT": 4}

# 오류 코드 → 관리 웹에 보여 줄 대응 — 스테이션 ERRORS 와 같은 형식 (12/18 severity 삭제)
ERRORS = {
    "QR_UNKNOWN":      "알 수 없는 QR(주문 상태 토픽에 없는 주문·토큰 다름) · 손님에게 QR 확인 안내 (LCD에 표시됨)",
    "TAKEN_BEFORE_QR": "QR 인증 전에 바구니가 바뀜 · 직원이 픽업대 확인",
    "ITEMS_LEFT":      "수령 확인 후 상품이 남음(일부 미수령) · 직원이 바구니 회수 후 손님 연락",
    "NOT_PICKED_UP":   "미수령(QR 인증 없음) · 직원이 바구니 회수, 주문 보류",
    "CAM_FAIL":        "웹캠 연결 확인 (USB·/dev/v4l/by-path) · 다시 잡히면 자동 복구",
    "CHECK_FAIL":      "빈 바구니 검사 중 프로그램 예외 · 파이 로그의 traceback 확인 (직원이 바구니 확인)",
    "DET_NOT_READY":   "검출 모델 없음·로드 실패 · models/det640.onnx 확인 (onnxruntime 설치 여부도)",
    "NO_REFERENCE":    "빈 바구니 기준 사진 없음 · /setup 에서 '기준 저장' 또는 CALIB 명령",
    "AI_NOT_READY":    "AI 비전 학습 전 · /setup 에서 빈/상품 사진 추가 후 'AI 학습' (그동안 기준 사진 비교로 대체)",
    "BUSY":            "이 픽업대 바구니에 진행 중인 주문이 있음 · 새 READY 주문은 CLEAR 후 처리",
    "BAD_REQUEST":     "요청 형식 확인: 명령(CONFIRM·CLEAR 등) 또는 retail/order/<주문>/status JSON",
}

# LCD 안내 문구 (12/16 사용자 설명)
LCD_MSG = {
    "IDLE":         ("주문 QR을 카메라에 보여 주세요", "휴대폰의 주문 QR을 아래 카메라에 보여 주세요"),
    "WAIT_RECEIPT": ("{no}번 픽업대에서 상품을 수령해 주세요", "바구니는 두고 상품만 가져가세요 · 수령 후 [수령 확인]을 눌러 주세요"),
    "CHECKING":     ("바구니를 확인하고 있습니다", "잠시만 기다려 주세요"),
    "DONE_EMPTY":   ("이용해 주셔서 감사합니다", "직원이 바구니를 회수합니다"),
    "ALERT":        ("바구니에 상품이 남아 있습니다", "직원을 호출했습니다. 잠시만 기다려 주세요"),
}
# QR 인증 없이 바구니가 비었을 때(TAKEN_BEFORE_QR) — "감사합니다" 대신 직원 확인 안내
# 수령 확인 후 반복 검사 중 (12/17 시나리오)
LCD_TAKE_ITEMS = ("상품을 모두 꺼내 주세요", "바구니가 비면 자동으로 완료돼요")
LCD_NOQR_EMPTY = ("바구니가 비어 있습니다", "QR 인증 기록이 없어 직원이 확인합니다")

print_lock = threading.Lock()


def log(*a):
    with print_lock:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def now_ms():
    return int(time.time() * 1000)



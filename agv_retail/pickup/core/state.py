"""픽업대 상태 — 단계(S)·화면 보조값(ui)·시험값(sim)·상태 파일 저장/복원. 모든 모듈이 같은 객체를 공유한다."""
import json, os, threading, time

from core.config import args, SUB_NO
import core.config as cfg

lock = threading.RLock()
S = {"stage": "IDLE", "order_id": None, "pickup_no": args.pickup_no, "emoji": None, "nickname": "", "token": None,
     "step_no": None, "cmd_id": None, "ready_ts": None, "deadline": None, "qr_verified": False,
     "timeout_s": args.timeout, "last_check": None,
     "check_mode": None, "check_start": None, "check_deadline": None, "empty_streak": 0, "checks": 0}
ui = {"flash": "", "flash_sub": "", "flash_kind": "error", "flash_until": 0, "check": None}
sim = {"items": 0}


cams = {}                                  # 웹캠 {"basket": Cam, "qr": Cam} — core/cams.py 가 채움
hw = {"oled": None}                        # OLED 객체 — core/stage.py 가 채움


def save_state():
    tmp = cfg.STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(S, f, ensure_ascii=False)
    os.replace(tmp, cfg.STATE_FILE)


def load_state():
    try:
        with open(cfg.STATE_FILE, encoding="utf-8") as f:
            S.update(json.load(f))
        return True
    except (OSError, ValueError):
        return False


def sub_label():
    k = SUB_NO[S["stage"]]
    return f"{S['step_no']}-{k}" if S.get("step_no") is not None else str(k)


def ctx_fields():
    out = {"order_id": S.get("order_id") or "-", "pickup_no": S.get("pickup_no"),
           "stage": S["stage"], "sub_no": SUB_NO[S["stage"]], "sub": sub_label()}
    for k in ("step_no", "cmd_id"):
        if S.get(k) is not None:
            out[k] = S[k]
    return out


def remain_s():
    if S["stage"] in ("IDLE", "WAIT_RECEIPT") and S["deadline"]:       # IDLE = 상품이 도착해 QR을 기다리는 중
        return max(0, int(S["deadline"] - time.time()))
    if S["stage"] == "CHECKING" and S.get("check_mode") == "receipt" and S.get("check_deadline"):
        return max(0, int(S["check_deadline"] - time.time()))      # 수령 확인 후 남은 검사 시간
    return None



def flash(msg, sub="", sec=5, kind="error"):
    """LCD 가운데 팝업 카드 (굵은 문구 + 보조 문구), sec초 뒤 사라짐. kind = error(빨강) / info(파랑)"""
    ui["flash"], ui["flash_sub"], ui["flash_kind"], ui["flash_until"] = msg, sub, kind, time.time() + sec

"""현재 상태(S) — status·event 에 붙는 값(work_state·cmd_id·order_id·step_no·zone)"""
import threading

S = {"work_state": "IDLE", "cmd_id": None, "order_id": None, "step_no": None,
     "zone": None, "holding": False}
lock = threading.RLock()
_on_change = {"fn": None}          # mqtt_io 가 status 발행 함수를 넣음


def order_fields(order_id, step_no):
    d = {}
    if order_id is not None:
        d["order_id"] = order_id
    if step_no is not None:
        d["step_no"] = step_no
    return d


def ctx_fields():
    """지금 작업의 order_id·step_no (있을 때만)"""
    return order_fields(S["order_id"], S["step_no"])


def set_state(work_state=None, publish=True, **kw):
    """상태 바꾸고 status 즉시 발행. set_state("MOVING", cmd_id=41, order_id=...)"""
    with lock:
        changed = False
        if work_state is not None and S["work_state"] != work_state:
            S["work_state"] = work_state
            changed = True
        for k, v in kw.items():
            if S.get(k) != v:
                S[k] = v
                changed = True
    if changed and publish and _on_change["fn"]:
        _on_change["fn"]()

"""주문 상태 토픽 (retail/order/<주문번호>/status, retained) — 서버가 올리면 파이는 구독해서 기억해 둔다 (12/17)

  {"state": "PREPARING"}                                        상품 준비 중
  {"state": "READY", "nickname": "우비", "pickup_no": 1}          준비 완료 (바구니가 이 번호 픽업대에 도착)
  {"state": "PICKED_UP"}                                        수령 완료
  (선택) "token": "x7k2"  — 있으면 QR 의 토큰과 같아야 인증됨,  "step_no", "cmd_id" — 공정 단계 번호 표시용
  빈 메시지(retained 삭제) = 그 주문을 목록에서 뺌
"""
import json, time

from core.config import args, log
from core.state import S, lock
from core.mqtt_io import event, error
from core.stage import set_stage
from core.basket_check import guard_reset

NICK_MAX = 8
orders = {}            # order_id(대문자) → {"state","nickname","pickup_no","token","step_no","cmd_id","ts"}


def order_key(oid):
    return str(oid).strip().upper()


def on_order_status(order_id, payload):
    """MQTT 로 온 주문 상태 처리 (mqtt_io 가 부른다)"""
    key = order_key(order_id)
    text = payload.strip()
    if not text:                                   # retained 삭제
        orders.pop(key, None)
        return log("주문 상태 삭제:", order_id)
    try:
        j = json.loads(text)
        st = str(j["state"]).upper()
    except (ValueError, KeyError, TypeError):
        return error("BAD_REQUEST", f"order/{order_id}/status: {text[:120]}")
    info = {"state": st, "nickname": str(j.get("nickname") or "")[:NICK_MAX], "pickup_no": j.get("pickup_no"),
            "token": j.get("token"), "step_no": j.get("step_no"), "cmd_id": j.get("cmd_id"), "ts": time.time()}
    with lock:
        before = orders.get(key, {}).get("state")
        orders[key] = info
        log(f"주문 상태: {order_id} = {st}" + (f" ({info['nickname']}, {info['pickup_no']}번)" if st == "READY" else ""))
        if st == "READY" and before != "READY" and mine(info):
            arrive(str(order_id), info)


def mine(info):
    try:
        return int(info.get("pickup_no")) == int(args.pickup_no)
    except (TypeError, ValueError):
        return False


def arrive(order_id, info):
    """이 픽업대에 상품이 도착 — QR 기다리는 주문으로 올림 (lock 안에서 호출). 미수령 시간은 여기서부터"""
    if S["stage"] != "IDLE" or S.get("order_id"):
        if S.get("order_id") != order_id:
            error("BUSY", f"진행 중 {S.get('order_id')} ({S['stage']}) · 새 READY {order_id}")
        return
    t = int(S["timeout_s"] or args.timeout)
    S.update(order_id=order_id, pickup_no=int(info["pickup_no"]), nickname=info["nickname"], token=info.get("token"),
             step_no=info.get("step_no"), cmd_id=info.get("cmd_id"), ready_ts=time.time(), deadline=time.time() + t,
             qr_verified=False, timeout_s=t, last_check=None, emoji=None)
    guard_reset()
    event("ORDER_READY", timeout_s=t, nickname=S["nickname"])
    set_stage("IDLE")                              # 화면은 그대로 (QR 대기), 저장·status 만 갱신

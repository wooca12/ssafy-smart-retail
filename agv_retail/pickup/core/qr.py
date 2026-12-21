"""주문 QR 읽기(웹캠2)·해석·검증"""
import json, time
from urllib.parse import urlparse, parse_qs

from core.state import S, lock, flash, ui
from core.mqtt_io import event, error
from core.stage import set_stage
from core.orders import orders, order_key, mine, arrive

_qr_decode = None


def read_qr(frame):
    """프레임에서 QR 문자열 목록"""
    global _qr_decode
    import cv2
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    try:
        if _qr_decode is None:
            from pyzbar.pyzbar import decode, ZBarSymbol
            _qr_decode = lambda im: [r.data.decode("utf-8", "ignore") for r in decode(im, symbols=[ZBarSymbol.QRCODE])]
        out = _qr_decode(g)
        if out:
            return out
    except ImportError:
        pass
    txt, _, _ = cv2.QRCodeDetector().detectAndDecode(g)
    return [txt] if txt else []


def parse_qr(text):
    """QR 내용 → (order_id, token).  허용 형식:
       ORD-0003  ·  RETAIL|ORD-0003|x7k2  ·  {"order_id":"ORD-0003","token":"x7k2"}  ·  https://…?order=ORD-0003&t=x7k2"""
    t = text.strip()
    if t.startswith("{"):
        try:
            j = json.loads(t)
            return str(j.get("order_id", "")), j.get("token")
        except ValueError:
            return t, None
    if t.lower().startswith("http"):
        q = parse_qs(urlparse(t).query)
        return (q.get("order") or q.get("order_id") or [""])[0], (q.get("t") or q.get("token") or [None])[0]
    if "|" in t:
        p = t.split("|")
        if p[0].upper() == "RETAIL":
            p = p[1:]
        return p[0], (p[1] if len(p) > 1 else None)
    return t, None


qr_seen = {"text": None, "until": 0}


def handle_qr(text, src="cam"):
    """읽은 QR 처리 (웹캠2 또는 QR 명령). 주문 상태는 retail/order/<주문>/status 로 받아 둔 것(core/orders.py)을 본다"""
    with lock:
        if text == qr_seen["text"] and time.time() < qr_seen["until"]:
            return                                   # 같은 QR을 계속 비추는 동안 안내·오류 반복 방지
        qr_seen.update(text=text, until=time.time() + 4)
        oid, tok = parse_qr(text)
        info = orders.get(order_key(oid))
        st = S["stage"]
        if st != "IDLE":                             # 다른 손님이 이용 중 (수령 확인·검사·완료 화면)
            if S.get("order_id") and order_key(S["order_id"]) == order_key(oid):
                return                               # 인증한 손님이 또 찍음 — 무시
            event("QR_SCANNED", read=oid, result="BUSY")
            return flash("다른 분이 이용 중입니다", "잠시 후 다시 찍어 주세요", kind="info")
        if info is None or (info.get("token") and tok != info["token"]):
            why = "목록에 없는 주문" if info is None else "토큰 다름"
            flash("알 수 없는 QR입니다", "주문 QR을 다시 확인해 주세요")
            return error("QR_UNKNOWN", f"read={oid} ({why})")
        state = info["state"]
        if state == "PICKED_UP":
            event("QR_SCANNED", read=oid, result="PICKED_UP")
            return flash("이미 수령한 주문입니다", "", kind="info")
        if state != "READY":
            event("QR_SCANNED", read=oid, result="NOT_READY", state=state)
            return flash("주문하신 상품을 준비하고 있습니다", "잠시만 기다려 주세요", kind="info")
        if not mine(info):
            event("QR_SCANNED", read=oid, result="OTHER_PICKUP", pickup_no=info.get("pickup_no"))
            return flash(f"{info.get('pickup_no')}번 픽업대로 가 주세요", "상품이 그쪽 픽업대에 있어요", kind="info")
        if S.get("order_id") is None:                # READY 메시지가 아직 처리 전이면 지금 올림
            arrive(str(oid), info)
        if order_key(S.get("order_id") or "") != order_key(oid):
            event("QR_SCANNED", read=oid, result="BUSY")
            return flash("다른 분이 이용 중입니다", "잠시 후 다시 찍어 주세요", kind="info")
        S["qr_verified"] = True
        S["stage"] = "WAIT_RECEIPT"
        ui["flash"] = ui["flash_sub"] = ""           # 남아 있던 안내는 인증과 동시에 지움
        event("QR_VERIFIED", read=oid)
        set_stage("WAIT_RECEIPT")

"""LCD 키오스크·설정 화면 웹서버 — web/ 정적 파일 전달 + /state·/confirm·/ai/* API"""
import json, os, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from core import config as cfg
from core.config import args, LCD_MSG, LCD_NOQR_EMPTY, LCD_TAKE_ITEMS
from core.state import S, ui, sub_label, remain_s, cams
from core.mqtt_io import event
from core.flow import do_receipt
from core.basket_check import ai, ai_add, ai_train, calibrate, check_empty, compare, prep, ref

# 화면 파일은 web/ 폴더 (12/17 분리 — 디자인은 web/kiosk.html·kiosk.css·kiosk.js 만 고치면 됨, 규격은 web/README.md)
WEB_DIR = cfg.WEB_DIR
WEB_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
             ".js": "application/javascript; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
             ".svg": "image/svg+xml", ".woff2": "font/woff2", ".ttf": "font/ttf"}


def web_file(name):
    """web/ 안의 파일만 (경로 밖으로 못 나가게)"""
    path = os.path.realpath(os.path.join(WEB_DIR, name))
    if not path.startswith(os.path.realpath(WEB_DIR) + os.sep) or not os.path.isfile(path):
        return None, None
    with open(path, "rb") as f:
        return f.read(), WEB_TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")


def lcd_state():
    st = S["stage"]
    m1, m2 = LCD_MSG[st]
    if st == "DONE_EMPTY" and not S["qr_verified"]:
        m1, m2 = LCD_NOQR_EMPTY
    if st == "CHECKING" and S.get("check_mode") == "receipt":
        m1, m2 = LCD_TAKE_ITEMS
    no = S.get("pickup_no")
    pk = f"{no}번 픽업대"
    big = {"IDLE": "QR", "WAIT_RECEIPT": pk, "CHECKING": pk,
           "DONE_EMPTY": "✓" if S["qr_verified"] else "!", "ALERT": "!"}.get(st, "")
    nick = f"{S['nickname']} 님" if S.get("nickname") and st != "IDLE" else ""     # 닉네임은 QR 인증 뒤부터
    return {"stage": st, "sub": sub_label(), "order_id": S.get("order_id") if st != "IDLE" else None,
            "pickup_no": no, "nick": nick, "big": big,
            "m1": m1.format(no=no if no is not None else ""), "m2": m2, "remain_s": remain_s() if st != "IDLE" else None,
            "flash": ui["flash"] if time.time() < ui["flash_until"] else "",
            "flash_sub": ui["flash_sub"] if time.time() < ui["flash_until"] else "",
            "flash_kind": ui["flash_kind"], "check": ui["check"],
            "qr_verified": S["qr_verified"], "check_mode": S.get("check_mode") if st == "CHECKING" else None}


def jpeg(name):
    import cv2
    if args.nocam:
        return None
    if name == "diff":
        f = cams["basket"].get()
        if f is None or ref["img"] is None:
            return None
        _, _, mask = compare(prep(f), ref["img"])
        img = mask
    else:
        img = cams[name].get() if name in cams else None
        if img is None:
            return None
        if name == "basket" and args.roi:
            x, y, w, h = [int(v) for v in args.roi.split(",")]
            cv2.rectangle(img, (x, y), (x + w, y + h), (0, 200, 255), 2)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return buf.tobytes() if ok else None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path).path
        if p in ("/", "/setup") or p.startswith("/web/"):
            name = {"/": "kiosk.html", "/setup": "setup.html"}.get(p, p[5:])
            body, ctype = web_file(name)
            if body is None:
                return self._send(404, f"web/{name} 없음 — pickup.py 옆에 web 폴더를 함께 두세요", "text/plain; charset=utf-8")
            return self._send(200, body, ctype)
        if p == "/state":
            return self._send(200, json.dumps(lcd_state(), ensure_ascii=False))
        if p == "/ai/status":
            return self._send(200, json.dumps(dict(ai.status(), detector=args.detector), ensure_ascii=False))
        if p.startswith("/cam/") and p.endswith(".jpg"):
            b = jpeg(p[5:-4])
            return self._send(200, b, "image/jpeg") if b else self._send(404, "no frame", "text/plain")
        self._send(404, "not found", "text/plain")

    def do_POST(self):
        p = urlparse(self.path).path
        if p == "/confirm":
            ok = do_receipt("button")
            return self._send(200, json.dumps({"ok": ok, "stage": S["stage"]}))
        if p == "/calib":
            ok, info = calibrate()
            if ok:
                event("CALIBRATED", ok=True, detail=info)
            return self._send(200, json.dumps({"ok": ok, "detail": info}, ensure_ascii=False))
        if p.startswith("/ai/"):
            q = parse_qs(urlparse(self.path).query)
            if p == "/ai/add":
                label = (q.get("label") or [""])[0]
                if label not in ("empty", "items"):
                    return self._send(400, "label = empty 또는 items", "text/plain; charset=utf-8")
                ok, msg = ai_add(label, int((q.get("n") or ["1"])[0]))
            elif p == "/ai/train":
                ok, msg = ai_train()
            elif p == "/ai/reset":
                ai.reset()
                ok, msg = True, "학습 사진 모두 지움"
            else:
                return self._send(404, "not found", "text/plain")
            return self._send(200, json.dumps({"ok": ok, "detail": msg, "ai": ai.status()}, ensure_ascii=False))
        if p == "/check":
            r = check_empty()
            ui["check"] = r
            return self._send(200, json.dumps({"check": r}, ensure_ascii=False))
        self._send(404, "not found", "text/plain")


def serve():
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    return srv

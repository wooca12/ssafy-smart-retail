#!/usr/bin/env python3
"""기록 재생기 — demo_order.py 가 저장한 기록(demo_runs/<주문>_<시각>/)으로, 장비 없이 관리자 웹·손님 웹의 화면 흐름을 다시 보여 준다

원리: 웹은 Firestore 하고만 이야기한다(retail_web/README). 그래서 기록된 MQTT 메시지를 시각 순서대로 읽어,
실제 주문 서버(order_sim.py)가 Firestore 에 쓰던 것과 같은 모양으로 써 준다.
  orders(상태·단계·수령 QR) · events · errors · devices(AGV 위치 포함) · products 재고 · stock_logs · units
Firestore 에뮬레이터를 쓰면 실제 DB·계정 없이 PC 한 대로 된다.

준비 (PC, retail_web/ 에서)
  1. 터미널 A:  firebase emulators:start --only firestore,auth,hosting     (Firestore 8080, Hosting 5000)
  2. 터미널 B:  cd server;  set FIRESTORE_EMULATOR_HOST=localhost:8080   (맥·리눅스는 export)
                python seed.py                    # 상품·장치·설정 (처음 한 번)
  3. 웹: http://localhost:5000/?emu  (손님)   http://localhost:5000/admin/?emu  (관리자)
     * 관리자는 에뮬레이터 Authentication 에 계정을 만들고 admins/{uid} 를 seed.py --admin-uid 로 등록(README 3·4)

재생
  python replay_demo.py ../../demo_order/demo_runs/ORD-9001_20261218_232515
        → 손님 웹에서 주문(결제)하면 그때부터 기록대로 진행. 실제 장치가 보낸 시각 간격 그대로
  python replay_demo.py <기록폴더> --make-order demo-customer
        → 손님 웹 없이 기록된 주문(닉네임·상품)을 직접 만들어 재생 (관리자 웹만 볼 때)
  python replay_demo.py <기록폴더> --make-order <손님 uid>      손님 웹 계정의 uid 를 넣으면 그 손님 화면에도 나옴
  --rate 4        4배 빠르게 (기본 1 = 기록과 같은 속도).  --rate 0 = 쉬지 않고 한 번에
  --dry-run       Firestore 없이 "무엇을 쓰는지"만 화면에 출력 (기록 확인용)
  --republish 192.168.0.31   같은 메시지를 MQTT 브로커에도 같은 간격으로 다시 발행 (mosquitto_sub 로 확인용)
  --info          기록 요약(단계·장치·결과)만 출력하고 끝

관리자 웹에서 누른 STOP·RESUME·GOTO·ORDER_RESUME 는 "기록 재생 중" 이유로 REJECTED 처리해 화면이 멈춰 있지 않게 한다.
"""
import argparse
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

ap = argparse.ArgumentParser(description="demo_order.py 기록을 Firestore 로 재생")
ap.add_argument("run_dir", help="demo_runs/<주문>_<시각> 폴더")
ap.add_argument("--rate", type=float, default=1.0, help="재생 배속 (기본 1, 0 = 쉬지 않음)")
ap.add_argument("--make-order", metavar="UID", help="손님 웹 주문을 기다리지 않고 기록된 주문을 이 uid 로 직접 만듦")
ap.add_argument("--key", help="서비스 계정 키 (에뮬레이터면 필요 없음)")
ap.add_argument("--dry-run", action="store_true", help="Firestore 없이 쓰는 내용만 출력")
ap.add_argument("--republish", metavar="BROKER", help="기록된 MQTT 메시지를 이 브로커에 다시 발행")
ap.add_argument("--info", action="store_true", help="기록 요약만 출력")
ap.add_argument("--timeout-s", type=int, default=0, help="수령 마감 시간 초 (0 = settings/store 값)")
a = ap.parse_args()

utc = lambda: datetime.now(timezone.utc)


def log(*x):
    print(time.strftime("%H:%M:%S"), *x, flush=True)


# ───────────────────────── 기록 읽기 ─────────────────────────
def load(run_dir):
    run = {}
    p = os.path.join(run_dir, "run.json")
    if os.path.exists(p):
        run = json.load(open(p, encoding="utf-8"))
    recs = []
    with open(os.path.join(run_dir, "mqtt.jsonl"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    recs.append(json.loads(line))
                except ValueError:
                    pass
    recs.sort(key=lambda r: r["t"])
    return run, recs


def body_of(r):
    try:
        b = json.loads(r["payload"]) if r["payload"] else {}
    except ValueError:
        return r["payload"]
    return b


run, recs = load(a.run_dir)
if not recs:
    sys.exit("기록이 비어 있음: " + a.run_dir)
REC_ORDER = run.get("order_id") or "?"
first_step = next((r for r in recs if r["topic"] == "demo/step"), None)
T0 = first_step["t"] if first_step else recs[0]["t"]
init = [r for r in recs if r["t"] < T0]            # 시작 전에 받은 retained status → 장치 처음 상태
timeline = [r for r in recs if r["t"] >= T0]

if a.info:
    print(f"주문 {REC_ORDER} · 닉네임 {run.get('nickname')} · 상품 디스펜서 {run.get('items')} · 결과 {'성공' if run.get('ok') else '중단: ' + str(run.get('abort_reason'))}")
    print(f"메시지 {len(recs)}개 · 기록 길이 {(recs[-1]['t'] - T0) / 1000:.0f}초 · 수령 QR {run.get('qr_text')}")
    for s in run.get("steps", []):
        print(f"  +{(s['t'] - T0) / 1000:6.1f}s  {s['label']}  {({k: v for k, v in s.items() if k not in ('t', 'label')})}")
    print("장치 로그:", run.get("attached_logs") or "없음 (demo_order.py --attach-log 로 붙일 수 있음)")
    sys.exit(0)

# ───────────────────────── 맵 (order_sim.py · public/js/common.js 와 같은 값) ─────────────────────────
LOOP_LEN = 2512
ZONE_S = [460, 1094, 1546, 1886, 2170, 0]
ZONE_NAME = ["바구니 보관소", "디스펜서 1", "디스펜서 2", "디스펜서 3", "고객 픽업대", "대기 장소(홈)"]
fwd = lambda f, t: (t - f) % LOOP_LEN
SKU_OF_DISP = {1: "A", 2: "B", 3: "C"}

AGV_ERR_ACTION = {      # AGV 통신 명세 8.2 대응표 (AGV error 에는 action 이 없음)
    "E-AGV-CAMERA_TIMEOUT": "카메라 영상 수신·처리 갱신 확인 (복구되면 자동 재개)",
    "E-AGV-SERVO_OVERLOAD": "보고된 모터 ID의 하중·기구 접촉 확인 후 [재개]",
    "E-AGV-SERVO_COMM_FAIL": "보고된 모터 ID의 연결 확인 후 [재개]",
}

# cmd_id → 명령 이름·목표, GOTO 가 걸린 시간
cmd_info, goto_dur = {}, {}
_start = {}
for r in recs:
    parts = r["topic"].split("/")
    if len(parts) == 3 and parts[1] == "agv-1":
        b = body_of(r)
        if not isinstance(b, dict):
            continue
        if parts[2] == "cmd" and b.get("cmd_id") is not None:
            cmd_info[b["cmd_id"]] = {"cmd": b.get("cmd"), "target": b.get("target")}
        elif parts[2] == "event":
            if b.get("type") == "CMD_START":
                _start[b.get("cmd_id")] = r["t"]
            elif b.get("type") == "CMD_DONE" and b.get("cmd_id") in _start:
                goto_dur[b["cmd_id"]] = (r["t"] - _start[b["cmd_id"]]) / 1000.0


# ───────────────────────── 쓰기 대상: Firestore / 화면 출력 ─────────────────────────
class Dry:
    """--dry-run: 쓰는 내용을 출력만"""
    oid = "dry-run"

    def w(self, what, **f):
        log("  [쓰기]", what, json.dumps({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in f.items()}, ensure_ascii=False, default=str)[:260])

    def wait_order(self, run):
        no = REC_ORDER
        self.items = [{"sku": SKU_OF_DISP[d], "qty": run.get("items", []).count(d)} for d in sorted(set(run.get("items", [])))]
        self.units = [{"id": str(i), "sku": SKU_OF_DISP[d], "disp_no": d, "state": "WAIT"} for i, d in enumerate(run.get("items", []))]
        self.w("order", order_no=no, status="ACCEPTED", items=self.items)
        return no, {"nickname": run.get("nickname")}

    def set_order(self, **f): self.w("orders/update", **f)
    def event(self, did, typ, no, step, **x): self.w("events", device_id=did, type=typ, order_id=no, step_no=step, **x)
    def error(self, did, code, action, no, step, **x): self.w("errors", device_id=did, code=code, order_id=no, step_no=step, action=action, **x)
    def device(self, did, **f): self.w(f"devices/{did}", **f)
    def drop(self, no, disp, sku): self.w("drop(재고-1)", order_id=no, disp=disp, sku=sku)
    def secret_qr(self, no, token): self.w("orders/secret/qr", qr_text=f"RETAIL|{no}|{token}")
    def receipt_timeout(self): return a.timeout_s or 600
    def finish(self): pass


class Fire:
    """실제 Firestore (에뮬레이터 포함). order_sim.py 와 같은 문서 모양"""

    def __init__(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "retail_web", "server"))
        sys.path.insert(0, os.path.join(os.getcwd()))
        try:
            from common import connect, PRODUCTS
        except ImportError:
            sys.exit("retail_web/server/ 안에서 실행하거나 PYTHONPATH 에 server 폴더를 넣으세요 (common.py 필요)")
        from firebase_admin import firestore
        from google.cloud.firestore_v1.base_query import FieldFilter
        self.fs, self.FF = firestore, FieldFilter
        self.db = connect(a.key)
        self.NOW = firestore.SERVER_TIMESTAMP
        self.oid = None
        self.units = []
        self.PRODUCTS = PRODUCTS

    def w(self, *x, **y): pass

    def _accept(self, oid, o):
        """PAID → ACCEPTED: 주문 번호·재고 예약 (order_sim.py accept 의 간단판)"""
        db, fs = self.db, self.fs
        oref = db.collection("orders").document(oid)
        want = {}
        for it in o.get("items", []):
            want[it["sku"]] = want.get(it["sku"], 0) + int(it["qty"])

        @fs.transactional
        def tx_fn(tx):
            cref = db.collection("counters").document("orders")
            n = (cref.get(transaction=tx).to_dict() or {}).get("next", 1)
            prods = {s: db.collection("products").document(s).get(transaction=tx).to_dict() for s in want}
            for s, q in want.items():
                p = prods.get(s)
                if not p or p.get("stock", 0) - p.get("reserved", 0) < q:
                    return None
            no = f"ORD-{n:04d}"
            for s, q in want.items():
                tx.update(db.collection("products").document(s), {"reserved": fs.Increment(q)})
            tx.set(cref, {"next": n + 1})
            tx.update(oref, {"order_no": no, "status": "ACCEPTED", "step_no": 0, "agv_id": "agv-1",
                             "pickup_no": int((db.collection("settings").document("store").get().to_dict() or {}).get("pickup_no", 1)),
                             "accepted_at": self.NOW, "updated_at": self.NOW})
            return no

        no = tx_fn(db.transaction())
        if not no:
            oref.update({"status": "FAILED", "error_code": "OUT_OF_STOCK", "updated_at": self.NOW})
            log("주문 거절: 재고 부족 → 관리자 웹에서 재고를 채우거나 seed.py --stock 5")
            return None
        return no

    def wait_order(self, run):
        db, fs = self.db, self.fs
        if a.make_order:
            items = []
            for d in sorted(set(run.get("items", []))):
                sku = SKU_OF_DISP[d]
                items.append({"sku": sku, "qty": run["items"].count(d), "price": self.PRODUCTS[sku]["sale_price"]})
            ref = db.collection("orders").add({
                "uid": a.make_order, "nickname": run.get("nickname") or "손님", "items": items,
                "total": sum(i["qty"] * i["price"] for i in items), "status": "PAID", "step_no": 0,
                "created_at": self.NOW, "updated_at": self.NOW})[1]
            oid = ref.id
            log(f"기록된 주문을 직접 만듦 (uid={a.make_order}, 상품 {items})")
        else:
            log("손님 웹에서 주문(결제)을 기다리는 중 … (손님 웹: 닉네임 입력 → QR/담기 → 장바구니 → 주문)")
            oid = None
            while not oid:
                got = db.collection("orders").where(filter=self.FF("status", "==", "PAID")).limit(1).get()
                if got:
                    oid = got[0].id
                else:
                    time.sleep(1)
        o = db.collection("orders").document(oid).get().to_dict()
        no = self._accept(oid, o)
        if not no:
            sys.exit(1)
        self.oid = oid
        for it in sorted(o["items"], key=lambda i: i["sku"]):
            for _ in range(it["qty"]):
                disp = "ABC".index(it["sku"]) + 1
                uid = str(len(self.units))
                self.units.append({"id": uid, "sku": it["sku"], "disp_no": disp, "state": "WAIT"})
                db.collection("orders").document(oid).collection("units").document(uid).set(
                    {"sku": it["sku"], "disp_no": disp, "state": "WAIT"})
        log(f"주문 접수 {no} ({o.get('nickname')}) · 기록의 주문 {REC_ORDER} 흐름으로 진행")
        db.collection("events").add({"ts": utc(), "recv_ts": utc(), "device_id": "server", "type": "ORDER_ACCEPTED",
                                     "order_id": no, "step_no": 0})
        return no, o

    def set_order(self, **f):
        self.db.collection("orders").document(self.oid).update({**f, "updated_at": self.NOW})

    def event(self, did, typ, no, step, **x):
        t = utc()
        self.db.collection("events").add({"ts": t, "recv_ts": t, "device_id": did, "type": typ,
                                          "order_id": no, "step_no": step, **x})

    def error(self, did, code, action, no, step, **x):
        self.db.collection("errors").add({"ts": utc(), "device_id": did, "code": code, "action": action,
                                          "order_id": no, "step_no": step, "ack": False, **x})

    def device(self, did, **f):
        self.db.collection("devices").document(did).set({**f, "last_seen": utc()}, merge=True)

    def drop(self, no, disp, sku):
        db, fs = self.db, self.fs
        unit = next((u for u in self.units if u["disp_no"] == disp and u["state"] == "WAIT"), None)
        if not unit:
            return log(f"  (디스펜서 {disp} 배출이 이 주문 상품에 없음 — 재고·단위는 건드리지 않음)")
        unit["state"] = "DROP_OK"
        pref = db.collection("products").document(sku)

        @fs.transactional
        def tx_fn(tx):
            p = pref.get(transaction=tx).to_dict()
            before = p.get("stock", 0)
            tx.update(pref, {"stock": max(0, before - 1), "reserved": max(0, p.get("reserved", 0) - 1), "updated_at": self.NOW})
            tx.set(db.collection("stock_logs").document(), {"sku": sku, "before": before, "after": max(0, before - 1),
                                                            "delta": -1, "reason": "DROP_OK", "order_id": no, "ts": self.NOW})
        tx_fn(db.transaction())
        db.collection("orders").document(self.oid).collection("units").document(unit["id"]).update(
            {"state": "DROP_OK", "done_at": self.NOW})

    def secret_qr(self, no, token):
        self.db.collection("orders").document(self.oid).collection("secret").document("qr").set(
            {"qr_text": f"RETAIL|{no}|{token}", "token": token, "created_at": self.NOW})

    def receipt_timeout(self):
        st = self.db.collection("settings").document("store").get().to_dict() or {}
        return a.timeout_s or int(st.get("receipt_timeout_s", 600))

    def watch_commands(self):
        def on_cmd(snaps, changes, _):
            for ch in changes:
                if ch.type.name == "ADDED":
                    c = ch.document.to_dict()
                    ch.document.reference.update({"status": "REJECTED", "detail": "기록 재생 중 — 장치에 보내지 않음",
                                                  "sent_at": self.NOW, "done_at": self.NOW})
                    log(f"관리자 명령 {c.get('cmd')} → 기록 재생 중이라 REJECTED")
        self.db.collection("commands").where(filter=self.FF("status", "==", "PENDING")).on_snapshot(on_cmd)

    def finish(self):
        """주문 상품이 기록과 달라 남은 예약은 되돌림"""
        for u in self.units:
            if u["state"] == "WAIT":
                self.db.collection("products").document(u["sku"]).update({"reserved": self.fs.Increment(-1)})
                u["state"] = "RELEASED"


sink = Dry() if a.dry_run else Fire()
if not a.dry_run:
    sink.watch_commands()

# ───────────────────────── AGV 위치 (GOTO 시간 동안 맵 위를 움직임) ─────────────────────────
agv = {"zone": 5, "pos_s": 0.0, "mv": None}
agv_lock = threading.Lock()
stop_tick = threading.Event()


def agv_pos_loop():
    while not stop_tick.is_set():
        with agv_lock:
            mv = agv["mv"]
            if mv:
                frac = min(1.0, (time.monotonic() - mv["t0"]) / max(mv["dur"], 0.1))
                agv["pos_s"] = (mv["from_s"] + mv["dist"] * frac) % LOOP_LEN
                f = dict(pos_s=round(agv["pos_s"], 1), speed=round(mv["dist"] / max(mv["dur"], 0.1), 1), pos_ts=utc())
        if mv:
            sink.device("agv-1", **f)
        stop_tick.wait(1.0)


# ───────────────────────── 재생 ─────────────────────────
rate = a.rate
no_map = {}                      # 기록의 주문번호 → 실제 주문번호
cur = {"no": None, "status": None, "step": None}


def real_no(oid):
    return cur["no"] if oid in (REC_ORDER, None, "-") or oid == cur["no"] else oid


def bump_step(step_no):
    """주문이 진행 중일 때 단계 번호·상태 갱신"""
    if step_no is None or cur["status"] not in ("ACCEPTED", "PICKING"):
        return
    if cur["status"] == "ACCEPTED":
        cur["status"] = "PICKING"
        sink.set_order(status="PICKING", step_no=step_no)
        cur["step"] = step_no
    elif step_no != cur["step"]:
        cur["step"] = step_no
        sink.set_order(step_no=step_no)


def handle(r):
    topic = r["topic"]
    b = body_of(r)
    parts = topic.split("/")
    if topic == "demo/step":
        log(f"── 단계: {b.get('label')} {({k: v for k, v in b.items() if k != 'label'}) or ''}")
        if b.get("label") == "aborted":
            sink.set_order(status="FAILED", error_code="DEMO_ABORTED")
            cur["status"] = "FAILED"
        return
    if len(parts) == 4 and parts[1] == "order" and parts[3] == "status":
        if not isinstance(b, dict) or parts[2] != REC_ORDER:
            return
        st = b.get("state")
        if st == "READY":
            token = b.get("token")
            sink.secret_qr(cur["no"], token)
            exp = utc() + timedelta(seconds=sink.receipt_timeout())
            sink.set_order(status="READY", step_no=5, ready_at=utc(), expires_at=exp)
            cur["status"] = "READY"
            log(f"  READY {cur['no']} 수령 QR = RETAIL|{cur['no']}|{token}")
        elif st == "PICKED_UP":
            sink.set_order(status="PICKED_UP", picked_at=utc())
            cur["status"] = "PICKED_UP"
            log(f"  수령 완료 {cur['no']}")
        return
    if len(parts) != 3 or parts[0] != "retail" or not isinstance(b, dict):
        return
    dev, kind = parts[1], parts[2]
    no = real_no(b.get("order_id"))
    step = b.get("step_no")
    if kind == "status" and dev in ("agv-1", "pi-station", "pi-pickup", "esp32-st", "disp-1", "disp-2", "disp-3"):
        f = {"state": b.get("state", "online")}
        if dev == "agv-1":
            if b.get("work_state"):
                f["work_state"] = b["work_state"]
            if b.get("zone") is not None and not agv["mv"]:
                f["zone"] = b["zone"]
        sink.device(dev, **f)
    elif kind == "event":
        extra = {k: v for k, v in b.items() if k not in ("ts", "device_id", "seq", "type", "order_id", "step_no")}
        typ = b.get("type")
        if dev == "agv-1":
            ci = cmd_info.get(b.get("cmd_id"), {})
            extra = {"cmd": ci.get("cmd"), **({"target": ci["target"]} if ci.get("target") is not None else {}), **extra}
            bump_step(step)
            sink.event(dev, typ, no, step, **extra)
            handle_agv_event(typ, b, ci)
        else:
            sink.event(dev, typ, no, step, **extra)
            if dev.startswith("disp-") and typ == "DROP_OK":
                n = int(dev.split("-")[1])
                sink.drop(cur["no"], n, b.get("sku") if b.get("sku") in SKU_OF_DISP.values() else SKU_OF_DISP[n])
    elif kind == "error":
        code = b.get("code", "")
        action = b.get("action") or AGV_ERR_ACTION.get(code, "관리자 확인")
        extra = {k: b[k] for k in ("detail", "servo_id") if b.get(k) is not None}
        sink.error(dev, code, action, no, step, **extra)
        if code == "E-DSP-SCAN_MISMATCH":
            sink.set_order(status="HOLD", error_code=code)
            cur["status"] = "HOLD"


def handle_agv_event(typ, b, ci):
    cmd = ci.get("cmd")
    with agv_lock:
        if cmd == "GOTO" and typ == "CMD_START":
            tgt = ci.get("target")
            if b.get("zone") is not None:
                agv["zone"] = b["zone"]
                agv["pos_s"] = float(ZONE_S[b["zone"]])
            dist = fwd(agv["pos_s"], ZONE_S[tgt])
            dur = goto_dur.get(b.get("cmd_id"), 10.0) / (rate if rate > 0 else 1e6)
            agv["mv"] = {"from_s": agv["pos_s"], "dist": dist, "t0": time.monotonic(), "dur": max(dur, 0.05)}
            f = dict(to_zone=tgt, work_state="MOVING", order_id=cur["no"], step_no=b.get("step_no"))
        elif cmd == "GOTO" and typ in ("CMD_DONE", "CMD_FAILED"):
            agv["mv"] = None
            tgt = ci.get("target")
            if typ == "CMD_DONE" and tgt is not None:
                agv["zone"], agv["pos_s"] = tgt, float(ZONE_S[tgt])
            f = dict(zone=agv["zone"], to_zone=None, speed=0.0, pos_s=round(agv["pos_s"], 1), work_state="WAITING")
        elif typ == "CMD_START":
            f = dict(work_state="WORKING", order_id=cur["no"], step_no=b.get("step_no"))
        elif typ in ("CMD_DONE", "CMD_FAILED"):
            f = dict(work_state="WAITING")
        else:
            return
    sink.device("agv-1", **f)


def main():
    rep = None
    if a.republish:
        import paho.mqtt.client as mqtt
        try:
            rep = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="demo-replay")
        except AttributeError:
            rep = mqtt.Client(client_id="demo-replay")
        rep.connect(a.republish, 1883, 30)
        rep.loop_start()
        log("MQTT 재발행 →", a.republish)

    log(f"기록 {a.run_dir} · 메시지 {len(timeline)}개 · 길이 {(timeline[-1]['t'] - T0) / 1000:.0f}초 · 배속 {rate if rate > 0 else '즉시'}")
    # 장치 처음 상태: 시작 전에 받은 status (retained)
    for r in init:
        parts = r["topic"].split("/")
        b = body_of(r)
        if len(parts) == 3 and parts[2] == "status" and isinstance(b, dict):
            sink.device(parts[1], state=b.get("state", "online"))
    sink.device("agv-1", zone=5, to_zone=None, work_state="IDLE", speed=0.0, pos_s=0.0, order_id=None, step_no=None, state="online")

    cur["no"], _ = sink.wait_order(run)
    cur["status"] = "ACCEPTED"
    threading.Thread(target=agv_pos_loop, daemon=True).start()

    prev = T0
    try:
        for r in timeline:
            if rate > 0:
                time.sleep(max(0.0, (r["t"] - prev) / 1000.0 / rate))
            prev = r["t"]
            if rep and not r["topic"].startswith("demo/"):
                rep.publish(r["topic"], r["payload"], qos=1, retain=r.get("retain", False))
            try:
                handle(r)
            except Exception as e:                      # 한 메시지 오류로 재생 전체를 멈추지 않음
                log("  ! 처리 오류:", r["topic"], repr(e))
    except KeyboardInterrupt:
        log("Ctrl+C — 재생 중단")
    finally:
        stop_tick.set()
        with agv_lock:
            agv["mv"] = None
        sink.finish()
        if rep:
            rep.loop_stop()
    log("재생 끝 — 주문 상태:", cur["status"])


if __name__ == "__main__":
    main()


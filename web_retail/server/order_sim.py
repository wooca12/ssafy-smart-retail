"""주문 서버 시뮬레이터 — 장비 없이 손님 웹 ↔ Firestore ↔ 관리자 웹 흐름을 끝까지 돌려 보는 PC 스크립트

하는 일 (실제 주문 서버가 할 일과 같음, AGV·디스펜서만 가짜):
  1. 손님이 만든 status=PAID 주문을 받아 트랜잭션으로 접수
     → 주문 번호 ORD-0001(연속) 부여, 가격 다시 계산, 재고 예약(reserved +), 한도·1인 1주문 검사
     → 안 되면 status=FAILED + error_code (OUT_OF_STOCK · LIMIT · DISABLED · ACTIVE_ORDER)
  2. AGV 순서(사이트 13-1 단계 0~5, AGV 명령 7종)대로 events 기록 + devices/agv-1 위치를 1초마다 갱신
     GOTO 0 → PICK_BASKET → GOTO 1~3(상품마다 DROP_OK, 재고 -1) → GOTO 4 → PLACE_BASKET → READY → GOTO 5
  3. READY 때 수령 QR 원문(RETAIL|ORD-0001|토큰)을 orders/{id}/secret/qr 에, 마감 시각을 expires_at 에
  4. 수령: --pickup-after 초 뒤 자동 수령(가짜) 또는 --mqtt 로 픽업대 파이의 EMPTY_OK 를 받아 PICKED_UP
  5. 관리자 명령(commands): STOP · RESUME · GOTO(홈) · ORDER_RESUME(HOLD 재개) 처리 → DONE / REJECTED

  python order_sim.py                               가짜 수령 20초 뒤
  python order_sim.py --hold-disp 2                 디스펜서 2에서 검수 불일치 → HOLD (관리자 웹 [재개] 시험)
  python order_sim.py --mqtt 192.168.0.31           픽업대 파이와 실제 연동 (retail/order/<번호>/status retained 발행)
  python order_sim.py --speed 90 --pickup-after 0   실제 속도 비슷하게, 자동 수령 끔
"""
import argparse, json, math, queue, random, secrets, string, sys, threading, time
from datetime import datetime, timedelta, timezone

from common import connect, DEVICES

ap = argparse.ArgumentParser()
ap.add_argument("--key", help="서비스 계정 키 (기본 server/serviceAccount.json)")
ap.add_argument("--speed", type=float, default=120, help="가짜 AGV 속도 mm/s (기본 120)")
ap.add_argument("--pickup-after", type=float, default=20, help="READY 후 자동 수령까지 초 (0 = 자동 수령 안 함)")
ap.add_argument("--hold-disp", type=int, default=0, help="이 디스펜서(1~3)에서 한 번 검수 불일치 → HOLD")
ap.add_argument("--mqtt", help="브로커 IP (예 192.168.0.31). 주면 픽업대 파이와 주문 상태를 주고받음")
ap.add_argument("--port", type=int, default=1883)
a = ap.parse_args()

from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

db = connect(a.key)
NOW = firestore.SERVER_TIMESTAMP
utc = lambda: datetime.now(timezone.utc)
log = lambda *x: print(time.strftime("%H:%M:%S"), *x, flush=True)

# ── 맵 (public/js/common.js 와 같은 값: 홈에서 반시계 방향 거리 mm) ──
LOOP_LEN = 2512
ZONE_S = [460, 1094, 1546, 1886, 2170, 0]      # zone 0 바구니 · 1~3 디스펜서 · 4 픽업대 · 5 홈
ZONE_NAME = ["바구니 보관소", "디스펜서 1", "디스펜서 2", "디스펜서 3", "고객 픽업대", "대기 장소(홈)"]
fwd = lambda f, t: (t - f) % LOOP_LEN
ACTIVE = ["ACCEPTED", "PICKING", "HOLD", "READY"]

# ── 공유 상태 ──
agv = dict(zone=5, pos_s=0.0, to_zone=None, work_state="IDLE", order_id=None, step_no=None, speed=0.0)
paused = threading.Event()             # STOP 이면 set
agv_lock = threading.Lock()            # AGV 한 대: 주문 흐름과 관리자 GOTO 가 동시에 못 움직이게
holds = {}                             # 주문 번호 → threading.Event (ORDER_RESUME 오면 set)
pickups = {}                           # 주문 번호 → threading.Event (EMPTY_OK 오면 set)
cmd_seq = [int(time.time()) % 100000]
paid_q = queue.Queue()
seen = set()
mq = None


# ── 기록 도우미 ──
def event(device_id, typ, order_no=None, step_no=None, **extra):
    t = utc()
    db.collection("events").add({"ts": t, "recv_ts": t, "device_id": device_id, "type": typ,
                                 "order_id": order_no, "step_no": step_no, **extra})


def error(device_id, code, action, order_no=None, step_no=None, **extra):
    db.collection("errors").add({"ts": utc(), "device_id": device_id, "code": code, "action": action,
                                 "order_id": order_no, "step_no": step_no, "ack": False, **extra})


def agv_doc(**extra):
    agv.update(extra)
    db.collection("devices").document("agv-1").set({
        **{k: agv[k] for k in ("zone", "to_zone", "work_state", "order_id", "step_no")},
        "pos_s": round(agv["pos_s"], 1), "speed": round(agv["speed"], 1), "pos_ts": utc(),
        "state": "online", "last_seen": utc()}, merge=True)


def order_status_mqtt(order_no, body):
    """픽업대 파이가 구독하는 retained 주문 상태 (빈 dict = 삭제)"""
    if mq:
        mq.publish(f"retail/order/{order_no}/status", json.dumps(body, ensure_ascii=False) if body else "", qos=1, retain=True)


# ── AGV 가짜 동작 ──
def next_cmd():
    cmd_seq[0] += 1
    return cmd_seq[0]


def wait_if_paused():
    while paused.is_set():
        time.sleep(0.2)


def goto(zone, order_no=None, step_no=None):
    cid = next_cmd()
    event("agv-1", "CMD_START", order_no, step_no, cmd="GOTO", cmd_id=cid, zone=agv["zone"], target=zone)
    agv_doc(to_zone=zone, work_state="MOVING", order_id=order_no, step_no=step_no)
    while True:
        if paused.is_set():
            agv_doc(work_state="PAUSED", speed=0.0)
            wait_if_paused()
            event("agv-1", "RESUMED", order_no, step_no, cmd="GOTO", cmd_id=cid)
            agv_doc(work_state="MOVING")
        left = fwd(agv["pos_s"], ZONE_S[zone])
        v = a.speed * random.uniform(0.85, 1.1)   # telemetry speed_cmd × 보정값 이라고 가정
        if left <= v:
            agv["pos_s"] = float(ZONE_S[zone])
            break
        agv["pos_s"] = (agv["pos_s"] + v) % LOOP_LEN
        agv_doc(speed=v)
        time.sleep(1)
    time.sleep(left / max(a.speed, 1))
    agv_doc(zone=zone, to_zone=None, speed=0.0, work_state="WAITING")
    event("agv-1", "CMD_DONE", order_no, step_no, cmd="GOTO", cmd_id=cid, zone=zone)
    log(f"  AGV → {ZONE_NAME[zone]}")


def arm(cmd, order_no, step_no, secs):
    wait_if_paused()
    cid = next_cmd()
    event("agv-1", "CMD_START", order_no, step_no, cmd=cmd, cmd_id=cid, zone=agv["zone"])
    agv_doc(work_state="WORKING")
    time.sleep(secs)
    err = [round(random.gauss(0, 1.2), 1) for _ in range(5)]   # 서보 5개 |실제-목표| (가짜)
    event("agv-1", "CMD_DONE", order_no, step_no, cmd=cmd, cmd_id=cid, zone=agv["zone"], servo_err=err)
    agv_doc(work_state="WAITING")


# ── 주문 ──
def set_order(oid, **f):
    db.collection("orders").document(oid).update({**f, "updated_at": NOW})


def accept(oid):
    """PAID → ACCEPTED (트랜잭션: 번호·가격·재고 예약). 실패하면 FAILED"""
    oref = db.collection("orders").document(oid)
    o = oref.get().to_dict()
    if not o or o.get("status") != "PAID":
        return None
    st = db.collection("settings").document("store").get().to_dict() or {}
    max_q, max_n = int(st.get("max_qty_per_item", 2)), int(st.get("max_items_per_order", 3))
    disp_on = st.get("disp_enabled", {})

    # 1인 1주문 (진행 중 주문이 있으면 거절)
    act = db.collection("orders").where(filter=FieldFilter("uid", "==", o["uid"])) \
        .where(filter=FieldFilter("status", "in", ACTIVE)).limit(1).get()
    if act:
        set_order(oid, status="FAILED", error_code="ACTIVE_ORDER")
        return log(f"주문 거절 {oid}: 진행 중 주문 있음")

    want = {}
    for it in o.get("items", []):
        want[it["sku"]] = want.get(it["sku"], 0) + int(it["qty"])

    @firestore.transactional
    def tx_fn(tx):
        cref = db.collection("counters").document("orders")
        n = (cref.get(transaction=tx).to_dict() or {}).get("next", 1)
        prods = {s: db.collection("products").document(s).get(transaction=tx).to_dict() for s in want}
        if not want or sum(want.values()) > max_n or any(q > max_q for q in want.values()):
            return None, "LIMIT"
        for s, q in want.items():
            p = prods.get(s)
            if not p or not p.get("enabled", True) or not disp_on.get(str(p.get("disp_no")), True):
                return None, "DISABLED"
            if p.get("stock", 0) - p.get("reserved", 0) < q:
                return None, "OUT_OF_STOCK"
        items = [{"sku": s, "qty": q, "price": prods[s]["sale_price"]} for s, q in want.items()]
        no = f"ORD-{n:04d}"
        for s, q in want.items():
            tx.update(db.collection("products").document(s), {"reserved": firestore.Increment(q)})
        tx.set(cref, {"next": n + 1})
        tx.update(oref, {"order_no": no, "status": "ACCEPTED", "step_no": 0, "items": items,
                         "total": sum(i["qty"] * i["price"] for i in items), "agv_id": "agv-1",
                         "pickup_no": int(st.get("pickup_no", 1)), "accepted_at": NOW, "updated_at": NOW})
        return no, None

    no, why = tx_fn(db.transaction())
    if not no:
        set_order(oid, status="FAILED", error_code=why)
        return log(f"주문 거절 {oid}: {why}")
    log(f"주문 접수 {no} ({o.get('nickname')}) {want}")
    event("server", "ORDER_ACCEPTED", no, 0)
    order_status_mqtt(no, {"state": "PREPARING"})
    return no


def drop(oid, no, unit_id, sku, disp):
    """디스펜서 배출 성공: 단위 결과 + 재고 -1 · 예약 -1 + 재고 기록"""
    pref = db.collection("products").document(sku)

    @firestore.transactional
    def tx_fn(tx):
        p = pref.get(transaction=tx).to_dict()
        before = p.get("stock", 0)
        tx.update(pref, {"stock": max(0, before - 1), "reserved": max(0, p.get("reserved", 0) - 1), "updated_at": NOW})
        tx.set(db.collection("stock_logs").document(), {"sku": sku, "before": before, "after": max(0, before - 1),
                                                        "delta": -1, "reason": "DROP_OK", "order_id": no, "ts": NOW})
    tx_fn(db.transaction())
    db.collection("orders").document(oid).collection("units").document(unit_id).update({"state": "DROP_OK", "done_at": NOW})
    event(f"disp-{disp}", "DROP_OK", no, 3, sku=sku)


def run_order(oid, no):
    o = db.collection("orders").document(oid).get().to_dict()
    st = db.collection("settings").document("store").get().to_dict() or {}
    units = []
    for it in sorted(o["items"], key=lambda i: i["sku"]):
        for _ in range(it["qty"]):
            disp = "ABC".index(it["sku"]) + 1
            uid = str(len(units))
            db.collection("orders").document(oid).collection("units").document(uid).set(
                {"sku": it["sku"], "disp_no": disp, "state": "WAIT"})
            units.append((uid, it["sku"], disp))

    with agv_lock:
        set_order(oid, status="PICKING", step_no=1)
        goto(0, no, 1)
        arm("PICK_BASKET", no, 1, 6)
        held = False
        for disp in (1, 2, 3):
            mine = [u for u in units if u[2] == disp]
            if not mine:
                continue
            set_order(oid, step_no=2)
            goto(disp, no, 2)
            agv_doc(work_state="WAITING")
            if a.hold_disp == disp and not held:      # 검수 불일치 → HOLD → 관리자 [재개] 기다림
                held = True
                error(f"disp-{disp}", "E-DSP-SCAN_MISMATCH", "배출 금지, 직원이 매거진 교정 후 [재개]", no, 2,
                      detail=f"read=? expected={mine[0][1]}")
                set_order(oid, status="HOLD", error_code="E-DSP-SCAN_MISMATCH")
                log(f"  HOLD {no} — 관리자 웹에서 [HOLD 재개]")
                ev = holds.setdefault(no, threading.Event())
                ev.wait()
                holds.pop(no, None)
                event("server", "RESUMED", no, 2)
                set_order(oid, status="PICKING", error_code=None)
            set_order(oid, step_no=3)
            for uid, sku, d in mine:
                time.sleep(2.5)
                drop(oid, no, uid, sku, d)
        set_order(oid, step_no=4)
        goto(4, no, 4)
        arm("PLACE_BASKET", no, 4, 7)

        # 준비 완료: 수령 QR 원문은 secret/qr (본인·관리자만 읽음)
        token = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(4))
        timeout = int(st.get("receipt_timeout_s", 600))
        exp = utc() + timedelta(seconds=timeout)
        db.collection("orders").document(oid).collection("secret").document("qr").set(
            {"qr_text": f"RETAIL|{no}|{token}", "token": token, "created_at": NOW})
        set_order(oid, status="READY", step_no=5, ready_at=NOW, expires_at=exp)
        order_status_mqtt(no, {"state": "READY", "nickname": (o.get("nickname") or "")[:8],
                               "pickup_no": int(o.get("pickup_no") or st.get("pickup_no", 1)), "token": token, "step_no": 5})
        log(f"  READY {no} (토큰 {token}, {timeout}초)")
        goto(5, no, 5)
        agv_doc(work_state="IDLE", order_id=None, step_no=None)

    threading.Thread(target=wait_pickup, args=(oid, no, exp), daemon=True).start()


def wait_pickup(oid, no, exp):
    ev = pickups.setdefault(no, threading.Event())
    limit = (exp - utc()).total_seconds()
    auto = a.pickup_after if a.pickup_after > 0 else None
    got = ev.wait(min(limit, auto) if auto else limit)
    pickups.pop(no, None)
    if not got and auto and auto < limit:          # 가짜 수령
        event("pi-pickup", "QR_VERIFIED", no, 5)
        time.sleep(2)
        event("pi-pickup", "EMPTY_OK", no, 5)
        got = True
    if got:
        set_order(oid, status="PICKED_UP", picked_at=NOW)
        order_status_mqtt(no, {"state": "PICKED_UP"})
        log(f"수령 완료 {no}")
    else:
        set_order(oid, status="EXPIRED")
        error("server", "E-ORD-NOT_PICKED_UP", "직원이 바구니 회수 후 확인", no, 5)
        log(f"미수령 시간 초과 {no}")


def order_worker():
    while True:
        oid = paid_q.get()
        try:
            no = accept(oid)
            if no:
                run_order(oid, no)
        except Exception as e:
            log("주문 처리 오류", oid, repr(e))
            try:
                set_order(oid, status="FAILED", error_code="SERVER_ERROR")
            except Exception:
                pass


# ── 관리자 명령 ──
def handle_cmd(ref, c):
    ref.update({"status": "SENT", "sent_at": NOW})
    cmd, ok, detail = c.get("cmd"), True, None
    if cmd == "STOP":
        paused.set(); event("agv-1", "CMD_DONE", agv["order_id"], agv["step_no"], cmd="STOP")
    elif cmd == "RESUME":
        paused.clear(); event("agv-1", "CMD_DONE", agv["order_id"], agv["step_no"], cmd="RESUME")
    elif cmd == "GOTO":
        z = int(c.get("target_zone", 5))
        if agv_lock.acquire(blocking=False):
            def go():
                try:
                    goto(z); agv_doc(work_state="IDLE")
                finally:
                    agv_lock.release()
            threading.Thread(target=go, daemon=True).start()
        else:
            ok, detail = False, "BUSY (주문 처리 중)"
            event("agv-1", "CMD_REJECTED", agv["order_id"], agv["step_no"], cmd="GOTO", target=z)
    elif cmd == "ORDER_RESUME":
        ev = holds.get(c.get("order_id"))
        if ev:
            ev.set()
        else:
            ok, detail = False, "HOLD 중인 주문이 아님"
    else:
        ok, detail = False, "모르는 명령"
    ref.update({"status": "DONE" if ok else "REJECTED", "detail": detail, "done_at": NOW})
    log(f"명령 {cmd} → {'DONE' if ok else 'REJECTED ' + detail}")


# ── 장치 하트비트 (가짜 장치들이 살아 있다고 표시) ──
def heartbeat():
    while True:
        for did in DEVICES:
            if did == "pi-pickup" and mq:
                continue                              # 실제 픽업대는 MQTT status 로
            db.collection("devices").document(did).set({"state": "online", "last_seen": utc()}, merge=True)
        if agv["work_state"] != "MOVING":
            agv_doc()
        time.sleep(10)


# ── MQTT (선택: 픽업대 파이와 실제 연동) ──
def start_mqtt():
    global mq
    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        sys.exit("paho-mqtt 가 없습니다 →  pip install paho-mqtt")
    try:
        mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="order-sim")
    except AttributeError:                            # paho 1.x
        mq = mqtt.Client(client_id="order-sim")

    def on_connect(c, *_):
        c.subscribe([("retail/pi-pickup/event", 1), ("retail/pi-pickup/error", 1), ("retail/pi-pickup/status", 1)])
        log("MQTT 연결", a.mqtt)

    def on_message(c, u, m):
        try:
            j = json.loads(m.payload.decode() or "{}")
        except ValueError:
            return
        no = j.get("order_id")
        kind = m.topic.rsplit("/", 1)[-1]
        if kind == "status":
            db.collection("devices").document("pi-pickup").set({"state": j.get("state", "online"), "last_seen": utc()}, merge=True)
        elif kind == "event":
            extra = {k: v for k, v in j.items() if k not in ("ts", "device_id", "seq", "type", "order_id", "step_no")}
            event("pi-pickup", j.get("type"), no, j.get("step_no"), **extra)
            if j.get("type") == "EMPTY_OK" and no in pickups:
                pickups[no].set()
        elif kind == "error":
            error("pi-pickup", j.get("code"), j.get("action", ""), no, j.get("step_no"), detail=j.get("detail"))

    mq.on_connect, mq.on_message = on_connect, on_message
    mq.connect(a.mqtt, a.port, 30)
    mq.loop_start()


# ── 시작 ──
def recover():
    """지난번 실행 중 멈춘 주문은 실패 처리하고 예약을 돌려놓음"""
    for d in db.collection("orders").where(filter=FieldFilter("status", "in", ["ACCEPTED", "PICKING", "HOLD"])).get():
        o = d.to_dict()
        for it in o.get("items", []):
            db.collection("products").document(it["sku"]).update({"reserved": firestore.Increment(-int(it["qty"]))})
        d.reference.update({"status": "FAILED", "error_code": "SERVER_RESTART", "updated_at": NOW})
        log("지난 실행에서 멈춘 주문 실패 처리:", o.get("order_no"))


def on_paid(snaps, changes, _):
    for ch in changes:
        if ch.type.name == "ADDED" and ch.document.id not in seen:
            seen.add(ch.document.id)
            paid_q.put(ch.document.id)


def on_cmd(snaps, changes, _):
    for ch in changes:
        if ch.type.name == "ADDED":
            threading.Thread(target=handle_cmd, args=(ch.document.reference, ch.document.to_dict()), daemon=True).start()


if __name__ == "__main__":
    if a.mqtt:
        start_mqtt()
    recover()
    agv_doc(zone=5, pos_s=0.0, to_zone=None, work_state="IDLE", speed=0.0, order_id=None, step_no=None)
    threading.Thread(target=order_worker, daemon=True).start()
    threading.Thread(target=heartbeat, daemon=True).start()
    db.collection("orders").where(filter=FieldFilter("status", "==", "PAID")).on_snapshot(on_paid)
    db.collection("commands").where(filter=FieldFilter("status", "==", "PENDING")).on_snapshot(on_cmd)
    log("주문 시뮬레이터 시작 — 손님 웹에서 주문해 보세요. 끝내려면 Ctrl+C")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        db.collection("devices").document("agv-1").set({"state": "offline"}, merge=True)
        log("종료")

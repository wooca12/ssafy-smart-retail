#!/usr/bin/env python3
"""주문 1건 전체 장치 데모 — 파이썬 파일 하나로 AGV · 디스펜서 스테이션 · 픽업대를 MQTT 로 차례로 움직인다

관리자 웹·Firestore 없이, 파이1(브로커 192.168.0.31)에서 실행한다. 이미 있는 장치 코드는 건드리지 않는다.
토픽·페이로드는 실제 코드와 같다 (AGV_MQTT_통신명세.md · station.py · pickup core/orders.py).

흐름 (step_no = 사이트 13-1 공정 단계)
  0  주문 접수       retail/order/<주문>/status  {"state":"PREPARING"} (retained)
  1  AGV 바구니      GOTO 0 → PICK_BASKET
  2~3 디스펜서 n     GOTO n → PREPARE_RECEIVE → station SCAN(바코드 검수 + 배출, DROP_OK) → FINISH_RECEIVE
  4  픽업대          GOTO 4 → PLACE_BASKET
  5  준비 완료       retail/order/<주문>/status  {"state":"READY","nickname","pickup_no","token","step_no"} (retained)
     손님 수령       픽업대가 retail/pi-pickup/event EMPTY_OK 를 보내면 PICKED_UP (retained) → AGV GOTO 5(대기)

실행 (파이1)
  pip3 install paho-mqtt            # 없으면
  python3 demo_order.py                          # 디스펜서 1·2에서 상품 1개씩
  python3 demo_order.py --items 1,2,3            # 디스펜서 1·2·3 (같은 번호 반복 가능: 1,1,3)
  python3 demo_order.py --auto-qr                # 휴대폰 대신 QR 문구를 픽업대에 직접 보냄 (수령 확인은 LCD 터치)
  python3 demo_order.py --clear-after            # 끝나면 retained 주문 상태 삭제 + 픽업대 CLEAR
  python3 demo_order.py --clear-only ORD-9001    # 지난번 retained 주문 상태만 지우고 종료
  python3 demo_order.py --check-only             # 장치 3종 online 여부만 확인하고 종료
  python3 demo_order.py --skip-agv               # AGV 없이 (디스펜서·픽업대만 시험)
  python3 demo_order.py --agv-drive-only         # AGV 가 agv.py --drive-only(실주행 단독)일 때: TEST 주문 GOTO 만, 팔 명령 건너뜀

기록 (나중에 장비 없이 웹 화면을 재생하기 위해, 기본으로 켜짐)
  demo_runs/<주문>_<날짜시각>/ 에 저장한다:
    mqtt.jsonl   브로커의 retail/# 메시지 전부 (시각 t[ms], topic, payload, retain, qos) + 단계 표시(topic "demo/step")
    run.json     실행 옵션 · 주문 · 토큰 · 장치 목록과 시작 때 status · 결과(성공/중단 이유) · 단계별 시각
    demo.log     이 프로그램이 화면에 찍은 로그 전부
    logs/        --attach-log 로 붙인 장치 로그 파일 (스테이션·픽업대·AGV 프로그램 출력)
  재생: replay_demo.py (기록 → Firestore 에뮬레이터/DB 에 써서 관리자 웹·손님 웹 화면 흐름을 보여 줌)
  python3 demo_order.py --attach-log station=/home/pi/station.log --attach-log pickup=/home/pi/pickup.log
  (장치 로그 파일은 각 프로그램을 `python3 station.py ... 2>&1 | tee ~/station.log` 로 켜 두면 생긴다)

실행 중 키보드: r + Enter = AGV RESUME,  s + Enter = AGV STOP,  q + Enter = 중단
Ctrl+C = AGV 에 STOP 을 보내고 종료
"""
import argparse
import json
import os
import random
import shutil
import string
import sys
import threading
import time

try:
    import paho.mqtt.client as mqtt
except ImportError:
    sys.exit("paho-mqtt 가 없습니다 →  pip3 install paho-mqtt")

# ───────────────────────── 옵션 ─────────────────────────
ap = argparse.ArgumentParser(description="주문 1건 전체 장치 데모")
ap.add_argument("--broker", default="192.168.0.31", help="MQTT 브로커 (기본 192.168.0.31)")
ap.add_argument("--port", type=int, default=1883)
ap.add_argument("--user", help="브로커 사용자 이름 (있을 때만)")
ap.add_argument("--password", help="브로커 비밀번호")
ap.add_argument("--order", default="ORD-9001", help="주문 번호 (기본 ORD-9001)")
ap.add_argument("--nickname", default="우비", help="픽업대에 표시할 닉네임 (8자까지)")
ap.add_argument("--token", help="수령 QR 토큰을 직접 정함 (기본: 매번 무작위 4자). 정하면 같은 QR 사진을 계속 쓸 수 있음 — QR 문구 = RETAIL|<주문>|<토큰>")
ap.add_argument("--pickup-no", type=int, default=1, help="픽업대 번호 (픽업대 --pickup-no 와 같아야 함, 기본 1)")
ap.add_argument("--items", default="1,2", help="상품을 받을 디스펜서 번호 목록 (기본 1,2)")
ap.add_argument("--auto-qr", action="store_true", help="READY 뒤 QR 문구를 픽업대 cmd 로 직접 보냄 (카메라 QR 대신)")
ap.add_argument("--clear-after", action="store_true", help="끝나면 retained 주문 상태 삭제 + 픽업대 CLEAR")
ap.add_argument("--clear-only", metavar="ORDER", help="그 주문의 retained 상태만 지우고 종료")
ap.add_argument("--check-only", action="store_true", help="장치 online 확인만 하고 종료")
ap.add_argument("--no-check", action="store_true", help="시작 전 장치 online 확인을 건너뜀")
ap.add_argument("--skip-agv", action="store_true", help="AGV 명령을 보내지 않음")
ap.add_argument("--agv-drive-only", action="store_true",
                help="AGV 가 실주행 단독 모드(agv.py --drive-only)일 때: order_id 를 TEST 로 보내고 팔 명령(PICK·PREPARE·FINISH·PLACE)은 건너뜀")
ap.add_argument("--skip-home", action="store_true", help="수령 후 AGV GOTO 5 를 보내지 않음")
ap.add_argument("--disp-retry", type=int, default=1, help="NO_BARCODE · ESP_OFFLINE 일 때 같은 상품 재요청 횟수 (기본 1)")
ap.add_argument("--t-goto", type=float, default=120, help="GOTO 응답 대기 시간 초 (기본 120)")
ap.add_argument("--t-arm", type=float, default=60, help="팔 동작 응답 대기 시간 초 (기본 60)")
ap.add_argument("--t-disp", type=float, default=60, help="디스펜서 1개 검수+배출 대기 시간 초 (기본 60)")
ap.add_argument("--t-pickup", type=float, default=600, help="수령 대기 시간 초 (기본 600)")
ap.add_argument("--record-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_runs"),
                help="기록을 저장할 폴더 (기본: 이 파일 옆 demo_runs/)")
ap.add_argument("--no-record", action="store_true", help="기록을 저장하지 않음")
ap.add_argument("--attach-log", action="append", default=[], metavar="이름=경로",
                help="끝나면 기록 폴더에 복사할 장치 로그 파일 (여러 번 가능)")
ap.add_argument("--verbose", action="store_true", help="telemetry·status 도 모두 출력")
args = ap.parse_args()

AGV, STATION, PICKUP = "agv-1", "pi-station", "pi-pickup"
DISP = {n: f"disp-{n}" for n in (1, 2, 3)}
ZONE_NAME = ["바구니 보관소", "디스펜서 1", "디스펜서 2", "디스펜서 3", "고객 픽업대", "대기 장소(홈)"]
ORDER = args.order.strip()
T_ORDER = f"retail/order/{ORDER}/status"


class Recorder:
    """기록 폴더 · mqtt.jsonl · demo.log. --no-record 면 아무것도 안 함"""

    def __init__(self):
        self.on = False
        self.lock = threading.Lock()

    def start(self):
        if args.no_record or args.check_only or args.clear_only:
            return
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.dir = os.path.join(args.record_dir, f"{args.order.strip()}_{stamp}")
        os.makedirs(self.dir, exist_ok=True)
        self.mq = open(os.path.join(self.dir, "mqtt.jsonl"), "a", encoding="utf-8")
        self.lg = open(os.path.join(self.dir, "demo.log"), "a", encoding="utf-8")
        self.on = True
        self.t0 = int(time.time() * 1000)

    def msg(self, topic_, payload, retain, qos):
        self.line({"t": int(time.time() * 1000), "topic": topic_, "retain": bool(retain), "qos": qos, "payload": payload})

    def step(self, label, **extra):
        self.line({"t": int(time.time() * 1000), "topic": "demo/step", "retain": False, "qos": 0,
                   "payload": json.dumps({"label": label, **extra}, ensure_ascii=False)})

    def line(self, d):
        if self.on:
            with self.lock:
                self.mq.write(json.dumps(d, ensure_ascii=False) + "\n")
                self.mq.flush()

    def text(self, t):
        if self.on:
            with self.lock:
                self.lg.write(t + "\n")
                self.lg.flush()


rec = Recorder()
steps = []                                   # run.json 에 넣을 단계별 시각


def log(*a):
    line = time.strftime("%H:%M:%S") + " " + " ".join(str(x) for x in a)
    print(line, flush=True)
    rec.text(line)


def step(label, **extra):
    steps.append({"t": int(time.time() * 1000), "label": label, **extra})
    rec.step(label, **extra)


class Abort(Exception):
    """데모를 더 진행할 수 없을 때 (이유를 담아 올린다)"""


# ───────────────────────── MQTT ─────────────────────────
try:
    cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="demo-order")
except AttributeError:                       # paho 1.x
    cli = mqtt.Client(client_id="demo-order")
if args.user:
    cli.username_pw_set(args.user, args.password)

inbox = []                                   # (번호, 토픽, dict 또는 str) — 받은 메시지 전부
cond = threading.Condition()
status_now = {}                              # 장치 → 마지막 status JSON
seq = [0]
tele = {"n": 0, "last": 0.0}


def on_connect(c, userdata, flags, rc, props=None):
    if getattr(rc, "value", rc) != 0:
        return log("브로커 접속 실패:", rc)
    log("브로커 연결", args.broker)
    c.subscribe([("retail/#", 1)])           # 전부 받아서 기록 (화면에 찍는 건 장치 메시지만)


def on_message(c, userdata, msg):
    text = msg.payload.decode("utf-8", "ignore")
    try:
        body = json.loads(text) if text else {}
    except ValueError:
        body = text
    rec.msg(msg.topic, text, msg.retain, msg.qos)
    parts = msg.topic.split("/")
    dev, kind = (parts[1], parts[2]) if len(parts) == 3 else ("?", "?")
    with cond:
        if kind == "status" and isinstance(body, dict):
            status_now[dev] = body
        inbox.append((len(inbox), dev, kind, body))
        cond.notify_all()
    show(dev, kind, body)


def show(dev, kind, body):
    """받은 메시지를 사람이 읽기 좋게 한 줄로"""
    if not isinstance(body, dict):
        return
    if kind == "telemetry":
        tele["n"] += 1
        if args.verbose or time.time() - tele["last"] > 5:
            tele["last"] = time.time()
            log(f"  ← {dev} 주행 중 (L={body.get('speed_cmd_l')} R={body.get('speed_cmd_r')})")
    elif kind == "status":
        if args.verbose:
            log(f"  ← {dev} status {body.get('state')} {body.get('work_state', '')} zone={body.get('zone', '')}")
    elif kind == "event":
        extra = {k: v for k, v in body.items() if k not in ("ts", "device_id", "seq", "type", "order_id", "step_no", "cmd_id")}
        log(f"  ← {dev} {body.get('type')} cmd_id={body.get('cmd_id')} {extra if extra else ''}")
    elif kind == "error":
        log(f"  ← {dev} ⚠ 오류 {body.get('code')} {body.get('detail', '')} {body.get('servo_id', '')}")


def pub(topic_, body, retain=False):
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
    cli.publish(topic_, text, qos=1, retain=retain)


def mark():
    with cond:
        return len(inbox)


def wait_for(start, pred, timeout, what):
    """start 번호 이후 받은 메시지 중 pred(dev, kind, body) 가 참인 첫 메시지. 시간 안에 없으면 Abort"""
    end = time.monotonic() + timeout
    i = start
    with cond:
        while True:
            while i < len(inbox):
                _, dev, kind, body = inbox[i]
                i += 1
                if isinstance(body, dict) and pred(dev, kind, body):
                    return dev, kind, body
            if stop_flag.is_set():
                raise Abort("사용자가 중단함")
            left = end - time.monotonic()
            if left <= 0:
                raise Abort(f"{what}: {timeout:.0f}초 안에 응답 없음")
            cond.wait(min(left, 1.0))


stop_flag = threading.Event()

# ───────────────────────── AGV ─────────────────────────
agv_zone = [None]                    # 마지막으로 도착한 영역 (drive-only 에서 같은 영역 GOTO 거절 피하기)
cmd_id = [int(time.time())]          # 서버가 발급하는 정수. 실행할 때마다 커지므로 재사용되지 않음


def agv_cmd(cmd, target=None, step_no=None, timeout=60):
    """AGV 에 명령 1개를 보내고 CMD_DONE 까지 기다림. FAILED·REJECTED·시간 초과면 Abort"""
    label = cmd + (f" {target} ({ZONE_NAME[target]})" if target is not None else "")
    if args.skip_agv:
        return log(f"[AGV 건너뜀] {label}")
    order_for_agv = ORDER
    if args.agv_drive_only:                         # 실주행 단독 모드: TEST 주문의 GOTO 만 받는다
        order_for_agv = "TEST"
        if cmd != "GOTO":
            return log(f"[AGV 팔 명령 건너뜀 — drive-only] {label}")
        if agv_zone[0] is None:
            agv_zone[0] = status_now.get(AGV, {}).get("zone")
        if target == agv_zone[0]:
            return log(f"[AGV 이미 {ZONE_NAME[target]} 에 있음 — GOTO 건너뜀] {label}")
    cmd_id[0] += 1
    cid = cmd_id[0]
    seq[0] += 1
    body = {"ts": int(time.time() * 1000), "device_id": "server", "seq": seq[0], "cmd_id": cid, "cmd": cmd,
            "order_id": order_for_agv, "step_no": step_no}
    if target is not None:
        body["target"] = target
    log(f"→ AGV {label}  (step {step_no}, cmd_id {cid}, 최대 {timeout:.0f}초 대기)")
    m = mark()
    pub(f"retail/{AGV}/cmd", body)
    hinted = [False]

    def pred(dev, kind, b):
        if dev != AGV:
            return False
        if kind == "error" and b.get("cmd_id") == cid and not hinted[0]:
            hinted[0] = True
            if "SERVO" in str(b.get("code")):
                log("  ※ 서보 오류 — 원인 확인 후 r + Enter 로 RESUME 하면 이어서 실행")
        return kind == "event" and b.get("cmd_id") == cid and b.get("type") in ("CMD_DONE", "CMD_FAILED", "CMD_REJECTED")

    _, _, ev = wait_for(m, pred, timeout, f"AGV {label}")
    if ev["type"] != "CMD_DONE":
        hint = ""
        if ev["type"] == "CMD_REJECTED":
            hint = (" — AGV 가 거절함. 흔한 원인: ① AGV 가 실주행 단독 모드(--drive-only)라 TEST 주문 GOTO 만 받음 → "
                    "--agv-drive-only 로 다시 실행 ② AGV 가 IDLE 이 아님(직전 status 확인) ③ 같은 영역으로 GOTO ④ 팔 명령 조건(영역·바구니)")
        raise Abort(f"AGV {label} → {ev['type']}{hint}")
    if cmd == "GOTO":
        agv_zone[0] = target
    log(f"✓ AGV {label} 완료")


def agv_raw(cmd):
    """STOP · RESUME (주문 정보 없음, 응답은 기다리지 않음)"""
    if args.skip_agv:
        return
    cmd_id[0] += 1
    seq[0] += 1
    pub(f"retail/{AGV}/cmd", {"ts": int(time.time() * 1000), "device_id": "server", "seq": seq[0],
                              "cmd_id": cmd_id[0], "cmd": cmd})
    log(f"→ AGV {cmd}")


# ───────────────────────── 디스펜서 ─────────────────────────
RETRY_OK = ("E-DSP-NO_BARCODE", "E-DSP-ESP_OFFLINE")      # 배출 전에 멈춘 오류만 다시 요청해도 안전


def dispense(n, step_no):
    """스테이션에 SCAN n 을 요청 → 바코드 검수 → 배출 → DROP_OK. 오류면 Abort"""
    for attempt in range(args.disp_retry + 1):
        cmd_id[0] += 1
        cid = cmd_id[0]
        log(f"→ 스테이션 SCAN 디스펜서 {n} (바코드 검수 + 배출, 최대 {args.t_disp:.0f}초){'' if attempt == 0 else f' [재요청 {attempt}]'}")
        m = mark()
        pub(f"retail/{STATION}/cmd", {"cmd": "SCAN", "disp": [n], "order_id": ORDER, "step_no": step_no, "cmd_id": cid})

        def pred(dev, kind, b):
            if b.get("order_id") != ORDER or b.get("cmd_id") not in (cid, None):
                return False
            if dev == DISP[n] and kind == "event" and b.get("type") == "DROP_OK":
                return True
            return (dev == DISP[n] and kind == "error") or (dev == STATION and kind == "error")

        _, kind, b = wait_for(m, pred, args.t_disp, f"디스펜서 {n} 배출")
        if kind == "event":
            log(f"✓ 디스펜서 {n} 배출 완료 (상품 {b.get('sku')}, 모터 {b.get('motor_s')}초)")
            return
        code = b.get("code")
        if code in RETRY_OK and attempt < args.disp_retry:
            log(f"  {code} — 배출 전에 멈춘 오류라 3초 뒤 다시 요청")
            time.sleep(3)
            continue
        raise Abort(f"디스펜서 {n}: {code} — {b.get('action', b.get('detail', ''))}")


# ───────────────────────── 주문 상태 · 픽업대 ─────────────────────────
def order_status(body):
    """retail/order/<주문>/status retained. 빈 값(None) = 삭제"""
    pub(T_ORDER, json.dumps(body, ensure_ascii=False) if body else "", retain=True)


def save_qr_png(text):
    """qrcode 패키지가 있으면 QR 사진을 기록 폴더에 저장 (없으면 조용히 건너뜀)"""
    if not rec.on:
        return
    try:
        import qrcode
        path = os.path.join(rec.dir, "qr_" + "".join(c if c.isalnum() or c in "-_" else "_" for c in text) + ".png")
        qrcode.make(text, box_size=12, border=4).save(path)
        log(f"  수령 QR 사진 저장: {path}")
    except Exception:
        log("  (QR 사진은 pip install qrcode 후 저장됨 — 지금은 문구만 출력)")


def wait_pickup(token):
    qr = f"RETAIL|{ORDER}|{token}"
    log(f"  수령용 QR 문구: {qr}")
    save_qr_png(qr)
    log("  → 이 문구를 QR 로 만들어 픽업대 카메라에 보여 주고 LCD 에서 [수령 확인]을 누르세요")
    m = mark()
    if args.auto_qr:
        time.sleep(1)
        pub(f"retail/{PICKUP}/cmd", f"QR {qr}")
        log("→ 픽업대에 QR 문구를 직접 전달 (--auto-qr)")

    def pred(dev, kind, b):
        if dev != PICKUP or b.get("order_id") not in (ORDER, None, "-"):
            return False
        return (kind == "event" and b.get("type") == "EMPTY_OK") or (kind == "error" and b.get("code") in (
            "E-PK-ITEMS_LEFT", "E-PK-NOT_PICKED_UP"))

    _, kind, b = wait_for(m, pred, args.t_pickup, "손님 수령")
    if kind == "error":
        raise Abort(f"픽업대 {b.get('code')} — {b.get('action', b.get('detail', ''))}")
    log("✓ 픽업대: 바구니가 비었음 (EMPTY_OK)")


# ───────────────────────── 장치 확인 ─────────────────────────
def check_devices():
    """retained status 로 장치가 켜져 있는지 확인 (3초 대기)"""
    time.sleep(3)
    ok = True
    wanted = [(STATION, "디스펜서 스테이션"), (PICKUP, "픽업대")] + ([] if args.skip_agv else [(AGV, "AGV")])
    for dev, name in wanted:
        st = status_now.get(dev)
        if not st or st.get("state") != "online":
            log(f"  ✗ {name}({dev}) online 아님 — 프로그램이 켜져 있는지 확인")
            ok = False
        else:
            extra = f" work_state={st.get('work_state')} zone={st.get('zone')}" if dev == AGV else ""
            log(f"  ✓ {name}({dev}) online{extra}")
    return ok


def keyboard():
    for line in sys.stdin:
        c = line.strip().lower()
        if c == "r":
            agv_raw("RESUME")
        elif c == "s":
            agv_raw("STOP")
        elif c == "q":
            stop_flag.set()
            with cond:
                cond.notify_all()
            return


# ───────────────────────── 주문 1건 ─────────────────────────
def run():
    items = []
    for t in args.items.split(","):
        t = t.strip()
        if t:
            n = int(t)
            if n not in DISP:
                raise Abort(f"--items: 디스펜서는 1~3 ({n})")
            items.append(n)
    if not items:
        raise Abort("--items 가 비어 있음")
    plan = sorted(set(items))                   # 디스펜서 번호 순서로 방문
    log(f"주문 {ORDER} · 닉네임 {args.nickname} · 상품 디스펜서 {items} · 방문 순서 {plan}")
    t0 = time.time()

    run_info.update(items=items, plan=plan)
    step("order_accepted", step_no=0, order_id=ORDER, nickname=args.nickname, items=items)
    order_status({"state": "PREPARING", "step_no": 0})
    log("[0] 주문 접수 → PREPARING 발행")

    step("pick_basket", step_no=1)
    log("[1] AGV 바구니 집기")
    agv_cmd("GOTO", 0, 1, args.t_goto)
    agv_cmd("PICK_BASKET", None, 1, args.t_arm)

    for n in plan:
        step("dispenser", step_no=2, disp=n, count=items.count(n))
        log(f"[2~3] 디스펜서 {n}")
        agv_cmd("GOTO", n, 2, args.t_goto)
        agv_cmd("PREPARE_RECEIVE", None, 2, args.t_arm)
        for _ in range(items.count(n)):
            dispense(n, 3)
        agv_cmd("FINISH_RECEIVE", None, 3, args.t_arm)

    step("place_basket", step_no=4)
    log("[4] 픽업대에 바구니 내려놓기")
    agv_cmd("GOTO", 4, 4, args.t_goto)
    agv_cmd("PLACE_BASKET", None, 4, args.t_arm)

    token = args.token or "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(4))
    order_status({"state": "READY", "nickname": args.nickname[:8], "pickup_no": args.pickup_no,
                  "token": token, "step_no": 5})
    run_info.update(token=token, qr_text=f"RETAIL|{ORDER}|{token}", pickup_no=args.pickup_no)
    step("ready", step_no=5, token=token)
    log(f"[5] READY 발행 (토큰 {token}) — 주문 소요 {time.time() - t0:.0f}초")
    wait_pickup(token)

    step("picked_up", step_no=5)
    order_status({"state": "PICKED_UP", "step_no": 5})
    log("PICKED_UP 발행")
    if not args.skip_home:
        agv_cmd("GOTO", 5, 5, args.t_goto)
    run_info["total_s"] = round(time.time() - t0, 1)
    step("done", step_no=5)
    log(f"★ 주문 {ORDER} 완료 — 총 {time.time() - t0:.0f}초")


run_info = {}                                # run.json 에 들어갈 결과 정보
DEVICE_IPS = {"agv-1": "192.168.0.32", "pi-station": "192.168.0.31 (브로커)", "pi-pickup": "192.168.0.29",
              "esp32-st": None, "disp-1": None, "disp-2": None, "disp-3": None}


def save_run(code, why):
    """run.json 저장 + 장치 로그 복사 (기록이 켜져 있을 때)"""
    if not rec.on:
        return
    attached = []
    for item in args.attach_log:
        name, _, path = item.partition("=")
        if not path or not os.path.isfile(os.path.expanduser(path)):
            log(f"  (장치 로그 건너뜀: {item})")
            continue
        os.makedirs(os.path.join(rec.dir, "logs"), exist_ok=True)
        dst = os.path.join("logs", f"{name}.log")
        shutil.copyfile(os.path.expanduser(path), os.path.join(rec.dir, dst))
        attached.append(dst)
    info = {"format": 1, "order_id": ORDER, "nickname": args.nickname, "pickup_no": args.pickup_no,
            "broker": args.broker, "started_ms": rec.t0, "ended_ms": int(time.time() * 1000),
            "ok": code == 0, "exit_code": code, "abort_reason": why,
            "options": {k: ("***" if k == "password" and v else v) for k, v in vars(args).items()},
            "devices": DEVICE_IPS, "status_at_start": start_status, "status_at_end": status_now,
            "steps": steps, "attached_logs": attached, **run_info}
    with open(os.path.join(rec.dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2, default=str)
    rec.mq.close()
    rec.lg.close()
    rec.on = False
    print(f"기록 저장: {rec.dir}", flush=True)


start_status = {}


def main():
    cli.on_connect, cli.on_message = on_connect, on_message
    try:
        cli.connect(args.broker, args.port, 30)
    except OSError as e:
        sys.exit(f"브로커 {args.broker}:{args.port} 에 연결할 수 없음 ({e}) — IP·mosquitto 확인")
    cli.loop_start()
    time.sleep(1)

    if args.clear_only:
        pub(f"retail/order/{args.clear_only}/status", "", retain=True)
        time.sleep(0.5)
        return log(f"retained 주문 상태 삭제: {args.clear_only}")

    code, why = 0, None
    try:
        rec.start()
        if rec.on:
            log("기록 폴더:", rec.dir)
        if not args.no_check:
            log("장치 확인")
            if not check_devices() and not args.check_only:
                raise Abort("꺼져 있는 장치가 있음 (그래도 진행하려면 --no-check)")
        if args.check_only:
            return
        if sys.stdin.isatty():
            threading.Thread(target=keyboard, daemon=True).start()
        start_status.update(status_now)
        run()
    except Abort as e:
        log(f"✗ 중단: {e}")
        code, why = 1, str(e)
        step("aborted", reason=why)
    except KeyboardInterrupt:
        log("Ctrl+C — AGV 에 STOP 전송")
        agv_raw("STOP")
        code, why = 130, "Ctrl+C"
        step("aborted", reason=why)
    finally:
        if args.clear_after and not args.check_only:
            order_status(None)
            pub(f"retail/{PICKUP}/cmd", "CLEAR")
            log("정리: retained 주문 상태 삭제 + 픽업대 CLEAR")
        time.sleep(0.8)                      # 마지막 메시지가 기록되도록
        cli.loop_stop()
        cli.disconnect()
        save_run(code, why)
    sys.exit(code)


if __name__ == "__main__":
    main()


"""빈 바구니 검사 (웹캠1) — AI 비전(기본) / 기준 사진 차이 비율(대체) / YOLO(선택) + QR 전 바구니 감시"""
import os, time

from core import config as cfg
from core.config import args, log
from core.state import sim, cams
from core.mqtt_io import event, error

ref = {"img": None}
_yolo = {"m": None}
from core.basket_ai import BasketAI
ai = BasketAI(cfg.AI_MODEL, cfg.AI_DATA, args.roi or None, log=lambda *a: log(*a))
_ai_warned = {"v": False}
nodetect = {"v": False, "sent": False}   # 판정 수단(AI 학습·기준 사진) 없음 → 반복해도 소용없음


def ai_frames(n=3):
    """웹캠1 프레임 n장 (0.15초 간격)"""
    fr = []
    for _ in range(n * 4):
        f = cams["basket"].get()
        if f is not None:
            fr.append(f.copy())
            if len(fr) >= n:
                break
        time.sleep(0.15)
    return fr


def ai_add(label, n=1):
    if args.nocam:
        return False, "nocam"
    added = 0
    for _ in range(max(1, min(int(n), 30))):
        f = cams["basket"].get()
        if f is not None:
            ai.add(f.copy(), label)
            added += 1
        time.sleep(0.4)
    st = ai.status()
    return added > 0, f"{label} {added}장 추가 · 지금 빈 {st['empty']} / 상품 {st['items']}"


def ai_train():
    ok, msg = ai.train()
    log("AI 학습:", msg)
    if ok:
        event("AI_TRAINED", **ai.status(), detail=msg)
    return ok, msg


def prep(frame):
    import cv2
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if args.roi:
        x, y, w, h = [int(v) for v in args.roi.split(",")]
        g = g[y:y + h, x:x + w]
    return cv2.GaussianBlur(g, (7, 7), 0)


def load_ref():
    import cv2
    if os.path.exists(cfg.REF_FILE):
        ref["img"] = cv2.imread(cfg.REF_FILE, cv2.IMREAD_GRAYSCALE)
        log("빈 바구니 기준 사진:", cfg.REF_FILE)


def median_frame(n=5):
    """웹캠1 프레임 n장의 중앙값 (손 그림자·노이즈 줄이기)"""
    import numpy as np
    frames = []
    for _ in range(n * 4):
        f = cams["basket"].get()
        if f is not None:
            frames.append(prep(f))
            if len(frames) >= n:
                break
        time.sleep(0.12)
    if not frames:
        return None
    return np.median(np.stack(frames), axis=0).astype("uint8")


def calibrate():
    import cv2
    if args.nocam:
        ref["img"] = "sim"
        return True, "nocam"
    g = median_frame(7)
    if g is None:
        return False, "웹캠1 프레임 없음"
    cv2.imwrite(cfg.REF_FILE, g)
    ref["img"] = g
    return True, cfg.REF_FILE


def compare(a, b):
    """두 회색 이미지 차이 → (변화 비율, 상품 덩어리 수, 마스크)"""
    import cv2, numpy as np
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]))
    a2 = a.astype(np.int16) - int(a.mean()) + int(b.mean())        # 전체 밝기 변화 보정
    d = np.abs(a2 - b.astype(np.int16)).astype(np.uint8)
    mask = (d > args.diff).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    blobs = int(sum(1 for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= args.min_blob))
    return float((mask > 0).mean()), blobs, mask


def check_empty():
    """→ dict(empty, items, ratio, method) 또는 None(판정 불가)"""
    if args.nocam:
        return {"empty": sim["items"] == 0, "items": sim["items"], "ratio": None, "method": "sim"}
    if args.detector == "ai":
        if ai.ready():
            fr = ai_frames(3)
            if not fr:
                error("CAM_FAIL", "웹캠1 프레임 없음 (빈 바구니 검사)", cam="basket")
                return None
            r = ai.predict(fr)
            out = {"empty": r["empty"], "items": 0 if r["empty"] else 1, "ratio": None, "method": "ai",
                   "p_items": r["p_items"], "conf": r["conf"]}
            if ref["img"] is not None and not isinstance(ref["img"], str):   # 참고값: 기준 사진 차이 (로그·이상치 분석용)
                g = prep(fr[-1])
                ratio, blobs, _ = compare(g, ref["img"])
                out["ratio"] = round(ratio, 4)
                if not r["empty"]:
                    out["items"] = max(blobs, 1)
            return out
        if not _ai_warned["v"]:
            error("AI_NOT_READY", f"학습 사진 빈 {ai.info['empty']} / 상품 {ai.info['items']}")
            _ai_warned["v"] = True
    if args.detector == "det":                  # 12/18: 단일 클래스 product 검출(det640.onnx) — 개수 0 = 빈 바구니
        from core import basket_det
        if basket_det.ready():
            r = basket_det.run()
            if r is not None:
                r.pop("boxes", None)
            return r
        if not _ai_warned["v"]:
            error("DET_NOT_READY", basket_det.model_path())
            _ai_warned["v"] = True
    if args.detector == "yolo":
        f = cams["basket"].get()
        if f is None:
            error("CAM_FAIL", "웹캠1 프레임 없음 (빈 바구니 검사)", cam="basket")
            return None
        if _yolo["m"] is None:
            from ultralytics import YOLO
            _yolo["m"] = YOLO(cfg.YOLO_MODEL)
        r = _yolo["m"](f, conf=0.5, verbose=False)[0]
        k = len(r.boxes)
        return {"empty": k == 0, "items": k, "ratio": None, "method": "yolo"}
    if ref["img"] is None:
        nodetect["v"] = True
        if not nodetect["sent"]:         # 주문당 한 번만 알림 (1초마다 반복 방지)
            nodetect["sent"] = True
            error("NO_REFERENCE", cfg.REF_FILE)
        return None
    g = median_frame(5)
    if g is None:
        error("CAM_FAIL", "웹캠1 프레임 없음 (빈 바구니 검사)", cam="basket")
        return None
    ratio, blobs, _ = compare(g, ref["img"])
    empty = ratio < args.empty_ratio
    return {"empty": empty, "items": 0 if empty else max(blobs, 1), "ratio": round(ratio, 4), "method": "diff"}


# QR 전 바구니 감시 (K4): READY 때 찍은 '상품 든 바구니'와 계속 비교
guard = {"img": None, "since": None, "fired": False}


def guard_reset():
    guard.update(img=None, since=None, fired=False)
    nodetect.update(v=False, sent=False)


def guard_tick():
    if args.nocam or args.guard_ratio <= 0 or guard["fired"]:
        return
    if not (ai.ready() or ref["img"] is not None):   # 웹캠1 설정(AI 학습·기준 사진) 전에는 오탐만 나므로 감시 안 함
        return
    f = cams["basket"].get()
    if f is None:
        return
    g = prep(f)
    if guard["img"] is None:
        guard["img"] = g
        return
    ratio, _, _ = compare(g, guard["img"])
    if ratio > args.guard_ratio:
        guard["since"] = guard["since"] or time.time()
        if time.time() - guard["since"] >= args.guard_sec:
            guard["fired"] = True
            error("TAKEN_BEFORE_QR", f"QR 전 바구니 변화 {ratio:.3f} ({args.guard_sec:.0f}초 이상)")
    else:
        guard["since"] = None

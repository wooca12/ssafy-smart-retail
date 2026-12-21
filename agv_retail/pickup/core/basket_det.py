"""det640.onnx 단일 클래스(product) 상품 검출 — MQTT VISION_CHECK 와 --detector det 가 쓴다 (12/18)
웹캠1 프레임 n장을 검출해 개수 중앙값으로 판정한다: 개수 0 = 빈 바구니. 모델 = YOLO11n 파인튜닝 ONNX(models/det640.onnx).
"""
import os, threading, time

from core import config as cfg
from core.config import args, log
from core.state import cams, sim
from core.mqtt_io import error

_det = {"m": None}
_lock = threading.Lock()          # 동시에 두 요청이 와도 한 번에 하나씩 (파이 CPU 보호)
LAST_JPG = "last_vision.jpg"      # data/ 안: 마지막 검사 사진(박스 그림)


def model_path():
    return cfg.under(cfg.MODEL_DIR, args.det_model)


def ready():
    return os.path.exists(model_path())


def get():
    if _det["m"] is None:
        from core.det_onnx import BasketDetector
        _det["m"] = BasketDetector(model_path(), args.det_imgsz, args.det_conf, threads=args.det_threads)
        log(f"검출 모델 로드: {os.path.basename(model_path())} · imgsz {args.det_imgsz} · conf {args.det_conf}")
    return _det["m"]


def warmup():
    """시작할 때 모델을 미리 올리고 한 번 돌려 둠 → 첫 요청이 느리지 않게 (백그라운드)"""
    def go():
        if not ready() or args.nocam:
            return
        try:
            import numpy as np
            get().detect(np.zeros((480, 640, 3), np.uint8))
        except Exception as e:                                   # 모델·onnxruntime 문제는 첫 요청 때 오류로 알림
            log("검출 모델 준비 실패:", e)
    threading.Thread(target=go, daemon=True).start()


def frames(n=3):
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


def run(n=3, save=True):
    """→ dict(empty, items, counts, boxes, method, conf, imgsz, ms, model) 또는 None(오류는 이미 MQTT로 알림)"""
    if args.nocam:
        k = sim["items"]
        return {"empty": k == 0, "items": k, "ratio": None, "method": "sim"}
    if not ready():
        error("DET_NOT_READY", model_path())
        return None
    with _lock:
        try:
            det = get()
        except Exception as e:
            error("DET_NOT_READY", f"모델 로드 실패: {e}")
            return None
        fr = frames(n)
        if not fr:
            error("CAM_FAIL", "웹캠1 프레임 없음 (빈 바구니 검사)", cam="basket")
            return None
        t0 = time.perf_counter()
        per = [det.detect(f) for f in fr]
        ms = (time.perf_counter() - t0) * 1000
    counts = [p[0] for p in per]
    med = sorted(counts)[len(counts) // 2]
    idx = max(i for i, c in enumerate(counts) if c == med)       # 중앙값과 같은 개수인 마지막 프레임
    boxes = [[round(v) for v in b[:4]] + [round(b[4], 2)] for b in per[idx][1]]
    if save:
        try:
            import cv2
            img = fr[idx].copy()
            for x1, y1, x2, y2, c in per[idx][1]:
                cv2.rectangle(img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 0, 255), 2)
                cv2.putText(img, f"{c:.2f}", (int(x1) + 3, max(14, int(y1) - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
            cv2.imwrite(os.path.join(cfg.DATA_DIR, LAST_JPG), img)
        except Exception as e:
            log("검사 사진 저장 실패:", e)
    return {"empty": med == 0, "items": med, "counts": counts, "boxes": boxes, "ratio": None, "method": "det",
            "conf": args.det_conf, "imgsz": args.det_imgsz, "ms": round(ms), "model": os.path.basename(model_path())}

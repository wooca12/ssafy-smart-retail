#!/usr/bin/env python3
"""픽업대 빈 바구니 AI 비전 검사 (웹캠1)

방식: 전이 학습(transfer learning)
  1) 백본 = YOLOv8n-cls (ImageNet 사전 학습) — 분류층 직전 1280차원 특징만 뽑는 ONNX(basket_backbone.onnx)
  2) 현장 사진으로 '빈 바구니(empty)' / '상품 있음(items)' 두 부류를 찍어 두면
     파이에서 몇 초 만에 분류기(로지스틱 회귀)를 학습한다. 사진마다 좌우 반전·밝기·위치 변형을 더해 적은 장수로도 버티게 함.
  3) 검사할 때는 프레임 3장의 '상품 있음 확률'을 평균해 0.5 이상이면 상품 있음.

필요한 것: basket_backbone.onnx (프로젝트 파일 pickup/ 에 있음) + onnxruntime(권장) 또는 OpenCV(cv2.dnn)
학습 사진: data/basket_data/empty/*.jpg, data/basket_data/items/*.jpg (나중에 PC에서 YOLO를 다시 학습할 때도 그대로 씀)

단독 시험:
  python3 core/basket_ai.py --add empty -n 10      # 빈 바구니를 10장 (0.5초 간격, 바구니를 조금씩 움직이기)
  python3 core/basket_ai.py --add items -n 10      # 상품 1~3개를 바꿔 가며 10장
  python3 core/basket_ai.py --train                # 학습 + 교차 검증 정확도
  python3 core/basket_ai.py --check                # 지금 화면 판정
"""
import glob
import json
import os
import time

import numpy as np

LABELS = ("empty", "items")
MIN_PER_CLASS = 3


_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # pickup/
DEFAULT_MODEL = os.path.join(_ROOT, "models", "basket_backbone.onnx")
DEFAULT_DATA = os.path.join(_ROOT, "data", "basket_data")


class BasketAI:
    def __init__(self, model_path=DEFAULT_MODEL, data_dir=DEFAULT_DATA, roi=None, log=print):
        self.model_path = model_path
        self.data_dir = data_dir
        self.roi = roi                      # "x,y,w,h" 또는 None
        self.log = log
        self.backend = None
        self.net = None
        self.W = None                       # (1280,) 가중치
        self.b = 0.0
        self.mu = None                      # 특징 평균 (정규화)
        self.info = {"trained": False, "empty": 0, "items": 0, "cv_acc": None, "backend": None}
        self._cache = {}                    # 파일 경로 → 특징 목록
        for lb in LABELS:
            os.makedirs(os.path.join(data_dir, lb), exist_ok=True)

    # ---------- 백본 ----------
    def ready_model(self):
        if self.net is not None:
            return True
        if not os.path.exists(self.model_path):
            self.log("AI 모델 파일 없음:", self.model_path)
            return False
        try:
            import onnxruntime as ort
            self.net = ort.InferenceSession(self.model_path, providers=["CPUExecutionProvider"])
            self.backend = "onnxruntime"
        except Exception:
            import cv2
            self.net = cv2.dnn.readNetFromONNX(self.model_path)
            self.backend = "cv2.dnn"
        self.info["backend"] = self.backend
        self.log("AI 백본 로드:", self.model_path, "·", self.backend)
        return True

    def _crop(self, frame):
        if self.roi:
            x, y, w, h = [int(v) for v in str(self.roi).split(",")]
            frame = frame[y:y + h, x:x + w]
        return frame

    def _feat(self, bgr_list):
        """BGR 이미지 목록 → L2 정규화된 특징 (N,1280)"""
        import cv2
        blob = cv2.dnn.blobFromImages([self._crop(f) for f in bgr_list], 1 / 255.0, (224, 224), swapRB=True)
        out = []
        for i in range(blob.shape[0]):              # 모델 입력은 배치 1 (오래된 OpenCV와도 호환)
            x = blob[i:i + 1]
            if self.backend == "onnxruntime":
                out.append(self.net.run(None, {self.net.get_inputs()[0].name: x})[0].reshape(-1))
            else:
                self.net.setInput(x)
                out.append(self.net.forward().reshape(-1))
        out = np.stack(out)
        out = out.reshape(len(bgr_list), -1).astype(np.float32)
        return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-6)

    @staticmethod
    def _augment(img):
        """적은 사진으로 버티게: 원본 + 좌우 반전 + 밝게/어둡게 + 살짝 이동·확대"""
        import cv2
        h, w = img.shape[:2]
        outs = [img, cv2.flip(img, 1),
                cv2.convertScaleAbs(img, alpha=1.0, beta=30),
                cv2.convertScaleAbs(img, alpha=0.8, beta=-20)]
        dx, dy = int(w * 0.06), int(h * 0.06)
        outs.append(cv2.resize(img[dy:h - dy, dx:w - dx], (w, h)))
        M = np.float32([[1, 0, dx], [0, 1, -dy]])
        outs.append(cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_REFLECT))
        return outs

    # ---------- 데이터 ----------
    def files(self, label):
        return sorted(glob.glob(os.path.join(self.data_dir, label, "*.jpg")))

    def add(self, frame, label):
        import cv2
        assert label in LABELS
        path = os.path.join(self.data_dir, label, time.strftime("%m%d_%H%M%S") + f"_{int(time.time()*1000)%1000:03d}.jpg")
        cv2.imwrite(path, frame)
        self.info[label] = len(self.files(label))
        return path

    def reset(self, label=None):
        for lb in ([label] if label else LABELS):
            for p in self.files(lb):
                os.remove(p)
            self.info[lb] = 0
        self.W, self.info["trained"], self.info["cv_acc"] = None, False, None
        self._cache.clear()

    def _feats_for(self, path):
        import cv2
        if path not in self._cache:
            img = cv2.imread(path)
            self._cache[path] = self._feat(self._augment(img)) if img is not None else np.zeros((0, 1280), np.float32)
        return self._cache[path]

    # ---------- 학습 ----------
    @staticmethod
    def _fit(X, y, l2=1e-4, iters=1500, lr=2.0):
        """로지스틱 회귀 (numpy 경사 하강)"""
        mu = X.mean(0)
        Xc = X - mu
        W = np.zeros(X.shape[1], np.float32)
        b = 0.0
        pos = max(y.mean(), 1e-3)
        sw = np.where(y == 1, 0.5 / pos, 0.5 / max(1 - pos, 1e-3))      # 부류 균형
        for _ in range(iters):
            z = Xc @ W + b
            p = 1 / (1 + np.exp(-z))
            g = (p - y) * sw
            W -= lr * (Xc.T @ g / len(y) + l2 * W)
            b -= lr * g.mean()
        return W, b, mu

    def train(self):
        if not self.ready_model():
            return False, "모델 파일 없음"
        groups = {lb: self.files(lb) for lb in LABELS}
        for lb in LABELS:
            self.info[lb] = len(groups[lb])
        if min(len(v) for v in groups.values()) < MIN_PER_CLASS:
            return False, f"사진 부족 (빈 {self.info['empty']} · 상품 {self.info['items']}, 각 {MIN_PER_CLASS}장 이상)"
        paths = [(p, 0) for p in groups["empty"]] + [(p, 1) for p in groups["items"]]
        F = [self._feats_for(p) for p, _ in paths]
        # 사진 단위 교차 검증 (최대 5묶음) — 같은 사진의 변형이 시험에 섞이지 않게
        k = min(5, len(paths))
        idx = np.arange(len(paths))
        np.random.default_rng(0).shuffle(idx)
        correct = 0
        for fold in range(k):
            te = set(idx[fold::k].tolist())
            Xtr = np.concatenate([F[i] for i in range(len(paths)) if i not in te])
            ytr = np.concatenate([np.full(len(F[i]), paths[i][1], np.float32) for i in range(len(paths)) if i not in te])
            if len(set(ytr.tolist())) < 2:
                continue
            W, b, mu = self._fit(Xtr, ytr)
            for i in te:
                p = 1 / (1 + np.exp(-((F[i][:1] - mu) @ W + b)))[0]     # 원본 1장으로 시험
                correct += int((p >= 0.5) == bool(paths[i][1]))
        X = np.concatenate(F)
        y = np.concatenate([np.full(len(F[i]), paths[i][1], np.float32) for i in range(len(paths))])
        self.W, self.b, self.mu = self._fit(X, y)
        self.info.update(trained=True, cv_acc=round(correct / len(paths), 3), trained_at=time.strftime("%H:%M:%S"))
        self._save()
        return True, f"학습 완료 · 사진 빈 {self.info['empty']} / 상품 {self.info['items']} · 교차 검증 정확도 {self.info['cv_acc']*100:.0f}%"

    def _save(self):
        np.savez(os.path.join(self.data_dir, "classifier.npz"), W=self.W, b=self.b, mu=self.mu)
        with open(os.path.join(self.data_dir, "classifier.json"), "w", encoding="utf-8") as f:
            json.dump(self.info, f, ensure_ascii=False)

    def load(self):
        """저장된 분류기 불러오기 (재시작 시)"""
        for lb in LABELS:
            self.info[lb] = len(self.files(lb))
        p = os.path.join(self.data_dir, "classifier.npz")
        if os.path.exists(p):
            z = np.load(p)
            self.W, self.b, self.mu = z["W"], float(z["b"]), z["mu"]
            try:
                with open(os.path.join(self.data_dir, "classifier.json"), encoding="utf-8") as f:
                    self.info.update(json.load(f))
            except Exception:
                pass
            self.info["trained"] = True
        return self.info["trained"]

    # ---------- 판정 ----------
    def ready(self):
        return self.W is not None and self.ready_model()

    def predict(self, frames):
        """BGR 프레임 목록 → {'empty', 'p_items', 'conf'}"""
        Fm = self._feat(frames)
        p = 1 / (1 + np.exp(-((Fm - self.mu) @ self.W + self.b)))
        pm = float(p.mean())
        return {"empty": pm < 0.5, "p_items": round(pm, 3), "conf": round(abs(pm - 0.5) * 2, 3)}

    def status(self):
        for lb in LABELS:
            self.info[lb] = len(self.files(lb))
        return dict(self.info)


# ---------------------------------------------------------------------
if __name__ == "__main__":
    import argparse
    import cv2
    ap = argparse.ArgumentParser()
    ap.add_argument("--cam", default="auto", help="웹캠1 장치 (auto = by-path 첫 번째)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--data", default=DEFAULT_DATA)
    ap.add_argument("--roi", default=None)
    ap.add_argument("--add", choices=LABELS)
    ap.add_argument("-n", type=int, default=5)
    ap.add_argument("--train", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    ai = BasketAI(a.model, a.data, a.roi)
    ai.load()
    cam = None
    if a.add or a.check:
        dev = a.cam
        if dev == "auto":
            c = sorted(glob.glob("/dev/v4l/by-path/*video-index0"))
            dev = c[0] if c else 0
        cam = cv2.VideoCapture(dev, cv2.CAP_V4L2) if isinstance(dev, str) else cv2.VideoCapture(dev)
        for _ in range(5):
            cam.read()
    if a.add:
        for i in range(a.n):
            ok, f = cam.read()
            if ok:
                print(i + 1, ai.add(f, a.add))
            time.sleep(0.5)
    if a.train or a.add:
        print(ai.train()[1])
    if a.check:
        fr = [cam.read()[1] for _ in range(3)]
        print(ai.predict([f for f in fr if f is not None]) if ai.ready() else "학습 먼저 (--train)")

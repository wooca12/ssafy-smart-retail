#!/usr/bin/env python3
"""파이용 ONNX 검출기 — ultralytics 없이 onnxruntime + OpenCV 만으로 상품 개수를 센다.
YOLO11 detect ONNX 출력 (1, 4+클래스수, N) 을 읽어 점수 임계값 → NMS → 원래 사진 좌표로 되돌린다.
사용(코드에서):  det = BasketDetector("best.onnx", imgsz=640, conf=0.25);  n, boxes = det.detect(frame)
"""
import cv2
import numpy as np


def letterbox(img, size):
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    nw, nh = round(w * r), round(h * r)
    px, py = (size - nw) // 2, (size - nh) // 2
    out = np.full((size, size, 3), 114, np.uint8)
    out[py:py + nh, px:px + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return out, r, px, py


def postprocess(out, r, px, py, shape, conf=0.25, iou=0.5):
    """out: (1,C,N) 또는 (1,N,C). 반환 [(x1,y1,x2,y2,score), ...] (원래 사진 좌표)"""
    o = np.asarray(out)[0]
    if o.shape[0] > o.shape[1]:          # (N, C) 로 나온 경우
        o = o.T
    scores = o[4:].max(0)                # 클래스가 하나면 그 점수, 여럿이면 가장 큰 점수
    k = scores >= conf
    if not k.any():
        return []
    b, s = o[:4, k].T, scores[k]
    xywh = np.stack([b[:, 0] - b[:, 2] / 2, b[:, 1] - b[:, 3] / 2, b[:, 2], b[:, 3]], 1)
    keep = cv2.dnn.NMSBoxes(xywh.tolist(), s.tolist(), conf, iou)
    H, W = shape[:2]
    res = []
    for i in np.array(keep).reshape(-1):
        x, y, w, h = xywh[i]
        x1, y1 = np.clip((x - px) / r, 0, W), np.clip((y - py) / r, 0, H)
        x2, y2 = np.clip((x + w - px) / r, 0, W), np.clip((y + h - py) / r, 0, H)
        res.append((float(x1), float(y1), float(x2), float(y2), float(s[i])))
    return res


class BasketDetector:
    def __init__(self, path, imgsz=640, conf=0.25, iou=0.5, threads=4, min_area=0.0, roi=None):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])
        self.inp = self.sess.get_inputs()[0].name
        self.imgsz, self.conf, self.iou = imgsz, conf, iou
        self.min_area, self.roi = min_area, roi           # 화면 대비 최소 넓이 · (x,y,w,h) 0~1 안에 중심이 있는 박스만

    def raw(self, frame):
        img, r, px, py = letterbox(frame, self.imgsz)
        x = np.ascontiguousarray(img[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        return self.sess.run(None, {self.inp: x})[0], r, px, py

    def detect(self, frame, conf=None):
        out, r, px, py = self.raw(frame)
        boxes = postprocess(out, r, px, py, frame.shape, self.conf if conf is None else conf, self.iou)
        H, W = frame.shape[:2]
        if self.min_area > 0:
            boxes = [b for b in boxes if (b[2] - b[0]) * (b[3] - b[1]) / (W * H) >= self.min_area]
        if self.roi:
            rx, ry, rw, rh = self.roi
            boxes = [b for b in boxes if rx <= (b[0] + b[2]) / 2 / W <= rx + rw and ry <= (b[1] + b[3]) / 2 / H <= ry + rh]
        return len(boxes), boxes

    def count_frames(self, frames):
        """프레임 여러 장의 개수 중앙값 (깜빡임 방지) → (개수, 장별 개수)"""
        ns = [self.detect(f)[0] for f in frames]
        return int(np.median(ns)), ns

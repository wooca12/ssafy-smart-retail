# -*- coding: utf-8 -*-
"""Pure drive logic extracted from 1218-4 notebook. No widget initialization."""
import math
import numpy as np

DRIVE_OUTPUT = .15
STEERING_GAIN = .20
MAX_MOTOR_COMMAND = .30
FRAME_TIMEOUT = 1.0
STOP_CONFIRM_FRAMES = 2
EXIT_FRAMES = 5
APPROACH_LOSS_MARGIN = .03
STATIONS = dict.fromkeys(range(6))

def make_predictor(path):
    import numpy as np
    import torch
    import torchvision
    from PIL import Image
    from torchvision.transforms import functional as TF

    if not torch.cuda.is_available():
        raise RuntimeError('Jetson Jupyter 커널에서 CUDA가 활성화된 PyTorch를 확인하세요.')

    device = torch.device('cuda')
    model = torchvision.models.resnet18(pretrained=False)
    model.fc = torch.nn.Linear(512, 2)
    model.load_state_dict(torch.load(str(path), map_location='cpu'))
    model = model.to(device).eval().half()
    mean = torch.tensor([0.485, 0.456, 0.406]).to(device).half()[:, None, None]
    std = torch.tensor([0.229, 0.224, 0.225]).to(device).half()[:, None, None]

    def predict(frame):
        # TrainModel.ipynb는 채널을 BGR로 뒤집고 정규화한다.
        image = TF.resize(Image.fromarray(frame), (224, 224))
        tensor = TF.to_tensor(image).to(device).half()
        with torch.no_grad():
            xy = model(((tensor - mean) / std).unsqueeze(0)).float().cpu().numpy()[0]
        if not np.isfinite(xy).all() or np.any(np.abs(xy) > 1):
            raise ValueError('예측 좌표 범위 오류: {}'.format(xy))
        return float(xy[0]), float(xy[1])

    return predict

def marker_positions(corners, ids, height):
    import cv2
    centers = {}
    sizes = {}
    if ids is not None:
        for quad, marker_id in zip(corners, ids.ravel()):
            marker_id = int(marker_id)
            if marker_id not in STATIONS:
                continue
            quad = quad.reshape(4, 2)
            size = cv2.contourArea(quad)
            if size > sizes.get(marker_id, 0):
                sizes[marker_id] = size
                centers[marker_id] = float(quad[:, 1].mean() / (height - 1))
    return centers


class StationStop:
    def __init__(self):
        self.blocked = {}
        self.hits = {}
        self.near = None
        self.missing = 0

    def depart(self, visible, positions):
        self.hits.clear()
        self.near = None
        self.missing = 0
        # A marker below its stop line at departure can already be underneath the vehicle.
        for marker_id, center in visible.items():
            if marker_id in positions and center >= positions[marker_id]:
                self.blocked[marker_id] = 0

    def detect(self, visible, positions):
        for marker_id in tuple(self.blocked):
            if marker_id in visible:
                self.blocked[marker_id] = 0
            else:
                self.blocked[marker_id] += 1
                if self.blocked[marker_id] >= EXIT_FRAMES:
                    del self.blocked[marker_id]
        candidates = {i: y for i, y in visible.items() if i in positions and i not in self.blocked}
        self.hits = {i: self.hits.get(i, 0) + 1 for i in candidates}
        if self.near is not None and self.near[0] not in candidates:
            self.missing += 1
            if self.missing >= STOP_CONFIRM_FRAMES:
                marker_id, center = self.near
                return marker_id, center, "정지선 부근에서 마커 소실"
        else:
            self.missing = 0

        reached = [(center - positions[i], i, center) for i, center in candidates.items()
                   if center >= positions[i] and self.hits[i] >= STOP_CONFIRM_FRAMES]
        if reached:
            _, marker_id, center = min(reached)
            return marker_id, center, "저장한 정지 위치 도달"
        approaching = [(center - positions[i], i, center) for i, center in candidates.items()
                       if self.hits[i] >= STOP_CONFIRM_FRAMES
                       and positions[i] - APPROACH_LOSS_MARGIN <= center < positions[i]]
        if approaching:
            _, marker_id, center = max(approaching)
            self.near = marker_id, center
        elif self.near is not None and self.near[0] in candidates:
            self.near = None
        return None


def make_basic_marker_detector(cv2):
    import numpy as np

    # First six entries of OpenCV's DICT_4X4_50, in marker ID order.
    codes = ((181, 50), (15, 154), (51, 45), (153, 70), (84, 158), (121, 205))
    pattern_ids = {}
    for marker_id, code in enumerate(codes):
        bits = np.unpackbits(np.array(code, dtype=np.uint8)).reshape(4, 4)
        for quarter_turn in range(4):
            pattern_ids[np.packbits(np.rot90(bits, quarter_turn)).tobytes()] = marker_id

    # The warp includes a one-module white margin outside the black border.
    module_px = 12
    patch_size = module_px * 8
    inner_lo = module_px
    inner_hi = module_px * 7 - 1
    canonical = np.float32([[inner_lo, inner_lo], [inner_hi, inner_lo],
                            [inner_hi, inner_hi], [inner_lo, inner_hi]])

    def decode(gray, quad):
        center = quad.mean(axis=0)
        angles = np.arctan2(quad[:, 1] - center[1], quad[:, 0] - center[0])
        quad = quad[np.argsort(angles)]
        transform = cv2.getPerspectiveTransform(quad, canonical)
        patch = cv2.warpPerspective(gray, transform, (patch_size, patch_size),
                                    borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        inner = patch[inner_lo:inner_hi+1, inner_lo:inner_hi+1]
        dark, light = np.percentile(inner, (10, 90))
        if light - dark < 30:
            return None
        level, _ = cv2.threshold(inner, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        # Sample cell interiors to leave room for blur and small corner errors.
        cells = (patch.reshape(8, module_px, 8, module_px)[:, 3:-3, :, 3:-3]
                 > level).mean(axis=(1, 3))
        border = np.concatenate((cells[1, 1:7], cells[6, 1:7],
                                 cells[2:6, 1], cells[2:6, 6]))
        if np.any(border > .25):
            return None
        rim = (cells[0, 1:7], cells[7, 1:7], cells[1:7, 0], cells[1:7, 7])
        if sum(side.mean() >= .65 for side in rim) < 3:
            return None
        payload = cells[2:6, 2:6]
        if np.any((payload > .30) & (payload < .70)):
            return None
        marker_id = pattern_ids.get(np.packbits(payload >= .5).tobytes())
        return None if marker_id is None else (marker_id, quad)

    def detect(gray):
        adaptive = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                                        cv2.THRESH_BINARY_INV, 21, 7)
        _, global_mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        detections = []
        for mask in (adaptive, global_mask):
            contours = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[-2]
            for contour in contours:
                if cv2.contourArea(contour) < 280:
                    continue
                perimeter = cv2.arcLength(contour, True)
                polygon = cv2.approxPolyDP(contour, perimeter * .035, True)
                if len(polygon) != 4 or not cv2.isContourConvex(polygon):
                    continue
                quad = polygon.reshape(4, 2).astype(np.float32)
                side = float(np.linalg.norm(np.roll(quad, 1, axis=0) - quad, axis=1).min())
                if side < 24:
                    continue
                decoded = decode(gray, quad)
                if decoded is None:
                    continue
                marker_id, quad = decoded
                center = quad.mean(axis=0)
                if any(np.linalg.norm(center - prior.mean(axis=0)) < side * .25
                       for _, prior in detections):
                    continue
                detections.append((marker_id, quad))
        if not detections:
            return [], None, []
        corners = [quad.reshape(1, 4, 2) for _, quad in detections]
        ids = np.array([[marker_id] for marker_id, _ in detections], dtype=np.int32)
        return corners, ids, []

    return detect


def make_marker_detector(cv2):
    aruco = getattr(cv2, 'aruco', None)
    if aruco is None:
        print(f'OpenCV {cv2.__version__} · 기본 검출기 사용 (DICT_4X4_50, ID 0~5)')
        return make_basic_marker_detector(cv2)
    dictionary_get = getattr(aruco, 'getPredefinedDictionary', None)
    if dictionary_get is None:
        dictionary_get = aruco.Dictionary_get
    dictionary = dictionary_get(aruco.DICT_4X4_50)
    if hasattr(aruco, 'ArucoDetector'):
        return aruco.ArucoDetector(dictionary).detectMarkers

    def detect(gray):
        return aruco.detectMarkers(gray, dictionary)

    return detect




def steering(x, y):
    angle = math.atan2(x, max(1.0 - y, .1))
    limit = .8 * DRIVE_OUTPUT
    correction = max(-limit, min(limit, STEERING_GAIN * angle))
    left, right = DRIVE_OUTPUT + correction, DRIVE_OUTPUT - correction
    scale = min(1.0, MAX_MOTOR_COMMAND / max(left, right))
    return left * scale, right * scale

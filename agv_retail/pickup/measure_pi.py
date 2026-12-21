#!/usr/bin/env python3
"""파이에서 ONNX 검출기의 속도·메모리·정확도를 잰다 → measurement.csv (AICore 2회차 성능 기록표와 같은 형식).
사용: python3 measure_pi.py --model best.onnx --imgsz 640 --conf 0.7 --data basket_data --manifest manifest.json --gt gt_counts.json --name det640
(여러 모델을 돌리면 measurement.csv 에 한 줄씩 이어 붙는다)
"""
from jsonio import load_json
import argparse, csv, json, os, statistics as st, time
import cv2
import numpy as np
from det_onnx import BasketDetector


def rss_mb():
    for ln in open("/proc/self/status"):
        if ln.startswith("VmRSS"):
            return int(ln.split()[1]) / 1024
    return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--conf", type=float, default=0.7)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--data", default="basket_data")
    ap.add_argument("--manifest", default="manifest.json")
    ap.add_argument("--gt", default="gt_counts.json")
    ap.add_argument("--runs", type=int, default=50)
    ap.add_argument("--min-area", type=float, default=0.0)
    ap.add_argument("--roi", default=None, help="x,y,w,h (0~1)")
    ap.add_argument("--name", default="det")
    ap.add_argument("--out", default="measurement.csv")
    a = ap.parse_args()
    man = load_json(a.manifest)
    gt = load_json(a.gt)
    # PC(Windows)에서 만든 manifest 는 경로가 items\\a.jpg 처럼 역슬래시라 파이(리눅스)용으로 바꿈
    norm = lambda r: r.replace("\\", "/")
    test = [(norm(r), l) for r, l in man["test"]]
    gt = {norm(k): v for k, v in gt.items()}
    m0 = rss_mb()
    det = BasketDetector(a.model, a.imgsz, a.conf, threads=a.threads, min_area=a.min_area,
                         roi=[float(v) for v in a.roi.split(",")] if a.roi else None)
    mem = rss_mb() - m0
    imgs = [cv2.imread(os.path.join(a.data, r)) for r, _ in test[:a.runs + 5]]
    miss = [r for (r, _), im in zip(test, imgs) if im is None]
    if miss:
        raise SystemExit(f"사진을 못 읽음 {len(miss)}장 (예: {os.path.join(a.data, miss[0])}) — --data 경로 확인")
    for im in imgs[:3]:
        det.detect(im)
    ts = []
    for im in imgs[3:]:
        t0 = time.perf_counter(); det.detect(im); ts.append((time.perf_counter() - t0) * 1000)
    mem_peak = rss_mb() - m0
    fp = fn = ne = ni = 0; diffs = []
    print(f"속도 측정 끝: 평균 {st.mean(ts):.0f} ms/장. 이제 시험 사진 {len(test)}장 판정 중 (약 {len(test) * st.mean(ts) / 1000 / 60:.1f}분)…", flush=True)
    for i, (r, l) in enumerate(test, 1):
        if i % 50 == 0 or i == len(test):
            print(f"  판정 {i}/{len(test)}", flush=True)
        im = cv2.imread(os.path.join(a.data, r))
        if im is None:                     # 앞 50장 밖의 사진이 안 읽히면 건너뛰고 알림
            print("읽기 실패:", os.path.join(a.data, r)); continue
        n = det.detect(im)[0]
        if l == 0:
            ne += 1; fp += n > 0
        else:
            ni += 1; fn += n == 0
        if r in gt:
            diffs.append(n - gt[r])
    d = np.array(diffs)
    row = {"name": a.name, "model_mb": round(os.path.getsize(a.model) / 1e6, 1), "imgsz": a.imgsz,
           "threads": a.threads, "conf": a.conf, "min_area": a.min_area, "roi": a.roi or "", "infer_ms_mean": round(st.mean(ts), 1),
           "infer_ms_p95": round(float(np.percentile(ts, 95)), 1), "fps": round(1000 / st.mean(ts), 1),
           "mem_load_mb": round(mem, 0), "mem_peak_mb": round(mem_peak, 0),
           "verdict_acc": round(1 - (fp + fn) / (ne + ni), 4), "false_alarm": round(fp / max(ne, 1), 4),
           "miss": round(fn / max(ni, 1), 4),
           "count_exact": round(float((d == 0).mean()), 4) if len(d) else "", "count_mae": round(float(np.abs(d).mean()), 3) if len(d) else ""}
    new = not os.path.exists(a.out)
    with open(a.out, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    print(json.dumps(row, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()


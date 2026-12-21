#!/usr/bin/env python3
"""초점 자동 비교 — 디스펜서2·3(CSI 카메라)의 렌즈 값을 35 → 15로 바꿔 가며 사진·인식 결과를 저장한다.

실행 (station.py · find_focus.py는 끈 상태에서. 카메라는 한 프로그램만 쓸 수 있음)
  python3 focus_sweep.py                    # 디스펜서2·3, 35 → 15, 1씩
  python3 focus_sweep.py --disp 2           # 디스펜서2만
  python3 focus_sweep.py --step 0.5         # 0.5 간격
  python3 focus_sweep.py --start 40 --end 20
  python3 focus_sweep.py --nolight          # 조명 없이

결과 (sweep_날짜_시각/ 폴더)
  d2/lens_35.0.jpg …      렌즈 값마다 원본 사진(1280×720)
  sheet_d2.jpg            렌즈 값별 비교 시트(값 · 거리 · 선명도 막대 · 인식 결과, 최고값 초록 테두리)
  results.csv             disp, lens, 거리cm, 선명도, 인식횟수/시도, 바코드, 방법
노트북으로 가져오기: scp -r pi@192.168.219.53:~/agv_retail/station/sweep_* .

선명도 = 바코드 영역(인식되면 그 위치, 안 되면 화면 가운데)의 라플라시안 분산. 같은 장면끼리 비교용 상대값.
LensPosition은 디옵터(1/거리m) → 거리 ≈ 100/값 cm (35 ≈ 2.9cm, 15 ≈ 6.7cm).
"""
import argparse, csv, os, time
from datetime import datetime

import cv2

from common import Lights, parse_disps, open_picam, set_lens, robust_decode, sharpness, CAMERA_OF

ap = argparse.ArgumentParser(description="CSI 카메라 초점 값 자동 비교")
ap.add_argument("--disp", default="2,3", help="2, 3, 2,3 (기본 2,3 — CSI 카메라만)")
ap.add_argument("--start", type=float, default=35.0, help="시작 렌즈 값 (기본 35)")
ap.add_argument("--end", type=float, default=15.0, help="끝 렌즈 값 (기본 15)")
ap.add_argument("--step", type=float, default=1.0, help="간격 (기본 1)")
ap.add_argument("--reads", type=int, default=3, help="렌즈 값마다 인식 시도 횟수 (기본 3)")
ap.add_argument("--settle", type=float, default=0.6, help="렌즈 이동 후 기다리는 초 (기본 0.6)")
ap.add_argument("--nolight", action="store_true", help="조명 끄고 시험")
ap.add_argument("--out", default=None, help="저장 폴더 (기본 sweep_날짜_시각)")
args = ap.parse_args()

disps = [n for n in parse_disps(args.disp, allowed=(2, 3)) if CAMERA_OF[n] != "usb"]
step = abs(args.step) if args.start <= args.end else -abs(args.step)
lens_values, v = [], args.start
while (v <= args.end + 1e-9) if step > 0 else (v >= args.end - 1e-9):
    lens_values.append(round(v, 2))
    v += step
out = args.out or datetime.now().strftime("sweep_%Y%m%d_%H%M%S")
os.makedirs(out, exist_ok=True)
print(f"디스펜서 {disps} · 렌즈 {lens_values[0]} → {lens_values[-1]} ({len(lens_values)}단계) · 저장: {out}/")

lights = Lights(disps, enabled=not args.nolight)
rows = []


def barcode_roi(frame):
    """바코드 위치를 찾아 그 영역만 잘라 선명도를 잰다. 못 찾으면 화면 가운데."""
    try:
        from pyzbar.pyzbar import decode, ZBarSymbol
        import cv2
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        r = decode(g, symbols=[ZBarSymbol.CODE128])
        if r:
            x, y, w, h = r[0].rect
            pad = max(8, h // 4)
            return frame[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
    except Exception:
        pass
    H, W = frame.shape[:2]
    return frame[H // 4:H * 3 // 4, W // 4:W * 3 // 4]


def contact_sheet(n, items, path):
    """렌즈 값별 사진을 한 장으로: 값 · 거리 · 선명도 막대 · 인식 결과."""
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for f in ("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(f):
            font = ImageFont.truetype(f, 22)
            break
    font = font or ImageFont.load_default()
    TW, TH, LH, pad, cols = 400, 225, 64, 10, 5
    rws = -(-len(items) // cols)
    sheet = Image.new("RGB", (cols * (TW + pad) + pad, rws * (TH + LH + pad) + pad), (20, 24, 28))
    d = ImageDraw.Draw(sheet)
    ok_items = [it for it in items if it["ok"]]
    best = max(ok_items or items, key=lambda it: it["sharp"])
    mx = max(it["sharp"] for it in items) or 1
    for k, it in enumerate(items):
        r, c = divmod(k, cols)
        x, y = pad + c * (TW + pad), pad + r * (TH + LH + pad)
        im = Image.open(it["file"]).convert("RGB").resize((TW, TH))
        sheet.paste(im, (x, y + LH))
        col = (80, 220, 120) if it is best else ((230, 235, 240) if it["ok"] else (240, 110, 100))
        if it is best:
            d.rectangle([x - 4, y - 4, x + TW + 3, y + LH + TH + 3], outline=col, width=4)
        d.text((x + 4, y + 2), f"lens {it['lens']:g} (~{it['cm']:.1f}cm)  {it['code'] or 'NO READ'} {it['hit']}/{args.reads}",
               font=font, fill=col)
        bw = int(170 * it["sharp"] / mx)
        d.rectangle([x + 4, y + 36, x + 4 + bw, y + 54], fill=col)
        d.text((x + 12 + bw, y + 32), f"sharp {it['sharp']:.0f}" + (" BEST" if it is best else ""), font=font, fill=col)
    sheet.save(path, quality=88)
    return best


try:
    for n in disps:
        print(f"--- 디스펜서{n} (카메라{n}) ---")
        try:
            cam = open_picam(n)
        except Exception as e:
            print(f"카메라{n} 열기 실패: {e}")
            continue
        os.makedirs(f"{out}/d{n}", exist_ok=True)
        items = []
        try:
            if not args.nolight:
                lights.on(n)
            for lens in lens_values:
                set_lens(cam, lens)
                time.sleep(args.settle)
                frame = cam.capture_array()            # RGB888 = 메모리상 BGR → cv2로 바로 저장 가능
                hit, code, how = 0, None, None
                for i in range(args.reads):
                    f = frame if i == 0 else cam.capture_array()
                    c, m = robust_decode(f)
                    if c:
                        hit += 1
                        code, how = code or c, how or m
                path = f"{out}/d{n}/lens_{lens:04.1f}.jpg"
                cv2.imwrite(path, frame)
                s = sharpness(barcode_roi(frame))
                cm = 100.0 / lens if lens > 0 else float("inf")
                actual = cam.capture_metadata().get("LensPosition", lens)
                items.append(dict(lens=lens, cm=cm, sharp=s, hit=hit, ok=hit > 0, code=code, file=path))
                rows.append([n, lens, round(float(actual), 2), round(cm, 2), round(s, 1), f"{hit}/{args.reads}", code or "", how or ""])
                print(f"[D{n}] lens {lens:5.1f} (실제 {float(actual):5.2f}, ≈{cm:.1f}cm) · sharp {s:7.1f} · "
                      f"{hit}/{args.reads} {code or '인식 실패'}{' (' + how + ')' if how else ''}")
        finally:
            lights.off(n)
            cam.stop()
            cam.close()
        if items:
            best = contact_sheet(n, items, f"{out}/sheet_d{n}.jpg")
            ok = [it["lens"] for it in items if it["ok"]]
            rng = f"{min(ok):g} ~ {max(ok):g}" if ok else "없음"
            print(f"[D{n}] 인식 가능 범위: {rng} · 선명도 최고: lens {best['lens']:g} (≈{best['cm']:.1f}cm) "
                  f"→ station.py --lens{n} {best['lens']:g}   (시트: {out}/sheet_d{n}.jpg)")
finally:
    lights.close()
    if rows:
        with open(f"{out}/results.csv", "w", newline="", encoding="utf-8-sig") as fp:
            w = csv.writer(fp)
            w.writerow(["disp", "lens", "lens_actual", "distance_cm", "sharpness", "reads", "barcode", "method"])
            w.writerows(rows)
        print(f"저장 완료: {out}/results.csv")

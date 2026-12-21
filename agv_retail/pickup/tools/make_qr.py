#!/usr/bin/env python3
"""시험용 주문 QR 만들기 — 노트북·휴대폰 화면에 띄워 웹캠2에 보여 준다.

python3 tools/make_qr.py                       # ORD1(정상) · ORD2(다른 주문) · RETAIL|ORD3|x7k2(토큰) → tools/qr/ 폴더 PNG
python3 tools/make_qr.py ORD-0003 "RETAIL|ORD-0003|x7k2"   # 원하는 내용
필요: pip install qrcode   (PIL 은 이미 있음)
"""
import os, sys

import qrcode

texts = sys.argv[1:] or ["ORD1", "ORD2", "RETAIL|ORD3|x7k2"]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qr")     # tools/qr/ (어디서 실행해도 같은 곳)
os.makedirs(OUT, exist_ok=True)
for t in texts:
    name = "".join(c if c.isalnum() or c in "-_" else "_" for c in t)
    img = qrcode.make(t, box_size=12, border=4)
    path = os.path.join(OUT, f"{name}.png")
    img.save(path)
    print(path, "←", t)
print("노트북에서 열기: 사진 뷰어로 tools/qr/*.png 를 화면 가득 띄우고 웹캠2 앞 20~30cm")

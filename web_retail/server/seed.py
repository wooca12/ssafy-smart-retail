"""Firestore 처음 채우기 (한 번만 실행, 다시 실행해도 안전)

  python seed.py                         상품 A/B/C · 매장 설정 · 장치 7개 · 주문 번호 카운터 만들기
  python seed.py --admin-uid <UID>       관리자 등록 (Authentication 에서 만든 이메일 계정의 UID)
  python seed.py --stock 3               재고를 3개로 맞춤 (기본: 이미 있으면 재고는 안 건드림)
  python seed.py --clear-orders          시험 주문·이벤트·오류·명령·재고 기록 지우고 번호를 ORD-0001부터 다시
  --key 경로                             서비스 계정 키 (기본 server/serviceAccount.json)
"""
import argparse
from common import connect, PRODUCTS, MAX_STOCK, SETTINGS, DEVICES

ap = argparse.ArgumentParser()
ap.add_argument("--key")
ap.add_argument("--admin-uid", action="append", default=[], help="여러 명이면 여러 번")
ap.add_argument("--stock", type=int, help="재고를 이 값으로 맞춤 (0~5)")
ap.add_argument("--clear-orders", action="store_true")
a = ap.parse_args()

from firebase_admin import firestore
db = connect(a.key)
NOW = firestore.SERVER_TIMESTAMP

# 1) 상품
for sku, p in PRODUCTS.items():
    ref = db.collection("products").document(sku)
    snap = ref.get()
    doc = {**p, "max_stock": MAX_STOCK, "enabled": True, "updated_at": NOW}
    if not snap.exists:
        doc.update(stock=MAX_STOCK if a.stock is None else a.stock, reserved=0)
    elif a.stock is not None:
        doc.update(stock=max(0, min(MAX_STOCK, a.stock)))
    ref.set(doc, merge=True)
    print("상품", sku, p["name"])

# 2) 매장 설정 (이미 있으면 빠진 값만 채움)
ref = db.collection("settings").document("store")
cur = ref.get().to_dict() or {}
ref.set({**SETTINGS, **cur, "updated_at": NOW}, merge=True)
print("설정 settings/store")

# 3) 장치
for did, d in DEVICES.items():
    db.collection("devices").document(did).set({**d, "state": "unknown"}, merge=True)
print("장치", len(DEVICES), "개")

# 4) 주문 번호 카운터
cref = db.collection("counters").document("orders")
if a.clear_orders or not cref.get().exists:
    cref.set({"next": 1})
    print("주문 번호 카운터 → ORD-0001")

# 5) 관리자
for uid in a.admin_uid:
    db.collection("admins").document(uid).set({"created_at": NOW})
    print("관리자 등록", uid)

# 6) 시험 기록 지우기
def wipe(col, sub=()):
    n = 0
    for d in db.collection(col).stream():
        for s in sub:
            for x in d.reference.collection(s).stream():
                x.reference.delete()
        d.reference.delete(); n += 1
    print(f"지움 {col}: {n}")

if a.clear_orders:
    wipe("orders", ("units", "secret"))
    for c in ("events", "errors", "commands", "stock_logs"):
        wipe(c)
    for sku in PRODUCTS:
        db.collection("products").document(sku).update({"reserved": 0})
print("완료")

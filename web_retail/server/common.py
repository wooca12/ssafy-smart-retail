"""PC 서버 스크립트 공통: 서비스 계정 키로 Firestore 연결 + 매장 기본값

서비스 계정 키(JSON)는 Firebase 콘솔 → 프로젝트 설정 → 서비스 계정 → "새 비공개 키 생성" 으로 받는다.
이 파일은 DB 전체를 마음대로 바꿀 수 있는 열쇠라 깃에 올리면 안 된다 (.gitignore 에 들어 있음).
"""
import os, sys

DEFAULT_KEY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "serviceAccount.json")

# 상품 표시값은 매대 가격표(package_wrap/make_shelf_label3.py)와 같게
PRODUCTS = {
    "A": dict(brand="보태닉글로우", name="센텔라 카밍 세럼", vol="50ml", price=32000, sale_price=21900, disp_no=1,
              color="#f3ecdf", desc="병풀 추출물이 예민해진 피부를 진정시켜 주는 가벼운 세럼이에요."),
    "B": dict(brand="허바 레지나", name="펩타이드 퍼밍 크림", vol="50ml", price=28000, sale_price=19600, disp_no=2,
              color="#dfece2", desc="펩타이드 성분으로 탄력을 채워 주는 영양 크림이에요."),
    "C": dict(brand="비타 보타니카", name="비타민C 브라이트닝 에센스", vol="30ml", price=25000, sale_price=17500, disp_no=3,
              color="#fbeacd", desc="비타민C로 칙칙한 피부 톤을 맑게 가꿔 주는 에센스예요."),
}
MAX_STOCK = 5          # 디스펜서 매거진 한 칸 = 5개

SETTINGS = dict(receipt_timeout_s=600, max_qty_per_item=2, max_items_per_order=3, pickup_no=1,
                disp_enabled={"1": True, "2": True, "3": True})

# 장치 목록 (IP는 12/17~18 사용자 확정값)
DEVICES = {
    "agv-1":      dict(label="AGV", ip="192.168.0.32"),
    "pi-station": dict(label="스테이션 파이 · 브로커", ip="192.168.0.31"),
    "esp32-st":   dict(label="ESP32 모터", ip=None),
    "disp-1":     dict(label="디스펜서 1", ip=None),
    "disp-2":     dict(label="디스펜서 2", ip=None),
    "disp-3":     dict(label="디스펜서 3", ip=None),
    "pi-pickup":  dict(label="픽업대 파이", ip="192.168.0.29"),
}


def connect(key_path=None):
    """firebase-admin 초기화 후 Firestore 클라이언트 반환"""
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
    except ImportError:
        sys.exit("firebase-admin 이 없습니다 →  pip install -r requirements.txt")
    if os.environ.get("FIRESTORE_EMULATOR_HOST"):          # 에뮬레이터: 키 없이 demo- 프로젝트로
        if not firebase_admin._apps:
            from google.auth.credentials import AnonymousCredentials

            class _Anon(credentials.Base):
                def get_credential(self):
                    return AnonymousCredentials()
            firebase_admin.initialize_app(_Anon(), {"projectId": os.environ.get("GCLOUD_PROJECT", "demo-retail")})
        print("에뮬레이터 연결:", os.environ["FIRESTORE_EMULATOR_HOST"])
        return firestore.client()
    key_path = key_path or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") or DEFAULT_KEY
    if not os.path.exists(key_path):
        sys.exit(f"서비스 계정 키가 없습니다: {key_path}\n"
                 "Firebase 콘솔 → 프로젝트 설정 → 서비스 계정 → 새 비공개 키 생성 → server/serviceAccount.json 으로 저장")
    if not firebase_admin._apps:
        firebase_admin.initialize_app(credentials.Certificate(key_path))
    return firestore.client()

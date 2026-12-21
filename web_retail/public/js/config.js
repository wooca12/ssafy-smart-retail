// ─────────────────────────────────────────────────────────────
// Firebase 설정 — 콘솔 > 프로젝트 설정 > 내 앱(웹) > SDK 설정 및 구성 > "구성" 값을 그대로 붙여 넣기
// 손님 웹(/)과 관리자 웹(/admin/)이 이 파일 하나를 같이 쓴다 (Firebase 프로젝트 1개 · Firestore 1개).
// apiKey가 "YOUR_..." 그대로면 Firebase 없이 "데모 모드"(가짜 데이터)로 열린다.
// ─────────────────────────────────────────────────────────────
export const firebaseConfig = {
  apiKey: "AIzaSyDOH8pqPmhgH6A8tZEfTJ_0jNa53QwX5Hc",
  authDomain: "ssafy-smart-retail.firebaseapp.com",
  projectId: "ssafy-smart-retail",
  storageBucket: "ssafy-smart-retail.firebasestorage.app",
  messagingSenderId: "52607661489",
  appId: "1:52607661489:web:173cdcb0cbab28609e7990"
};

// Firebase JS SDK 버전 (강의자료와 같은 CDN 방식)
export const SDK_VERSION = "12.8.0";

const Q = new URLSearchParams(location.search);
// 주소 끝에 ?emu 를 붙이면 내 PC의 Firebase 에뮬레이터(firebase emulators:start)에 연결 (콘솔 설정 없이 시험)
export const EMULATOR = Q.has("emu");
// 주소 끝에 ?demo 를 붙이면 설정이 있어도 데모 모드(가짜 데이터)로 연다
export const DEMO = !EMULATOR && (firebaseConfig.apiKey.startsWith("YOUR_") || Q.has("demo"));

// 매장 규칙 기본값 (실제 값은 Firestore settings/store 문서가 우선)
export const DEFAULT_SETTINGS = {
  receipt_timeout_s: 600,     // 준비 완료 후 수령 대기 시간 (10분)
  max_qty_per_item: 2,        // 상품 1종당 최대 수량
  max_items_per_order: 3,     // 주문 1건 최대 개수 (상품 합)
  pickup_no: 1,               // 픽업대 번호 (번호 없는 고정 키오스크, 기본 1번)
  disp_enabled: { 1: true, 2: true, 3: true },
};

export const NICK_MAX = 8;    // 픽업대 LCD에 뜨는 닉네임 최대 글자 수

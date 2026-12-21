// 손님 웹 · 관리자 웹이 같이 쓰는 이름표 · 계산 함수 (Firebase와 무관)

// AGV 영역 ID (AGV MQTT 명세 12/18) — 공정 단계 번호(step_no)와 숫자가 비슷하니 화면에는 항상 이름으로
export const ZONES = [
  { id: 0, name: "바구니 보관소", color: "#f2c230", x: 840, y: 491 },
  { id: 1, name: "디스펜서 1",   color: "#f08a24", x: 493, y: 841 },
  { id: 2, name: "디스펜서 2",   color: "#36a96b", x: 150, y: 668 },
  { id: 3, name: "디스펜서 3",   color: "#8b5cc7", x: 148, y: 328 },
  { id: 4, name: "고객 픽업대",  color: "#2f6fd1", x: 317, y: 156 },
  { id: 5, name: "대기 장소(홈)", color: "#d8453b", x: 659, y: 148 },
];
export const zoneName = (z) => (z === null || z === undefined ? "확인 전" : (ZONES[z]?.name ?? `영역 ${z}`));

// 공정 단계 번호 (사이트 13-1)
export const STEPS = ["주문 접수", "빈 바구니 픽업", "디스펜서 이동·검사", "배출·투입", "픽업대 이동·밀기", "수령·복귀"];

// 주문 상태 (사이트 15번)
export const ORDER_STATUS = {
  PAID: "결제 완료", ACCEPTED: "접수", PICKING: "피킹 중", READY: "준비 완료",
  PICKED_UP: "수령 완료", HOLD: "지연(HOLD)", FAILED: "실패", EXPIRED: "시간 초과",
};
export const ACTIVE_STATUSES = ["PAID", "ACCEPTED", "PICKING", "HOLD", "READY"];

// 손님 화면 4단계: 접수 → 피킹 중 → 준비 완료 → 수령 완료
export function customerStep(status) {
  return { PAID: 0, ACCEPTED: 0, PICKING: 1, HOLD: 1, READY: 2, PICKED_UP: 3 }[status] ?? 0;
}

// AGV 작업 상태
export const WORK_STATE = {
  IDLE: "대기", MOVING: "이동 중", WORKING: "팔 동작", WAITING: "배출 대기", PAUSED: "정지", FAULT: "오류",
};

// 주행 맵 (키트 매트 998×994mm, 바깥 루프 = 모서리 반경 150mm 둥근 사각형, 반시계 = 공정 순서)
// 위치는 "대기 장소(빨강)에서 반시계로 몇 mm" 하나로 표현한다 (서버 order_sim.py 와 같은 계산)
export const MAP = { w: 998, h: 994, x0: 148, x1: 840, y0: 148, y1: 841, r: 150 };
const R = MAP.r, Q = Math.PI * R / 2;
const SEG = (() => {
  // 아래 변(→) · 오른쪽 아래 모서리 · 오른쪽 변(↑) · 오른쪽 위 모서리 · 위 변(←) · 왼쪽 위 모서리 · 왼쪽 변(↓) · 왼쪽 아래 모서리
  const { x0, x1, y0, y1 } = MAP;
  return [
    { type: "L", ax: x0 + R, ay: y0, bx: x1 - R, by: y0 },
    { type: "C", cx: x1 - R, cy: y0 + R, a0: -Math.PI / 2 },
    { type: "L", ax: x1, ay: y0 + R, bx: x1, by: y1 - R },
    { type: "C", cx: x1 - R, cy: y1 - R, a0: 0 },
    { type: "L", ax: x1 - R, ay: y1, bx: x0 + R, by: y1 },
    { type: "C", cx: x0 + R, cy: y1 - R, a0: Math.PI / 2 },
    { type: "L", ax: x0, ay: y1 - R, bx: x0, by: y0 + R },
    { type: "C", cx: x0 + R, cy: y0 + R, a0: Math.PI },
  ].map((s) => ({ ...s, len: s.type === "L" ? Math.hypot(s.bx - s.ax, s.by - s.ay) : Q }));
})();
const LOOP_FROM_START = SEG.reduce((a, s) => a + s.len, 0);
function rawPoint(u) { // u = 아래 변 왼쪽 끝(x0+R, y0)부터 반시계 거리
  u = ((u % LOOP_FROM_START) + LOOP_FROM_START) % LOOP_FROM_START;
  for (const s of SEG) {
    if (u <= s.len) {
      if (s.type === "L") { const t = u / s.len; return { x: s.ax + (s.bx - s.ax) * t, y: s.ay + (s.by - s.ay) * t }; }
      const a = s.a0 + u / R; return { x: s.cx + R * Math.cos(a), y: s.cy + R * Math.sin(a) };
    }
    u -= s.len;
  }
  return { x: MAP.x0 + R, y: MAP.y0 };
}
function rawOf(x, y) { // 루프 위에서 (x,y)에 가장 가까운 거리값
  let best = 0, bd = 1e9;
  for (let u = 0; u < LOOP_FROM_START; u += 2) { const p = rawPoint(u); const d = Math.hypot(p.x - x, p.y - y); if (d < bd) { bd = d; best = u; } }
  return best;
}
const HOME_RAW = rawOf(ZONES[5].x, ZONES[5].y);
export const LOOP_LEN = LOOP_FROM_START;                    // ≈ 2512mm
export const pointAt = (s) => rawPoint(s + HOME_RAW);       // s = 홈에서 반시계 거리
export const ZONE_S = ZONES.map((z) => (((rawOf(z.x, z.y) - HOME_RAW) % LOOP_LEN) + LOOP_LEN) % LOOP_LEN);
export const forwardDist = (from, to) => (((to - from) % LOOP_LEN) + LOOP_LEN) % LOOP_LEN;

// 형식
export const won = (n) => (n ?? 0).toLocaleString("ko-KR") + "원";
export const pct = (p, s) => Math.round((1 - s / p) * 100);
export const tsMs = (t) => (t?.toMillis ? t.toMillis() : typeof t === "number" ? t : t instanceof Date ? t.getTime() : null);
export function hhmmss(t) { const m = tsMs(t); if (!m) return "-"; const d = new Date(m); return d.toTimeString().slice(0, 8); }
export function hhmm(t) { return hhmmss(t).slice(0, 5); }
export function ago(t) {
  const m = tsMs(t); if (!m) return "-"; const s = Math.max(0, Math.round((Date.now() - m) / 1000));
  return s < 60 ? `${s}초 전` : s < 3600 ? `${Math.floor(s / 60)}분 전` : `${Math.floor(s / 3600)}시간 전`;
}
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const available = (p) => Math.max(0, (p.stock ?? 0) - (p.reserved ?? 0));

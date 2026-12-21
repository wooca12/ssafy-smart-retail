// 데모 모드 — Firebase 없이 화면을 확인하는 가짜 데이터 (firestore-api.js 와 함수 이름·모양이 같다)
// config.js 의 apiKey가 "YOUR_..." 그대로이거나 주소에 ?demo=1 을 붙이면 이 파일이 쓰인다.
// 페이지마다 따로 돌아간다(손님 탭에서 주문해도 관리자 탭에 안 보임). 진짜 연동 확인은 Firestore 모드에서.
import { DEFAULT_SETTINGS, NICK_MAX } from "../config.js";
import { ZONE_S, LOOP_LEN, forwardDist } from "../common.js";

export const MODE = "demo";
export async function init() { startSim(); return MODE; }

const T0 = Date.now();
const S = {
  user: JSON.parse(localStorage.getItem("demo_user") || "null"),
  settings: { ...DEFAULT_SETTINGS },
  products: [
    { id: "A", brand: "보태닉글로우", name: "센텔라 카밍 세럼", vol: "50ml", price: 32000, sale_price: 21900, stock: 4, reserved: 0, max_stock: 5, disp_no: 1, enabled: true, color: "#f3ecdf", desc: "병풀 추출물이 예민해진 피부를 진정시켜 주는 가벼운 세럼이에요." },
    { id: "B", brand: "허바 레지나", name: "펩타이드 퍼밍 크림", vol: "50ml", price: 28000, sale_price: 19600, stock: 5, reserved: 0, max_stock: 5, disp_no: 2, enabled: true, color: "#dfece2", desc: "펩타이드 성분으로 탄력을 채워 주는 영양 크림이에요." },
    { id: "C", brand: "비타 보타니카", name: "비타민C 브라이트닝 에센스", vol: "30ml", price: 25000, sale_price: 17500, stock: 0, reserved: 0, max_stock: 5, disp_no: 3, enabled: true, color: "#fbeacd", desc: "비타민C로 칙칙한 피부 톤을 맑게 가꿔 주는 에센스예요." },
  ],
  orders: [
    mkOrder("o1", "ORD-0001", "하늘", [["A", 1]], "PICKED_UP", -2400, 5),
    mkOrder("o2", "ORD-0002", "민트", [["B", 1], ["A", 1]], "PICKED_UP", -1500, 5),
    mkOrder("o3", "ORD-0003", "우비", [["A", 1], ["B", 1]], "PICKING", -40, 2),
  ],
  units: {},
  events: [], errors: [], stockLogs: [], commands: {},
  devices: [
    dev("agv-1", "AGV", "192.168.0.32", { work_state: "MOVING", zone: 0, to_zone: 1, pos_s: ZONE_S[0], speed: 90, order_id: "ORD-0003", step_no: 2 }),
    dev("pi-station", "스테이션 파이 · 브로커", "192.168.0.31"),
    dev("esp32-st", "ESP32 모터", null),
    dev("disp-1", "디스펜서 1", null), dev("disp-2", "디스펜서 2", null), dev("disp-3", "디스펜서 3", null),
    dev("pi-pickup", "픽업대 파이", "192.168.0.29"),
  ],
};
S.products[0].reserved = 1; S.products[1].reserved = 1;
function mkOrder(id, no, nick, items, status, dt, step) {
  const it = items.map(([sku, qty]) => ({ sku, qty, price: { A: 21900, B: 19600, C: 17500 }[sku] }));
  const c = T0 + dt * 1000;
  return { id, order_no: no, uid: "x" + id, nickname: nick, items: it, total: it.reduce((a, i) => a + i.qty * i.price, 0),
    status, step_no: step, pickup_no: 1, agv_id: "agv-1", created_at: c, updated_at: c, ready_at: status === "PICKED_UP" ? c + 62000 : null, picked_at: status === "PICKED_UP" ? c + 140000 : null };
}
function dev(id, label, ip, extra = {}) { return { id, label, state: "online", ip, last_seen: Date.now(), ...extra }; }
// 지난 기록(통계·로그 화면용)
(function history() {
  let t = T0 - 2500 * 1000, cmd = 30;
  const segs = [[5, 0, 6.1], [0, 1, 6.4], [1, 2, 12.6], [2, 3, 8.2], [3, 4, 7.9], [4, 5, 5.4]];
  for (const no of ["ORD-0001", "ORD-0002"]) {
    for (const [f, to, d] of segs) {
      cmd++; const step = to === 0 ? 1 : to <= 3 ? 2 : to === 4 ? 4 : 5;
      ev(t, "agv-1", no, step, "CMD_START", { cmd: "GOTO", cmd_id: cmd, zone: f, target: to });
      t += d * 1000 * (0.9 + Math.random() * 0.2);
      ev(t, "agv-1", no, step, "CMD_DONE", { cmd: "GOTO", cmd_id: cmd, zone: to });
      if (to === 0) { cmd++; ev(t, "agv-1", no, 1, "CMD_START", { cmd: "PICK_BASKET", cmd_id: cmd }); t += 7800; ev(t, "agv-1", no, 1, "CMD_DONE", { cmd: "PICK_BASKET", cmd_id: cmd, servo_err: [-1.2, 0.4, 0.8, 2.9, 0.3] }); }
      if (to >= 1 && to <= 3) { ev(t + 1500, "disp-" + to, no, 3, "DROP_OK", { sku: "ABC"[to - 1] }); t += 9000; }
      if (to === 4) { cmd++; ev(t, "agv-1", no, 4, "CMD_START", { cmd: "PLACE_BASKET", cmd_id: cmd }); t += 9100; ev(t, "agv-1", no, 4, "CMD_DONE", { cmd: "PLACE_BASKET", cmd_id: cmd, servo_err: [0.6, -0.3, 1.1, 1.4, 0.2] }); }
    }
    t += 300 * 1000;
  }
  err(T0 - 2100 * 1000, "agv-1", "ORD-0001", 1, "E-AGV-SERVO_OVERLOAD", "보고된 모터 ID의 하중·기구 접촉 확인 후 [재개]", { servo_id: 4 }, true);
  err(T0 - 1300 * 1000, "esp32-st", null, null, "E-NET-OFFLINE", "자동 재연결 → RESUMED", {}, true);
  err(T0 - 95 * 1000, "disp-2", "ORD-0003", 2, "E-DSP-SCAN_MISMATCH", "배출 금지, 직원이 매거진 교정 후 [재개]", { detail: "read=C expected=B" }, false);
  ev(T0 - 600 * 1000, "pi-pickup", "ORD-0002", 5, "QR_VERIFIED", {});
  ev(T0 - 560 * 1000, "pi-pickup", "ORD-0002", 5, "EMPTY_OK", {});
})();
function ev(ts, device_id, order_id, step_no, type, extra = {}) { S.events.unshift({ id: "e" + S.events.length, ts, recv_ts: ts, device_id, order_id, step_no, type, ...extra }); }
function err(ts, device_id, order_id, step_no, code, action, extra = {}, ack = false) { S.errors.unshift({ id: "r" + S.errors.length, ts, device_id, order_id, step_no, code, action, ack, ...extra }); }

// 아주 작은 구독 장치
const subs = new Set();
const sub = (fn) => { subs.add(fn); fn(); return () => subs.delete(fn); };
const emit = () => subs.forEach((f) => { try { f(); } catch (e) { console.error(e); } });
const clone = (x) => JSON.parse(JSON.stringify(x));

// ── 인증 ──
export function onUser(cb) { setTimeout(() => cb(S.user), 0); return () => {}; }
export async function loginNickname(n) {
  n = String(n).trim().slice(0, NICK_MAX); if (!n) throw new Error("닉네임을 입력해 주세요");
  S.user = { uid: "demo", nickname: n, anonymous: true }; localStorage.setItem("demo_user", JSON.stringify(S.user)); return S.user;
}
export async function adminLogin() { S.user = { uid: "admin-demo", email: "admin@demo" }; return S.user.uid; }
export async function isAdmin() { return true; }
export async function logout() { S.user = null; localStorage.removeItem("demo_user"); }

// ── 상품·설정 ──
export const watchProducts = (cb) => sub(() => cb(clone(S.products)));
export const watchSettings = (cb) => sub(() => cb(clone(S.settings)));
export async function saveSettings(p) { Object.assign(S.settings, p); emit(); }
export async function updateProduct(sku, p) { Object.assign(S.products.find((x) => x.id === sku), p); emit(); }
export async function changeStock(sku, mode, value, by) {
  const p = S.products.find((x) => x.id === sku); const before = p.stock;
  let after = mode === "add" ? before + value : mode === "set" ? value : p.max_stock;
  after = Math.max(p.reserved, Math.min(p.max_stock, after)); p.stock = after;
  if (after !== before) S.stockLogs.unshift({ id: "s" + S.stockLogs.length, sku, before, after, delta: after - before, reason: mode === "refill" ? "REFILL" : "ADMIN_ADD", by, ts: Date.now() });
  emit(); return after;
}
export const watchStockLogs = (cb) => sub(() => cb(clone(S.stockLogs.slice(0, 20))));

// ── 주문 ──
export async function createOrder(user, items, products) {
  const price = Object.fromEntries(products.map((p) => [p.id, p.sale_price]));
  const it = items.map((i) => ({ sku: i.sku, qty: i.qty, price: price[i.sku] }));
  const o = { id: "d" + Date.now(), uid: user.uid, nickname: user.nickname, items: it, total: it.reduce((a, i) => a + i.qty * i.price, 0), status: "PAID", step_no: 0, created_at: Date.now(), updated_at: Date.now() };
  S.orders.unshift(o); emit(); runDemoOrder(o); return o.id;
}
export const watchMyLatestOrder = (uid, cb) => sub(() => cb(clone(S.orders.filter((o) => o.uid === uid).sort((a, b) => b.created_at - a.created_at)[0] || null)));
export const watchQr = (id, cb) => sub(() => { const o = S.orders.find((x) => x.id === id); cb(o?.qr || null); });
export const watchOrders = (cb) => sub(() => cb(clone(S.orders)));
export const watchUnits = (id, cb) => sub(() => {
  const o = S.orders.find((x) => x.id === id); if (!o) return cb([]);
  const u = []; o.items.forEach((i) => { for (let k = 0; k < i.qty; k++) u.push({ id: String(u.length), sku: i.sku, disp_no: "ABC".indexOf(i.sku) + 1,
    state: o.status === "PICKED_UP" || o.status === "READY" ? "DROP_OK" : o.status === "HOLD" && i.sku === "B" ? "FAIL" : u.length === 0 && o.step_no >= 2 ? "DROP_OK" : "WAIT" }); });
  cb(u);
});
export const watchEvents = (cb, { orderId = null, n = 100 } = {}) => sub(() => cb(clone(S.events.filter((e) => !orderId || e.order_id === orderId).slice(0, n))));
export const watchErrors = (cb, n = 50) => sub(() => cb(clone(S.errors.slice(0, n))));
export async function ackError(id, by) { const e = S.errors.find((x) => x.id === id); if (e) { e.ack = true; e.ack_by = by; e.ack_ts = Date.now(); } emit(); }
export const watchDevices = (cb) => sub(() => cb(clone(S.devices)));
export async function sendCommand(c, by) {
  const id = "c" + Date.now(); S.commands[id] = { ...c, by, status: "PENDING", ts: Date.now() }; emit();
  setTimeout(() => { S.commands[id].status = "SENT"; emit(); }, 400);
  setTimeout(() => {
    const agv = S.devices[0];
    if (c.cmd === "STOP") agv.work_state = "PAUSED";
    if (c.cmd === "RESUME") agv.work_state = agv.to_zone != null ? "MOVING" : "IDLE";
    if (c.cmd === "GOTO") { agv.to_zone = c.target_zone; agv.work_state = "MOVING"; }
    if (c.cmd === "ORDER_RESUME") { const o = S.orders.find((x) => x.order_no === c.order_id || x.id === c.order_id); if (o) o.status = "PICKING"; S.errors.forEach((e) => { if (e.order_id === c.order_id) e.ack = true; }); }
    S.commands[id].status = "DONE"; ev(Date.now(), c.target === "server" ? "server" : c.target, c.order_id || null, null, "CMD_DONE", { cmd: c.cmd }); emit();
  }, 1300);
  return id;
}
export const watchCommand = (id, cb) => sub(() => cb(S.commands[id] ? clone(S.commands[id]) : null));

// ── 움직임 흉내 ──
let simStarted = false;
function startSim() {
  if (simStarted) return; simStarted = true;
  const route = [0, 1, 2, 3, 4, 5];
  setInterval(() => {
    const agv = S.devices[0]; agv.last_seen = Date.now();
    S.devices.forEach((d) => { if (d.state === "online") d.last_seen = Date.now() - Math.random() * 3000; });
    if (agv.work_state === "MOVING" && agv.to_zone != null) {
      const target = ZONE_S[agv.to_zone];
      const left = forwardDist(agv.pos_s, target);
      agv.speed = 85 + Math.random() * 20;
      if (left <= agv.speed) {
        agv.pos_s = target; agv.zone = agv.to_zone; agv.work_state = "WAITING";
        ev(Date.now(), "agv-1", agv.order_id, agv.step_no, "CMD_DONE", { cmd: "GOTO", zone: agv.zone });
        setTimeout(() => { // 2.5초 머문 뒤 다음 영역으로 (데모 순환)
          if (agv.work_state !== "WAITING") return;
          const nz = route[(route.indexOf(agv.zone) + 1) % route.length];
          agv.to_zone = nz; agv.work_state = "MOVING";
          ev(Date.now(), "agv-1", agv.order_id, agv.step_no, "CMD_START", { cmd: "GOTO", zone: agv.zone, target: nz }); emit();
        }, 2500);
      } else agv.pos_s = (agv.pos_s + agv.speed) % LOOP_LEN;
      agv.pos_ts = Date.now();
    }
    emit();
  }, 1000);
}
function runDemoOrder(o) {
  const p = (sku) => S.products.find((x) => x.id === sku);
  const at = (ms, fn) => setTimeout(() => { fn(); o.updated_at = Date.now(); emit(); }, ms);
  at(1200, () => { o.status = "ACCEPTED"; o.order_no = "ORD-" + String(S.orders.length).padStart(4, "0"); o.pickup_no = 1; o.items.forEach((i) => (p(i.sku).reserved += i.qty)); });
  at(3500, () => { o.status = "PICKING"; o.step_no = 2; });
  at(9000, () => { o.items.forEach((i) => { p(i.sku).stock -= i.qty; p(i.sku).reserved -= i.qty; }); o.step_no = 4; });
  at(12000, () => {
    o.status = "READY"; o.step_no = 5; o.ready_at = Date.now(); o.expires_at = Date.now() + S.settings.receipt_timeout_s * 1000;
    const token = Math.random().toString(36).slice(2, 6); o.qr = { token, qr_text: `RETAIL|${o.order_no}|${token}` };
  });
  at(40000, () => { o.status = "PICKED_UP"; o.picked_at = Date.now(); });
}

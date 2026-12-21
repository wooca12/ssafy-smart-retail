// Firestore 실제 연결 — 손님 웹·관리자 웹이 쓰는 함수 모음
// 컬렉션 구조는 사이트 15번 3장(12/18 개정)과 같다. 화면 코드는 이 파일의 함수만 부른다(데모 모드는 mock-api.js가 같은 이름으로 대신함).
import { loadFirebase } from "./firebase.js";
import { DEFAULT_SETTINGS, NICK_MAX } from "../config.js";

export const MODE = "firestore";
let F; // { db, auth, fs, au }
export async function init() { F = await loadFirebase(); return MODE; }

const col = (...p) => F.fs.collection(F.db, ...p);
const docRef = (...p) => F.fs.doc(F.db, ...p);
const now = () => F.fs.serverTimestamp();
const list = (snap) => snap.docs.map((d) => ({ id: d.id, ...d.data() }));
const onErr = (where) => (e) => console.error(`[firestore] ${where}`, e.code || "", e.message);

// ── 인증 ───────────────────────────────────────────────
// 손님: 익명 로그인(자동) + 닉네임만 users/{uid} 에 저장
export function onUser(cb) {
  return F.au.onAuthStateChanged(F.auth, async (u) => {
    if (!u) return cb(null);
    let nickname = null;
    try { const s = await F.fs.getDoc(docRef("users", u.uid)); nickname = s.exists() ? s.data().nickname : null; } catch (e) { onErr("users")(e); }
    cb({ uid: u.uid, email: u.email, anonymous: u.isAnonymous, nickname });
  });
}
export async function loginNickname(nickname) {
  nickname = String(nickname).trim().slice(0, NICK_MAX);
  if (!nickname) throw new Error("닉네임을 입력해 주세요");
  const cur = F.auth.currentUser || (await F.au.signInAnonymously(F.auth)).user;
  await F.fs.setDoc(docRef("users", cur.uid), { nickname, created_at: now() }, { merge: true });
  return { uid: cur.uid, nickname, anonymous: true };
}
// 관리자: 이메일 계정 + admins/{uid} 문서가 있어야 관리자 (seed.py --admin-uid 로 등록)
export async function adminLogin(email, password) {
  const { user } = await F.au.signInWithEmailAndPassword(F.auth, email, password);
  return user.uid;
}
export async function isAdmin(uid) {
  try { return (await F.fs.getDoc(docRef("admins", uid))).exists(); } catch { return false; }
}
export const logout = () => F.au.signOut(F.auth);

// ── 상품·재고·설정 ─────────────────────────────────────
export function watchProducts(cb) {
  return F.fs.onSnapshot(F.fs.query(col("products"), F.fs.orderBy("disp_no")), (s) => cb(list(s)), onErr("products"));
}
export function watchSettings(cb) {
  return F.fs.onSnapshot(docRef("settings", "store"), (s) => cb({ ...DEFAULT_SETTINGS, ...(s.data() || {}) }), onErr("settings"));
}
export const saveSettings = (patch) => F.fs.setDoc(docRef("settings", "store"), { ...patch, updated_at: now() }, { merge: true });
export const updateProduct = (sku, patch) => F.fs.updateDoc(docRef("products", sku), { ...patch, updated_at: now() });

// 재고 변경은 트랜잭션 + stock_logs 기록. mode: "add"(delta 더하기) · "set"(값으로) · "refill"(최대로)
export async function changeStock(sku, mode, value, by) {
  return F.fs.runTransaction(F.db, async (tx) => {
    const ref = docRef("products", sku);
    const p = (await tx.get(ref)).data();
    const before = p.stock ?? 0, min = p.reserved ?? 0, max = p.max_stock ?? 5;
    let after = mode === "add" ? before + value : mode === "set" ? value : max;
    after = Math.max(min, Math.min(max, Math.round(after)));   // 예약된 수량 아래로는 못 내림
    if (after === before) return before;
    tx.update(ref, { stock: after, updated_at: now() });
    tx.set(F.fs.doc(col("stock_logs")), {
      sku, before, after, delta: after - before,
      reason: mode === "refill" ? "REFILL" : mode === "set" ? "ADMIN_SET" : "ADMIN_ADD", by: by || null, ts: now(),
    });
    return after;
  });
}
export function watchStockLogs(cb, n = 20) {
  return F.fs.onSnapshot(F.fs.query(col("stock_logs"), F.fs.orderBy("ts", "desc"), F.fs.limit(n)), (s) => cb(list(s)), onErr("stock_logs"));
}

// ── 주문 (손님) ─────────────────────────────────────────
// 손님은 status=PAID 문서만 만든다. 주문 번호(ORD-0001)·가격 재계산·재고 예약은 PC 서버가 접수 때 한다.
export async function createOrder(user, items, products) {
  const price = Object.fromEntries(products.map((p) => [p.id, p.sale_price]));
  const clean = items.map((i) => ({ sku: i.sku, qty: i.qty, price: price[i.sku] ?? 0 }));
  const ref = await F.fs.addDoc(col("orders"), {
    uid: user.uid, nickname: user.nickname, items: clean,
    total: clean.reduce((a, i) => a + i.qty * i.price, 0),
    status: "PAID", step_no: 0, created_at: now(), updated_at: now(),
  });
  return ref.id;
}
// 내 주문 중 가장 최근 것 (진행 중이든 끝났든)
export function watchMyLatestOrder(uid, cb) {
  const q = F.fs.query(col("orders"), F.fs.where("uid", "==", uid), F.fs.orderBy("created_at", "desc"), F.fs.limit(1));
  return F.fs.onSnapshot(q, (s) => cb(list(s)[0] || null), onErr("my orders"));
}
// 수령 QR 원문은 orders/{id}/secret/qr (본인·관리자만 읽기, 서버만 쓰기)
export function watchQr(orderId, cb) {
  return F.fs.onSnapshot(docRef("orders", orderId, "secret", "qr"), (s) => cb(s.exists() ? s.data() : null), onErr("qr"));
}

// ── 주문·로그 (관리자) ───────────────────────────────────
export function watchOrders(cb, n = 50) {
  return F.fs.onSnapshot(F.fs.query(col("orders"), F.fs.orderBy("created_at", "desc"), F.fs.limit(n)), (s) => cb(list(s)), onErr("orders"));
}
export function watchUnits(orderId, cb) {
  return F.fs.onSnapshot(col("orders", orderId, "units"), (s) => cb(list(s)), onErr("units"));
}
export function watchEvents(cb, { orderId = null, n = 100 } = {}) {
  const parts = [col("events")];
  if (orderId) parts.push(F.fs.where("order_id", "==", orderId));
  parts.push(F.fs.orderBy("ts", "desc"), F.fs.limit(n));
  return F.fs.onSnapshot(F.fs.query(...parts), (s) => cb(list(s)), onErr("events"));
}
export function watchErrors(cb, n = 50) {
  return F.fs.onSnapshot(F.fs.query(col("errors"), F.fs.orderBy("ts", "desc"), F.fs.limit(n)), (s) => cb(list(s)), onErr("errors"));
}
export const ackError = (id, by) => F.fs.updateDoc(docRef("errors", id), { ack: true, ack_by: by || null, ack_ts: now() });
export function watchDevices(cb) {
  return F.fs.onSnapshot(col("devices"), (s) => cb(list(s)), onErr("devices"));
}

// ── 명령 (관리자 → 서버 → MQTT) ─────────────────────────
// {target:"agv-1", cmd:"STOP"|"RESUME"} · 홈 = {target:"agv-1", cmd:"GOTO", target_zone:5} · HOLD 재개 = {target:"server", cmd:"ORDER_RESUME", order_id}
export async function sendCommand(c, by) {
  const ref = await F.fs.addDoc(col("commands"), { ...c, by: by || null, status: "PENDING", ts: now() });
  return ref.id;
}
export function watchCommand(id, cb) {
  return F.fs.onSnapshot(docRef("commands", id), (s) => cb(s.data() || null), onErr("command"));
}

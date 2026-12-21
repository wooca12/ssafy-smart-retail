// 손님 모바일 웹 — 화면 전환(#/home 등), 이벤트, Firestore 구독
import { api } from "../data/api.js";
import { DEFAULT_SETTINGS, NICK_MAX } from "../config.js";
import { available } from "../common.js";
import { icon } from "../icons.js";
import { cart } from "./cart.js";
import { startScanner, stopScanner } from "./scanner.js";
import * as V from "./views.js";

const app = document.getElementById("app");
const st = { mode: null, user: null, products: [], settings: { ...DEFAULT_SETTINGS }, order: null, qr: null, sheet: 0, sheetMsg: "", pay: false, q: "" };
let unsubOrder = null, unsubQr = null, lastStatus = null, timer = null;

function toast(msg) {
  const t = document.createElement("div"); t.className = "toast"; t.innerHTML = `${icon("check")} ${msg}`;
  document.body.appendChild(t); setTimeout(() => t.remove(), 2200);
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b); // 바뀐 게 없으면 다시 그리지 않음
const route = () => (location.hash.replace(/^#\//, "") || "home").split("/");
const activeOrder = () => st.order && ["PAID", "ACCEPTED", "PICKING", "HOLD", "READY"].includes(st.order.status);

function render() {
  const [page, arg] = route();
  const demo = st.mode === "demo" ? '<div class="demo">데모 모드 — config.js에 Firebase 설정을 넣으면 실제 Firestore에 연결돼요</div>' : "";
  if (!st.user?.nickname) { app.innerHTML = demo + V.login(); bindLogin(); return; }
  if (page !== "scan") stopScanner();
  let html = "", tab = -1;
  if (page === "scan") html = V.scanner();
  else if (page === "p") {
    const p = st.products.find((x) => x.id === arg);
    html = p ? V.product(p, st.sheet, cart.count(), st.sheetMsg) : `<div class="pad"><p class="sub">등록되지 않은 상품이에요 (${arg})</p><a href="#/home">홈으로</a></div>`;
  } else if (page === "cart") {
    const P = Object.fromEntries(st.products.map((p) => [p.id, p]));
    const tot = cart.items().reduce((a, i) => a + (P[i.sku]?.sale_price || 0) * i.qty, 0);
    html = V.cartView(cart.items(), st.products, st.settings, activeOrder()) + (st.pay ? V.payConfirm(tot) : ""); tab = 1;
  }
  else if (page === "order") { html = V.order(st.order, st.products, st.user, st.qr, st.settings); tab = 2; }
  else { html = V.home(st.user, st.products, st.order, st.q); tab = 0; }
  app.innerHTML = demo + html + (tab >= 0 ? V.tabbar(tab, cart.count()) : "");
  if (page === "scan") openScanner();
  const q = app.querySelector("#q"); if (q) q.oninput = () => { st.q = q.value; const pos = q.selectionStart; render(); const n = app.querySelector("#q"); n.focus(); n.setSelectionRange(pos, pos); };
}

function bindLogin() {
  const inp = app.querySelector("#nick"), cnt = app.querySelector("#cnt");
  inp.oninput = () => (cnt.textContent = `${inp.value.length}/${NICK_MAX}`);
  inp.onkeydown = (e) => e.key === "Enter" && doLogin();
  inp.focus();
}
async function doLogin() {
  const v = app.querySelector("#nick").value;
  try { st.user = await api.loginNickname(v); watchMine(); location.hash = "#/home"; render(); }
  catch (e) { app.innerHTML = V.login(e.message || "로그인하지 못했어요 (Firebase 익명 로그인이 켜져 있는지 확인)"); bindLogin(); }
}

async function openScanner() {
  await startScanner("reader", (code) => {
    const sku = code.toUpperCase();
    if (st.products.some((p) => p.id === sku)) { stopScanner(); st.sheet = 1; st.sheetMsg = checkAdd(sku); location.hash = `#/p/${sku}`; }
    else { const t = app.querySelector(".camtxt b"); if (t) t.textContent = "등록되지 않은 상품이에요"; }
  }, (msg) => { app.innerHTML = V.scanner(msg); });
}
function checkAdd(sku) {
  const p = st.products.find((x) => x.id === sku); if (!p) return "";
  return cart.canAdd(sku, available(p), st.settings) || "";
}

// 버튼 처리 (data-act)
app.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]"); if (!b) return;
  const act = b.dataset.act, [page, arg] = route();
  if (act === "login") return doLogin();
  if (act === "scan") { st.sheet = 0; location.hash = "#/scan"; return; }
  if (act === "closeScan") { await stopScanner(); location.hash = "#/home"; return; }
  if (act === "openSheet") { st.sheet = 1; st.sheetMsg = checkAdd(arg); return render(); }
  if (act === "closeSheet") { st.sheet = 0; st.pay = false; return render(); }          // 배경·×·아니오 = 카드만 닫힘
  if (act === "addYes") { cart.add(arg); st.sheet = 2; return render(); }
  if (act === "goCart") { st.sheet = 0; location.hash = "#/cart"; return; }
  if (act === "inc") { const p = st.products.find((x) => x.id === b.dataset.sku); const m = cart.canAdd(p.id, available(p), st.settings); if (m) return toast(m); cart.add(p.id); return render(); }
  if (act === "dec") { cart.add(b.dataset.sku, -1); return render(); }
  if (act === "del") { cart.remove(b.dataset.sku); return render(); }
  if (act === "pay") { st.pay = true; return render(); }
  if (act === "payYes") {
    b.disabled = true;
    try { await api.createOrder(st.user, cart.items(), st.products); cart.clear(); st.pay = false; toast("결제가 완료됐어요"); location.hash = "#/order"; }
    catch (err) { console.error(err); st.pay = false; render(); toast("주문을 보내지 못했어요"); }
  }
});
window.addEventListener("hashchange", () => { if (!route()[0].startsWith("p")) st.sheet = 0; render(); });
window.addEventListener("offline", () => document.body.insertAdjacentHTML("afterbegin", '<div class="offline" id="off">연결이 불안정해요</div>'));
window.addEventListener("online", () => document.getElementById("off")?.remove());

function watchMine() {
  unsubOrder?.();
  unsubOrder = api.watchMyLatestOrder(st.user.uid, (o) => {
    if (same(st.order, o)) return;
    st.order = o;
    if (o && o.status === "READY" && lastStatus && lastStatus !== "READY") notifyReady();
    lastStatus = o?.status || null;
    unsubQr?.(); unsubQr = null; st.qr = null;
    if (o && o.status === "READY") unsubQr = api.watchQr(o.id, (q) => { if (same(st.qr, q)) return; st.qr = q; if (route()[0] === "order") render(); });
    if (route()[0] !== "scan") render();
  });
}
function notifyReady() { // 준비 완료 알림: 진동 + 소리 + 제목 깜빡임 (웹 푸시 없이, 화면이 열려 있을 때)
  try { navigator.vibrate?.([300, 120, 300]); } catch {}
  try { const c = new AudioContext(), o = c.createOscillator(); o.frequency.value = 880; o.connect(c.destination); o.start(); setTimeout(() => o.stop(), 350); } catch {}
  let n = 0; const t0 = document.title; const iv = setInterval(() => { document.title = n++ % 2 ? t0 : "🔔 준비됐어요!"; if (n > 10) { clearInterval(iv); document.title = t0; } }, 700);
  toast("주문이 준비됐어요");
}

(async function start() {
  st.mode = await api.init();
  api.watchProducts((p) => { if (same(st.products, p)) return; st.products = p; if (route()[0] !== "scan") render(); });
  api.watchSettings((s) => (st.settings = s));
  api.onUser((u) => { st.user = u; if (u?.nickname) watchMine(); render(); });
  timer = setInterval(() => { // 남은 시간 글자만 바꿈
    const el = document.getElementById("left"); if (!el || st.order?.status !== "READY") return;
    const ms = st.order.expires_at?.toMillis ? st.order.expires_at.toMillis() : st.order.expires_at;
    const left = Math.max(0, Math.round(((ms || 0) - Date.now()) / 1000));
    el.textContent = `${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}`;
    el.parentElement.classList.toggle("warn", left <= 120);
  }, 1000);
  render();
})();

// 관리자 웹 — 로그인 · 위쪽 탭 4개 · Firestore 구독 · 버튼 처리
import { api } from "../data/api.js";
import { DEFAULT_SETTINGS } from "../config.js";
import { icon } from "../icons.js";
import { esc } from "../common.js";
import * as Dash from "./dashboard.js";
import * as Orders from "./orders.js";
import * as Stats from "./stats.js";
import * as Stock from "./stock.js";
import { setAgv, startMapLoop } from "./map.js";

const root = document.getElementById("root");
const S = { mode: null, me: null, products: [], settings: { ...DEFAULT_SETTINGS }, orders: [], events: [], errors: [], devices: [], stockLogs: [], cmdState: null };
const ui = { tab: location.hash.slice(2) || "dash", osub: "orders", ofilter: "ALL", orderId: null, orderEvents: [], units: [], edit: null };
const TABS = [["dash", "관제", "map"], ["orders", "주문·로그", "list"], ["stats", "통계", "chart"], ["stock", "재고·상품", "stockI"]];
const unsubs = [];
let unsubOrder = [];

function loginView(err = "") {
  if (!err && root.querySelector("#em")) return;            // 이미 로그인 화면이면 다시 그리지 않음 (입력 중인 값 유지)
  const prevEm = root.querySelector("#em")?.value || "";
  root.innerHTML = `<div class="center"><div class="card login"><h1>${icon("robot")} AGV 관리자</h1><p style="color:var(--sub);font-size:13px">관리자 계정(이메일)으로 로그인</p>
    <form id="lf" style="display:contents"><input type="email" id="em" placeholder="이메일" autocomplete="username"><input type="password" id="pw" placeholder="비밀번호" autocomplete="current-password">
    <button class="b blue" id="go" type="submit">로그인</button></form>${err ? `<p class="err">${esc(err)}</p>` : ""}
    ${S.mode === "demo" ? '<p class="note">데모 모드: 아무 값이나 넣고 로그인</p>' : ""}</div></div>`;
  const go = async () => {
    try { const uid = await api.adminLogin(root.querySelector("#em").value, root.querySelector("#pw").value);
      if (!(await api.isAdmin(uid))) { await api.logout(); return loginView(`관리자 권한이 없어요. seed.py --admin-uid ${uid} 로 등록하세요`); }
    } catch (e) { loginView("로그인 실패: " + (e.code || e.message)); }
  };
  root.querySelector("#em").value = prevEm;
  root.querySelector("#lf").onsubmit = (e) => { e.preventDefault(); go(); };   // 버튼 클릭·Enter 둘 다
}

function shell() {
  const unack = S.errors.filter((e) => !e.ack).length;
  return `<header class="top"><div class="logo">${icon("robot")} AGV 관리자</div>
    <nav class="tabs">${TABS.map(([k, l, ic]) => `<a class="tab ${ui.tab === k ? "on" : ""}" href="#/${k}" style="text-decoration:none">${icon(ic)} ${l}${k === "orders" && unack ? `<span class="cnt">${unack}</span>` : ""}</a>`).join("")}</nav>
    <span class="sp"></span><span class="live ${S.mode === "demo" ? "demo" : ""}"><i></i>${S.mode === "demo" ? "데모 데이터" : "실시간 · Firestore"}</span>
    <span class="who">${esc(S.me?.email || "")} <button class="b sm" id="logout">${icon("logout")} 로그아웃</button></span></header>
    ${navigator.onLine ? "" : '<div class="banner">인터넷 연결 끊김 — Firestore 재연결 중</div>'}
    <div class="wrap" id="view"></div>`;
}

let drawn = "";
function draw(full = false) {
  if (!S.me) return;
  if (full || !document.getElementById("view")) { root.innerHTML = shell(); drawn = ""; root.querySelector("#logout").onclick = () => api.logout().then(() => { S.me = null; loginView(); }); }
  else { const t = document.createElement("div"); t.innerHTML = shell(); root.querySelector(".tabs").innerHTML = t.querySelector(".tabs").innerHTML; }
  const view = document.getElementById("view");
  if (ui.tab === "dash") {
    if (drawn !== "dash") { view.innerHTML = Dash.render(S); drawn = "dash"; startMapLoop(); } else Dash.patch(S);
    setAgv(S.devices.find((d) => d.id === "agv-1"));
  } else {
    drawn = ui.tab;
    const y = window.scrollY;
    view.innerHTML = ui.tab === "orders" ? Orders.render(S, ui) : ui.tab === "stats" ? Stats.render(S) : Stock.render(S, ui);
    window.scrollTo(0, y);
    if (ui.tab === "orders") watchSelected();
  }
}
let pending = 0; const redraw = () => { if (ui.edit) return; cancelAnimationFrame(pending); pending = requestAnimationFrame(() => draw()); }; // 수정 중에는 다시 그리지 않음

let watchedId = null;
function watchSelected() {
  const o0 = S.orders.find((x) => x.id === ui.orderId);
  const key = ui.orderId + "|" + (o0?.order_no || "");      // 접수되어 주문 번호가 생기면 다시 구독
  if (key === watchedId) return; watchedId = key;
  unsubOrder.forEach((u) => u()); unsubOrder = [];
  if (!ui.orderId) return;
  const o = S.orders.find((x) => x.id === ui.orderId);
  unsubOrder.push(api.watchUnits(ui.orderId, (u) => { ui.units = u; redraw(); }));
  unsubOrder.push(api.watchEvents((e) => { ui.orderEvents = e; redraw(); }, { orderId: o?.order_no || ui.orderId, n: 200 }));
}

// 명령 보내기 (정지·재개·홈 = 확인창 → commands → 상태 표시)
function confirmBox(text, ok) {
  const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div class="card"><b style="font-size:16px">${text}</b><p>서버가 MQTT로 AGV에 전달해요.</p><div class="row"><button class="b" id="no">취소</button><button class="b blue" id="yes">확인</button></div></div>`;
  document.body.appendChild(m); m.querySelector("#no").onclick = () => m.remove(); m.querySelector("#yes").onclick = () => { m.remove(); ok(); };
}
async function sendCmd(c, label) {
  S.cmdState = { text: `${label} 보냄…`, cls: "" }; redraw();
  const id = await api.sendCommand(c, S.me.email);
  const un = api.watchCommand(id, (d) => {
    if (!d) return;
    S.cmdState = d.status === "DONE" ? { text: `${label} 완료 ✓`, cls: "ok" } : ["REJECTED", "FAIL"].includes(d.status) ? { text: `${label} ${d.status === "REJECTED" ? "거절됨" : "실패"}`, cls: "bad" } : { text: `${label} ${d.status === "SENT" ? "전달 중…" : "보냄…"}`, cls: "" };
    redraw(); if (["DONE", "REJECTED", "FAIL"].includes(d.status)) { un?.(); setTimeout(() => { S.cmdState = null; redraw(); }, 6000); }
  });
}

root.addEventListener("click", async (e) => {
  const t = e.target.closest("button,[data-enable],[data-disp],[data-sub]"); if (!t) return;
  const d = t.dataset;
  if (d.cmd) {
    const map = { STOP: [{ target: "agv-1", cmd: "STOP" }, "정지", "AGV를 정지할까요?"], RESUME: [{ target: "agv-1", cmd: "RESUME" }, "재개", "AGV를 재개할까요?"], HOME: [{ target: "agv-1", cmd: "GOTO", target_zone: 5 }, "홈", "AGV를 대기 장소(홈)로 보낼까요?"] }[d.cmd];
    return confirmBox(map[2], () => sendCmd(map[0], map[1]));
  }
  if (d.resume) return confirmBox(`${d.resume} 주문을 재개할까요?`, () => sendCmd({ target: "server", cmd: "ORDER_RESUME", order_id: d.resume }, "주문 재개"));
  if (d.sub) { ui.osub = d.sub; return draw(); }
  if (d.oid) { ui.orderId = d.oid; ui.orderEvents = []; ui.units = []; return draw(); }
  if (d.ack) return api.ackError(d.ack, S.me.email);
  if (d.stock) return api.changeStock(d.stock, d.mode, Number(d.v || 0), S.me.email).catch((er) => alert(er.message));
  if (d.enable) { const p = S.products.find((x) => x.id === d.enable); return api.updateProduct(p.id, { enabled: !p.enabled }); }
  if (d.edit) { ui.edit = d.edit; return draw(); }
  if (t.hasAttribute("data-editoff")) { ui.edit = null; return draw(); }
  if (d.save) {
    const v = (id) => root.querySelector("#" + id).value;
    await api.updateProduct(d.save, { brand: v("e_brand"), name: v("e_name"), vol: v("e_vol"), price: Number(v("e_price")), sale_price: Number(v("e_sale")), desc: v("e_desc") });
    ui.edit = null; return draw();
  }
  if (d.disp) { t.classList.toggle("on"); return; }
  if (t.hasAttribute("data-savesettings")) {
    const n = (id) => Number(root.querySelector("#" + id).value);
    const de = {}; root.querySelectorAll("[data-disp]").forEach((x) => (de[x.dataset.disp] = x.classList.contains("on")));
    await api.saveSettings({ receipt_timeout_s: n("s_to"), max_qty_per_item: n("s_mi"), max_items_per_order: n("s_mo"), disp_enabled: de });
    t.textContent = "저장됨 ✓"; setTimeout(() => (t.textContent = "설정 저장"), 1500);
  }
});
root.addEventListener("change", (e) => { if (e.target.id === "ofilter") { ui.ofilter = e.target.value; ui.orderId = null; draw(); } });
window.addEventListener("hashchange", () => { ui.tab = location.hash.slice(2) || "dash"; ui.edit = null; draw(true); });
window.addEventListener("online", () => draw(true)); window.addEventListener("offline", () => draw(true));

function subscribeAll() {
  unsubs.forEach((u) => u()); unsubs.length = 0;
  unsubs.push(api.watchProducts((v) => { S.products = v; redraw(); }));
  unsubs.push(api.watchSettings((v) => { S.settings = v; if (ui.tab !== "stock") redraw(); }));
  unsubs.push(api.watchOrders((v) => { S.orders = v; redraw(); }));
  unsubs.push(api.watchEvents((v) => { S.events = v; redraw(); }, { n: 300 }));
  unsubs.push(api.watchErrors((v) => { S.errors = v; redraw(); }));
  unsubs.push(api.watchDevices((v) => { S.devices = v; setAgv(v.find((d) => d.id === "agv-1")); if (ui.tab === "dash") redraw(); }));
  unsubs.push(api.watchStockLogs((v) => { S.stockLogs = v; if (ui.tab === "stock") redraw(); }));
}

(async function start() {
  S.mode = await api.init();
  api.onUser(async (u) => {
    if (u && !u.anonymous && (await api.isAdmin(u.uid))) { S.me = u; subscribeAll(); draw(true); }
    else { S.me = null; loginView(); }
  });
  if (S.mode === "demo") { await api.adminLogin(); S.me = { uid: "admin-demo", email: "admin@demo" }; subscribeAll(); draw(true); }
})();

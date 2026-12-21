// ② 주문·로그 — 주문 목록 · 선택한 주문의 단계 타임라인·배출 결과 · HOLD [재개] / 오류 표(확인 처리) · 이벤트 표
import { STEPS, ORDER_STATUS, zoneName, esc, hhmmss, tsMs, won } from "../common.js";

const ST_CHIP = { PAID: "", ACCEPTED: "", PICKING: "blue", READY: "ok", PICKED_UP: "ok", HOLD: "warn", FAILED: "bad", EXPIRED: "bad" };

export function render(S, ui) {
  const list = S.orders.filter((o) => ui.ofilter === "ALL" || o.status === ui.ofilter);
  const sel = S.orders.find((o) => o.id === ui.orderId) || list[0] || null;
  if (sel && ui.orderId !== sel.id) ui.orderId = sel.id;   // 처음엔 맨 위 주문을 선택 (단위·이벤트 구독이 따라오게)
  if (sel) ui.orderId = sel.id;
  return `<div class="subtabs">${[["orders", "주문"], ["errors", `오류 ${S.errors.filter((e) => !e.ack).length ? `(${S.errors.filter((e) => !e.ack).length})` : ""}`], ["events", "이벤트"]].map(([k, l]) => `<button data-sub="${k}" class="${ui.osub === k ? "on" : ""}">${l}</button>`).join("")}</div>
  ${ui.osub === "errors" ? errors(S) : ui.osub === "events" ? events(S, ui) : `<div class="grid split">
    <div class="card"><h3>주문 목록<span class="r">${list.length}건</span></h3>
      <div class="filt"><select id="ofilter">${["ALL", ...Object.keys(ORDER_STATUS)].map((k) => `<option value="${k}" ${ui.ofilter === k ? "selected" : ""}>${k === "ALL" ? "전체" : ORDER_STATUS[k]}</option>`).join("")}</select></div>
      <div class="olist">${list.map((o) => `<button class="oi ${sel && o.id === sel.id ? "on" : ""}" data-oid="${o.id}"><div><b class="mono">${esc(o.order_no || "(접수 전)")}</b><small>${esc(o.nickname || "")} · ${hhmmss(o.created_at)}</small></div><span class="chip ${ST_CHIP[o.status]}">${ORDER_STATUS[o.status] || o.status}</span></button>`).join("") || '<p class="empty">주문 없음</p>'}</div></div>
    <div class="card" id="odetail">${detail(sel, S, ui)}</div></div>`}`;
}

export function detail(o, S, ui) {
  if (!o) return '<p class="empty">주문을 고르세요</p>';
  const evs = (ui.orderEvents || []).slice().sort((a, b) => tsMs(a.ts) - tsMs(b.ts));
  // 단계별 시작·끝 = 그 step_no 이벤트의 첫 시각 ~ 마지막 시각
  let t0 = Math.min(tsMs(o.created_at) || Infinity, ...evs.map((e) => tsMs(e.ts) || Infinity));  // 접수와 첫 이벤트 중 빠른 쪽
  if (!isFinite(t0)) t0 = Date.now();
  const tEnd = Math.max(t0 + 1000, ...evs.map((e) => tsMs(e.ts)), tsMs(o.ready_at) || 0);
  const rows = STEPS.map((name, i) => {
    const se = evs.filter((e) => e.step_no === i); if (!se.length) return { name, i };
    const a = tsMs(se[0].ts), b = tsMs(se[se.length - 1].ts);
    return { name, i, a, b, resumed: se.some((e) => e.type === "RESUMED") };
  });
  const span = tEnd - t0;
  return `<h3><span class="mono" style="font-size:15px">${esc(o.order_no || o.id)}</span><span class="chip ${ST_CHIP[o.status]}">${ORDER_STATUS[o.status]}</span>
    <span style="font-weight:500;color:var(--sub)">${esc(o.nickname || "")} · ${esc(o.agv_id || "agv-1")} · 픽업대 ${o.pickup_no ?? "-"}번</span>
    ${o.status === "HOLD" ? `<button class="b blue sm" data-resume="${esc(o.order_no || o.id)}" style="margin-left:auto">HOLD 재개</button>` : ""}</h3>
  <div class="row" style="gap:18px;color:var(--sub);font-size:13px;margin-bottom:14px">
    <span>품목 ${o.items.map((i) => `<b>${i.sku}</b>×${i.qty}`).join(", ")}</span><span>합계 ${won(o.total)}</span><span>접수 ${hhmmss(o.created_at)}</span>
    <span>준비 완료 ${hhmmss(o.ready_at)}</span><span>수령 ${hhmmss(o.picked_at)}</span>${o.error_code ? `<span style="color:var(--bad)">오류 ${esc(o.error_code)}</span>` : ""}</div>
  <b style="font-size:13px">단계 타임라인</b>
  <div class="tl">${rows.map((r) => `<div class="tlr"><span>${r.i} ${r.name}</span><div class="tlb">${r.a ? `<b style="left:${((r.a - t0) / span) * 100}%;width:${Math.max(1.5, ((r.b - r.a) / span) * 100)}%;${r.resumed ? "background:var(--warn)" : ""}"></b>` : ""}</div>
    <span class="mono" style="color:var(--mute)">${r.a ? `${Math.round((r.b - r.a) / 1000)}초${r.resumed ? " · RESUMED" : ""}` : "-"}</span></div>`).join("")}</div>
  <b style="font-size:13px;display:block;margin-top:18px">단위별 배출 결과</b>
  <table style="margin-top:6px"><thead><tr><th>#</th><th>상품</th><th>디스펜서</th><th>결과</th></tr></thead><tbody>
    ${(ui.units || []).map((u) => `<tr><td>${u.id}</td><td>${u.sku}</td><td>disp-${u.disp_no}</td><td><span class="chip ${u.state === "DROP_OK" ? "ok" : u.state === "FAIL" ? "bad" : ""}">${u.state}</span></td></tr>`).join("") || '<tr><td colspan="4" class="empty">아직 없음 (서버가 접수하면 생김)</td></tr>'}</tbody></table>
  <b style="font-size:13px;display:block;margin-top:18px">이 주문의 이벤트</b>
  <table style="margin-top:6px"><thead><tr><th>시각</th><th>장치</th><th>단계</th><th>종류</th><th>내용</th></tr></thead><tbody>
    ${evs.slice(-25).reverse().map(evRow).join("") || '<tr><td colspan="5" class="empty">없음</td></tr>'}</tbody></table>`;
}

const evRow = (e) => `<tr><td class="mono">${hhmmss(e.ts)}</td><td>${esc(e.device_id)}</td><td>${e.step_no ?? "-"}</td><td><span class="chip ${e.type === "CMD_DONE" || e.type === "DROP_OK" ? "ok" : e.type === "CMD_START" ? "blue" : e.type === "RESUMED" ? "warn" : e.type.includes("FAIL") || e.type.includes("REJECT") ? "bad" : ""}">${e.type}</span></td>
  <td>${[e.cmd, e.zone != null ? `영역 ${zoneName(e.zone)}` : "", e.target != null ? `→ ${zoneName(e.target)}` : "", e.sku ? `상품 ${e.sku}` : "", e.servo_err ? `서보 오차 [${e.servo_err.join(", ")}]` : "", e.detail || ""].filter(Boolean).map(esc).join(" · ")}</td></tr>`;

function errors(S) {
  return `<div class="card"><h3>오류<span class="r">확인 안 한 오류는 빨간 줄 · 대응 문구는 서버 오류 코드 대응표</span></h3>
  <table><thead><tr><th>시각</th><th>장치(엣지)</th><th>주문</th><th>단계</th><th>코드</th><th>내용</th><th>대응</th><th></th></tr></thead><tbody>
  ${S.errors.map((e) => `<tr class="${e.ack ? "" : "unack"}"><td class="mono">${hhmmss(e.ts)}</td><td>${esc(e.device_id)}</td><td class="mono">${esc(e.order_id || "-")}</td><td>${e.step_no ?? "-"}</td>
    <td class="mono">${esc(e.code)}</td><td>${esc([e.detail, e.servo_id ? `서보 ${e.servo_id}` : ""].filter(Boolean).join(" · "))}</td><td>${esc(e.action || "")}</td>
    <td>${e.ack ? '<span class="chip ok">확인</span>' : `<button class="b sm" data-ack="${e.id}">확인</button>`}</td></tr>`).join("") || '<tr><td colspan="8" class="empty">오류 없음</td></tr>'}</tbody></table></div>`;
}
function events(S) {
  return `<div class="card"><h3>이벤트<span class="r">최근 ${S.events.length}건 · 시간순</span></h3>
  <table><thead><tr><th>시각</th><th>장치</th><th>단계</th><th>종류</th><th>내용</th></tr></thead><tbody>${S.events.map((e) => evRow(e).replace("<tr>", `<tr><!--${esc(e.order_id || "")}-->`)).join("")}</tbody></table></div>`;
}

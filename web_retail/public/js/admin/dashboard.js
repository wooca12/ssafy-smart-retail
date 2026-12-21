// ① 관제 — 숫자 카드 4개 · 매장 맵 시뮬레이션 · 알림 · 장치 상태 · 진행 중 주문 단계 바
import { icon } from "../icons.js";
import { STEPS, WORK_STATE, ORDER_STATUS, ACTIVE_STATUSES, zoneName, esc, ago, hhmmss, tsMs } from "../common.js";
import { mapSvg } from "./map.js";

const DEV_LABEL = { "agv-1": "AGV 1", "pi-station": "스테이션 파이 · 브로커", "esp32-st": "ESP32 모터", "disp-1": "디스펜서 1", "disp-2": "디스펜서 2", "disp-3": "디스펜서 3", "pi-pickup": "픽업대 파이" };
const STALE_MS = 30000; // 30초 넘게 소식 없으면 회색

export function devState(d, errors) {
  const age = Date.now() - (tsMs(d.last_seen) || 0);
  if (d.state === "offline" || age > STALE_MS) return "off";
  if (errors.some((e) => !e.ack && e.device_id === d.id)) return "err";
  return "ok";
}

export function kpis(S) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const t0 = today.getTime();
  const done = S.orders.filter((o) => o.status === "PICKED_UP" && (tsMs(o.created_at) || 0) >= t0);
  const durs = S.orders.filter((o) => o.ready_at && o.created_at).map((o) => (tsMs(o.ready_at) - tsMs(o.created_at)) / 1000);
  const avg = durs.length ? Math.round(durs.reduce((a, b) => a + b, 0) / durs.length) : null;
  const online = S.devices.filter((d) => devState(d, S.errors) !== "off").length;
  const unack = S.errors.filter((e) => !e.ack).length;
  return `<div class="grid kpis">
    <div class="card kpi"><div class="lb">오늘 완료 주문</div><div class="v">${done.length}<small>건</small></div><div class="s">진행 중 ${S.orders.filter((o) => ACTIVE_STATUSES.includes(o.status)).length}건</div></div>
    <div class="card kpi"><div class="lb">평균 처리 시간 (접수 → 준비 완료)</div><div class="v">${avg ?? "-"}<small>${avg ? "초" : ""}</small></div><div class="s">표본 ${durs.length}건</div></div>
    <div class="card kpi"><div class="lb">장치 연결</div><div class="v ${online < S.devices.length ? "bad" : ""}">${online}<small>/ ${S.devices.length}</small></div><div class="s">30초 넘게 소식 없으면 끊김으로 셈</div></div>
    <div class="card kpi"><div class="lb">확인 안 한 오류</div><div class="v ${unack ? "bad" : ""}">${unack}<small>건</small></div><div class="s">주문·로그 탭에서 확인 처리</div></div>
  </div>`;
}

function stepBar(o) {
  if (!o) return '<p class="empty">진행 중인 주문이 없어요</p>';
  const cur = o.step_no ?? 0, done = o.status === "PICKED_UP";
  return `<div class="row" style="margin-bottom:10px"><b class="mono" style="font-size:14px">${esc(o.order_no || o.id.slice(0, 6))}</b>
    <span class="chip ${o.status === "HOLD" ? "warn" : o.status === "READY" ? "ok" : "blue"}">${ORDER_STATUS[o.status] || o.status}</span>
    <span style="color:var(--sub)">${esc(o.nickname || "")} · ${o.items.map((i) => `${i.sku}×${i.qty}`).join(", ")} · ${esc(o.agv_id || "agv-1")}</span>
    <span class="r" style="margin-left:auto;color:var(--mute);font-size:12px">접수 ${hhmmss(o.created_at)}</span></div>
  <div class="stepbar">${STEPS.map((l, i) => {
    let c = i < cur || done ? "done" : i === cur ? "cur" : ""; if (o.status === "HOLD" && i === cur) c = "hold";
    return `<div class="sp6 ${c}"><i>${c === "done" ? "✓" : i}</i><span>${l}${c === "hold" ? "<br><b>HOLD</b>" : ""}</span></div>${i < 5 ? `<div class="sl ${i < cur || done ? "done" : ""}"></div>` : ""}`;
  }).join("")}</div>`;
}

export function alertsHtml(S) {
  const items = [
    ...S.errors.slice(0, 12).map((e) => ({ t: tsMs(e.ts), c: e.ack ? "#a7b4bb" : "#c0392b", h: `${esc(e.device_id)} · ${esc(e.code)}`, p: `${e.step_no != null ? e.step_no + "단계 · " : ""}${esc(e.action || e.detail || "")}` })),
    ...S.events.filter((e) => ["RESUMED", "CMD_FAILED", "CMD_REJECTED", "QR_VERIFIED", "EMPTY_OK", "DROP_OK"].includes(e.type)).slice(0, 8)
      .map((e) => ({ t: tsMs(e.ts), c: e.type.startsWith("CMD_") ? "#e08a1e" : "#2f9e57", h: `${esc(e.device_id)} · ${e.type}`, p: `${esc(e.order_id || "")}${e.zone != null ? " · " + zoneName(e.zone) : ""}${e.sku ? " · 상품 " + e.sku : ""}` })),
  ].sort((a, b) => b.t - a.t).slice(0, 10);
  return items.length ? items.map((a) => `<div class="al"><span class="dot" style="background:${a.c}"></span><div><b>${a.h}</b><p>${a.p}</p></div><span class="t">${ago(a.t)}</span></div>`).join("") : '<p class="empty">알림 없음</p>';
}

export function devicesHtml(S) {
  return S.devices.slice().sort((a, b) => a.id.localeCompare(b.id)).map((d) => {
    const s = devState(d, S.errors);
    return `<div class="dv ${s}"><i></i><span>${DEV_LABEL[d.id] || d.label || d.id}</span><small>${s === "off" ? "끊김" : ago(d.last_seen)}</small></div>`;
  }).join("");
}

export function agvInfoHtml(agv, cmdState) {
  if (!agv) return '<span class="empty">AGV 정보 없음 (devices/agv-1)</span>';
  const off = agv.state === "offline";
  const where = agv.work_state === "MOVING" && agv.to_zone != null ? `${zoneName(agv.zone)} → <b>${zoneName(agv.to_zone)}</b>` : `<b>${zoneName(agv.zone)}</b>`;
  return `<span><b>agv-1</b></span><span class="chip ${off ? "off" : agv.work_state}">${off ? "연결 끊김" : WORK_STATE[agv.work_state] || agv.work_state || "-"}</span>
    <span>위치 ${where}</span><span>주문 <span class="mono">${esc(agv.order_id || "-")}</span> · ${agv.step_no ?? "-"}단계</span>
    <div class="ctrl"><span class="cmdst ${cmdState?.cls || ""}" id="cmdst">${cmdState?.text || ""}</span>
      <button class="b red" data-cmd="STOP">${icon("stop")} 정지</button><button class="b blue" data-cmd="RESUME">${icon("play")} 재개</button><button class="b" data-cmd="HOME">${icon("home")} 홈</button></div>`;
}

export function render(S) {
  const cur = S.orders.find((o) => ["ACCEPTED", "PICKING", "HOLD", "READY"].includes(o.status)) || null;
  return `${kpis(S)}
  <div class="grid dash">
    <div class="col">
      <div class="card map"><h3>${icon("map")} 매장 맵 · 실시간<span class="r">AGV 위치는 주행 제어값으로 계산한 추정치 · 도착하면 칸에 맞춤</span></h3>
        <div class="mapwrap">${mapSvg()}<span class="est">추정 위치</span></div>
        <div class="agvinfo" id="agvinfo">${agvInfoHtml(S.devices.find((d) => d.id === "agv-1"), S.cmdState)}</div></div>
      <div class="card"><h3>진행 중 주문</h3><div id="stepbar">${stepBar(cur)}</div></div>
    </div>
    <div class="col">
      <div class="card"><h3>${icon("bell")} 알림 현황<span class="r">오류 · 재접속 · 배출 · 수령</span></h3><div class="alerts" id="alerts">${alertsHtml(S)}</div></div>
      <div class="card"><h3>장치 상태</h3><div class="devs" id="devs">${devicesHtml(S)}</div></div>
    </div>
  </div>`;
}
// 맵은 그대로 두고 글자만 바꿈 (맵 애니메이션이 끊기지 않게)
export function patch(S) {
  const cur = S.orders.find((o) => ["ACCEPTED", "PICKING", "HOLD", "READY"].includes(o.status)) || null;
  const set = (id, h) => { const el = document.getElementById(id); if (el && el.innerHTML !== h) el.innerHTML = h; };
  set("agvinfo", agvInfoHtml(S.devices.find((d) => d.id === "agv-1"), S.cmdState));
  set("stepbar", stepBar(cur)); set("alerts", alertsHtml(S)); set("devs", devicesHtml(S));
  const k = document.querySelector(".kpis"); if (k) { const t = document.createElement("div"); t.innerHTML = kpis(S); if (k.outerHTML !== t.firstElementChild.outerHTML) k.replaceWith(t.firstElementChild); }
}

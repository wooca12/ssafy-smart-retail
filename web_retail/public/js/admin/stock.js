// ④ 재고·상품 — 재고 [−][+][보충] (트랜잭션 + stock_logs) · 상품 정보 수정 · 판매 중지 · 매장 설정
import { won, esc, hhmmss, available } from "../common.js";

export function render(S, ui) {
  const s = S.settings;
  return `<div class="grid prods">${S.products.map((p) => { const a = available(p); return `
    <div class="card pc ${a <= 1 ? "low" : ""}">
      <div class="hd"><div class="th" style="background:${p.color || "#eef1f3"}">${p.id}</div><div><small style="color:var(--sub)">${esc(p.brand)} · 디스펜서 ${p.disp_no}</small><div style="font-weight:700">${esc(p.name)} ${esc(p.vol)}</div></div>
        <span style="margin-left:auto" title="판매 중/중지"><span class="sw ${p.enabled ? "on" : ""}" data-enable="${p.id}"></span></span></div>
      <div class="big">${p.stock}<small> / ${p.max_stock ?? 5}개</small></div>
      <div style="font-size:12.5px;color:var(--sub)">주문 예약 ${p.reserved || 0}개 · 손님에게 보이는 남은 수량 <b>${a}</b>개${a <= 1 ? ' · <b style="color:var(--warn)">보충 필요</b>' : ""}</div>
      <div class="gauge">${Array.from({ length: p.max_stock ?? 5 }, (_, i) => `<i class="${i < (p.reserved || 0) ? "res" : i < p.stock ? "on" : ""}"></i>`).join("")}</div>
      <div class="row"><button class="b" data-stock="${p.id}" data-mode="add" data-v="-1">−1</button><button class="b" data-stock="${p.id}" data-mode="add" data-v="1">+1</button>
        <button class="b blue" data-stock="${p.id}" data-mode="refill">보충 (${p.max_stock ?? 5}개로)</button></div>
      ${ui.edit === p.id ? `<div class="form">
        <span>브랜드</span><input type="text" id="e_brand" value="${esc(p.brand)}"><span>상품명</span><input type="text" id="e_name" value="${esc(p.name)}">
        <span>용량</span><input type="text" id="e_vol" value="${esc(p.vol)}"><span>정가</span><input type="number" id="e_price" value="${p.price}">
        <span>할인가</span><input type="number" id="e_sale" value="${p.sale_price}"><span>설명</span><input type="text" id="e_desc" value="${esc(p.desc || "")}">
        <span></span><div class="row"><button class="b blue sm" data-save="${p.id}">저장</button><button class="b sm" data-editoff>취소</button></div></div>`
      : `<div class="row" style="margin-top:12px;font-size:13px;color:var(--sub)"><span>${won(p.price)} → <b style="color:var(--tx)">${won(p.sale_price)}</b></span><button class="b sm" data-edit="${p.id}" style="margin-left:auto">상품 정보 수정</button></div>`}
    </div>`; }).join("")}</div>
  <div class="grid" style="grid-template-columns:1fr 1fr;margin-top:16px">
    <div class="card"><h3>매장 설정<span class="r">settings/store</span></h3>
      <div class="form">
        <span>수령 대기 시간</span><div class="row"><input type="number" id="s_to" value="${s.receipt_timeout_s}" style="width:100px"> 초 <small style="color:var(--mute)">(시연 때 줄여서 미수령 예외 만들기)</small></div>
        <span>상품당 최대</span><div class="row"><input type="number" id="s_mi" value="${s.max_qty_per_item}" style="width:80px"> 개</div>
        <span>주문당 최대</span><div class="row"><input type="number" id="s_mo" value="${s.max_items_per_order}" style="width:80px"> 개</div>
        <span>디스펜서 사용</span><div class="row">${[1, 2, 3].map((n) => `disp-${n} <span class="sw ${s.disp_enabled?.[n] !== false ? "on" : ""}" data-disp="${n}"></span>`).join(" &nbsp; ")}</div>
        <span></span><div><button class="b blue sm" data-savesettings>설정 저장</button></div></div></div>
    <div class="card"><h3>재고 변경 기록<span class="r">stock_logs · 최근 20건</span></h3>
      <table><thead><tr><th>시각</th><th>상품</th><th>변경</th><th>이유</th><th>누가</th></tr></thead><tbody>
      ${(S.stockLogs || []).map((l) => `<tr><td class="mono">${hhmmss(l.ts)}</td><td>${l.sku}</td><td class="mono">${l.before} → ${l.after} (${l.delta > 0 ? "+" : ""}${l.delta})</td><td>${{ REFILL: "보충", ADMIN_ADD: "수동", ADMIN_SET: "수동", DROP_OK: "배출" }[l.reason] || l.reason}</td><td>${esc(l.by || "서버")}</td></tr>`).join("") || '<tr><td colspan="5" class="empty">기록 없음</td></tr>'}</tbody></table></div>
  </div>`;
}

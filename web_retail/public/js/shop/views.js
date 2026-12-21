// 손님 화면 HTML 만들기 (그리기만 하고 데이터는 main.js 가 넘겨준다)
import { icon } from "../icons.js";
import { won, pct, esc, available, customerStep, hhmm, tsMs } from "../common.js";
import { NICK_MAX } from "../config.js";
import { qrSvg } from "../qr.js";

export const thumb = (p, s = 64) =>
  `<div class="thumb" style="width:${s}px;height:${s}px;background:${p.color || "#eef1f3"}"><span style="font-size:${Math.round(s * 0.42)}px">${esc(p.id)}</span></div>`;

export function tabbar(active, cartCount) {
  const t = [["home", "홈", "#/home"], ["cart", "장바구니", "#/cart"], ["box", "내 주문", "#/order"]];
  return `<nav class="tabbar">${t.map(([ic, lb, h], i) => `<a class="tb ${i === active ? "on" : ""}" href="${h}" style="text-decoration:none">${icon(ic)}<span>${lb}</span>${ic === "cart" && cartCount ? `<b class="badge">${cartCount}</b>` : ""}</a>`).join("")}</nav>`;
}

// M1 로그인 — 닉네임만 (PIN 없음, 12/18 결정)
export const login = (err = "") => `
<div class="pad center" style="padding-top:90px">
  <div class="logo">PICK·UP<br><span>스마트 픽업 스토어</span></div>
  <h1 style="margin-top:56px">주문하려면<br>닉네임만 알려 주세요</h1>
  <div style="text-align:left"><label for="nick">닉네임</label>
  <div class="inp"><input id="nick" maxlength="${NICK_MAX}" autocomplete="nickname" placeholder="예: 우비"><span class="cnt" id="cnt">0/${NICK_MAX}</span></div>
  <p class="sub" style="margin-top:12px">픽업대 화면에 이 닉네임이 떠요. 최대 ${NICK_MAX}글자예요.</p>
  ${err ? `<p class="errtxt">${esc(err)}</p>` : ""}</div>
</div><div class="fixed"><button class="btn red" data-act="login">시작하기</button></div>`;

function orderBanner(o) {
  if (!o || !["PAID", "ACCEPTED", "PICKING", "HOLD", "READY"].includes(o.status)) return "";
  const m = {
    PAID: ["blue", "주문 접수 중", "곧 로봇이 출발해요"], ACCEPTED: ["blue", "접수 완료", "로봇이 출발해요"],
    PICKING: ["blue", "피킹 중", "로봇이 상품을 담고 있어요"], HOLD: ["warn", "잠시 지연", "직원이 확인하고 있어요"],
    READY: ["green", "준비 완료!", "픽업대에서 QR을 보여 주세요"],
  }[o.status];
  return `<a class="banner ${m[0]}" href="#/order" style="text-decoration:none">${icon(o.status === "READY" ? "bell" : "robot")}<div><b>${esc(o.order_no || "주문")} · ${m[1]}</b><span>${m[2]}</span></div><em>›</em></a>`;
}

// M2 홈
export function home(user, products, order, q = "") {
  const list = products.filter((p) => !q || (p.name + p.brand + p.id).toLowerCase().includes(q.toLowerCase()));
  return `<div class="pad">
  <div class="hello">안녕하세요, <b>${esc(user.nickname)}</b>님</div>
  <div class="search">${icon("search")}<input id="q" placeholder="상품 검색" value="${esc(q)}"></div>
  <button class="scanbtn" data-act="scan">${icon("scan")}<div><b>스캔해서 담기</b><span>매대 가격표의 QR을 찍어 주세요</span></div></button>
  ${orderBanner(order)}
  <h3>매장 상품</h3>
  ${list.map((p) => { const a = available(p), so = !p.enabled || a === 0; return `
    <a class="prow ${so ? "so" : ""}" href="#/p/${p.id}" style="text-decoration:none;color:inherit">${thumb(p)}<div class="pi"><small>${esc(p.brand)}</small>
      <div class="pn">${esc(p.name)} <i>${esc(p.vol)}</i></div>
      <div class="pp">${so ? `<span class="soldtag">${p.enabled ? "품절" : "판매 중지"}</span>` : `<b class="pct">${pct(p.price, p.sale_price)}%</b> <b>${won(p.sale_price)}</b> <s>${(p.price).toLocaleString()}</s>`}</div>
      <div class="stock">${so ? "다음 입고를 기다려 주세요" : `재고 ${a}개`}</div></div></a>`; }).join("") || '<p class="sub">찾는 상품이 없어요</p>'}
  </div>`;
}

// M3 스캐너
export const scanner = (msg = "") => `
<div class="cam"><div id="reader"></div>
  <div class="camtop"><button class="ic" data-act="closeScan">${icon("x")}</button><b>QR 스캔</b><span style="width:40px"></span></div>
  <div class="frame"><i class="c1"></i><i class="c2"></i><i class="c3"></i><i class="c4"></i><div class="laser"></div></div>
  <div class="camtxt"><b>${msg ? esc(msg) : "가격표의 QR을 네모 안에 맞춰 주세요"}</b><span>${msg ? "아래 목록에서 골라 주세요" : "자동으로 인식돼요"}</span></div>
  <button class="camalt" data-act="closeScan">인식이 안 되나요? <u>목록에서 고르기</u></button>
</div>`;

// M4 상품 페이지 (+ 카드 1 "담을까요?" / 카드 2 "담았어요")
export function product(p, sheet, cartCount, msg) {
  const a = available(p), so = !p.enabled || a === 0;
  let card = "";
  if (sheet === 1) card = `<div class="dim" data-act="closeSheet"></div><div class="sheet"><div class="grab"></div>
    <div class="srow">${thumb(p, 56)}<div><small>${esc(p.brand)}</small><div class="pn">${esc(p.name)} ${esc(p.vol)}</div><b class="redt">${won(p.sale_price)}</b></div></div>
    <div class="q">${so ? "품절이에요" : "장바구니에 담을까요?"}</div>${msg ? `<p class="errtxt center" style="margin:-8px 0 14px">${esc(msg)}</p>` : ""}
    <div class="two"><button class="btn ghost" data-act="closeSheet">아니오</button><button class="btn red" data-act="addYes" ${so || msg ? "disabled" : ""}>네</button></div></div>`;
  if (sheet === 2) card = `<div class="dim" data-act="closeSheet"></div><div class="sheet"><div class="grab"></div><button class="sx" data-act="closeSheet">${icon("x")}</button>
    <div class="okc">${icon("check")}</div><div class="q" style="margin-top:12px">장바구니에 담았어요</div>
    <p class="sub center">${esc(p.name)} 1개 · 장바구니 ${cartCount}개</p>
    <div class="two"><button class="btn ghost" data-act="scan">이어서 쇼핑</button><button class="btn red" data-act="goCart">내 장바구니 가기</button></div></div>`;
  return `<div style="position:relative"><div class="pp-top"><a class="ic" href="#/home">${icon("back")}</a><a class="ic" href="#/cart">${icon("cart")}</a></div>
  <div class="hero" style="background:${p.color || "#eef1f3"}"><span>${esc(p.id)}</span><em>${esc(p.brand)}</em></div></div>
  <div class="pad"><small class="brand">${esc(p.brand)}</small><div class="title">${esc(p.name)} <i>${esc(p.vol)}</i></div>
  <div class="price"><b class="pct">${pct(p.price, p.sale_price)}%</b> <b class="big">${won(p.sale_price)}</b> <s>${won(p.price)}</s></div>
  <p class="desc">${esc(p.desc || "")}</p><div class="stock">${so ? (p.enabled ? "품절" : "판매 중지") : `재고 ${a}개`}</div></div>
  <div class="fixed"><button class="btn red" data-act="openSheet" ${so ? "disabled" : ""}>${so ? "품절" : "장바구니 담기"}</button></div>${card}`;
}

// M5 장바구니
export function cartView(items, products, s, active) {
  const P = Object.fromEntries(products.map((p) => [p.id, p]));
  const rows = items.filter((i) => P[i.sku]);
  if (!rows.length) return `<div class="hdr">장바구니</div><div class="empty">${icon("cart")}<p class="sub" style="margin:14px 0 20px">아직 담은 상품이 없어요</p><button class="btn red" data-act="scan" style="max-width:240px;margin:0 auto">스캔해서 담기</button></div>`;
  const sum = rows.reduce((a, i) => a + P[i.sku].price * i.qty, 0), tot = rows.reduce((a, i) => a + P[i.sku].sale_price * i.qty, 0);
  const n = rows.reduce((a, i) => a + i.qty, 0);
  return `<div class="hdr">장바구니 <span>${n}</span></div><div class="pad">
  ${rows.map((i) => { const p = P[i.sku]; return `<div class="crow">${thumb(p)}<div class="pi"><small>${esc(p.brand)}</small><div class="pn">${esc(p.name)}</div><b>${won(p.sale_price)}</b>
    <div class="qty"><button data-act="dec" data-sku="${p.id}">${icon("minus")}</button><b>${i.qty}</b><button data-act="inc" data-sku="${p.id}">${icon("plus")}</button></div></div>
    <button class="del" data-act="del" data-sku="${p.id}">${icon("trash")}</button></div>`; }).join("")}
  <div class="sum"><div><span>상품 금액</span><span>${won(sum)}</span></div><div><span>할인</span><span class="redt">−${won(sum - tot)}</span></div>
  <div class="tot"><span>합계</span><b>${won(tot)}</b></div></div>
  <p class="sub">${active ? "진행 중인 주문을 받은 뒤 새로 주문할 수 있어요." : `결제하면 로봇이 바로 상품을 꺼내 픽업대로 가져와요. (한 번에 최대 ${s.max_items_per_order}개)`}</p></div>
  <div class="fixed above"><button class="btn red" data-act="pay" data-total="${tot}" ${active ? "disabled" : ""}>${won(tot)} 결제하기</button></div>`;
}

export const payConfirm = (tot) => `<div class="dim" data-act="closeSheet"></div><div class="sheet"><div class="grab"></div>
  <div class="q">${won(tot)}을 결제할까요?</div><p class="sub center">시연용 모의 결제예요. 실제로 돈이 나가지 않아요.</p>
  <div class="two"><button class="btn ghost" data-act="closeSheet">취소</button><button class="btn red" data-act="payYes">결제</button></div></div>`;

function steps(o) {
  const lb = ["접수", "피킹 중", "준비 완료", "수령 완료"], cur = customerStep(o.status), done = o.status === "PICKED_UP";
  return `<div class="steps">${lb.map((l, i) => {
    let c = i < cur || done ? "done" : i === cur ? "cur" : "";
    if (o.status === "HOLD" && i === cur) c = "hold";
    return `<div class="st ${c}"><i>${c === "done" ? "✓" : i + 1}</i><span>${l}</span></div>${i < 3 ? `<div class="ln ${i < cur || done ? "done" : ""}"></div>` : ""}`;
  }).join("")}</div>`;
}
function info(o, P) {
  return `<div class="oinfo">${o.items.map((i) => `<div><span>${esc(P[i.sku]?.name || i.sku)}</span><span>${i.qty}개 · ${won(i.price * i.qty)}</span></div>`).join("")}
  <div class="t"><span>합계</span><b>${won(o.total)}</b></div><div><span>주문 시각</span><span>${hhmm(o.created_at)}</span></div>
  ${o.picked_at ? `<div><span>수령 시각</span><span>${hhmm(o.picked_at)}</span></div>` : ""}</div>`;
}

// M7 내 주문 · M8 수령 완료
export function order(o, products, user, qr, s) {
  if (!o) return `<div class="hdr">내 주문</div><div class="empty">${icon("box")}<p class="sub" style="margin-top:14px">아직 주문이 없어요</p></div>`;
  const P = Object.fromEntries(products.map((p) => [p.id, p]));
  const head = `<div class="hdr">내 주문 <span class="oid">${esc(o.order_no || "접수 중")}</span></div><div class="pad">${steps(o)}`;
  if (o.status === "READY") {
    const left = Math.max(0, Math.round(((tsMs(o.expires_at) || 0) - Date.now()) / 1000));
    const pickNo = o.pickup_no || s.pickup_no || 1;
    return `${head}<div class="ready"><div class="no">${pickNo}번<br>픽업대</div><div><b>${esc(user.nickname)}님, 준비됐어요!</b><span>${pickNo}번 픽업대 카메라에 QR을 보여 주세요</span></div></div>
    <div class="qrbox">${qr?.qr_text ? qrSvg(qr.qr_text) : '<span class="sub">QR 준비 중…</span>'}</div>
    <div class="timer ${left <= 120 ? "warn" : ""}">${icon("clock")} 남은 시간 <b id="left">${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}</b></div>
    <p class="sub center">화면 밝기를 높이면 더 잘 읽혀요</p></div>`;
  }
  if (o.status === "PICKED_UP") return `${head}<div class="center" style="margin-top:26px"><div class="okc big">${icon("check")}</div>
    <h1 style="margin-top:18px">감사합니다!</h1><p class="sub">상품을 받으셨어요. 또 만나요.</p></div>${info(o, P)}</div>
    <div class="fixed above"><a class="btn dark" href="#/home" style="text-decoration:none">홈으로</a></div>`;
  const st = {
    PAID: ["blue", "robot", "주문을 접수하고 있어요", "잠시만 기다려 주세요"],
    ACCEPTED: ["blue", "robot", "주문이 접수됐어요", "로봇이 빈 바구니를 가지러 가요"],
    PICKING: ["blue", "robot", "로봇이 상품을 담고 있어요", "보통 1분 정도 걸려요"],
    HOLD: ["warn", "alert", "잠시 지연되고 있어요", "직원이 확인하고 있어요. 해결되면 자동으로 이어서 진행돼요."],
    FAILED: ["gray", "alert", "주문을 처리하지 못했어요", o.fail_reason === "OUT_OF_STOCK" ? "재고가 부족했어요. 직원에게 문의해 주세요." : "직원에게 문의해 주세요."],
    EXPIRED: ["gray", "clock", "수령 시간이 지났어요", "직원에게 문의해 주세요."],
  }[o.status] || ["blue", "robot", o.status, ""];
  return `${head}<div class="stage ${st[0]}">${icon(st[1])}<div><b>${st[2]}</b><span>${st[3]}</span></div></div>${info(o, P)}
    ${["FAILED", "EXPIRED"].includes(o.status) ? "" : '<p class="sub center" style="margin-top:20px">따로 하실 일은 없어요. 준비되면 알려 드릴게요.</p>'}</div>`;
}

// ③ 통계 — AGV 명세 8.1 기준: 구간별·작업별 평균 시간, 단계별 병목, 오류 횟수, 서보 완료 오차 + 로그 이상치(주문 처리 시간 z-score)
// 숫자는 이 파일(나중엔 서버)이 계산한다. 평균 옆에 표본 수를 같이 보여 준다.
import { STEPS, zoneName, tsMs, esc } from "../common.js";

const avg = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
const sd = (a) => { const m = avg(a); return a.length > 1 ? Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)) : 0; };

export function compute(S) {
  const ev = S.events.slice().sort((a, b) => tsMs(a.ts) - tsMs(b.ts));
  const start = {}; const seg = {}, task = {}, servo = {};
  for (const e of ev) {
    if (!e.device_id?.startsWith("agv-") || e.cmd_id == null) continue;
    if (e.type === "CMD_START") start[e.cmd_id] = e;
    if (e.type === "CMD_DONE" && start[e.cmd_id]) {
      const s = start[e.cmd_id], sec = (tsMs(e.ts) - tsMs(s.ts)) / 1000, cmd = e.cmd || s.cmd;
      if (cmd === "GOTO") { const k = `${s.zone}→${e.zone}`; (seg[k] ||= []).push(sec); }
      else if (cmd) { (task[cmd] ||= []).push(sec); }
      if (e.servo_err && cmd) (servo[cmd] ||= []).push(e.servo_err.map((v) => (v == null ? null : Math.abs(v))));
    }
  }
  const steps = STEPS.map((_, i) => {
    const per = {}; ev.filter((e) => e.step_no === i && e.order_id).forEach((e) => { (per[e.order_id] ||= []).push(tsMs(e.ts)); });
    const d = Object.values(per).map((t) => (Math.max(...t) - Math.min(...t)) / 1000).filter((x) => x > 0);
    return { i, n: d.length, avg: avg(d) };
  });
  const codes = {}; S.errors.forEach((e) => { const k = e.code + (e.servo_id ? ` (서보 ${e.servo_id})` : ""); codes[k] = (codes[k] || 0) + 1; });
  const durs = S.orders.filter((o) => o.ready_at && o.created_at).map((o) => ({ no: o.order_no || o.id, sec: (tsMs(o.ready_at) - tsMs(o.created_at)) / 1000 }));
  const m = avg(durs.map((d) => d.sec)), s = sd(durs.map((d) => d.sec));
  const outliers = durs.map((d) => ({ ...d, z: s ? (d.sec - m) / s : 0 })).filter((d) => Math.abs(d.z) >= 2);
  return { seg, task, servo, steps, codes, durs, m, s, outliers };
}

function bars(rows, unit = "초") {
  if (!rows.length) return '<p class="empty">데이터 없음</p>';
  const mx = Math.max(...rows.map((r) => r.v));
  return `<div class="bars">${rows.map((r) => `<div class="br"><span>${r.k}</span><div class="bt"><b class="${r.v === mx ? "max" : ""}" style="width:${(r.v / mx) * 100}%"></b></div><span class="mono">${r.v.toFixed(1)}${unit} <small style="color:var(--mute)">n=${r.n}</small></span></div>`).join("")}</div>`;
}

export function render(S) {
  const C = compute(S);
  const segRows = Object.entries(C.seg).map(([k, a]) => { const [f, t] = k.split("→").map(Number); return { k: `${zoneName(f)} → ${zoneName(t)}`, v: avg(a), n: a.length }; });
  const taskRows = Object.entries(C.task).map(([k, a]) => ({ k, v: avg(a), n: a.length }));
  const stepRows = C.steps.filter((s) => s.n).map((s) => ({ k: `${s.i} ${STEPS[s.i]}`, v: s.avg, n: s.n }));
  const servoRows = Object.entries(C.servo).map(([cmd, arr]) => `<tr><td>${cmd}</td>${[0, 1, 2, 3, 4].map((j) => { const v = avg(arr.map((r) => r[j]).filter((x) => x != null)); return `<td class="mono" style="${v > 2 ? "color:var(--warn);font-weight:700" : ""}">${v == null ? "-" : v.toFixed(1) + "°"}</td>`; }).join("")}<td>${arr.length}</td></tr>`).join("");
  return `<div class="grid" style="grid-template-columns:1fr 1fr">
    <div class="card"><h3>구간별 평균 이동 시간 (GOTO)<span class="r">가장 긴 구간 주황</span></h3>${bars(segRows)}</div>
    <div class="card"><h3>공정 단계별 평균 시간 (병목)<span class="r">step_no 이벤트 첫~끝</span></h3>${bars(stepRows)}</div>
    <div class="card"><h3>작업별 평균 시간 (팔 동작)</h3>${bars(taskRows)}</div>
    <div class="card"><h3>오류 횟수<span class="r">코드별</span></h3>${bars(Object.entries(C.codes).map(([k, n]) => ({ k: esc(k), v: n, n })), "회")}</div>
    <div class="card"><h3>서보 완료 오차 (|실제 − 목표| 평균)<span class="r">2° 넘으면 주황 · 원인 확정 아님</span></h3>
      <table><thead><tr><th>명령</th><th>1 좌우</th><th>2 어깨</th><th>3 팔꿈치</th><th>4 집게</th><th>5 카메라</th><th>n</th></tr></thead><tbody>${servoRows || '<tr><td colspan="7" class="empty">데이터 없음</td></tr>'}</tbody></table></div>
    <div class="card"><h3>로그 이상치 · 주문 처리 시간<span class="r">z-score |z| ≥ 2</span></h3>
      <p style="font-size:13px">평균 <b>${C.m ? C.m.toFixed(1) : "-"}초</b> · 표준편차 ${C.s ? C.s.toFixed(1) : "-"}초 · 표본 ${C.durs.length}건</p>
      ${C.outliers.length ? `<table style="margin-top:8px"><thead><tr><th>주문</th><th>처리 시간</th><th>z</th></tr></thead><tbody>${C.outliers.map((o) => `<tr><td class="mono">${esc(o.no)}</td><td>${o.sec.toFixed(0)}초</td><td class="mono" style="color:var(--warn)">${o.z.toFixed(2)}</td></tr>`).join("")}</tbody></table>` : '<p class="empty">튀는 주문 없음</p>'}
      <p class="note">평가 항목 "로그 이상치"용. 표본이 적으면(5건 미만) 의미가 약하니 발표 때 표본 수를 같이 말할 것.</p></div>
  </div>`;
}

// 매장 맵 + AGV 실시간 시뮬레이션
// 위치 계산: 서버가 devices/agv-1 에 pos_s(홈에서 반시계 mm)·speed(mm/s, telemetry speed_cmd × 보정값)·pos_ts 를 1초마다 쓴다.
// 화면은 그 사이를 speed로 앞으로 밀어 부드럽게 그리고(추측 항법), CMD_DONE으로 zone이 확정되면 그 칸 중앙에 맞춘다.
import { MAP, ZONES, ZONE_S, LOOP_LEN, pointAt, forwardDist, tsMs } from "../common.js";

const W = MAP.w, H = MAP.h;
const sx = (x) => x, sy = (y) => H - y;  // 매트 좌표(위가 +y) → 화면 좌표

export function mapSvg() {
  // 트랙(바깥 루프) 경로
  let d = "";
  for (let s = 0; s <= LOOP_LEN; s += 10) { const p = pointAt(s); d += (s ? "L" : "M") + sx(p.x).toFixed(1) + " " + sy(p.y).toFixed(1); }
  const zones = ZONES.map((z, i) => {
    const p = pointAt(ZONE_S[i]);
    return `<g><rect x="${sx(p.x) - 56}" y="${sy(p.y) - 56}" width="112" height="112" rx="14" fill="${z.color}" opacity=".22"/>
      <rect x="${sx(p.x) - 56}" y="${sy(p.y) - 56}" width="112" height="112" rx="14" fill="none" stroke="${z.color}" stroke-width="3"/>
      <text x="${sx(p.x) + labelDx(p)}" y="${sy(p.y) + labelDy(p)}" text-anchor="middle" font-size="28" font-weight="700" fill="#173747">${z.id} ${z.name}</text></g>`;
  }).join("");
  return `<svg viewBox="-10 -10 ${W + 20} ${H + 20}" id="mapsvg" preserveAspectRatio="xMidYMid meet">
    <rect x="0" y="0" width="${W}" height="${H}" rx="18" fill="#fff" stroke="#dde6eb" stroke-width="3"/>
    <path d="${d}" fill="none" stroke="#2b3a44" stroke-width="20" stroke-linecap="round"/>
    <path d="${d}" fill="none" stroke="#fff" stroke-width="2" stroke-dasharray="14 18" opacity=".6"/>
    ${zones}
    <g id="route"></g>
    <g id="agv" transform="translate(0,0)">
      <circle r="44" fill="#2f6fd1" opacity=".18" id="agvHalo"/>
      <rect x="-30" y="-24" width="60" height="48" rx="12" fill="#2f6fd1" id="agvBody" stroke="#fff" stroke-width="5"/>
      <text y="9" text-anchor="middle" font-size="24" font-weight="800" fill="#fff">AGV</text>
    </g>
    <text x="${W / 2}" y="${H - 28}" text-anchor="middle" font-size="26" fill="#9aa8b0">반시계 한 방향 순환 · 키트 매트 998×994mm</text>
  </svg>`;
}
function labelDx(p) { return p.x > 700 ? -150 : p.x < 300 ? 160 : 0; }
function labelDy(p) { return p.y > 700 ? 100 : p.y < 300 ? -80 : 10; }

const COLORS = { MOVING: "#2f6fd1", WORKING: "#2f9e57", WAITING: "#2f9e57", IDLE: "#536b78", PAUSED: "#e08a1e", FAULT: "#c0392b" };
let agv = null, shown = null, raf = 0;

export function setAgv(d) { agv = d; }

export function startMapLoop() {
  cancelAnimationFrame(raf);
  const step = () => {
    const g = document.getElementById("agv");
    if (g && agv) {
      const target = estimate(agv);
      // 화면 위치를 목표로 부드럽게 따라감 (튀지 않게)
      if (shown === null) shown = target;
      const diff = ((target - shown + LOOP_LEN * 1.5) % LOOP_LEN) - LOOP_LEN / 2;
      shown = (shown + diff * 0.15 + LOOP_LEN) % LOOP_LEN;
      const p = pointAt(shown), q = pointAt(shown + 5);
      const ang = Math.atan2(-(q.y - p.y), q.x - p.x) * 180 / Math.PI;
      g.setAttribute("transform", `translate(${sx(p.x)},${sy(p.y)}) rotate(${ang})`);
      const off = agv.state === "offline";
      const col = off ? "#a7b4bb" : COLORS[agv.work_state] || "#536b78";
      document.getElementById("agvBody").setAttribute("fill", col);
      document.getElementById("agvHalo").setAttribute("fill", col);
      drawRoute(agv);
    }
    raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
}

// 추정 위치 (mm, 홈에서 반시계)
export function estimate(a) {
  if (a.state === "offline") return a.pos_s ?? ZONE_S[a.zone ?? 5];
  if (a.work_state !== "MOVING") return a.zone != null ? ZONE_S[a.zone] : a.pos_s ?? ZONE_S[5];
  const base = a.pos_s ?? ZONE_S[a.zone ?? 5];
  const dt = Math.min(3, Math.max(0, (Date.now() - (tsMs(a.pos_ts) || Date.now())) / 1000)); // 3초 넘게 소식 없으면 멈춤
  let s = base + (a.speed || 0) * dt;
  if (a.to_zone != null) { const lim = forwardDist(base, ZONE_S[a.to_zone]); if ((a.speed || 0) * dt > lim) s = ZONE_S[a.to_zone]; } // 목적지를 넘어가지 않음
  return ((s % LOOP_LEN) + LOOP_LEN) % LOOP_LEN;
}

let lastRouteKey = "";
function drawRoute(a) { // 이동 중이면 남은 경로를 파란 선으로
  const el = document.getElementById("route"); if (!el) return;
  const key = a.work_state === "MOVING" && a.to_zone != null ? `${Math.round(shown / 20)}-${a.to_zone}` : "";
  if (key === lastRouteKey) return; lastRouteKey = key;
  if (!key) { el.innerHTML = ""; return; }
  const len = forwardDist(shown, ZONE_S[a.to_zone]); let d = "";
  for (let s = 0; s <= len; s += 10) { const p = pointAt(shown + s); d += (s ? "L" : "M") + sx(p.x).toFixed(1) + " " + sy(p.y).toFixed(1); }
  el.innerHTML = `<path d="${d}" fill="none" stroke="#2f6fd1" stroke-width="10" stroke-linecap="round" opacity=".55"/>`;
}

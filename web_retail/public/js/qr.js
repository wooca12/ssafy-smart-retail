// 수령 QR을 SVG로 그림 — qrcode-generator (public/vendor/qrcode.js, 전역 qrcode)
// 내용 형식 "RETAIL|ORD-0003|토큰" = 픽업대 pickup.py 가 읽는 형식
export function qrSvg(text) {
  if (!window.qrcode) return `<div style="font-size:12px;color:#888">QR 라이브러리 없음<br>${text}</div>`;
  const q = window.qrcode(0, "M");
  q.addData(text); q.make();
  const n = q.getModuleCount(); let r = "";
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) r += `M${x} ${y}h1v1h-1z`;
  return `<svg viewBox="0 0 ${n} ${n}" shape-rendering="crispEdges"><path d="${r}" fill="#111"/></svg>`;
}

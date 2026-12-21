// 매대 가격표 QR 스캐너 — html5-qrcode (public/vendor, 오프라인 동작). 카메라는 HTTPS 또는 localhost 에서만 열린다.
// QR 내용은 상품 ID "A" · "B" · "C" (qr_labels/make_qr_labels.py · 가격표와 같음)
let scanner = null, lastText = "", lastAt = 0;

export async function startScanner(elId, onCode, onFail) {
  if (!window.Html5Qrcode) return onFail("스캐너를 불러오지 못했어요");
  if (!window.isSecureContext) return onFail("카메라는 https 주소에서만 열려요");
  scanner = new window.Html5Qrcode(elId, { formatsToSupport: [window.Html5QrcodeSupportedFormats.QR_CODE], verbose: false });
  try {
    await scanner.start({ facingMode: "environment" }, { fps: 10, qrbox: 220, aspectRatio: 0.5625 }, (text) => {
      const t = text.trim();
      if (t === lastText && Date.now() - lastAt < 2000) return;  // 같은 코드 2초 무시
      lastText = t; lastAt = Date.now();
      onCode(t);
    });
  } catch (e) {
    onFail(String(e).includes("Permission") || String(e).includes("NotAllowed") ? "카메라를 허용해 주세요" : "카메라를 열지 못했어요");
  }
}
export async function stopScanner() {
  if (!scanner) return;
  try { if (scanner.isScanning) await scanner.stop(); scanner.clear(); } catch { /* 이미 멈춤 */ }
  scanner = null;
}

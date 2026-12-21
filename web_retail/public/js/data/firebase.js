// Firebase 초기화 — 강의자료(PJT02·PJT04)와 같은 CDN 방식. 데모 모드에서는 불러오지 않는다.
import { firebaseConfig, SDK_VERSION, EMULATOR } from "../config.js";

const CDN = `https://www.gstatic.com/firebasejs/${SDK_VERSION}`;
let cache = null;

export async function loadFirebase() {
  if (cache) return cache;
  const [appMod, fs, au] = await Promise.all([
    import(`${CDN}/firebase-app.js`),
    import(`${CDN}/firebase-firestore.js`),
    import(`${CDN}/firebase-auth.js`),
  ]);
  // 에뮬레이터는 설정값이 비어 있어도 되므로 demo- 프로젝트로 연다
  const cfg = EMULATOR && firebaseConfig.apiKey.startsWith("YOUR_") ? { apiKey: "demo-key", projectId: "demo-retail" } : firebaseConfig;
  // 관리자 웹은 앱 이름을 따로 줘서 로그인 상태를 손님 웹과 따로 저장 (같은 PC·브라우저에서 둘 다 열어도 서로 로그아웃 안 됨)
  const name = location.pathname.includes("/admin") ? "admin" : "[DEFAULT]";
  const app = appMod.initializeApp(cfg, name);
  const db = fs.getFirestore(app);
  const auth = au.getAuth(app);
  if (EMULATOR) {
    fs.connectFirestoreEmulator(db, location.hostname, 8080);
    au.connectAuthEmulator(auth, `http://${location.hostname}:9099`, { disableWarnings: true });
  }
  cache = { app, db, auth, fs, au };
  return cache;
}

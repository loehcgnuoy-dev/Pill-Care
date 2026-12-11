// 백엔드 호출은 전부 이 파일에서만 합니다. 기준: 「03_필케어_API명세서」 (/api/v1, 같은 도메인 + 프록시 전제)
//
// 인증: 로그인(JWT, Authorization) 또는 비로그인(X-Session-Token) 둘 다 지원합니다.
// 서버/DB/AI 연결 문제(서버 꺼짐, API 미구현, 5xx)는 NotReadyError → 화면에는 "준비중입니다. (구체적 원인)"으로 보여줍니다.
// 그 외(입력 오류, 401, 409 등)는 ApiError → 사용자가 고칠 수 있는 오류 메시지로 보여줍니다.

const BASE = "/api/v1";

export class NotReadyError extends Error {
  constructor(what, reason) { super(`준비중입니다. (${reason})`); this.name = "NotReadyError"; this.what = what; this.reason = reason; }
}
export class ApiError extends Error {
  constructor(message, status, data) { super(message); this.name = "ApiError"; this.status = status; this.data = data; }
}

/* ---------- 임시 데모 연결점 ----------
   js/demo.js가 있으면 여기에 자신을 등록합니다. demo.js 파일과 main.js의 import 한 줄을 지우면 데모가 통째로 사라집니다. */
export const demoHook = { enabled: () => false, handlers: null, landingButton: null, banner: null };
const run = (name, args, real) => {
  const d = demoHook.enabled() && demoHook.handlers && demoHook.handlers[name];
  return d ? d(...args) : real(...args);
};

/* ---------- 저장소(실패해도 동작) ---------- */
const store = {
  get(area, k) { try { return window[area].getItem(k); } catch { return null; } },
  set(area, k, v) { try { window[area].setItem(k, v); } catch { /* 무시 */ } },
  del(area, k) { try { window[area].removeItem(k); } catch { /* 무시 */ } },
};

/* ---------- 인증 상태 ----------
   access_token은 이 탭의 sessionStorage에만 보관합니다(명세서에 토큰 갱신 API가 없음). */
let accessToken = null;
let accessExp = 0;
(() => {
  try {
    const t = JSON.parse(store.get("sessionStorage", "pc-token") || "null");
    if (t && t.exp > Date.now()) { accessToken = t.token; accessExp = t.exp; } else store.del("sessionStorage", "pc-token");
  } catch { /* 무시 */ }
})();

const listeners = new Set();
const notify = () => listeners.forEach((fn) => fn());

// 만료됐거나 서버가 거절한 토큰은 버려서, 이후 요청이 만료된 토큰으로 계속 실패하지 않게 합니다.
function dropToken() {
  if (!accessToken) return;
  accessToken = null;
  accessExp = 0;
  store.del("sessionStorage", "pc-token");
  notify();
}

function sessionToken() {
  let t = store.get("localStorage", "pc-sess");
  if (!t) {
    t = "sess_" + (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").slice(0, 16) : String(Date.now()));
    store.set("localStorage", "pc-sess", t);
  }
  return t;
}

export const auth = {
  get loggedIn() { return !!accessToken; },
  get guest() { return store.get("sessionStorage", "pc-guest") === "1"; },
  get entered() { return this.loggedIn || this.guest || demoHook.enabled(); },
  onChange(fn) { listeners.add(fn); },
  startGuest() { store.set("sessionStorage", "pc-guest", "1"); notify(); },
  logout() {
    accessToken = null;
    accessExp = 0;
    store.del("sessionStorage", "pc-token");
    store.del("sessionStorage", "pc-guest");
    store.del("sessionStorage", "pc-profile-id");
    notify();
  },
};

/* ---------- 공통 요청 ---------- */
const NO_SERVER = "백엔드 서버에 연결할 수 없습니다.";

function messageFrom(data, status) {
  if (data) {
    if (typeof data.error_detail === "string") return data.error_detail;
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail)) return data.detail.map((e) => String(e.msg || "").replace(/^Value error, /, "")).filter(Boolean).join("\n");
    const vals = Object.values(data).filter((v) => typeof v === "string");
    if (vals.length) return vals.join("\n"); // {"필드명": "메시지"} 형태
  }
  if (status === 401) return "로그인이 필요하거나 인증이 만료되었어요.";
  return "요청을 처리하지 못했어요.";
}

async function request(path, { method = "GET", body, query, form, what, blob = false } = {}) {
  let url = BASE + path;
  if (query) {
    const qs = new URLSearchParams(Object.entries(query).filter(([, v]) => v != null && v !== ""));
    if ([...qs].length) url += "?" + qs;
  }
  if (accessToken && accessExp <= Date.now()) dropToken(); // 요청 전에 만료 확인
  const sentToken = !!accessToken;
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  else headers["X-Session-Token"] = sessionToken();

  let res;
  try {
    res = await fetch(url, { method, headers, body: form || (body !== undefined ? JSON.stringify(body) : undefined) });
  } catch {
    throw new NotReadyError(what, NO_SERVER);
  }
  if (res.ok && blob) {
    const cd = res.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename="?([^";]+)"?/);
    return { blob: await res.blob(), filename: m ? m[1] : "download" };
  }
  let data = null;
  try { data = await res.json(); } catch { /* 본문 없음 */ }
  if (res.ok) return data;

  if (res.status === 401 && sentToken) dropToken(); // 서버가 토큰을 거절 → 로그아웃 상태로 되돌림
  if (res.status === 502 || res.status === 504) throw new NotReadyError(what, NO_SERVER);
  // FastAPI 기본 404/405 = 서버에 이 주소의 API가 아직 없다는 뜻
  if ((res.status === 404 || res.status === 405) && data && (data.detail === "Not Found" || data.detail === "Method Not Allowed")) {
    throw new NotReadyError(what, "서버에 이 API가 아직 구현되지 않았습니다.");
  }
  if (res.status >= 500) {
    // 서버가 원인을 직접 알려 주면(error_detail) 그대로 보여 줍니다.
    if (data && typeof data.error_detail === "string") throw new NotReadyError(what, data.error_detail);
    throw new NotReadyError(what, `서버 내부 오류로 처리하지 못했습니다. (HTTP ${res.status}) DB 연결 등 서버 준비 상태를 확인해야 합니다.`);
  }
  throw new ApiError(messageFrom(data, res.status), res.status, data);
}

/* ================= 회원 ================= */
export async function signup({ email, password, nickname, driverType, consents = [] }) {
  return request("/accounts/signup", {
    method: "POST", what: "회원가입",
    body: { email, password, nickname, driver_type: driverType, consents },
  });
}
export async function login(email, password) {
  const data = await request("/accounts/login", {
    method: "POST", what: "로그인",
    body: { login_type: "EMAIL", email, password },
  });
  accessToken = data.access_token;
  accessExp = Date.now() + (data.expires_in || 3600) * 1000;
  store.set("sessionStorage", "pc-token", JSON.stringify({ token: accessToken, exp: accessExp }));
  store.del("sessionStorage", "pc-guest");
  notify();
}

/* ================= 생활정보 ================= */
export const getProfile = () => run("getProfile", [], () => request("/drivers/profile", {
  what: "생활정보 조회", query: { profile_id: accessToken ? null : store.get("sessionStorage", "pc-profile-id") },
}));
export const putProfile = (body) => run("putProfile", [body], async () => {
  const data = await request("/drivers/profile", { method: "PUT", body, what: "생활정보 저장" });
  if (data && data.profile_id) store.set("sessionStorage", "pc-profile-id", data.profile_id);
  return data;
});
export const currentProfileId = () => store.get("sessionStorage", "pc-profile-id");

/* ================= OCR ================= */
export const uploadOcr = (files, documentType) => run("uploadOcr", [files, documentType], () => {
  const form = new FormData();
  files.forEach((f) => form.append("images", f));
  form.append("document_type", documentType);
  return request("/ocr/prescriptions", { method: "POST", form, what: "이미지 인식(OCR)" });
});
export const confirmOcrItems = (sessionId, body) => run("confirmOcrItems", [sessionId, body], () =>
  request(`/ocr/sessions/${encodeURIComponent(sessionId)}/items`, { method: "PATCH", body, what: "인식 결과 확정" }));

/* ================= 의약품 ================= */
export const searchDrugs = (keyword, page = 1, size = 10) => run("searchDrugs", [keyword, page, size], () =>
  request("/drugs/search", { query: { keyword, page, size }, what: "의약품 검색" }));
export const getDrug = (itemSeq) => run("getDrug", [itemSeq], () =>
  request(`/drugs/${encodeURIComponent(itemSeq)}`, { what: "의약품 정보 조회" }));
export const analyzeDriving = (sessionId, itemSeqs) => run("analyzeDriving", [sessionId, itemSeqs], () =>
  request("/analysis/driving-cautions", { method: "POST", body: { session_id: sessionId || undefined, item_seqs: itemSeqs }, what: "운전 주의정보 분석" }));

/* ================= 가이드 ================= */
export const generateGuide = (body) => run("generateGuide", [body], () =>
  request("/guides/generate", { method: "POST", body, what: "복약·운전 가이드 생성(AI)" }));
export const getGuide = (id) => run("getGuide", [id], () =>
  request(`/guides/${encodeURIComponent(id)}`, { what: "가이드 조회" }));

// 가이드 평가 (👍/👎 + 이유). 프롬프트 버전별로 모아 개선에 사용
export const sendGuideFeedback = (id, body) => run("sendGuideFeedback", [id, body], () =>
  request(`/guides/${encodeURIComponent(id)}/feedback`, { method: "POST", body, what: "가이드 평가" }));

/* ================= 챗봇 ================= */
export const getPresets = (guideId) => run("getPresets", [guideId], () =>
  request("/chatbot/presets", { query: { guide_id: guideId }, what: "질문 버튼 목록" }));
export const sendMessage = (body) => run("sendMessage", [body], () =>
  request("/chatbot/messages", { method: "POST", body, what: "AI 챗봇 답변" }));
export const sendMessageFeedback = (messageId, body) => run("sendMessageFeedback", [messageId, body], () =>
  request(`/chatbot/messages/${encodeURIComponent(messageId)}/feedback`, { method: "POST", body, what: "답변 평가" }));

// 음성 번호 명령: 브라우저 음성 인식 결과("1번")를 보내면 해당 질문 버튼의 답변을 돌려줍니다.
export const sendVoiceCommand = (body) => run("sendVoiceCommand", [body], () =>
  request("/chatbot/voice-commands", { method: "POST", body, what: "음성 선택" }));
// 답변 읽어주기: 서버가 읽기 좋게 문장을 나눠 주고, 소리는 브라우저(speechSynthesis)로 냅니다.
export const getSpeechSegments = (messageId) => run("getSpeechSegments", [messageId], () =>
  request("/tts/synthesize", { method: "POST", body: { message_id: messageId }, what: "읽어주기" }));

/* ================= 상담 질문지 ================= */
export const generateQuestions = (body) => run("generateQuestions", [body], () =>
  request("/consultations/questions/generate", { method: "POST", body, what: "상담 질문지 생성(AI)" }));
export const exportQuestions = (id, format) => run("exportQuestions", [id, format], () =>
  request(`/consultations/questions/${encodeURIComponent(id)}/export`, { query: { format }, blob: true, what: "질문지 저장" }));

/* ================= 복약 기록 ================= */
export const listRecords = (page = 1, size = 10) => run("listRecords", [page, size], () =>
  request("/records", { query: { page, size }, what: "복약 기록 목록" }));
export const saveRecord = (body) => run("saveRecord", [body], () =>
  request("/records", { method: "POST", body, what: "복약 기록 저장" }));
export const deleteRecord = (id) => run("deleteRecord", [id], () =>
  request(`/records/${encodeURIComponent(id)}`, { method: "DELETE", what: "복약 기록 삭제" }));

// ============================================================================
// [임시] 데모 / 샘플 데이터 — 서버 없이 화면을 둘러보기 위한 테스트용 파일입니다.
//
// 지우는 방법 (이 두 가지만 하면 데모가 통째로 사라집니다):
//   1) 이 파일(js/demo.js)을 삭제
//   2) js/main.js 맨 위의 `import "./demo.js";` 한 줄을 삭제
// 시작 화면의 "데모 계정으로 둘러보기" 버튼, 상단 데모 배너, 샘플 데이터가 모두 이 파일에서 만들어집니다.
// 이름과 내용은 전부 가상의 예시이며 실제 의약품 정보가 아닙니다.
// ============================================================================
import { ApiError, demoHook } from "./api.js";
import { h } from "./ui.js";

const KEY = "pc-demo";
const on = () => {
  try {
    const q = new URLSearchParams(location.search).get("demo");
    if (q === "1") sessionStorage.setItem(KEY, "1");
    if (q === "0") sessionStorage.removeItem(KEY);
    return sessionStorage.getItem(KEY) === "1";
  } catch { return false; }
};
const setOn = (v) => { try { v ? sessionStorage.setItem(KEY, "1") : sessionStorage.removeItem(KEY); } catch { /* 무시 */ } };
const wait = (ms = 350) => new Promise((r) => setTimeout(r, ms));

/* ---------- 샘플 의약품 ---------- */
const DRUGS = {
  S0001: {
    item_seq: "S0001", item_name: "예시감기약정 (샘플)", entp_name: "예시제약", main_ingredient: "예시성분 A", main_ingredients: ["예시성분 A"],
    strength: "10mg", dosage_form: "정제", data_source: "식약처 (샘플)", code: "DW-02",
    efficacy: "감기 증상의 완화 (샘플)",
    official_dosage_raw: "성인 1회 1정, 1일 3회 식후에 복용한다. 증상에 따라 적절히 증감한다.",
    official_caution_raw: "이 약을 복용한 후에는 졸음이 올 수 있으므로 운전이나 기계 조작을 하지 않도록 주의한다.",
    official_side_effects_raw: "졸음, 입 마름 (샘플)", dur_info: ["다른 감기약과 중복 복용에 주의 (샘플)"],
    spans: [{ section_name: "사용상의 주의사항", matched_sentence: "이 약을 복용한 후에는 졸음이 올 수 있으므로 운전이나 기계 조작을 하지 않도록 주의한다.", keywords: ["졸음", "운전", "기계 조작"] }],
    plain: "복용 후 졸음이 올 수 있어요. 졸음이 느껴지면 운전을 피하고 안전한 곳에서 쉬어 주세요.",
  },
  S0002: {
    item_seq: "S0002", item_name: "예시혈압약정 5mg (샘플)", entp_name: "예시제약", main_ingredient: "예시성분 B", main_ingredients: ["예시성분 B"],
    strength: "5mg", dosage_form: "정제", data_source: "식약처 (샘플)", code: "DW-03",
    efficacy: "혈압 조절 (샘플)",
    official_dosage_raw: "성인 1일 1회 1정을 복용한다.",
    official_caution_raw: "어지러움, 시야 흐림 등이 나타날 수 있으므로 이러한 증상이 있는 경우 운전 등 위험이 따르는 작업을 피한다.",
    official_side_effects_raw: "어지러움, 두통 (샘플)", dur_info: [],
    spans: [{ section_name: "이상반응", matched_sentence: "어지러움, 시야 흐림 등이 나타날 수 있으므로 이러한 증상이 있는 경우 운전 등 위험이 따르는 작업을 피한다.", keywords: ["어지러움", "시야 흐림", "운전"] }],
    plain: "어지러운 느낌이나 시야 흐림이 생기면 운전을 피하고, 증상이 반복되면 의료진과 상담해 보세요.",
  },
  S0003: {
    item_seq: "S0003", item_name: "예시혈압약정 10mg (샘플)", entp_name: "예시제약", main_ingredient: "예시성분 B", main_ingredients: ["예시성분 B"],
    strength: "10mg", dosage_form: "정제", data_source: "식약처 (샘플)", code: "DW-03",
    efficacy: "혈압 조절 (샘플)", official_dosage_raw: "성인 1일 1회 1정을 복용한다.",
    official_caution_raw: "어지러움이 나타날 수 있으므로 운전에 주의한다.", official_side_effects_raw: "어지러움 (샘플)", dur_info: [],
    spans: [{ section_name: "사용상의 주의사항", matched_sentence: "어지러움이 나타날 수 있으므로 운전에 주의한다.", keywords: ["어지러움", "운전"] }],
    plain: "어지러움이 생길 수 있어요. 운전 전에 컨디션을 확인해 주세요.",
  },
  S0004: {
    item_seq: "S0004", item_name: "예시안약 (샘플)", entp_name: "예시제약", main_ingredient: "예시성분 C", main_ingredients: ["예시성분 C"],
    strength: "0.1%", dosage_form: "점안액", data_source: "식약처 (샘플)", code: "DW-01",
    efficacy: "눈의 염증 완화 (샘플)",
    official_dosage_raw: "1회 1~2방울 1일 4~5회 점안합니다. 증상에 따라 적절히 증감합니다.",
    official_caution_raw: "점안 직후 일시적으로 시야가 흐려질 수 있으므로 증상이 회복될 때까지 운전을 하지 않는다.",
    official_side_effects_raw: "일시적 시야 흐림 (샘플)", dur_info: [],
    spans: [{ section_name: "사용상의 주의사항", matched_sentence: "점안 직후 일시적으로 시야가 흐려질 수 있으므로 증상이 회복될 때까지 운전을 하지 않는다.", keywords: ["시야가 흐려질", "운전을 하지 않는다"] }],
    plain: "점안 직후 시야가 흐려질 수 있어 운전을 피하라는 공식 안내가 있어요.",
  },
  S0005: {
    item_seq: "S0005", item_name: "예시영양제 (샘플)", entp_name: "예시제약", main_ingredient: "예시성분 D", main_ingredients: ["예시성분 D"],
    strength: "500mg", dosage_form: "캡슐", data_source: "식약처 (샘플)", code: "DW-04",
    efficacy: "영양 보충 (샘플)", official_dosage_raw: "1일 1회 1캡슐 (샘플)",
    official_caution_raw: "", official_side_effects_raw: "", dur_info: [], spans: [], plain: "",
  },
};
const SOURCE = { source_name: "식약처 의약품 허가정보 (샘플)", source_updated_at: "2026-11-01", last_synced_at: "2026-11-20T09:00:00Z" };
const DISCLAIMER_TEXT = "이 안내는 공식 의약품 정보를 쉽게 정리한 것이며, 운전 가능 여부를 판단하지 않습니다. 증상이 있거나 걱정되면 의사·약사에게 확인해 주세요.";
const DRIVING_NOTICE = "운전 중에는 사용하지 마세요. 안전한 곳에 정차한 뒤 이용해 주세요.";

/* ---------- 샘플 상태(메모리) ---------- */
let profile = null;
const records = [{
  record_id: "rec_sample1", guide_id: "guide_sample", hospital_name: "예시내과의원", prescribed_date: "2026-11-18", max_duration_days: 3,
  record_title: "예시 처방 기록", drug_names: ["예시감기약정 (샘플)", "예시혈압약정 5mg (샘플)"], overall_caution_code: "DW-03", saved_at: "2026-11-18T14:30:00Z",
}];

const guideOf = (seqs = ["S0001", "S0002"]) => ({
  guide_id: "guide_sample",
  prescription_summary: { hospital_name: "예시내과의원", prescribed_date: "2026-11-18", max_duration_days: 3, total_drug_count: seqs.length },
  safety_disclaimer: DISCLAIMER_TEXT,
  medication_guides: seqs.map((s) => {
    const d = DRUGS[s] || DRUGS.S0001;
    return {
      item_seq: d.item_seq, item_name: d.item_name, source_labels: ["OCR_TEXT", "OFFICIAL_DATA", "AI_GENERATED"],
      dosage_card: {
        dose_per_intake: s === "S0004" ? "1~2방울" : "1정", daily_frequency: s === "S0004" ? "4~5회" : s === "S0001" ? "3회" : "1회",
        administration_route: s === "S0004" ? "눈에 점안" : "경구 복용", duration_days: 3, conditional_note: s === "S0004" ? "증상에 따른 용량 조절은 의료진 또는 약사에게 확인" : null,
        prescribed_dosage_raw: s === "S0002" ? null : "처방전: 1일 3회 식후 30분", official_dosage_raw: d.official_dosage_raw,
        dosage_basis: s === "S0002" ? "OFFICIAL_LABEL" : "PERSONAL_PRESCRIPTION",
      },
      driving_caution_code: d.code, driving_guide_plain: d.plain || "공식 자료에서 운전 관련 주의문구를 찾지 못했어요.", official_caution_raw: d.official_caution_raw,
    };
  }),
  symptom_safety_checklist: [
    "졸음이나 어지러움이 느껴지면 운전을 멈추고 안전한 곳에 정차해요.",
    "증상이 계속되면 운전을 하지 말고 의사·약사에게 문의해요.",
    "복용량이나 시간을 스스로 바꾸지 않아요.",
  ],
  grounding_verified: true, latency_ms: 1200,
});

const analysisOf = (seqs) => {
  const list = seqs.map((s) => DRUGS[s]).filter(Boolean);
  const order = ["DW-01", "DW-02", "DW-03", "DW-04"];
  const overall = list.map((d) => d.code).sort((a, b) => order.indexOf(a) - order.indexOf(b))[0] || "DW-04";
  return {
    analysis_id: "ana_sample", overall_caution_code: overall, overall_display_label: "운전 관련 주의 필요 (샘플)",
    safety_notice: "공식 주의문구가 없는 약은 '확인 필요'로 표시되며, 안전하다는 뜻이 아닙니다.",
    integrated_summary: "복용 중인 약 중 운전에 영향을 줄 수 있다는 공식 문구가 확인된 약이 있어요. (샘플)",
    drug_analyses: list.map((d) => ({
      item_seq: d.item_seq, item_name: d.item_name, caution_code: d.code, caution_type_label: d.code, display_label: d.code,
      summary_plain_korean: d.plain, matched_spans: d.spans, source_citation: { source_name: SOURCE.source_name, source_updated_at: SOURCE.source_updated_at },
    })),
    latency_ms: 800,
  };
};

const ANSWERS = {
  p1: { answer: "예시감기약정 허가사항에 \"복용 후 졸음이 올 수 있다\"는 문구가 있어요. 졸음이 느껴지면 운전을 피해 주세요.", item: "예시감기약정 (샘플)", excerpt: "졸음이 올 수 있으므로 운전이나 기계 조작을 하지 않도록 주의한다." },
  p2: { answer: "공식 주의문구에는 졸음·어지러움 증상이 있으면 운전이나 기계 조작을 피하라고 되어 있어요. 안전한 곳에 정차한 뒤 확인해 주세요.", item: "예시혈압약정 5mg (샘플)", excerpt: "어지러움, 시야 흐림 등이 나타날 수 있으므로 … 운전 등 위험이 따르는 작업을 피한다." },
  p3: { answer: "처방전에는 \"1일 3회 식후 30분\"으로 적혀 있어요. 처방전 인식 결과이므로 약봉투와 한 번 더 확인해 주세요.", item: "예시감기약정 (샘플)", excerpt: "성인 1회 1정, 1일 3회 식후에 복용한다." },
  p4: { answer: "이렇게 물어보실 수 있어요: \"이 약을 먹고 졸음이 오는데, 운전 업무에 영향이 없는지 확인할 수 있을까요?\" 복용 시간 조절이나 약 변경은 의료진이 판단해요.", item: "AI 설명", excerpt: "의료진 상담용 예시 질문 (샘플)" },
};

/* ---------- 데모 핸들러: api.js의 같은 이름 함수 대신 실행됩니다 ---------- */
const handlers = {
  async uploadOcr(files, documentType) {
    await wait(700);
    return {
      session_id: "ocr_sample", image_quality: { status: "OK", retake_recommended: false, message: "" },
      extracted_metadata: { hospital_name: "예시내과의원", prescribed_date: "2026-11-18", ocr_confidence: 0.91 },
      extracted_items: [
        { item_index: 0, raw_ocr_text: "예시감기약정 10mg 1정 1일3회", drug_name: "예시감기약정", strength: "10mg",
          prescribed_dosage: { dose_per_time: 1, dose_per_time_max: null, dose_unit: "정", times_per_day: 3, times_per_day_max: null, route: "경구", total_days: 3, condition_text: "식후 30분" },
          unconfirmed_fields: [], match_status: "AUTO_MATCHED", requires_user_confirmation: false,
          candidates: [{ item_seq: "S0001", item_name: "예시감기약정 (샘플)", entp_name: "예시제약", strength: "10mg", similarity_score: 0.97 }] },
        { item_index: 1, raw_ocr_text: "예시혈압약 ?mg 1정 1일1회", drug_name: "예시혈압약", strength: null,
          prescribed_dosage: { dose_per_time: 1, dose_per_time_max: null, dose_unit: "정", times_per_day: 1, times_per_day_max: null, route: null, total_days: 3, condition_text: null },
          unconfirmed_fields: ["strength", "route"], match_status: "NEEDS_CONFIRM", requires_user_confirmation: true,
          candidates: [
            { item_seq: "S0002", item_name: "예시혈압약정 5mg (샘플)", entp_name: "예시제약", strength: "5mg", similarity_score: 0.82 },
            { item_seq: "S0003", item_name: "예시혈압약정 10mg (샘플)", entp_name: "예시제약", strength: "10mg", similarity_score: 0.80 },
          ] },
      ],
      latency_ms: { ocr_ms: 600, matching_ms: 90 }, image_retention_policy: "원본 이미지는 인식 직후 파기됩니다 (샘플)",
    };
  },
  async confirmOcrItems(sessionId, body) { await wait(); return { session_id: sessionId, all_confirmed: true, confirmed_items: body.confirmed_items }; },
  async searchDrugs(keyword) {
    await wait();
    const k = keyword.replace(/\s/g, "");
    const items = Object.values(DRUGS).filter((d) => d.item_name.replace(/\s/g, "").includes(k) || d.main_ingredient.includes(k));
    return { total_count: items.length, page: 1, items: items.map(({ item_seq, item_name, entp_name, main_ingredient, strength, dosage_form, data_source }) => ({ item_seq, item_name, entp_name, main_ingredient, strength, dosage_form, data_source })) };
  },
  async getDrug(seq) {
    await wait(250);
    const d = DRUGS[seq];
    if (!d) throw new ApiError("해당 의약품을 찾을 수 없습니다.", 404);
    return { item_seq: d.item_seq, item_name: d.item_name, entp_name: d.entp_name, main_ingredients: d.main_ingredients, efficacy: d.efficacy,
      official_dosage_raw: d.official_dosage_raw, official_caution_raw: d.official_caution_raw, official_side_effects_raw: d.official_side_effects_raw, dur_info: d.dur_info, source_metadata: SOURCE };
  },
  async analyzeDriving(_sid, seqs) { await wait(600); return analysisOf(seqs); },
  async generateGuide(body) { await wait(800); return guideOf((body.confirmed_medications || []).map((m) => m.item_seq).filter((s) => DRUGS[s])); },
  async getGuide() { await wait(250); return guideOf(); },
  async getPresets() {
    await wait(200);
    return { driving_safety_notice: DRIVING_NOTICE, presets: [
      { button_number: 1, preset_id: "p1", question_text: "이 약은 졸음을 유발하나요?", voice_trigger_phrases: ["1번 선택"] },
      { button_number: 2, preset_id: "p2", question_text: "운전할 때 주의할 사항이 있나요?", voice_trigger_phrases: ["2번 선택"] },
      { button_number: 3, preset_id: "p3", question_text: "이 약은 언제 복용해야 하나요?", voice_trigger_phrases: ["3번 선택"] },
      { button_number: 4, preset_id: "p4", question_text: "의사·약사에게 무엇을 물어봐야 하나요?", voice_trigger_phrases: ["4번 선택"] },
    ] };
  },
  async sendMessage(body) {
    await wait(700);
    const a = ANSWERS[body.preset_id];
    const base = { chat_session_id: "chat_sample", message_id: "msg_" + Date.now(), driving_safety_notice: DRIVING_NOTICE, latency_ms: 700 };
    if (!a) {
      return { ...base, answer: "샘플 화면에서는 아래 버튼 질문만 자세히 답해요. 진단이나 처방 변경, 운전 가능 여부 판단은 도와드릴 수 없어요.",
        is_within_scope: false, safety_flag: "REFUSED", citations: [], suggested_followups: ["이 약은 졸음을 유발하나요?"], medical_consult_recommended: true };
    }
    return { ...base, answer: a.answer, is_within_scope: true, safety_flag: null,
      citations: [{ item_name: a.item, source_name: "식약처 의약품 허가정보 (샘플)", excerpt: a.excerpt }],
      suggested_followups: ["어지러움이 생기면 어떻게 해야 하나요?"], medical_consult_recommended: a === ANSWERS.p4 };
  },
  async sendMessageFeedback(id, body) { await wait(150); return { feedback_id: "fb_sample", message_id: id, rating: body.rating }; },
  async generateQuestions() {
    await wait(800);
    return {
      question_id: "q_sample", safety_verified: true, privacy_notice: "이 질문지에는 개인 생활정보가 포함돼 있어요. 저장·공유는 직접 선택해 주세요. (샘플)",
      card_news_slides: [
        { slide_no: 1, title: "저의 상황", body: "저는 야간에 운전하는 직업이고, 현재 고혈압 약을 복용 중입니다." },
        { slide_no: 2, title: "걱정되는 점", body: "새로 처방받은 감기약을 먹은 뒤 졸음이 있어 운전 업무가 걱정됩니다." },
        { slide_no: 3, title: "여쭤보고 싶은 것", body: "졸음 관련 주의사항이 적은 다른 약이 있는지, 복용 시간 조절이 가능한지 확인받을 수 있을까요?" },
      ],
      full_question_text: "저는 야간에 운전하는 직업이고 고혈압 약을 복용 중입니다. 새로 처방받은 감기약을 먹은 뒤 졸음이 있어 운전 업무가 걱정됩니다. 졸음 관련 주의사항이 적은 다른 약이 있는지, 복용 시간 조절이 가능한지 확인받을 수 있을까요?",
    };
  },
  async exportQuestions(id, format) {
    await wait(300);
    return { blob: new Blob(["샘플 질문지 (실제 파일이 아닙니다)"], { type: "text/plain" }), filename: `consultation_card_${id}_sample.txt` };
  },
  async listRecords() { await wait(250); return { total_count: records.length, records: [...records] }; },
  async saveRecord(body) {
    await wait(300);
    const rec = { record_id: "rec_" + Date.now(), guide_id: body.guide_id, hospital_name: body.hospital_name || "예시내과의원", prescribed_date: body.prescribed_date || "2026-11-18",
      max_duration_days: 3, record_title: body.record_title || "복약 기록", drug_names: ["예시감기약정 (샘플)"], overall_caution_code: "DW-02", saved_at: new Date().toISOString() };
    records.unshift(rec);
    return rec;
  },
  async deleteRecord(id) { await wait(200); const i = records.findIndex((r) => r.record_id === id); if (i >= 0) records.splice(i, 1); return { deleted_id: id, detail: "삭제되었습니다." }; },
  async getProfile() {
    await wait(200);
    if (!profile) throw new ApiError("저장된 생활정보가 없습니다.", 404);
    return profile;
  },
  async putProfile(body) { await wait(300); profile = { profile_id: "prof_sample", ...body }; return profile; },
};

/* ---------- 등록 ---------- */
demoHook.enabled = on;
demoHook.handlers = handlers;
demoHook.landingButton = () => h("div", { class: "demo-entry" },
  h("button", { class: "btn ghost block", type: "button", onclick: () => { setOn(true); location.hash = "#/"; location.reload(); } }, "🧪 데모 계정으로 둘러보기 (임시)"),
  h("p", { class: "small muted" }, "서버 없이 샘플 데이터로 화면만 볼 수 있어요. 테스트용이라 나중에 삭제됩니다."));
demoHook.banner = (rerender) => h("div", { class: "demo-banner" },
  h("span", null, "🧪 데모 모드: 샘플 데이터입니다. 의약품 이름과 내용은 모두 가상의 예시예요."),
  h("button", { type: "button", onclick: () => { setOn(false); location.hash = "#/"; location.reload(); } }, "끄기"));

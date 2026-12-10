// 화면 사이에서 잠깐 공유하는 값. 개인 건강정보라 새로고침하면 사라지게 메모리에만 둡니다.
export const state = {
  ocr: null,        // 1차 확인 화면의 작업 데이터 (아래 ocrFromResponse / manualOcr 참고)
  analysis: null,   // POST /analysis/driving-cautions 응답
  guide: null,      // POST /guides/generate 응답
  chatSessionId: null,
  chatGuideId: null, // chatSessionId가 속한 가이드. 가이드가 바뀌면 새 대화로 시작합니다.
};

export const DOC_TYPES = [
  ["PRESCRIPTION", "처방전"],
  ["PILL_ENVELOPE", "약봉투"],
  ["DRUG_PACKAGE", "의약품 포장지"],
  ["OTHER", "기타"],
];

let keySeq = 0;
export function blankItem() {
  return {
    key: `i${++keySeq}`, index: null, raw: "", drug_name: "", strength: "",
    dose_per_time: "", dose_per_time_max: null, dose_unit: "", times_per_day: "", times_per_day_max: null,
    route: "", total_days: "", condition_text: "",
    unconfirmed: [], match_status: "UNMATCHED", candidates: [], selected: null,
    ocr_confidence: null, possible_repeat: false,
  };
}

function normItem(it, i) {
  const pd = it.prescribed_dosage || {};
  const cands = it.candidates || [];
  const auto = it.match_status === "AUTO_MATCHED" || it.match_status === "CONFIRMED";
  const v = (x) => (x == null ? "" : x);
  return {
    ...blankItem(),
    index: it.item_index ?? i, raw: it.raw_ocr_text || "",
    drug_name: v(it.drug_name), strength: v(it.strength),
    dose_per_time: v(pd.dose_per_time), dose_per_time_max: pd.dose_per_time_max ?? null, dose_unit: v(pd.dose_unit),
    times_per_day: v(pd.times_per_day), times_per_day_max: pd.times_per_day_max ?? null,
    route: v(pd.route), total_days: v(pd.total_days), condition_text: v(pd.condition_text),
    unconfirmed: it.unconfirmed_fields || [],
    match_status: it.match_status || "UNMATCHED", candidates: cands,
    selected: auto && cands[0] ? cands[0].item_seq : null,
    ocr_confidence: it.ocr_confidence ?? null, possible_repeat: !!it.possible_repeat,
  };
}

// OCR 성공 응답 → 1차 확인 화면 데이터
export function ocrFromResponse(r, images, documentType) {
  const meta = r.extracted_metadata || {};
  return {
    sessionId: r.session_id, documentType, images, notReady: null,
    quality: r.image_quality || null,
    hospital_name: meta.hospital_name || "", prescribed_date: meta.prescribed_date || "", confidence: meta.ocr_confidence ?? null,
    items: (r.extracted_items || []).map(normItem),
    // OCR 자동 분류와 고른 문서 종류가 다를 때 안내, 약봉투·포장 주의문구(인식 원문)
    typeMessage: ((r.document_type_checks || []).find((c) => c.mismatch) || {}).message || "",
    notices: r.document_notices || [],
  };
}

// OCR을 쓸 수 없을 때: 사진을 보면서 직접 입력하는 빈 확인 화면
export function manualOcr(images, documentType, notReadyError) {
  return {
    sessionId: null, documentType, images, notReady: notReadyError, quality: null,
    hospital_name: "", prescribed_date: "", confidence: null, items: [blankItem()], typeMessage: "", notices: [],
  };
}

const num = (x) => (x === "" || x == null || Number.isNaN(Number(x)) ? null : Number(x));
export const toNum = num;

// 확인 화면의 항목 → PATCH /ocr/sessions/{id}/items 의 confirmed_items 원소
export function toConfirmedItem(it, i) {
  return {
    item_index: it.index ?? i, selected_item_seq: it.selected, drug_name: it.drug_name.trim(),
    prescribed_dosage: {
      dose_per_time: num(it.dose_per_time), dose_per_time_max: it.dose_per_time_max,
      dose_unit: it.dose_unit.trim() || null, times_per_day: num(it.times_per_day), times_per_day_max: it.times_per_day_max,
      route: it.route.trim() || null, total_days: num(it.total_days), condition_text: it.condition_text.trim() || null,
    },
    user_confirmed: true,
  };
}

// 개인 처방 복용법 원문 문자열 (가이드 생성 요청용). 입력한 값만 사용하고 임의로 채우지 않습니다.
export function dosageRaw(it) {
  const parts = [];
  if (it.dose_per_time !== "") parts.push(`1회 ${it.dose_per_time}${it.dose_unit || ""}`);
  if (it.times_per_day !== "") parts.push(`1일 ${it.times_per_day}회`);
  if (it.route) parts.push(it.route);
  if (it.condition_text) parts.push(it.condition_text);
  return parts.length ? parts.join(", ") : null;
}

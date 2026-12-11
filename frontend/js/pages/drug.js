import { ApiError, NotReadyError, getDrug } from "../api.js";
import { state } from "../state.js";
import { DISCLAIMER, DW, dwBadge, errorNotice, fmtDate, h, highlight, icon, prepNotice, srcLabel } from "../ui.js";

const val = (v) => (v ? h("div", { class: "v" }, v) : h("div", { class: "v unknown" }, "미확인"));
const dose = (k, v) => h("div", { class: "dose" }, h("div", { class: "k" }, k), val(v));

// 약 상세: 운전 주의문구(원문 키워드 강조) + 복용법 카드(개인 처방 / 공식 허가 용법 구분)
// 주소: #/drug/<item_seq>/<guide_id>  (가이드 없이 검색에서 와도 열림)
export default async function drug({ args }) {
  const [seq, gid] = args;
  const g = state.guide && (!gid || state.guide.guide_id === gid) ? state.guide : null;
  const mg = g && (g.medication_guides || []).find((m) => m.item_seq === seq);
  // 분석 결과는 같은 제출의 가이드(g)가 있을 때만 사용합니다(다른 처방의 분석이 섞이지 않게).
  const an = g && state.analysis && (state.analysis.drug_analyses || []).find((d) => d.item_seq === seq);
  const back = h("a", { href: gid ? `#/guide/${encodeURIComponent(gid)}` : "#/search", class: "small" }, gid ? "← 운전 주의정보" : "← 검색");

  let info = null, infoErr = null;
  try { info = await getDrug(seq); } catch (e) { infoErr = e; }

  if (!info && !mg && !an) {
    if (infoErr instanceof NotReadyError) return h("div", { class: "stack" }, back, prepNotice(infoErr));
    if (infoErr instanceof ApiError && infoErr.status === 404) {
      return h("div", { class: "stack" }, back, h("div", { class: "card empty" }, icon("help"), h("h2", null, "확인 불가"), h("p", { class: "muted" }, "이 약의 정보를 찾지 못했어요."), h("a", { class: "btn", href: "#/search" }, "약 이름으로 검색")));
    }
    return h("div", { class: "stack" }, back, errorNotice(infoErr ? infoErr.message : "정보를 불러오지 못했어요."));
  }

  const name = (mg && mg.item_name) || (info && info.item_name) || (an && an.item_name) || seq;
  const code = (mg && mg.driving_caution_code) || (an && an.caution_code) || "DW-04";
  const analyzed = !!(mg || an);
  const plain = (mg && mg.driving_guide_plain) || (an && an.summary_plain_korean) || "";
  const spans = (an && an.matched_spans) || [];
  const keywords = spans.flatMap((s) => s.keywords || []);
  const cautionRaw = (mg && mg.official_caution_raw) || (info && info.official_caution_raw) || "";
  const src = (info && info.source_metadata) || (an && an.source_citation) || null;
  const dc = mg && mg.dosage_card;
  const officialDosage = (dc && dc.official_dosage_raw) || (info && info.official_dosage_raw) || "";

  /* ---- 운전 주의 ---- */
  const cautionCard = h("section", { class: `card warn-card ${(DW[code] || DW["DW-04"]).cls} stack`, style: "gap:12px" },
    h("div", { class: "row" }, dwBadge(code), analyzed ? srcLabel("official") : null),
    plain ? h("div", null, h("div", { class: "row", style: "margin-bottom:4px" }, srcLabel("ai")), h("p", { style: "font-weight:500" }, plain)) : null,
    code === "DW-04"
      ? h("p", { class: "muted small" }, analyzed
        ? "공식 자료에서 운전 관련 주의문구를 찾지 못했어요. 문구가 없다고 해서 운전해도 안전하다는 뜻은 아니에요. 의사·약사에게 확인해 주세요."
        : "아직 운전 주의 분석 전이에요. 처방전을 제출하면 운전 관련 주의문구를 분석해 보여 드려요.")
      : null,
    spans.map((s) => h("blockquote", { style: "margin:0;padding-left:12px;border-left:3px solid var(--line)" },
      h("div", { class: "small muted" }, s.section_name), h("p", null, highlight(s.matched_sentence, s.keywords)))),
    cautionRaw ? h("details", { class: "orig" }, h("summary", null, "공식 원문 보기"),
      h("blockquote", null, highlight(cautionRaw, keywords)),
      src ? h("p", { class: "small muted", style: "margin:0 0 12px" }, `출처: ${src.source_name} · 공식 데이터 갱신 ${fmtDate(src.source_updated_at)}${src.last_synced_at ? ` · 최종 조회 ${fmtDate(src.last_synced_at)}` : ""}`) : null) : null,
    mg && mg.easy_summary && (mg.source_labels || []).includes("AI_GENERATED")
      ? h("div", null, h("div", { class: "row", style: "margin-bottom:4px" }, srcLabel("ai")), h("p", { class: "small" }, mg.easy_summary)) : null,
    // 의약품 DB 부작용 데이터: 운전에 영향을 줄 수 있는 증상과 알려진 부작용 (가이드에서 온 값)
    mg && (mg.driving_symptoms || []).length
      ? h("p", { class: "small" }, h("b", null, "운전 중 주의할 부작용: "), mg.driving_symptoms.join(", ")) : null,
    mg && (mg.side_effects || []).length
      ? h("details", { class: "orig" }, h("summary", null, "알려진 부작용 보기"), h("p", { class: "small" }, mg.side_effects.join(", "))) : null,
    infoErr instanceof NotReadyError ? prepNotice(infoErr) : null,
  );

  /* ---- 복용법 ---- */
  const dosageCard = h("section", { class: "card stack" },
    dc ? h("div", { class: "stack", style: "gap:10px" },
      h("div", { class: "row" }, h("h3", null, dc.dosage_basis === "PERSONAL_PRESCRIPTION" ? "내 처방 기준 복용법" : "제품 허가 용법 기준 복용법"), srcLabel(dc.dosage_basis === "PERSONAL_PRESCRIPTION" ? "personal" : "official")),
      h("div", { class: "dose-cards" }, dose("1회 투여량", dc.dose_per_intake), dose("1일 횟수", dc.daily_frequency), dose("투여 방법", dc.administration_route)),
      dc.duration_days ? h("p", { class: "small" }, `복용 기간: ${dc.duration_days}일`) : null,
      dc.conditional_note ? h("p", { class: "small muted" }, dc.conditional_note) : null,
      dc.prescribed_dosage_raw ? h("div", null, h("div", { class: "row" }, srcLabel("personal"), h("span", { class: "small muted" }, "내 처방 원문")), h("p", null, dc.prescribed_dosage_raw)) : null)
      : h("p", { class: "muted small" }, "처방 복용법은 처방전을 제출하면 카드로 정리해 드려요."),
    officialDosage ? h("details", { class: "orig" }, h("summary", null, "제품 허가 용법 원문 보기"), h("blockquote", null, officialDosage)) : h("p", { class: "muted small" }, "공식 허가 용법 정보를 찾지 못했어요 (확인 불가)."),
    h("p", { class: "small muted" }, "개인 처방이 있으면 처방 내용을 먼저 따르세요. 복용량·시간 변경은 의사·약사와 상의해 주세요."),
  );

  const more = info ? h("section", { class: "card stack" },
    h("h3", null, "공식 의약품 정보"),
    info.efficacy ? h("p", null, info.efficacy) : null,
    info.official_side_effects_raw ? h("details", { class: "orig" }, h("summary", null, "이상반응 원문"), h("blockquote", null, info.official_side_effects_raw)) : null,
    (info.dur_info || []).length ? h("div", null, h("div", { class: "small muted" }, "병용·주의(DUR)"), h("ul", { style: "margin:4px 0 0;padding-left:20px" }, info.dur_info.map((t) => h("li", null, t)))) : null,
  ) : null;

  const ingredients = (info && info.main_ingredients && info.main_ingredients.join(", ")) || "";
  return h("div", { class: "stack" }, back,
    h("header", null, h("h1", null, name), h("p", { class: "sub muted" }, [info && info.entp_name, ingredients].filter(Boolean).join(" · "))),
    h("div", { class: "detail-grid" },
      h("div", { class: "stack" }, h("h2", null, "운전 관련 주의정보"), cautionCard, more),
      h("div", { class: "stack" }, h("h2", null, "복용법"), dosageCard,
        gid ? h("a", { class: "btn secondary", href: `#/chat/${encodeURIComponent(gid)}` }, icon("chat"), "이 약에 대해 질문하기") : null)),
    h("p", { class: "disclaimer" }, (g && g.safety_disclaimer) || DISCLAIMER),
  );
}

import { ApiError, NotReadyError, getGuide, saveRecord } from "../api.js";
import { state } from "../state.js";
import { DISCLAIMER, DW, DW_ORDER, dwBadge, errorNotice, fmtDate, h, icon, prepNotice, toast } from "../ui.js";

// 제출 결과: 처방 요약 + 약별 운전 주의정보 + 증상 안전수칙
export default async function guide({ args }) {
  const id = args[0];
  let g = state.guide && state.guide.guide_id === id ? state.guide : null;
  const back = h("a", { href: "#/meds", class: "small" }, "← 내 약");
  if (!g) {
    try { g = await getGuide(id); }
    catch (e) {
      return h("div", { class: "stack" }, back, e instanceof NotReadyError ? prepNotice(e) : errorNotice(e.message));
    }
  }
  const sum = g.prescription_summary || {};
  const meds = g.medication_guides || [];
  const counts = Object.fromEntries(DW_ORDER.map((c) => [c, meds.filter((m) => m.driving_caution_code === c).length]));
  // 분석 결과는 지금 보는 가이드와 같은 제출에서 나온 것일 때만 씁니다(다른 처방의 요약이 섞이지 않게).
  const analysis = state.guide && state.guide.guide_id === g.guide_id ? state.analysis : null;

  /* 기록 저장 (사용자가 동의하고 직접 눌렀을 때만) */
  const saveMsg = h("div", { "aria-live": "polite" });
  const consent = h("input", { type: "checkbox", id: "consent", style: "width:20px;height:20px;accent-color:var(--brand)" });
  const saveBtn = h("button", { class: "btn secondary", type: "button" }, "복약 기록 저장하기");
  saveBtn.addEventListener("click", async () => {
    saveMsg.replaceChildren();
    if (!consent.checked) { saveMsg.replaceChildren(h("p", { class: "error-text", role: "alert" }, "저장에 동의해 주세요.")); return; }
    saveBtn.disabled = true;
    try {
      await saveRecord({ guide_id: g.guide_id, hospital_name: sum.hospital_name || undefined, prescribed_date: sum.prescribed_date || undefined, consent_to_store: true });
      toast("기록을 저장했어요");
      saveBtn.textContent = "저장했어요";
    } catch (e) {
      saveMsg.replaceChildren(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e instanceof ApiError ? e.message : "저장하지 못했어요."));
      saveBtn.disabled = false;
    }
  });

  return h("div", { class: "stack" }, back,
    h("header", { class: "page-head" }, h("div", null, h("h1", null, "운전 주의정보"), h("p", { class: "sub" }, "제출하신 약을 공식 자료로 확인한 결과예요."))),
    h("div", { class: "notice drive", role: "note" }, icon("car"), h("div", null, h("b", null, "운전 중에는 사용하지 마세요"), "안전한 곳에 정차한 뒤 확인해 주세요.")),

    h("section", { class: "card stack", "aria-labelledby": "ps-h" },
      h("h2", { id: "ps-h" }, "처방 요약"),
      h("dl", { class: "kv" },
        h("dt", null, "의료기관"), h("dd", null, sum.hospital_name || "미확인"),
        h("dt", null, "처방일"), h("dd", null, fmtDate(sum.prescribed_date)),
        h("dt", null, "복용 기간"), h("dd", null, sum.max_duration_days ? `최대 ${sum.max_duration_days}일` : "미확인"),
        h("dt", null, "약 개수"), h("dd", null, `${sum.total_drug_count ?? meds.length}개`))),

    h("section", { class: "card stack", "aria-labelledby": "sm-h" },
      h("h2", { id: "sm-h" }, "한눈에 보기"),
      h("div", { class: "summary-grid" }, DW_ORDER.map((c) => h("div", { class: `sum ${DW[c].cls}` }, h("div", { class: "n" }, counts[c]), h("div", { class: "small" }, DW[c].label)))),
      analysis && analysis.integrated_summary ? h("p", null, analysis.integrated_summary) : null,
      h("p", { class: "muted small" }, (analysis && analysis.safety_notice) || "‘확인 필요’는 공식 주의문구를 찾지 못했다는 뜻이며, 안전하다는 뜻이 아니에요.")),

    h("ul", { class: "list", "aria-label": "약 목록" }, meds.map((m) => h("li", null,
      h("a", { class: "item", href: `#/drug/${encodeURIComponent(m.item_seq)}/${encodeURIComponent(g.guide_id)}` },
        h("div", { class: "grow" },
          h("div", { class: "name" }, m.item_name),
          h("div", { class: "meta" }, m.dosage_card ? `1회 ${m.dosage_card.dose_per_intake} · 1일 ${m.dosage_card.daily_frequency}` : ""),
          h("div", { style: "margin-top:8px" }, dwBadge(m.driving_caution_code))),
        icon("chevron", "go"))))),

    (g.symptom_safety_checklist || []).length ? h("section", { class: "card stack", "aria-labelledby": "ck-h" },
      h("h2", { id: "ck-h" }, "이런 증상이 있으면"),
      h("ul", { style: "margin:0;padding-left:20px;display:grid;gap:6px" }, g.symptom_safety_checklist.map((t) => h("li", null, t)))) : null,

    g.grounding_verified === false ? h("p", { class: "chip check" }, icon("alert"), "근거 검증이 끝나지 않은 안내예요. 공식 원문을 꼭 확인해 주세요.") : null,

    h("div", { class: "row" },
      h("a", { class: "btn", href: `#/chat/${encodeURIComponent(g.guide_id)}` }, icon("chat"), "AI 상담"),
      h("a", { class: "btn secondary", href: `#/consult/${encodeURIComponent(g.guide_id)}` }, icon("doc"), "의료진 상담 질문지")),

    h("section", { class: "card stack", "aria-labelledby": "sv-h" },
      h("h2", { id: "sv-h" }, "기록으로 남기기"),
      h("p", { class: "muted small" }, "원본 사진은 저장하지 않고, 의료기관·처방일·약 이름·가이드 요약만 저장해요."),
      h("label", { class: "row", for: "consent", style: "gap:10px" }, consent, h("span", null, "위 정보를 저장하는 것에 동의해요")),
      saveBtn, saveMsg),

    h("p", { class: "disclaimer" }, g.safety_disclaimer || DISCLAIMER),
  );
}

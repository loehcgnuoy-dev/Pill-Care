import { ApiError, NotReadyError, getGuide, saveRecord, sendGuideFeedback } from "../api.js";
import { state } from "../state.js";
import { buildReminderIcs, downloadText } from "../reminders.js";
import { DISCLAIMER, DW, DW_ORDER, dwBadge, errorNotice, fmtDate, h, icon, prepNotice, srcLabel, toast } from "../ui.js";

const REASONS = [["HARD_TO_UNDERSTAND", "이해하기 어려워요"], ["WRONG_INFO", "내용이 달라요"], ["NOT_HELPFUL", "도움이 안 돼요"]];

// AI 쉬운 설명은 응답 뒤에 채워지므로(ai_pending), 잠시 뒤 다시 불러와 화면을 갱신합니다.
function waitForAi(id, tries = 6) {
  if (tries <= 0) return;
  setTimeout(async () => {
    if (!location.hash.startsWith(`#/guide/${encodeURIComponent(id)}`)) return; // 다른 화면으로 이동함
    try {
      const fresh = await getGuide(id);
      if (fresh.generation && fresh.generation.ai_pending) { waitForAi(id, tries - 1); return; }
      const prev = state.guide && state.guide.guide_id === fresh.guide_id ? state.guide : {};
      state.guide = { ...prev, ...fresh };
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    } catch { /* 다시 시도하지 않음: 템플릿 안내로 충분 */ }
  }, 2500);
}

function feedbackBox(guideId) {
  const box = h("div", { class: "row small", "aria-live": "polite" });
  const mk = (label, aria, fn) => h("button", { class: "btn ghost", type: "button", style: "min-height:36px;padding:0 12px", "aria-label": aria, onclick: fn }, label);
  async function rate(rating, reason) {
    box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try { await sendGuideFeedback(guideId, { rating, reason }); box.replaceChildren(h("span", { class: "muted" }, "평가해 주셔서 고마워요")); }
    catch (e) { box.querySelectorAll("button").forEach((b) => { b.disabled = false; }); toast(e instanceof NotReadyError ? `준비중입니다. (${e.reason})` : (e.message || "평가하지 못했어요.")); }
  }
  const askReason = () => box.replaceChildren(h("span", { class: "muted" }, "어떤 점이 아쉬웠나요?"),
    ...REASONS.map(([v, l]) => mk(l, l, () => rate("DOWN", v))));
  box.append(h("span", { class: "muted" }, "이 안내가 도움이 됐나요?"), mk("👍", "도움이 됐어요", () => rate("UP")), mk("👎", "도움이 안 됐어요", askReason));
  return box;
}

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
  const gen = g.generation || {};
  if (gen.ai_pending) waitForAi(g.guide_id);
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

    g.overall_summary || gen.ai_pending ? h("section", { class: "card stack", "aria-labelledby": "ov-h" },
      h("div", { class: "row" }, h("h2", { id: "ov-h" }, "쉬운 요약"), srcLabel("ai")),
      g.overall_summary ? h("p", null, g.overall_summary) : h("p", { class: "muted small", role: "status" }, "AI가 쉬운 설명을 정리하는 중이에요…")) : null,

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

    (g.life_guides || []).length ? h("section", { class: "card stack", "aria-labelledby": "lg-h" },
      h("div", { class: "row" }, h("h2", { id: "lg-h" }, "생활 습관 안내"), g.life_guides.some((t) => t.ai_generated) ? srcLabel("ai") : null),
      h("ul", { style: "margin:0;padding-left:20px;display:grid;gap:8px" }, g.life_guides.map((t) => h("li", null, h("b", null, t.title), h("div", null, t.body))))) : null,

    (g.symptom_safety_checklist || []).length ? h("section", { class: "card stack", "aria-labelledby": "ck-h" },
      h("h2", { id: "ck-h" }, "이런 증상이 있으면"),
      h("ul", { style: "margin:0;padding-left:20px;display:grid;gap:6px" }, g.symptom_safety_checklist.map((t) => h("li", null, t)))) : null,

    h("section", { class: "card stack", "aria-labelledby": "rm-h" },
      h("h2", { id: "rm-h" }, "복약 알림"),
      h("p", { class: "muted small" }, "처방 횟수·기간으로 캘린더 알림 파일을 만들어요. 휴대폰이나 PC 캘린더에 추가하면 정해진 시간에 알림이 와요. 시간은 캘린더에서 바꿀 수 있어요."),
      h("button", { class: "btn secondary", type: "button", onclick: () => {
        const ics = buildReminderIcs(g, { startDate: sum.prescribed_date });
        if (!ics) { toast("복용 횟수가 확인된 약이 없거나 복용 기간이 끝나 알림을 만들 수 없어요."); return; }
        downloadText(ics, `복약알림_${g.guide_id}.ics`, "text/calendar;charset=utf-8");
        toast("캘린더 파일을 받았어요. 열어서 캘린더에 추가해 주세요.");
      } }, icon("doc"), "캘린더에 복약 알림 추가")),

    feedbackBox(g.guide_id),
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

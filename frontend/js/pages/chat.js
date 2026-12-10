import { ApiError, NotReadyError, getGuide, getPresets, getSpeechSegments, sendMessage, sendMessageFeedback, sendVoiceCommand } from "../api.js";
import { state } from "../state.js";
import { DISCLAIMER, errorNotice, h, icon, prepNotice, srcLabel, toast } from "../ui.js";

const REASONS = [["HARD_TO_UNDERSTAND", "이해하기 어려워요"], ["WRONG_INFO", "내용이 달라요"], ["NOT_HELPFUL", "도움이 안 돼요"]];
const DEFAULT_NOTICE = "운전 중에는 사용하지 마세요. 안전한 곳에 정차한 뒤 이용해 주세요.";

// AI 상담: 가이드(guide_id)를 근거로 버튼식 질문 + 직접 입력 + 음성 번호 선택("1번") + 답변 읽어주기.
// 음성 인식·읽기는 브라우저 기능(Web Speech API)을 쓰고, 지원하지 않는 브라우저에서는 버튼을 숨기거나 막습니다.
const Recognition = typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);
const canSpeak = typeof window !== "undefined" && "speechSynthesis" in window;

async function speak(messageId, fallbackText) {
  window.speechSynthesis.cancel();
  let segments = [fallbackText];
  try { segments = (await getSpeechSegments(messageId)).segments || segments; } catch { /* 서버 실패 시 원문 그대로 읽기 */ }
  for (const text of segments) {
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "ko-KR";
    window.speechSynthesis.speak(u);
  }
}
export default async function chat({ args }) {
  const guideId = args[0] || (state.guide && state.guide.guide_id);
  const head = h("header", { class: "page-head" }, h("div", null, h("h1", null, "AI 상담"), h("p", { class: "sub" }, "공식 의약품 정보를 바탕으로 답해 드려요.")));
  if (!guideId) {
    /* ---- 음성 번호 선택 ---- */
  const voiceBtn = h("button", { class: "btn ghost", type: "button", disabled: !Recognition, "aria-disabled": String(!Recognition) },
    icon("mic"), Recognition ? "음성으로 선택 (예: \"1번\")" : "이 브라우저는 음성 인식을 지원하지 않아요");
  voiceBtn.addEventListener("click", () => {
    if (busy || !Recognition) return;
    const rec = new Recognition();
    rec.lang = "ko-KR";
    rec.interimResults = false;
    voiceBtn.textContent = "듣는 중이에요…";
    rec.onresult = (ev) => voiceAsk(ev.results[0][0].transcript);
    rec.onerror = () => toast("음성을 알아듣지 못했어요. 다시 눌러 주세요.");
    rec.onend = () => { voiceBtn.replaceChildren(icon("mic"), "음성으로 선택 (예: \"1번\")"); };
    rec.start();
  });
  async function voiceAsk(text) {
    if (busy) return;
    setBusy(true);
    log.append(h("div", { class: "bubble me" }, `🎤 ${text}`));
    try {
      const sessionId = state.chatGuideId === guideId ? state.chatSessionId : null;
      const r = await sendVoiceCommand({ recognized_text: text, chat_session_id: sessionId || undefined, item_seqs: itemSeqs.length ? itemSeqs : undefined, guide_id: guideId });
      if (r.answer) {
        state.chatSessionId = r.answer.chat_session_id;
        state.chatGuideId = guideId;
        log.append(answerBubble(r.answer));
        if (canSpeak) speak(r.answer.message_id, r.answer.answer); // 음성으로 물었으면 답도 읽어 줌
      } else {
        log.append(h("div", { class: "bubble muted" }, r.guide_text || "다시 말씀해 주세요."));
      }
    } catch (e) {
      log.append(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e instanceof ApiError ? e.message : "음성 선택을 처리하지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  return h("div", { class: "stack" }, head, h("div", { class: "card empty" }, icon("chat"),
      h("h2", null, "먼저 처방전을 제출해 주세요"),
      h("p", { class: "muted" }, "상담은 확인한 약 정보를 바탕으로 해요. 처방전을 올려 결과를 만든 뒤 이용할 수 있어요."),
      h("a", { class: "btn", href: "#/" }, "처방전 올리러 가기")));
  }

  // 질문 버튼 목록과 가이드(약 목록)를 동시에 불러옵니다.
  const cached = state.guide && state.guide.guide_id === guideId ? state.guide : null;
  const [presetRes, guideRes] = await Promise.allSettled([getPresets(guideId), cached || getGuide(guideId)]);

  let presets = [], notice = DEFAULT_NOTICE, presetErr = null;
  if (presetRes.status === "fulfilled") { presets = presetRes.value.presets || []; notice = presetRes.value.driving_safety_notice || DEFAULT_NOTICE; }
  else presetErr = presetRes.reason;

  // 가이드의 약 목록(item_seq)을 질문과 함께 보내, 챗봇이 처방받은 약 기준으로 답하게 합니다.
  const g = guideRes.status === "fulfilled" ? guideRes.value : null;
  const itemSeqs = [...new Set(((g && g.medication_guides) || []).map((m) => m.item_seq).filter(Boolean))];
  const noItemsNote = itemSeqs.length ? null
    : h("p", { class: "muted small", role: "status" }, "처방받은 약 목록을 불러오지 못했어요. 질문할 때 약 이름을 함께 적어 주세요.");

  const log = h("div", { class: "chat", "aria-live": "polite", "aria-label": "대화" });
  log.append(h("div", { class: "bubble" }, h("div", { class: "by" }, srcLabel("ai")),
    "복용 중인 약과 운전에 관해 궁금한 점을 골라 보세요. 진단이나 처방 변경, 운전 가능 여부 판단은 도와드릴 수 없어요."));

  /* ---- 답변 말풍선 ---- */
  function answerBubble(a) {
    const fb = h("div", { class: "row small", style: "margin-top:8px" });
    const mk = (label, aria, fn) => h("button", { class: "btn ghost", type: "button", style: "min-height:36px;padding:0 12px", "aria-label": aria, onclick: fn }, label);
    const paintFb = (done) => {
      // null을 replaceChildren에 넘기면 "null" 글자로 찍히므로 빼고 넘깁니다.
      fb.replaceChildren(
        h("span", { class: "muted" }, done ? "평가해 주셔서 고마워요" : "도움이 됐나요?"),
        ...(done ? [] : [
          mk("👍", "도움이 됐어요", () => rate("UP")),
          mk("👎", "도움이 안 됐어요", () => askReason()),
        ]),
      );
    };
    async function rate(rating, reason) {
      const btns = [...fb.querySelectorAll("button")];
      btns.forEach((b) => { b.disabled = true; }); // 처리 중 중복 클릭 방지
      try { await sendMessageFeedback(a.message_id, { rating, reason }); paintFb(true); }
      catch (e) { btns.forEach((b) => { b.disabled = false; }); toast(e instanceof NotReadyError ? `준비중입니다. (${e.reason})` : (e.message || "평가하지 못했어요.")); }
    }
    function askReason() {
      fb.replaceChildren(h("span", { class: "muted" }, "어떤 점이 아쉬웠나요?"),
        ...REASONS.map(([v, l]) => h("button", { class: "btn ghost", type: "button", style: "min-height:36px;padding:0 12px", onclick: () => rate("DOWN", v) }, l)));
    }
    paintFb(false);

    const readBtn = canSpeak && a.message_id
      ? h("button", { class: "btn ghost", type: "button", style: "min-height:36px;padding:0 12px", "aria-label": "답변 읽어주기", onclick: () => speak(a.message_id, a.answer) }, "읽어주기")
      : null;
    return h("div", { class: "bubble" },
      h("div", { class: "by row", style: "justify-content:space-between" }, srcLabel("ai"), readBtn),
      h("p", { style: "white-space:pre-line" }, a.answer),
      a.safety_flag === "REFUSED" || a.is_within_scope === false
        ? h("div", { class: "srcline" }, "이 질문은 서비스 범위 밖이라 답변하지 않았어요.") : null,
      a.medical_consult_recommended ? h("div", { class: "srcline" }, "💬 의사·약사와 상담해 보시길 권해요.") : null,
      (a.citations || []).length ? h("div", { class: "srcline" }, h("b", null, "근거"),
        h("ul", { style: "margin:4px 0 0;padding-left:18px" }, a.citations.map((c) => h("li", null, `${c.item_name} · ${c.source_name}${c.excerpt ? ` — “${c.excerpt}”` : ""}`)))) : null,
      (a.suggested_followups || []).length ? h("div", { class: "row", style: "margin-top:8px" }, a.suggested_followups.map((t) => h("button", { class: "chip", type: "button", style: "border:0;cursor:pointer;min-height:36px", onclick: () => ask(null, t, "TEXT") }, t))) : null,
      a.driving_safety_notice ? h("div", { class: "srcline" }, "🚗 ", a.driving_safety_notice) : null,
      fb);
  }

  // 답변을 기다리는 동안에는 새 질문을 보내지 않습니다(대화 세션이 여러 개 생기는 것 방지).
  let busy = false;
  function setBusy(v) {
    busy = v;
    qbtns.querySelectorAll("button").forEach((b) => { b.disabled = v; });
    form.querySelector("button[type=submit]").disabled = v;
  }

  async function ask(presetId, text, mode) {
    if (busy) return;
    setBusy(true);
    log.append(h("div", { class: "bubble me" }, text));
    const pending = h("div", { class: "bubble muted" }, "답변을 찾는 중이에요…");
    log.append(pending);
    pending.scrollIntoView({ block: "nearest" });
    try {
      // 다른 가이드의 대화 세션은 이어 쓰지 않습니다.
      const sessionId = state.chatGuideId === guideId ? state.chatSessionId : null;
      const a = await sendMessage({ chat_session_id: sessionId || undefined, guide_id: guideId, item_seqs: itemSeqs.length ? itemSeqs : undefined, question: text, preset_id: presetId || undefined, input_mode: mode });
      state.chatSessionId = a.chat_session_id;
      state.chatGuideId = guideId;
      pending.replaceWith(answerBubble(a));
    } catch (e) {
      pending.replaceWith(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e instanceof ApiError ? e.message : "답변을 가져오지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  const qbtns = h("div", { class: "qbtns", role: "group", "aria-label": "자주 묻는 질문" },
    presets.map((p) => h("button", { class: "qbtn", type: "button", onclick: () => ask(p.preset_id, p.question_text, "BUTTON") },
      h("span", { class: "no" }, p.button_number), p.question_text)));

  const form = h("form", { class: "composer", onsubmit: (e) => {
    e.preventDefault();
    const t = e.target.msg.value.trim();
    if (!t || busy) return;
    e.target.msg.value = "";
    ask(null, t, "TEXT");
  } },
    h("label", { class: "sr", for: "msg" }, "질문 입력"),
    h("input", { id: "msg", name: "msg", class: "input", placeholder: "궁금한 점을 입력하세요", autocomplete: "off", maxlength: "200" }),
    h("button", { class: "btn", type: "submit" }, "보내기"));

  /* ---- 음성 번호 선택 ---- */
  const voiceBtn = h("button", { class: "btn ghost", type: "button", disabled: !Recognition, "aria-disabled": String(!Recognition) },
    icon("mic"), Recognition ? "음성으로 선택 (예: \"1번\")" : "이 브라우저는 음성 인식을 지원하지 않아요");
  voiceBtn.addEventListener("click", () => {
    if (busy || !Recognition) return;
    const rec = new Recognition();
    rec.lang = "ko-KR";
    rec.interimResults = false;
    voiceBtn.textContent = "듣는 중이에요…";
    rec.onresult = (ev) => voiceAsk(ev.results[0][0].transcript);
    rec.onerror = () => toast("음성을 알아듣지 못했어요. 다시 눌러 주세요.");
    rec.onend = () => { voiceBtn.replaceChildren(icon("mic"), "음성으로 선택 (예: \"1번\")"); };
    rec.start();
  });
  async function voiceAsk(text) {
    if (busy) return;
    setBusy(true);
    log.append(h("div", { class: "bubble me" }, `🎤 ${text}`));
    try {
      const sessionId = state.chatGuideId === guideId ? state.chatSessionId : null;
      const r = await sendVoiceCommand({ recognized_text: text, chat_session_id: sessionId || undefined, item_seqs: itemSeqs.length ? itemSeqs : undefined, guide_id: guideId });
      if (r.answer) {
        state.chatSessionId = r.answer.chat_session_id;
        state.chatGuideId = guideId;
        log.append(answerBubble(r.answer));
        if (canSpeak) speak(r.answer.message_id, r.answer.answer); // 음성으로 물었으면 답도 읽어 줌
      } else {
        log.append(h("div", { class: "bubble muted" }, r.guide_text || "다시 말씀해 주세요."));
      }
    } catch (e) {
      log.append(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e instanceof ApiError ? e.message : "음성 선택을 처리하지 못했어요."));
    } finally {
      setBusy(false);
    }
  }

  return h("div", { class: "stack" }, head,
    h("div", { class: "notice drive" }, icon("car"), h("div", null, h("b", null, "운전 중에는 사용하지 마세요"), notice)),
    presetErr ? (presetErr instanceof NotReadyError ? prepNotice(presetErr) : errorNotice(presetErr.message)) : null,
    noItemsNote,
    log, qbtns, form,
    voiceBtn,
    h("p", { class: "disclaimer" }, DISCLAIMER),
  );
}

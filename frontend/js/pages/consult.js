import { ApiError, NotReadyError, currentProfileId, exportQuestions, generateQuestions, getProfile } from "../api.js";
import { state } from "../state.js";
import { DISCLAIMER, errorNotice, field, h, icon, prepNotice } from "../ui.js";

// 카드뉴스 PNG: 브라우저에서 슬라이드마다 1080×1080 이미지로 그려 저장 (서버 변환 불필요)
function wrap(ctx, text, maxWidth) {
  // 띄어쓰기 단위로 줄바꿈, 한 단어가 너무 길 때만 글자 단위로 자름
  const lines = [];
  for (const para of String(text || "").split("\n")) {
    let line = "";
    for (const word of para.split(" ")) {
      const next = line ? `${line} ${word}` : word;
      if (ctx.measureText(next).width <= maxWidth) { line = next; continue; }
      if (line) lines.push(line);
      line = "";
      for (const ch of word) {
        if (ctx.measureText(line + ch).width > maxWidth && line) { lines.push(line); line = ch; } else line += ch;
      }
    }
    lines.push(line);
  }
  return lines;
}
async function slidesToPng(q) {
  const slides = q.card_news_slides || [];
  for (const s of slides) {
    const c = document.createElement("canvas");
    c.width = 1080; c.height = 1080;
    const ctx = c.getContext("2d");
    const font = "'Pretendard','Apple SD Gothic Neo','Malgun Gothic','Noto Sans KR',sans-serif";
    ctx.fillStyle = "#F4FAF9"; ctx.fillRect(0, 0, 1080, 1080);
    ctx.fillStyle = "#0F766E"; ctx.fillRect(0, 0, 1080, 16);
    ctx.fillStyle = "#4F6968"; ctx.font = `500 34px ${font}`; ctx.fillText(`의료진 상담 질문지  ${s.slide_no} / ${slides.length}`, 80, 120);
    ctx.fillStyle = "#0E2A2B"; ctx.font = `700 64px ${font}`;
    let y = 240;
    for (const line of wrap(ctx, s.title, 920)) { ctx.fillText(line, 80, y); y += 84; }
    ctx.font = `400 46px ${font}`; y += 30;
    for (const line of wrap(ctx, s.body, 920).slice(0, 12)) { ctx.fillText(line, 80, y); y += 66; }
    ctx.fillStyle = "#4F6968"; ctx.font = `400 28px ${font}`;
    ctx.fillText("필케어 · 약을 바꾸거나 복용 시간을 정해 주지 않아요", 80, 1020);
    const blob = await new Promise((r) => c.toBlob(r, "image/png"));
    download({ blob, filename: `consult_card_${q.question_id}_${s.slide_no}.png` });
    await new Promise((r) => setTimeout(r, 300)); // 여러 파일 연속 저장 시 브라우저 차단 방지
  }
}

function download({ blob, filename }) {
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// 의료진 상담 질문지: 생활정보 + 확인한 약 → 카드뉴스 → PNG/PDF 저장 (저장·공유는 사용자가 직접)
export default async function consult({ args }) {
  const guideId = args[0] || (state.guide && state.guide.guide_id);
  const head = h("header", { class: "page-head" }, h("div", null, h("h1", null, "의료진 상담 질문지"),
    h("p", { class: "sub" }, "병원·약국에서 보여 드릴 수 있는 질문을 카드로 만들어 드려요.")));
  if (!guideId) {
    return h("div", { class: "stack" }, head, h("div", { class: "card empty" }, icon("doc"),
      h("h2", null, "먼저 처방전을 제출해 주세요"), h("p", { class: "muted" }, "질문지는 확인한 약 정보를 바탕으로 만들어요."), h("a", { class: "btn", href: "#/" }, "처방전 올리러 가기")));
  }

  // 질문지는 생활정보(직업·근무시간 등)가 필요합니다
  let profile = null, profileNote = null;
  try { profile = await getProfile(); }
  catch (e) {
    if (e instanceof NotReadyError) profileNote = prepNotice(e);
    else if (e instanceof ApiError && e.status === 404) profileNote = null;
    else profileNote = errorNotice(e.message);
  }
  const profileId = (profile && profile.profile_id) || currentProfileId();
  if (!profileId) {
    return h("div", { class: "stack" }, head, profileNote,
      h("div", { class: "card stack" }, h("h2", null, "생활정보를 먼저 입력해 주세요"),
        h("p", { class: "muted" }, "직업, 근무시간, 불편한 증상을 입력하면 상황에 맞는 질문을 만들 수 있어요. 입력하지 않은 내용은 질문에 넣지 않아요."),
        h("a", { class: "btn", href: "#/me" }, "생활정보 입력하러 가기")));
  }

  const result = h("div", { class: "stack", "aria-live": "polite" });
  const btn = h("button", { class: "btn lg block", type: "submit" }, "질문지 만들기");
  // 처방받은 약은 가이드(guide_id)로 서버가 알고 있으므로, 여기에는 "그 밖에" 먹는 약만 채웁니다(생활정보의 복용 약·건강기능식품).
  const meds = ((profile && profile.supplements) || []).join(", ");
  const form = h("form", { class: "stack" },
    field({ id: "existing", label: "함께 복용 중인 다른 약 (선택)", value: meds, hint: "쉼표(,)로 구분해 적어 주세요." }),
    field({ id: "concern", label: "걱정되는 점 (선택)", tag: "textarea", placeholder: "예: 약을 먹고 나서 졸음이 와요", maxlength: "300" }),
    btn);

  function showResult(q) {
    result.replaceChildren(
      h("div", { class: "row" }, h("h2", null, "만들어진 질문지"), q.safety_verified ? h("span", { class: "chip" }, "안전성 검증 완료") : h("span", { class: "chip check" }, icon("alert"), "안전성 검증 미완료")),
      h("div", { class: "slides", role: "list", "aria-label": "카드뉴스" }, (q.card_news_slides || []).map((s) =>
        h("section", { class: "slide card", role: "listitem" }, h("div", { class: "small muted" }, `${s.slide_no} / ${(q.card_news_slides || []).length}`), h("h3", null, s.title), h("p", null, s.body)))),
      h("section", { class: "card stack" }, h("h3", null, "전체 질문"), h("p", null, q.full_question_text)),
      h("div", { class: "row" },
        ...["png", "pdf"].map((fmt) => h("button", { class: "btn secondary", type: "button", onclick: async (e) => {
          const b = e.currentTarget; b.disabled = true;
          try {
            if (fmt === "png") await slidesToPng(q);
            else {
              // PDF: 인쇄용 화면을 새 창으로 열고 인쇄 창에서 'PDF로 저장' (팝업 차단을 피하려고 창을 먼저 엶)
              const win = window.open("", "_blank");
              const { blob } = await exportQuestions(q.question_id, fmt);
              const url = URL.createObjectURL(blob);
              if (win) { win.location.href = url; win.addEventListener("load", () => win.print(), { once: true }); }
              else download({ blob, filename: `상담질문지_${q.question_id}.html` });
            }
          }
          catch (err) { result.append(err instanceof NotReadyError ? prepNotice(err) : errorNotice(err.message || "저장하지 못했어요.")); }
          finally { b.disabled = false; }
        } }, icon("upload"), `${fmt.toUpperCase()}로 저장`))),
      q.privacy_notice ? h("p", { class: "disclaimer" }, q.privacy_notice) : null);
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    btn.disabled = true;
    result.replaceChildren(h("p", { class: "muted", role: "status" }, "질문지를 만드는 중이에요…"));
    const existing = String(new FormData(form).get("existing") || "").split(",").map((t) => t.trim()).filter(Boolean);
    try {
      const q = await generateQuestions({
        driver_profile_id: profileId, guide_id: guideId,
        existing_medications: existing.length ? existing : undefined, user_concern: String(new FormData(form).get("concern") || "").trim() || undefined,
      });
      showResult(q);
    } catch (err) {
      result.replaceChildren(err instanceof NotReadyError ? prepNotice(err) : errorNotice(err instanceof ApiError ? err.message : "만들지 못했어요."));
    } finally { btn.disabled = false; }
  });

  return h("div", { class: "stack" }, h("a", { class: "small", href: `#/guide/${encodeURIComponent(guideId)}` }, "← 운전 주의정보"), head,
    profileNote,
    h("section", { class: "card" }, form),
    result,
    h("p", { class: "disclaimer" }, "이 질문지는 약을 바꾸거나 복용 시간을 정해 주지 않아요. 의료진에게 확인할 질문만 정리해 드려요. " + DISCLAIMER));
}

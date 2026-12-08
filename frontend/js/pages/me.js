import { ApiError, NotReadyError, auth, getProfile, putProfile } from "../api.js";
import { errorNotice, field, h, icon, prepNotice, selectField, toast } from "../ui.js";

const DRIVING_FREQ = [["RARELY", "거의 안 해요"], ["SOMETIMES", "가끔"], ["WEEKLY_3_PLUS", "주 3회 이상"], ["DAILY", "매일"]];
const ALCOHOL_FREQ = [["NONE", "마시지 않아요"], ["MONTHLY_1_2", "월 1~2회"], ["WEEKLY_1_2", "주 1~2회"], ["WEEKLY_3_PLUS", "주 3회 이상"]];
const toList = (s) => String(s || "").split(/[,\n]/).map((t) => t.trim()).filter(Boolean);

// 내 정보: 계정 상태 + 생활정보(직업·근무시간 등) 등록·수정. 로그인/비로그인 모두 사용 가능.
export default async function me() {
  const head = h("header", { class: "page-head" }, h("div", null, h("h1", null, "내 정보")));

  const account = h("section", { class: "card stack", "aria-labelledby": "acc-h" },
    h("h2", { id: "acc-h" }, "계정"),
    auth.loggedIn ? h("p", null, "로그인된 상태예요.")
      : h("p", { class: "muted" }, auth.guest ? "로그인 없이 이용 중이에요. 로그인하면 기록을 계정에 보관할 수 있어요." : "로그인하지 않았어요."),
    h("div", { class: "row" },
      auth.loggedIn ? null : h("a", { class: "btn", href: "#/login" }, "로그인"),
      auth.loggedIn ? null : h("a", { class: "btn secondary", href: "#/signup" }, "회원가입"),
      auth.entered ? h("button", { class: "btn ghost", type: "button", onclick: () => { auth.logout(); location.hash = "#/"; location.reload(); } }, auth.loggedIn ? "로그아웃" : "처음 화면으로") : null));

  let profile = null, note = null;
  try { profile = await getProfile(); }
  catch (e) {
    if (e instanceof NotReadyError) note = prepNotice(e);
    else if (!(e instanceof ApiError && e.status === 404)) note = errorNotice(e.message);
  }
  const p = profile || {};

  const msg = h("div", { "aria-live": "polite" });
  const btn = h("button", { class: "btn lg block", type: "submit" }, "저장");
  const consent = h("input", { type: "checkbox", id: "consent", checked: !!p.consent_to_use, style: "width:20px;height:20px;accent-color:var(--brand)" });
  const form = h("form", { class: "stack" },
    h("p", { class: "muted small" }, "상담 질문지를 만들 때만 사용해요. 입력은 모두 선택이고, 입력하지 않은 내용은 사용하지 않아요."),
    h("div", { class: "form-grid two" },
      field({ id: "occupation", label: "직업·운전 형태", value: p.occupation || "", placeholder: "예: 야간 택시 운전기사" }),
      field({ id: "daily_driving_hours", label: "하루 운전 시간", type: "number", min: "0", max: "24", step: "0.5", value: p.daily_driving_hours ?? "", hint: "시간 단위" }),
      field({ id: "work_start_time", label: "근무 시작", type: "time", value: p.work_start_time || "" }),
      field({ id: "work_end_time", label: "근무 종료", type: "time", value: p.work_end_time || "" }),
      selectField({ id: "driving_frequency", label: "운전 빈도", options: DRIVING_FREQ, value: p.driving_frequency, placeholder: "선택 안 함" }),
      selectField({ id: "alcohol_frequency", label: "음주 빈도", options: ALCOHOL_FREQ, value: p.alcohol_frequency, placeholder: "선택 안 함" })),
    field({ id: "discomfort_symptoms", label: "불편한 증상", tag: "textarea", value: (p.discomfort_symptoms || []).join("\n"), hint: "한 줄에 하나씩 적어 주세요. 예: 감기약 먹고 졸음이 와요" }),
    field({ id: "supplements", label: "함께 먹는 약·건강기능식품", tag: "textarea", value: (p.supplements || []).join("\n"), hint: "한 줄에 하나씩 적어 주세요." }),
    h("label", { class: "row", for: "consent", style: "gap:10px;align-items:flex-start" }, consent, h("span", null, "생활정보를 수집하고 상담 질문지 만들기에 활용하는 것에 동의해요 (필수)")),
    msg, btn);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    msg.replaceChildren();
    if (!consent.checked) { msg.replaceChildren(h("p", { class: "error-text", role: "alert" }, "생활정보 등록을 위해 활용 동의가 필요해요.")); return; }
    const fd = new FormData(form);
    const s = (k) => String(fd.get(k) || "").trim();
    const hours = s("daily_driving_hours");
    btn.disabled = true;
    try {
      await putProfile({
        occupation: s("occupation") || undefined, work_start_time: s("work_start_time") || undefined, work_end_time: s("work_end_time") || undefined,
        daily_driving_hours: hours === "" ? undefined : Number(hours), driving_frequency: s("driving_frequency") || undefined, alcohol_frequency: s("alcohol_frequency") || undefined,
        discomfort_symptoms: toList(s("discomfort_symptoms")), supplements: toList(s("supplements")), consent_to_use: true,
      });
      toast("저장했어요");
    } catch (err) {
      msg.replaceChildren(err instanceof NotReadyError ? prepNotice(err) : errorNotice(err instanceof ApiError ? err.message : "저장하지 못했어요."));
    } finally { btn.disabled = false; }
  });

  return h("div", { class: "stack", style: "max-width:720px" }, head, account,
    h("section", { class: "card stack", "aria-labelledby": "life-h" }, h("h2", { id: "life-h" }, "생활정보"), note, form));
}

import { NotReadyError, login, signup } from "../api.js";
import { errorNotice, field, h, prepNotice, selectField } from "../ui.js";

export const DRIVER_TYPES = [["TAXI", "택시"], ["DELIVERY", "택배·배달"], ["BUS", "버스"], ["TRUCK", "화물"], ["GENERAL", "일반 운전자"]];

function formShell(title, sub, form, footer) {
  return h("div", { class: "stack", style: "max-width:480px" },
    h("header", { class: "page-head" }, h("div", null, h("h1", null, title), sub ? h("p", { class: "sub" }, sub) : null)),
    h("div", { class: "card" }, form),
    footer,
    h("a", { class: "small", href: "#/" }, "← 처음 화면으로"));
}

function wire(form, btn, msgBox, task) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    msgBox.replaceChildren();
    btn.disabled = true;
    const original = btn.textContent;
    btn.textContent = "잠시만요…";
    try { await task(new FormData(form)); }
    catch (err) {
      msgBox.replaceChildren(err instanceof NotReadyError ? prepNotice(err) : errorNotice(err.message || "처리하지 못했어요."));
    } finally { btn.disabled = false; btn.textContent = original; }
  });
}

export function loginPage() {
  const msg = h("div", { "aria-live": "assertive" });
  const btn = h("button", { class: "btn lg block", type: "submit" }, "로그인");
  const form = h("form", { class: "stack" },
    field({ id: "email", label: "이메일", type: "email", autocomplete: "username", required: true, placeholder: "name@example.com" }),
    field({ id: "password", label: "비밀번호", type: "password", autocomplete: "current-password", required: true }),
    msg, btn);
  wire(form, btn, msg, async (fd) => {
    await login(String(fd.get("email")).trim(), String(fd.get("password")));
    location.hash = "#/";
  });
  return formShell("로그인", null, form,
    h("p", { class: "muted" }, "처음이신가요? ", h("a", { href: "#/signup" }, "회원가입")));
}

export function signupPage() {
  const msg = h("div", { "aria-live": "assertive" });
  const btn = h("button", { class: "btn lg block", type: "submit" }, "가입하기");
  const form = h("form", { class: "stack" },
    field({ id: "email", label: "이메일", type: "email", autocomplete: "username", required: true }),
    field({ id: "password", label: "비밀번호", type: "password", autocomplete: "new-password", required: true, hint: "영문 대·소문자, 숫자, 특수문자를 섞어 8자 이상으로 만들어 주세요." }),
    field({ id: "nickname", label: "닉네임", required: true, maxlength: "20", autocomplete: "nickname" }),
    selectField({ id: "driver_type", label: "운전자 유형", options: DRIVER_TYPES, required: true, placeholder: "선택" }),
    msg, btn);
  wire(form, btn, msg, async (fd) => {
    const email = String(fd.get("email")).trim();
    const password = String(fd.get("password"));
    await signup({ email, password, nickname: String(fd.get("nickname")).trim(), driverType: String(fd.get("driver_type")) });
    await login(email, password);
    location.hash = "#/";
  });
  return formShell("회원가입", "가입 정보는 서비스 제공 목적으로만 사용해요.", form,
    h("p", { class: "muted" }, "이미 계정이 있나요? ", h("a", { href: "#/login" }, "로그인")));
}

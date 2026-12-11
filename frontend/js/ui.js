// 작은 DOM 헬퍼. 사용자 입력은 항상 textContent로만 넣어 XSS를 막습니다(innerHTML 사용 금지).
const SVG_NS = "http://www.w3.org/2000/svg";

export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  append(el, kids);
  return el;
}

export function append(el, kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export function icon(name, cls = "") {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", `ic ${cls}`.trim());
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

let toastTimer;
export function toast(message) {
  const box = document.getElementById("toast");
  box.replaceChildren(h("div", { class: "t" }, message));
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.replaceChildren(), 2600);
}

// 프론트엔드·API 영역 밖의 문제(서버 미연결, API 미구현, DB 미연결 등)는 모두 이 "준비중" 안내로 보여줍니다.
// err는 api.js의 NotReadyError({ what, reason })
export function prepNotice(err, actions = []) {
  return h("div", { class: "notice wip", role: "status" },
    h("span", { class: "wip-emoji", "aria-hidden": "true" }, "🚧"),
    h("div", null,
      h("b", null, "준비중입니다."),
      h("span", null, `(${err.reason})`),
      err.what ? h("span", { class: "small", style: "opacity:.85" }, `관련 기능: ${err.what}`) : null,
      actions.length ? h("div", { class: "actions" }, actions) : null,
    ),
  );
}

export function errorNotice(message) {
  return h("div", { class: "notice err", role: "alert" }, icon("alert"), h("div", null, message));
}

export function field({ id, label, hint, type = "text", tag = "input", ...rest }) {
  // textarea는 value 속성이 화면에 반영되지 않아 내용으로 넣습니다 (저장된 값 다시 보여주기)
  const { value, ...attrs } = rest;
  const control = tag === "textarea"
    ? h("textarea", { id, name: id, class: "input", rows: "3", ...attrs }, value ?? "")
    : h("input", { id, name: id, type, class: "input", ...rest });
  return h("div", { class: "field" },
    h("label", { for: id }, label),
    control,
    hint ? h("span", { class: "hint", id: `${id}-hint` }, hint) : null,
  );
}

export function selectField({ id, label, options, value, required, placeholder }) {
  return h("div", { class: "field" },
    h("label", { for: id }, label),
    h("select", { id, name: id, class: "input", required },
      placeholder ? h("option", { value: "" }, placeholder) : null,
      options.map(([v, l]) => h("option", { value: v, selected: v === value }, l))),
  );
}

// 운전 주의 분류(DW-01~04). 색만으로 구분하지 않도록 아이콘과 글자를 함께 씁니다.
export const DW = {
  "DW-01": { cls: "dw1", icon: "stop", label: "운전 회피 경고", short: "운전 회피" },
  "DW-02": { cls: "dw2", icon: "moon", label: "졸음 주의", short: "졸음" },
  "DW-03": { cls: "dw3", icon: "eye", label: "어지러움·시야 주의", short: "어지러움·시야" },
  "DW-04": { cls: "dw4", icon: "help", label: "확인 필요", short: "확인 필요" },
};
export const DW_ORDER = ["DW-01", "DW-02", "DW-03", "DW-04"];

export function dwBadge(code) {
  const d = DW[code] || DW["DW-04"];
  return h("span", { class: `badge ${d.cls}` }, icon(d.icon), d.label);
}

export function srcLabel(kind) {
  const map = { ocr: "OCR 원문", official: "공식 정보", ai: "AI 설명", personal: "개인 처방" };
  return h("span", { class: `src ${kind === "personal" ? "ocr" : kind}` }, map[kind]);
}

// 원문에서 키워드를 <mark>로 강조 (텍스트 노드만 만들어서 안전)
export function highlight(text, keywords = []) {
  const keys = [...new Set(keywords.filter(Boolean))].sort((a, b) => b.length - a.length);
  if (!text || !keys.length) return [text || ""];
  const re = new RegExp(`(${keys.map((k) => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "g");
  return text.split(re).map((part) => (keys.includes(part) ? h("mark", null, part) : part));
}

export const DISCLAIMER =
  "이 서비스는 공식 의약품 정보를 쉽게 정리해 보여 드립니다. 진단·처방 변경·운전 가능 여부 판단은 하지 않으며, 의사·약사와 상담을 대신하지 않습니다.";

export const fmtDate = (d) => (d ? String(d).slice(0, 10) : "미확인");

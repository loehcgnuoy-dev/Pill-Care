import { NotReadyError, searchDrugs } from "../api.js";
import { errorNotice, h, icon, prepNotice } from "../ui.js";

const SIZE = 10;

// 약 이름·성분명 직접 검색 (OCR이 실패해도 쓸 수 있어요)
export default async function search({ args }) {
  const q = (args[0] || "").trim();
  const form = h("form", { class: "row", role: "search", onsubmit: (e) => {
    e.preventDefault();
    const v = e.target.q.value.trim();
    location.hash = v ? `#/search/${encodeURIComponent(v)}` : "#/search";
  } },
    h("div", { class: "field", style: "flex:1;min-width:200px" },
      h("label", { class: "sr", for: "q" }, "약 이름 또는 성분명"),
      h("input", { id: "q", name: "q", class: "input", type: "search", value: q, placeholder: "약 이름이나 성분명을 입력하세요", autocomplete: "off" })),
    h("button", { class: "btn", type: "submit" }, icon("search"), "검색"));

  const head = h("header", { class: "page-head" },
    h("div", null, h("h1", null, "약 이름으로 찾기"), h("p", { class: "sub" }, "사진 인식이 어려울 때 약 이름으로 바로 확인해요.")));
  const list = h("ul", { class: "list", "aria-label": "검색 결과" });
  const foot = h("div", { class: "stack", "aria-live": "polite" });
  const page = h("div", { class: "stack" }, head, form, list, foot);
  if (!q) return page;

  const row = (d) => h("li", null, h("a", { class: "item", href: `#/drug/${encodeURIComponent(d.item_seq)}` },
    h("div", { class: "grow" }, h("div", { class: "name" }, d.item_name),
      h("div", { class: "meta" }, [d.entp_name, d.main_ingredient, d.strength, d.dosage_form].filter(Boolean).join(" · "))),
    icon("chevron", "go")));

  let pageNo = 0, shown = 0;
  async function load() {
    foot.replaceChildren(h("p", { class: "muted", role: "status" }, "찾는 중이에요…"));
    try {
      const r = await searchDrugs(q, pageNo + 1, SIZE);
      pageNo += 1;
      list.append(...(r.items || []).map(row));
      shown += (r.items || []).length;
      if (!shown) {
        foot.replaceChildren(h("div", { class: "card empty" }, icon("help"), h("h2", null, "확인 불가"),
          h("p", { class: "muted" }, `‘${q}’에 맞는 약을 찾지 못했어요. 철자를 확인하거나 약봉투에 적힌 이름을 입력해 보세요.`)));
      } else if (shown < r.total_count) {
        foot.replaceChildren(h("button", { class: "btn secondary", type: "button", onclick: load }, `더 보기 (${shown}/${r.total_count})`));
      } else foot.replaceChildren(h("p", { class: "muted small" }, `총 ${r.total_count}건`));
    } catch (e) {
      foot.replaceChildren(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e.message));
    }
  }
  await load();
  return page;
}

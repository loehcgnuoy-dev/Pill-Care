import { ApiError, NotReadyError, deleteRecord, listRecords } from "../api.js";
import { state } from "../state.js";
import { DISCLAIMER, dwBadge, errorNotice, fmtDate, h, icon, prepNotice, toast } from "../ui.js";

// 내 약: 저장해 둔 복약 기록 목록 (GET /records)
export default async function meds({ rerender }) {
  const head = h("header", { class: "page-head" }, h("div", null, h("h1", null, "내 약"), h("p", { class: "sub" }, "저장해 둔 복약 기록이에요.")));
  const current = state.guide
    ? h("a", { class: "btn secondary", href: `#/guide/${encodeURIComponent(state.guide.guide_id)}` }, icon("pill"), "방금 확인한 결과 보기") : null;

  let data;
  try { data = await listRecords(); }
  catch (e) {
    return h("div", { class: "stack" }, head, current, e instanceof NotReadyError ? prepNotice(e) : errorNotice(e.message));
  }
  const records = data.records || [];
  if (!records.length) {
    return h("div", { class: "stack" }, head, current,
      h("div", { class: "card empty" }, icon("pill"), h("h2", null, "저장된 기록이 없어요"),
        h("p", { class: "muted" }, "처방전을 올려 결과를 확인한 뒤 '기록 저장'을 누르면 여기에 모여요."),
        h("a", { class: "btn", href: "#/" }, "처방전 올리기")));
  }

  const remove = async (r) => {
    if (!confirm("이 기록을 삭제할까요? 삭제하면 되돌릴 수 없어요.")) return;
    try { await deleteRecord(r.record_id); toast("삭제했어요"); rerender(); }
    catch (e) { toast(e instanceof NotReadyError ? `준비중입니다. (${e.reason})` : (e instanceof ApiError ? e.message : "삭제하지 못했어요.")); }
  };

  return h("div", { class: "stack" }, head, current,
    h("ul", { class: "list", "aria-label": "복약 기록" }, records.map((r) => h("li", null,
      h("div", { class: "item" },
        h("a", { class: "grow", href: `#/guide/${encodeURIComponent(r.guide_id)}`, style: "text-decoration:none;color:inherit" },
          h("div", { class: "name" }, r.record_title || "복약 기록"),
          h("div", { class: "meta" }, `${r.hospital_name || "의료기관 미확인"} · ${fmtDate(r.prescribed_date)}${r.max_duration_days ? ` · ${r.max_duration_days}일` : ""}`),
          h("div", { class: "meta", style: "margin-top:4px" }, (r.drug_names || []).join(", ")),
          h("div", { style: "margin-top:8px" }, dwBadge(r.overall_caution_code))),
        h("button", { class: "btn ghost", type: "button", "aria-label": `${r.record_title || "기록"} 삭제`, onclick: () => remove(r) }, "삭제"))))),
    h("p", { class: "disclaimer" }, DISCLAIMER),
  );
}

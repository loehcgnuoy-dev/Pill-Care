import { ApiError, NotReadyError, analyzeDriving, confirmOcrItems, currentProfileId, generateGuide, searchDrugs } from "../api.js";
import { blankItem, dosageRaw, state, toConfirmedItem, toNum } from "../state.js";
import { errorNotice, h, icon, prepNotice, srcLabel } from "../ui.js";

const STATUS_CHIP = {
  AUTO_MATCHED: ["제품 자동 일치", ""], CONFIRMED: ["확인됨", ""],
  NEEDS_CONFIRM: ["제품 확인 필요", "check"], UNMATCHED: ["제품 미확인", "check"],
};
const FIELDS = [
  ["drug_name", "약 이름", { type: "text" }],
  ["strength", "함량", { type: "text", placeholder: "미확인" }],
  ["dose_per_time", "1회 복용량", { type: "number", step: "any", min: "0", inputmode: "decimal", placeholder: "미확인" }],
  ["dose_unit", "단위", { type: "text", placeholder: "예: 정, 포, 방울" }],
  ["times_per_day", "1일 횟수", { type: "number", step: "1", min: "0", inputmode: "numeric", placeholder: "미확인" }],
  ["route", "투여 방법", { type: "text", placeholder: "예: 경구, 점안" }],
  ["total_days", "복용 기간(일)", { type: "number", step: "1", min: "0", inputmode: "numeric", placeholder: "미확인" }],
  ["condition_text", "복용 조건", { type: "text", placeholder: "예: 식후 30분" }],
];

// 1차 확인 화면: 올린 사진을 보면서 인식 결과를 고치고, 제출하면 분석 → 가이드 생성으로 넘어갑니다.
export default function scan() {
  const o = state.ocr;
  if (!o) {
    return h("div", { class: "card empty" }, icon("doc"),
      h("h2", null, "확인할 사진이 없어요"),
      h("p", { class: "muted" }, "처방전이나 약봉투 사진을 먼저 올려 주세요."),
      h("a", { class: "btn", href: "#/" }, "사진 올리러 가기"));
  }

  const itemsBox = h("div", { class: "stack" });
  const result = h("div", { class: "stack", "aria-live": "polite" });
  const submitBtn = h("button", { class: "btn lg block", type: "button" }, "제출하기");

  /* ---- 약 한 개 카드 ---- */
  function itemCard(it, idx) {
    const [chipText, chipCls] = STATUS_CHIP[it.match_status] || STATUS_CHIP.UNMATCHED;
    const cands = h("fieldset", { class: "cands" });
    const finder = h("div", { class: "stack", style: "gap:8px" });

    const paintCands = () => {
      cands.replaceChildren(
        it.candidates.length ? h("legend", { style: "font-weight:700;margin-bottom:6px" }, "맞는 제품을 골라 주세요") : null,
        ...it.candidates.map((c) => h("label", { class: "cand" },
          h("input", { type: "radio", name: `${it.key}-c`, value: c.item_seq, checked: it.selected === c.item_seq, onchange: () => { it.selected = c.item_seq; } }),
          h("span", null, c.item_name, h("span", { class: "muted small" }, ` · ${c.entp_name || ""} ${c.strength || ""}`.trimEnd())))),
      );
      cands.hidden = it.candidates.length === 0;
    };

    const finderInput = h("input", { class: "input", type: "search", placeholder: "약 이름으로 제품 찾기", "aria-label": "제품 직접 찾기" });
    const finderMsg = h("div", { "aria-live": "polite" });
    const doFind = async () => {
      const q = finderInput.value.trim();
      if (!q) return;
      finderMsg.replaceChildren(h("p", { class: "muted small", role: "status" }, "찾는 중이에요…"));
      try {
        const r = await searchDrugs(q);
        if (!r.items.length) { finderMsg.replaceChildren(h("p", { class: "muted small" }, "확인 불가: 맞는 제품을 찾지 못했어요. 철자를 확인해 주세요.")); return; }
        for (const d of r.items) {
          if (!it.candidates.some((c) => c.item_seq === d.item_seq)) it.candidates.push({ item_seq: d.item_seq, item_name: d.item_name, entp_name: d.entp_name, strength: d.strength });
        }
        finderMsg.replaceChildren();
        paintCands();
      } catch (e) {
        finderMsg.replaceChildren(e instanceof NotReadyError ? prepNotice(e) : errorNotice(e.message));
      }
    };
    finder.append(h("div", { class: "row" },
      h("div", { style: "flex:1;min-width:180px" }, finderInput),
      h("button", { class: "btn secondary", type: "button", onclick: doFind }, icon("search"), "제품 찾기")), finderMsg);
    paintCands();

    return h("section", { class: "card ocr-item", "aria-labelledby": `${it.key}-t` },
      h("div", { class: "head" },
        h("h2", { id: `${it.key}-t` }, `약 ${idx + 1}`),
        h("span", { class: "row" }, srcLabel("ocr"), h("span", { class: `chip ${chipCls}` }, chipCls ? icon("alert") : null, chipText))),
      it.raw ? h("p", { class: "small muted" }, "인식된 원문: ", it.raw) : null,
      it.unconfirmed.includes("drug_name")
        ? h("p", { class: "chip check" }, icon("alert"), "약 이름 글자가 흐리게 인식됐어요. 사진과 비교해 확인해 주세요.") : null,
      it.possible_repeat
        ? h("p", { class: "chip check" }, icon("alert"), "같은 약이 두 번 인식된 것 같아요. 중복이면 '이 약 지우기'를 눌러 주세요.") : null,
      h("div", { class: "form-grid two" }, FIELDS.map(([k, label, attrs]) => {
        const id = `${it.key}-${k}`;
        const missing = it.unconfirmed.includes(k) && String(it[k]) === "";
        return h("div", { class: "field" },
          h("label", { for: id }, label, missing ? h("span", { class: "chip check", style: "margin-left:8px" }, "미확인") : null),
          h("input", { id, class: "input", value: it[k], ...attrs, oninput: (e) => { it[k] = e.target.value; } }));
      })),
      cands, finder,
      h("div", null, h("button", { class: "btn ghost", type: "button", onclick: () => { o.items.splice(idx, 1); paintItems(); } }, "이 약 지우기")),
    );
  }
  function paintItems() {
    itemsBox.replaceChildren(...o.items.map(itemCard));
    if (!o.items.length) itemsBox.append(h("p", { class: "muted" }, "약이 없어요. 아래에서 추가해 주세요."));
  }

  /* ---- 제출: 저장 → 분석 → 가이드 ---- */
  async function submit() {
    const errors = [];
    if (!o.items.length) errors.push("약을 한 개 이상 추가해 주세요.");
    o.items.forEach((it, i) => {
      if (!it.drug_name.trim()) errors.push(`약 ${i + 1}: 약 이름을 입력해 주세요.`);
      else if (!it.selected) errors.push(`약 ${i + 1} (${it.drug_name}): 맞는 제품을 골라 주세요. 후보가 없으면 '제품 찾기'를 이용해 주세요.`);
    });
    if (errors.length) {
      result.replaceChildren(h("div", { class: "notice err", role: "alert" }, icon("alert"), h("div", null, h("b", null, "확인이 필요해요"), errors.map((m) => h("span", null, m)))));
      return;
    }
    submitBtn.disabled = true;
    const step = (t) => result.replaceChildren(h("p", { class: "muted", role: "status" }, t));
    try {
      const hospital = o.hospital_name.trim() || undefined;
      const date = o.prescribed_date || undefined;
      if (o.sessionId) {
        step("확인한 내용을 저장하는 중이에요…");
        await confirmOcrItems(o.sessionId, { hospital_name: hospital, prescribed_date: date, confirmed_items: o.items.map(toConfirmedItem) });
      }
      step("공식 자료에서 운전 주의정보를 찾는 중이에요…");
      const seqs = o.items.map((it) => it.selected);
      const analysis = await analyzeDriving(o.sessionId, seqs);
      step("쉬운 설명을 만드는 중이에요…");
      const guide = await generateGuide({
        session_id: o.sessionId || undefined, analysis_id: analysis.analysis_id, hospital_name: hospital, prescribed_date: date,
        confirmed_medications: o.items.map((it) => ({ item_seq: it.selected, prescribed_dosage_raw: dosageRaw(it), duration_days: toNum(it.total_days) })),
        driver_profile_id: currentProfileId() || undefined,
      });
      state.analysis = analysis;
      state.guide = guide;
      location.hash = `#/guide/${encodeURIComponent(guide.guide_id)}`;
    } catch (e) {
      result.replaceChildren(
        e instanceof NotReadyError ? prepNotice(e) : errorNotice(e instanceof ApiError ? e.message : "제출하지 못했어요."),
        h("p", { class: "muted small" }, "입력하신 내용은 그대로 남아 있어요. 고친 뒤 다시 제출할 수 있어요."));
      submitBtn.disabled = false;
    }
  }
  submitBtn.addEventListener("click", submit);

  /* ---- 화면 ---- */
  const q = o.quality;
  paintItems();
  return h("div", { class: "stack" },
    h("header", { class: "page-head" },
      h("div", null, h("h1", null, "1차 확인"),
        h("p", { class: "sub" }, "올린 사진과 비교하면서 인식된 내용을 확인하고, 틀린 곳은 직접 고쳐 주세요."))),
    h("div", { class: "thumbs" }, o.images.map((im, i) => h("div", { class: "thumb" },
      im.isPdf ? h("div", { class: "pdf" }, icon("doc"), h("span", { class: "small" }, im.name)) : h("img", { src: im.url, alt: `올린 사진 ${i + 1}` })))),
    o.notReady ? prepNotice(o.notReady, []) : null,
    o.notReady ? h("p", { class: "muted small" }, "사진을 보면서 아래에 직접 입력해 주세요.") : null,
    q && (q.retake_recommended || q.status !== "OK")
      ? h("div", { class: "notice drive", role: "alert" }, icon("camera"),
        h("div", null, h("b", null, "사진이 흐리거나 읽기 어려워요"), q.message || "밝은 곳에서 문서 전체가 보이게 다시 촬영해 주세요.", h("div", { class: "actions" }, h("a", { class: "btn secondary", href: "#/" }, "다시 촬영하기"))))
      : null,
    o.typeMessage ? h("div", { class: "notice", role: "note" }, icon("alert"), h("div", null, o.typeMessage)) : null,
    (o.notices || []).length ? h("section", { class: "card stack", "aria-labelledby": "nt-h" },
      h("div", { class: "row" }, h("h2", { id: "nt-h" }, "약봉투 안내문구"), srcLabel("ocr")),
      h("ul", { style: "margin:0;padding-left:20px" }, o.notices.map((t) => h("li", null, t))),
      h("p", { class: "muted small" }, "사진에서 읽은 문구 그대로예요. 결과 화면의 증상 안전수칙에도 함께 보여 드려요.")) : null,
    h("p", { class: "disclaimer" }, "읽지 못한 항목은 '미확인'으로 비워 두었어요. 임의로 채우지 않으니 약봉투와 비교해 확인해 주세요."),
    h("section", { class: "card stack", "aria-labelledby": "meta-h" },
      h("div", { class: "row" }, h("h2", { id: "meta-h" }, "처방 정보"), srcLabel("ocr")),
      h("div", { class: "form-grid two" },
        h("div", { class: "field" }, h("label", { for: "hosp" }, "처방 의료기관"),
          h("input", { id: "hosp", class: "input", value: o.hospital_name, placeholder: "미확인", oninput: (e) => { o.hospital_name = e.target.value; } })),
        h("div", { class: "field" }, h("label", { for: "pdate" }, "처방일"),
          h("input", { id: "pdate", class: "input", type: "date", value: o.prescribed_date, oninput: (e) => { o.prescribed_date = e.target.value; } })))),
    itemsBox,
    h("button", { class: "btn secondary", type: "button", onclick: () => { o.items.push(blankItem()); paintItems(); } }, "+ 약 추가하기"),
    submitBtn, result,
    h("a", { class: "btn ghost", href: "#/" }, "처음으로 돌아가기"),
  );
}

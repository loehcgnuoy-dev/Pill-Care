"""운전 주의 안내 (DW-01~04).

- 분류 코드: 의약품 DB 파트가 적재한 drugs.dw_code_broad / dw_code_strict를 그대로 쓴다
  (어느 기준을 쓸지는 scripts/load_e_yak.py의 DRIVING_STATUS_BASIS와 같게 맞춤).
- 근거 문장: drug_driving_warnings에 행이 없으면 drug_texts 원문에서 규칙으로 문장을 찾아 채운다 (detected_by=RULE).
  drugs 테이블의 값(분류·상태)은 바꾸지 않는다.

SAF-002: 운전 가능/불가를 확정하지 않고 공식 문구와 의료진 확인 필요성만 안내
SAF-003: 문구가 없으면 '안전'이 아니라 DW-04 (확인된 운전 관련 문구 없음, 의사·약사 상담 안내)
"""

import re
from dataclasses import dataclass
from typing import Any

from tortoise.transactions import in_transaction

from app.models.drugs import DRIVING_CODE_INFO, DrivingCode, DrivingWarningType, Drug, DrugDrivingWarning, ExtractedBy
from app.services.drug_text import (
    SECTION_CAUTION,
    SECTION_LABEL,
    SECTION_SIDE_EFFECT,
    SECTION_WARNING,
    load_sections,
    split_sentences,
)

# scripts/load_e_yak.py의 DRIVING_STATUS_BASIS와 같은 값으로 둔다 ("broad" 넓게 / "strict" 엄격)
DRIVING_CODE_BASIS = "broad"

_AVOID = re.compile(r"운전|기계\s*조작|기계를\s*조작|위험한\s*기계|위험이\s*수반되는\s*작업")
_DROWSY = re.compile(r"졸음|진정|나른|수면\s*유도|잠이\s*오")
_DIZZY = re.compile(r"어지러|현기증|시야|흐려|눈의\s*조절|집중력\s*저하|저혈압|실신")

DW_CODE = {
    DrivingWarningType.AVOID_DRIVING: "DW-01",
    DrivingWarningType.DROWSINESS: "DW-02",
    DrivingWarningType.DIZZINESS_VISION: "DW-03",
}
DW_PRIORITY = ["DW-01", "DW-02", "DW-03", "DW-04"]
# 유형·화면 표시 문구는 의약품 DB 파트의 DRIVING_CODE_INFO를 그대로 사용
DW_LABEL = {str(code.value): (info["type"], info["label"]) for code, info in DRIVING_CODE_INFO.items()}
SAFETY_NOTICE = (
    "본 정보는 공식 허가사항 기반 참고 안내이며, 개인의 운전 가능 여부를 확정하지 않습니다. "
    "복용 지속 여부는 의사·약사와 확인하세요."
)
# 멘토 피드백: '안전하다' 대신 사실 그대로 + 상담 안내
NO_WARNING_NOTICE = "공식 허가사항에서 확인된 운전 관련 문구가 없습니다. 운전 전에 의사·약사와 상담하세요."
DRIVING_SAFETY_NOTICE = "운전 중에는 화면 조작을 하지 말고, 안전한 곳에 정차한 뒤 이용하세요."
_SUMMARY = {
    "DW-01": "복용 중 운전이나 위험한 기계 조작에 주의하라는 공식 안내가 있습니다.",
    "DW-02": "졸음이나 나른함이 나타날 수 있다는 공식 안내가 있습니다.",
    "DW-03": "어지러움이나 시야 이상 등 운전에 영향을 줄 수 있는 증상 안내가 있습니다.",
    "DW-04": NO_WARNING_NOTICE,
}


def summary_plain(code: str) -> str:
    """DW 코드별 쉬운 설명 한 줄."""
    return _SUMMARY[code]


_SEARCH_SECTIONS = (SECTION_WARNING, SECTION_CAUTION, SECTION_SIDE_EFFECT)

SOURCE_NAME_MFDS = "식품의약품안전처 의약품개요정보(e약은요)"
SOURCE_NAME_SAMPLE = "개발용 샘플 데이터 (공식 원문 아님)"


@dataclass(frozen=True)
class DetectedWarning:
    warning_type: DrivingWarningType
    source_field: str
    sentence: str
    start: int
    end: int


def classify_sentence(sentence: str) -> DrivingWarningType | None:
    if _AVOID.search(sentence) and (_DROWSY.search(sentence) or _DIZZY.search(sentence) or "주의" in sentence):
        return DrivingWarningType.AVOID_DRIVING
    if _AVOID.search(sentence) and re.search(r"하지\s*(말|마십시오|않도록)|금지|피하", sentence):
        return DrivingWarningType.AVOID_DRIVING
    if _DROWSY.search(sentence):
        return DrivingWarningType.DROWSINESS
    if _DIZZY.search(sentence):
        return DrivingWarningType.DIZZINESS_VISION
    return None


def detect(sections: dict[str, str]) -> list[DetectedWarning]:
    """섹션별 원문에서 운전 관련 문장 찾기. 위치는 drug_texts.raw_text 기준."""
    found: list[DetectedWarning] = []
    for field in _SEARCH_SECTIONS:
        for sentence, start, end in split_sentences(sections.get(field)):
            wtype = classify_sentence(sentence)
            if wtype:
                found.append(DetectedWarning(wtype, str(field), sentence, start, end))
    return found


def overall_code(codes: list[str]) -> str:
    return min(codes, key=DW_PRIORITY.index) if codes else "DW-04"


async def ensure_warnings(drug: Drug) -> list[DrugDrivingWarning]:
    """근거 문장이 아직 없으면 원문에서 찾아 저장 (한 번만). 이미 있으면 그대로 반환."""
    rows = await DrugDrivingWarning.filter(drug=drug).order_by("id")
    if rows:
        return list(rows)
    detected = detect(await load_sections(drug.id))
    if not detected:
        return []
    async with in_transaction():
        return [
            await DrugDrivingWarning.create(
                drug=drug,
                warning_type=d.warning_type,
                source_field=d.source_field,
                source_text=d.sentence,
                start_offset=d.start,
                end_offset=d.end,
                summary=_SUMMARY[DW_CODE[d.warning_type]],
                detected_by=ExtractedBy.RULE,
                source_updated_at=drug.source_updated_at,
            )
            for d in detected
        ]


def drug_code(drug: Drug, warnings: list[DrugDrivingWarning]) -> str:
    """DB 파트 분류(dw_code_broad/strict)를 우선, 없으면 근거 문장으로 판단."""
    code: DrivingCode | None = drug.dw_code_broad if DRIVING_CODE_BASIS == "broad" else drug.dw_code_strict
    if code is not None:
        return str(code.value if isinstance(code, DrivingCode) else code)
    return overall_code([DW_CODE[w.warning_type] for w in warnings])


def source_citation(drug: Drug) -> dict[str, Any]:
    return {
        "source_name": SOURCE_NAME_SAMPLE if drug.item_seq.startswith("SAMPLE") else SOURCE_NAME_MFDS,
        "source_updated_at": drug.source_updated_at.isoformat() if drug.source_updated_at else None,
    }


async def drug_driving_summary(drug: Drug) -> dict[str, Any]:
    """약 1개의 운전 주의 결과 (API 응답용)."""
    warnings = await ensure_warnings(drug)
    code = drug_code(drug, warnings)
    type_label, display_label = DW_LABEL[code]
    return {
        "item_seq": drug.item_seq,
        "item_name": drug.item_name,
        "caution_code": code,
        "caution_type_label": type_label,
        "display_label": display_label,
        "summary_plain_korean": _SUMMARY[code],
        "matched_spans": [
            {
                "warning_id": w.id,
                "caution_code": DW_CODE[w.warning_type],
                "section_name": SECTION_LABEL.get(w.source_field, w.source_field),  # type: ignore[call-overload]
                "matched_sentence": w.source_text,
                "start_offset": w.start_offset,
                "end_offset": w.end_offset,
            }
            for w in warnings
        ],
        "source_citation": source_citation(drug),
    }

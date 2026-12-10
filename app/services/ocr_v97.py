"""OCR 담당 v9.7 파서(OCR/scripts/ocr_document_v9_7.py) 연결부.

OCR 파트 코드는 수정하지 않고 파일을 그대로 불러와 쓴다.
- CLOVA 응답(payload) → parse_clova() → medications 후보
- 후보를 백엔드 ParsedItem 형식으로 바꿔 기존 약 매칭·복약 항목 생성 흐름에 넣는다
- CLOVA 원본 응답과 raw_lines는 메모리에서만 쓰고 저장하지 않는다
"""

import importlib.util
import re
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

from app.core import default_logger
from app.services.prescription_parser import (
    ParsedItem,
    ParsedPrescription,
    RuleBasedPrescriptionParser,
    _mark_unconfirmed,
)
from app.services.privacy import mask_pii

V97_PATH = Path(__file__).resolve().parents[2] / "OCR" / "scripts" / "ocr_document_v9_7.py"
V97_MODEL = "OCR_V9.7"
# v9.7의 저신뢰 기준(_quality: confidence < 0.65)과 같게 맞춤 → 약 이름을 '미확인'으로 표시하고 자동 연결하지 않음
LOW_NAME_CONFIDENCE = 0.65
MAX_NOTICES = 5

_AMOUNT = re.compile(r"(\d+(?:\.\d+)?|1/2)\s*([가-힣A-Za-z㎎㎖%]+)?")
_INT = re.compile(r"(\d+)")


@lru_cache(maxsize=1)
def load_v97() -> ModuleType | None:
    if not V97_PATH.exists():
        return None
    spec = importlib.util.spec_from_file_location("ocr_document_v9_7", V97_PATH)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    module = load_v97()
    if module is None:
        return None
    try:
        result: dict[str, Any] = module.parse_clova(payload)
    except Exception:
        default_logger.exception("OCR v9.7 파싱 실패")
        return None
    return result


def lines_text(result: dict[str, Any]) -> str:
    """v9.7이 복원한 줄 단위 텍스트 (ocr_results.full_text용, 마스킹 전)."""
    return "\n".join(line.get("text", "") for line in result.get("raw_lines", []))


def _amount(value: str | None) -> tuple[Decimal | None, str | None]:
    if not value:
        return None, None
    m = _AMOUNT.search(value)
    if not m:
        return None, None
    number = Decimal("0.5") if m.group(1) == "1/2" else _decimal(m.group(1))
    return number, m.group(2)


def _decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _int(value: str | None) -> int | None:
    m = _INT.search(value or "")
    return int(m.group(1)) if m else None


def to_item(med: dict[str, Any]) -> ParsedItem | None:
    name = (med.get("drug_name") or "").strip()
    if not name:
        return None
    dose, unit = _amount(med.get("dose_per_time"))
    parts = [name, med.get("dose_per_time"), med.get("times_per_day"), med.get("days"), med.get("timing")]
    item = ParsedItem(
        raw_text=" ".join(p for p in parts if p),
        raw_name=name,
        dose_per_time=dose,
        dose_unit=unit,
        times_per_day=_int(med.get("times_per_day")),
        total_days=_int(med.get("days")),
        route=med.get("timing"),
    )
    _mark_unconfirmed(item, name)
    confidence = med.get("ocr_confidence_min")
    item.ocr_confidence = float(confidence) if isinstance(confidence, int | float) else None
    if item.ocr_confidence is not None and item.ocr_confidence < LOW_NAME_CONFIDENCE:
        item.unconfirmed_fields.insert(0, "drug_name")
    item.possible_repeat = bool(med.get("possible_repeat"))
    return item


def notices(result: dict[str, Any]) -> list[str]:
    """약봉투·포장의 주의문구 줄 (v9.7 notices). 개인정보는 가린다."""
    texts = [mask_pii(n.get("text")) or "" for n in result.get("notices", [])]
    return list(dict.fromkeys(t for t in texts if t))[:MAX_NOTICES]


def review_reasons(result: dict[str, Any]) -> list[str]:
    reasons = [str(w["reason"]) for w in result.get("warnings", []) if w.get("requires_review") and w.get("reason")]
    if result.get("classification_requires_review"):
        reasons.append("document_type_uncertain")
    return list(dict.fromkeys(reasons))


class V97PrescriptionParser:
    """v9.7 후보가 있으면 그것을 쓰고, 의료기관·처방일은 규칙 파서로 채운다(v9.7은 추출하지 않음)."""

    model = V97_MODEL
    prompt_version = "ocr-v9.7"

    def __init__(self, result: dict[str, Any]):
        self.result = result
        self._rule = RuleBasedPrescriptionParser()

    async def parse(self, full_text: str) -> ParsedPrescription:
        base = await self._rule.parse(full_text)
        items = [item for med in self.result.get("medications", []) if (item := to_item(med))]
        return ParsedPrescription(
            institution_name=base.institution_name,
            issued_date=base.issued_date,
            items=items or base.items,
            detected_doc_type=self.result.get("detected_type"),
            notices=notices(self.result),
            review_reasons=review_reasons(self.result),
        )

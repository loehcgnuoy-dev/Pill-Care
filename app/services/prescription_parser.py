"""OCR 텍스트 → 처방 항목 구조화.

기본은 규칙 기반(RuleBasedPrescriptionParser). LLM 담당은 같은 형식(parse)으로 LLM 파서를 만들고
get_prescription_parser()에서 반환하도록 바꾸면 된다.
"""

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

_DATE = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_INSTITUTION = re.compile(r"([가-힣A-Za-z○0-9]+(?:의원|병원|클리닉|보건소|의료원))")
_TIMES = re.compile(r"(?:1일|하루)\s*(\d+)\s*(?:[~∼-]\s*(\d+))?\s*(?:회|번)")
_DOSE = re.compile(
    r"(?:1회\s*)?(\d+(?:\.\d+)?|1/2|반)\s*(?:[~∼-]\s*(\d+(?:\.\d+)?))?\s*(정|캡슐|포|ml|mL|g|환|알|방울|스푼)(?![가-힣])"
)
_DAYS = re.compile(r"(\d+)\s*일\s*분|[·,]\s*(\d+)\s*일(?![가-힣])")
_ROUTE = re.compile(r"(식후\s*\d*\s*분?|식전\s*\d*\s*분?|식사\s*직후|식간|취침\s*전|자기\s*전|공복)")
_CONDITION = re.compile(r"(아침|점심|저녁)")
# 약 이름으로 보이는 줄: 제형 단어가 들어 있음
_DRUG_HINT = re.compile(r"(정|캡슐|시럽|액|산|과립|연고|크림|주|패치|겔)")
_HEADER_WORDS = ("처방전", "처 방 전", "환자", "교부", "의료기관", "조제", "참고사항", "약국")


@dataclass
class ParsedItem:
    raw_text: str
    raw_name: str
    dose_per_time: Decimal | None = None
    dose_per_time_max: Decimal | None = None
    dose_unit: str | None = None
    times_per_day: int | None = None
    times_per_day_max: int | None = None
    total_days: int | None = None
    route: str | None = None
    condition_text: str | None = None
    # OCR이 숫자 자리에 영문자를 읽는 등 다시 확인이 필요한 부분 (FR-003 "미확인" 표시용)
    unconfirmed_fields: list[str] = field(default_factory=list)
    ocr_suspect_text: str | None = None
    # OCR v9.7 결과가 있을 때만 채움: 약 이름 글자 중 최저 인식 신뢰도, 같은 약 중복 인식 의심
    ocr_confidence: float | None = None
    possible_repeat: bool = False


@dataclass
class ParsedPrescription:
    institution_name: str | None
    issued_date: date | None
    items: list[ParsedItem]
    # OCR v9.7 결과가 있을 때만 채움: 자동 분류한 문서 종류, 약봉투·포장 주의문구(마스킹), 확인 필요 사유
    detected_doc_type: str | None = None
    notices: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["issued_date"] = self.issued_date.isoformat() if self.issued_date else None
        for item in data["items"]:
            for key in ("dose_per_time", "dose_per_time_max"):
                item[key] = float(item[key]) if item[key] is not None else None
        return data


class PrescriptionParser(Protocol):
    model: str
    prompt_version: str

    async def parse(self, full_text: str) -> ParsedPrescription: ...


def _to_decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if value in ("1/2", "반"):
        return Decimal("0.5")
    return Decimal(value)


def parse_line(line: str) -> ParsedItem | None:
    text = " ".join(line.split())
    if not text or any(w in text for w in _HEADER_WORDS):
        return None
    times = _TIMES.search(text)
    dose = _DOSE.search(text)
    # 이름 뒤에 함량(5mg)이 붙는 경우 _DOSE가 잡지 않도록 단위 목록에 mg는 넣지 않음
    first_token = min((m.start() for m in (times, dose) if m), default=None)
    if first_token is None:
        return None
    name = text[:first_token].strip(" ·,")
    if not name or not _DRUG_HINT.search(name):
        return None

    item = ParsedItem(raw_text=text, raw_name=name)
    _fill_dosage(item, text, times, dose)
    _mark_unconfirmed(item, name)
    return item


def _fill_dosage(item: ParsedItem, text: str, times: re.Match[str] | None, dose: re.Match[str] | None) -> None:
    if times:
        item.times_per_day = int(times.group(1))
        item.times_per_day_max = int(times.group(2)) if times.group(2) else None
    if dose:
        item.dose_per_time = _to_decimal(dose.group(1))
        item.dose_per_time_max = _to_decimal(dose.group(2))
        item.dose_unit = dose.group(3)
    if days := _DAYS.search(text):
        item.total_days = int(days.group(1) or days.group(2))
    if routes := _ROUTE.findall(text):
        item.route = " ".join(r.strip() for r in routes)
    if conditions := _CONDITION.findall(text):
        item.condition_text = "·".join(dict.fromkeys(conditions))


def _mark_unconfirmed(item: ParsedItem, name: str) -> None:
    # 숫자와 붙은 영문 O/I/l은 OCR 오인식 가능성 → 사용자 확인 필요
    suspect = re.search(r"\d*[OoIl]+\d*[Oo]*\s*(mg|밀리그)", name) or re.search(r"\d[OoIl]|[OoIl]\d", name)
    if suspect:
        item.unconfirmed_fields.append("strength")
        item.ocr_suspect_text = suspect.group(0)
    for key in ("dose_per_time", "times_per_day", "total_days"):
        if getattr(item, key) is None:
            item.unconfirmed_fields.append(key)


class RuleBasedPrescriptionParser:
    model = "RULE"
    prompt_version = "rule-v1"

    async def parse(self, full_text: str) -> ParsedPrescription:
        issued = None
        if m := _DATE.search(full_text):
            try:
                issued = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                issued = None
        institution = m.group(1) if (m := _INSTITUTION.search(full_text)) else None
        items = [item for line in full_text.splitlines() if (item := parse_line(line))]
        return ParsedPrescription(institution_name=institution, issued_date=issued, items=items)


def get_prescription_parser() -> PrescriptionParser:
    # TODO(LLM 담당): LLM 파서 구현 후 교체 (parse_model·prompt_version이 ocr_results에 기록됨)
    return RuleBasedPrescriptionParser()


_OFFICIAL_DOSE = re.compile(
    r"(?P<target>성인|만\s*\d+\s*세\s*이상[^:：,1]*|소아|어린이)?[^.]*?"
    r"1회\s*(?P<dmin>\d+(?:\.\d+)?)\s*(?:[~∼-]\s*(?P<dmax>\d+(?:\.\d+)?))?\s*(?P<unit>정|캡슐|포|mL|ml|g|환|알|방울)"
    r"[^.]*?1일\s*(?P<tmin>\d+)\s*(?:[~∼-]\s*(?P<tmax>\d+))?\s*회"
)
_OFFICIAL_DOSE_REV = re.compile(
    r"(?P<target>성인|만\s*\d+\s*세\s*이상[^:：,1]*|소아|어린이)?[^.]*?"
    r"1일\s*(?P<tmin>\d+)\s*(?:[~∼-]\s*(?P<tmax>\d+))?\s*회[^.]*?"
    r"1회\s*(?P<dmin>\d+(?:\.\d+)?)\s*(?:[~∼-]\s*(?P<dmax>\d+(?:\.\d+)?))?\s*(?P<unit>정|캡슐|포|mL|ml|g|환|알|방울)"
)


def parse_official_dosage(text: str | None) -> list[dict[str, Any]]:
    """허가 용법·용량 문장에서 1회 용량·1일 횟수를 뽑는다 (drug_dosages, extracted_by=RULE)."""
    if not text:
        return []
    results = []
    for sentence in re.split(r"(?<=[.])\s+|\n", text):
        m = _OFFICIAL_DOSE.search(sentence) or _OFFICIAL_DOSE_REV.search(sentence)
        if not m:
            continue
        route = r.group(1) if (r := _ROUTE.search(sentence)) else None
        results.append(
            {
                "target_text": (m.group("target") or "").strip() or None,
                "dose_min": Decimal(m.group("dmin")),
                "dose_max": Decimal(m.group("dmax")) if m.group("dmax") else None,
                "dose_unit": m.group("unit"),
                "times_min": int(m.group("tmin")),
                "times_max": int(m.group("tmax")) if m.group("tmax") else None,
                "route": route,
                "source_text": sentence.strip(),
            }
        )
    return results

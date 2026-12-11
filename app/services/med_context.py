"""가이드·챗봇·상담 질문지가 함께 쓰는 '복약 맥락' 조립."""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.models.drugs import Drug, DrugDosage, DrugDrivingWarning, DrugSideEffect
from app.models.medications import Medication
from app.models.users import UserLifeProfile
from app.services.driving_warning import DW_LABEL, drug_code, ensure_warnings, source_citation
from app.services.drug_text import SECTION_DOSAGE, SECTION_EFFICACY, load_sections

_UNIT_WORD = {"정": "정", "캡슐": "캡슐", "포": "포", "ml": "mL", "mL": "mL", "g": "g"}


def _num(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.normalize(), "f")


def dose_text(med: Medication) -> str | None:
    if med.dose_per_time is None:
        return None
    text = _num(med.dose_per_time) or ""
    if med.dose_per_time_max is not None:
        text += f"~{_num(med.dose_per_time_max)}"
    return text + _UNIT_WORD.get(med.dose_unit or "", med.dose_unit or "")


def frequency_text(med: Medication) -> str | None:
    if med.times_per_day is None:
        return None
    if med.times_per_day_max:
        return f"하루 {med.times_per_day}~{med.times_per_day_max}번"
    return f"하루 {med.times_per_day}번"


@dataclass
class DrugContext:
    medication: Medication
    drug: Drug | None
    sections: dict[str, str] = field(default_factory=dict)
    dosages: list[DrugDosage] = field(default_factory=list)
    warnings: list[DrugDrivingWarning] = field(default_factory=list)
    side_effects: list[DrugSideEffect] = field(default_factory=list)  # 의약품 DB 파트 정형 부작용

    @property
    def name(self) -> str:
        return self.drug.item_name if self.drug else self.medication.raw_name

    @property
    def driving_code(self) -> str:
        return drug_code(self.drug, self.warnings) if self.drug else "DW-04"

    @property
    def efficacy(self) -> str | None:
        return self.sections.get(SECTION_EFFICACY)

    @property
    def official_dosage(self) -> str | None:
        return self.sections.get(SECTION_DOSAGE)

    def driving(self) -> dict[str, Any]:
        code = self.driving_code
        return {
            "caution_code": code,
            "display_label": DW_LABEL[code][1],
            "sentences": [w.source_text for w in self.warnings],
            "warning_ids": [w.id for w in self.warnings],
        }

    def citation(self) -> dict[str, Any] | None:
        return source_citation(self.drug) if self.drug else None

    def snapshot(self) -> dict[str, Any]:
        """가이드 캐시 키(input_hash)에 들어갈 값: 이 값이 같으면 같은 가이드."""
        m = self.medication
        return {
            "medication_id": m.id,
            "drug_id": self.drug.id if self.drug else None,
            "source_updated_at": self.drug.source_updated_at.isoformat()
            if self.drug and self.drug.source_updated_at
            else None,
            "raw_name": m.raw_name,
            "dose_per_time": _num(m.dose_per_time),
            "dose_unit": m.dose_unit,
            "times_per_day": m.times_per_day,
            "route": m.route,
            "total_days": m.total_days,
            "condition_text": m.condition_text,
        }


async def build_contexts(meds: list[Medication]) -> list[DrugContext]:
    contexts = []
    for med in meds:
        await med.fetch_related("drug")
        drug = med.drug
        ctx = DrugContext(medication=med, drug=drug)
        if drug:
            ctx.sections = await load_sections(drug.id)
            ctx.dosages = await DrugDosage.filter(drug=drug).order_by("seq", "id")
            ctx.warnings = await ensure_warnings(drug)
            ctx.side_effects = await DrugSideEffect.filter(drug=drug, kind="부작용").order_by("seq", "id")
        contexts.append(ctx)
    return contexts


def profile_snapshot(profile: UserLifeProfile | None) -> dict[str, Any] | None:
    if profile is None:
        return None
    return {
        "occupation": profile.occupation,
        "work_start_time": profile.work_start_time.strftime("%H:%M") if profile.work_start_time else None,
        "work_end_time": profile.work_end_time.strftime("%H:%M") if profile.work_end_time else None,
        "driving_hours_per_day": float(profile.driving_hours_per_day) if profile.driving_hours_per_day else None,
        "driving_frequency": profile.driving_frequency,
        "alcohol_frequency": profile.alcohol_frequency,
        "discomfort_symptoms": list(profile.discomfort_symptoms or []),
        "supplements": list(profile.supplements or []),
    }

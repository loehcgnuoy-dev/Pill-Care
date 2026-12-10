"""챗봇에 넘기는 사용자 처방 복용법 (사용자가 1차 확인에서 확정한 값).

챗봇 Q3 '처방전에는 언제 먹으라고 적혀 있나요?'는 공식 허가 용법이 아니라 개인 처방 기준으로 답해야 하므로,
대화에 연결된 가이드의 복약 항목에서 값을 그대로 가져온다 (LLM을 거치지 않음).
"""

from app.models.guides import Guide
from app.models.medications import Medication
from app.models.users import User
from app.services.med_context import dose_text, frequency_text


async def owned_guide(user: User, guide_id: str | None) -> Guide | None:
    if not guide_id or not str(guide_id).isdigit():
        return None
    return await Guide.get_or_none(id=int(guide_id), user_id=user.id)


def prescribed_line(med: Medication) -> str:
    parts = [
        f"1회 {dose}" if (dose := dose_text(med)) else None,
        frequency_text(med),
        med.condition_text,
        med.route,
        f"{med.total_days}일분" if med.total_days else None,
    ]
    filled = [p for p in parts if p]
    return ", ".join(filled) if filled else "처방 복용법이 입력되지 않았어요 (약봉투를 확인해 주세요)"


async def prescribed_dosages(guide: Guide | None) -> dict[str, tuple[str, str]]:
    """item_seq → (약 이름, 처방 복용법 한 줄)."""
    if guide is None:
        return {}
    med_ids = [m["medication_id"] for m in (guide.input_snapshot or {}).get("medications", [])]
    meds = await Medication.filter(id__in=med_ids, user_id=guide.user_id).prefetch_related("drug")  # type: ignore[attr-defined]
    return {m.drug.item_seq: (m.drug.item_name, prescribed_line(m)) for m in meds if m.drug}

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from tortoise.transactions import in_transaction

from app.core import config
from app.models.documents import Document
from app.models.drugs import AliasType, Drug, DrugAlias
from app.models.medications import InputMethod, MatchStatus, Medication, MedicationCorrection
from app.models.users import User
from app.services.drug_matching import match_drug_name
from app.services.drug_text import normalize_name
from app.services.prescription_parser import ParsedItem

# 사용자가 수정할 수 있는 복약 필드 (수정 시 medication_corrections에 이력 저장)
EDITABLE_FIELDS = (
    "raw_name",
    "dose_per_time",
    "dose_per_time_max",
    "dose_unit",
    "times_per_day",
    "times_per_day_max",
    "route",
    "total_days",
    "condition_text",
    "start_date",
)


def today() -> date:
    return datetime.now(config.TIMEZONE).date()


async def create_from_parsed(user_id: int, document: Document, item: ParsedItem) -> Medication:
    match = await match_drug_name(item.raw_name)
    status_ = match.status
    # OCR 오인식 의심(예: 5OOmg)이나 약 이름 인식 신뢰도가 낮으면 자동 연결하지 않고 사용자 확인 요청
    if status_ == MatchStatus.AUTO_MATCHED and {"strength", "drug_name"} & set(item.unconfirmed_fields):
        status_ = MatchStatus.NEEDS_CONFIRM
    return await Medication.create(
        user_id=user_id,
        document=document,
        drug=match.drug,
        raw_name=item.raw_name,
        match_status=status_,
        match_score=match.score,
        match_candidates=match.candidates,
        prescription_text=item.raw_text[:300],
        dose_per_time=item.dose_per_time,
        dose_per_time_max=item.dose_per_time_max,
        dose_unit=item.dose_unit,
        times_per_day=item.times_per_day,
        times_per_day_max=item.times_per_day_max,
        route=item.route,
        total_days=item.total_days,
        condition_text=item.condition_text,
        start_date=document.issued_date,
        input_method=InputMethod.OCR,
        is_active=False,  # 사용자 확인 전에는 가이드·분석에 쓰지 않음 (SAF-004)
    )


def _fmt(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    return str(value)


class MedicationService:
    async def get(self, user: User, medication_id: int) -> Medication:
        med = await Medication.get_or_none(id=medication_id, user_id=user.id).prefetch_related("drug")
        if med is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="복약 항목을 찾을 수 없습니다.")
        return med

    async def list_for_user(
        self,
        user: User,
        *,
        document_id: int | None = None,
        upload_group_id: Any = None,
        active_only: bool = False,
    ) -> list[Medication]:
        query = Medication.filter(user_id=user.id)
        if document_id is not None:
            query = query.filter(document_id=document_id)
        if upload_group_id is not None:
            query = query.filter(document__upload_group_id=upload_group_id, document__deleted_at__isnull=True)
        if active_only:
            query = query.filter(is_active=True)
        return await query.order_by("id").prefetch_related("drug")

    async def create_manual(self, user: User, data: dict[str, Any]) -> Medication:
        drug_id = data.pop("drug_id", None)
        drug = await self._get_drug(drug_id) if drug_id else None
        raw_name = data.pop("raw_name", None) or (drug.item_name if drug else None)
        if not raw_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="drug_id 또는 raw_name이 필요합니다.")
        start = data.pop("start_date", None) or today()
        med = await Medication.create(
            user=user,
            drug=drug,
            raw_name=raw_name,
            match_status=MatchStatus.CONFIRMED if drug else MatchStatus.UNMATCHED,
            confirmed_at=datetime.now(config.TIMEZONE),
            input_method=InputMethod.SEARCH if drug else InputMethod.MANUAL,
            is_active=True,
            start_date=start,
            **{k: v for k, v in data.items() if k in EDITABLE_FIELDS},
        )
        med.end_date = self._end_date(med)  # type: ignore[assignment]
        await med.save(update_fields=["end_date"])
        await med.fetch_related("drug")
        return med

    async def update(self, user: User, medication_id: int, data: dict[str, Any], *, confirm: bool) -> Medication:
        med = await self.get(user, medication_id)
        async with in_transaction():
            changed: list[str] = []
            for key in EDITABLE_FIELDS:
                if key not in data:
                    continue
                before, after = getattr(med, key), data[key]
                if _fmt(before) != _fmt(after):
                    await MedicationCorrection.create(
                        medication=med, field=key, before_value=_fmt(before), after_value=_fmt(after)
                    )
                    setattr(med, key, after)
                    changed.append(key)

            if "drug_id" in data and data["drug_id"] != med.drug_id:  # type: ignore[attr-defined]
                drug = await self._get_drug(data["drug_id"]) if data["drug_id"] else None
                await MedicationCorrection.create(
                    medication=med,
                    field="drug_id",
                    before_value=_fmt(med.drug_id),  # type: ignore[attr-defined]
                    after_value=_fmt(drug.id if drug else None),
                )
                med.drug = drug
                changed.append("drug_id")

            if confirm:
                await self._confirm(med)
            elif changed and med.match_status == MatchStatus.CONFIRMED:
                med.end_date = self._end_date(med)  # type: ignore[assignment]
            await med.save()
        await med.fetch_related("drug")
        return med

    async def confirm_many(self, user: User, medication_ids: list[int]) -> list[Medication]:
        meds = []
        async with in_transaction():
            for med_id in medication_ids:
                med = await self.get(user, med_id)
                await self._confirm(med)
                await med.save()
                meds.append(med)
        return meds

    async def delete(self, user: User, medication_id: int) -> None:
        med = await self.get(user, medication_id)
        await med.delete()

    async def _confirm(self, med: Medication) -> None:
        med.match_status = MatchStatus.CONFIRMED if med.drug_id else MatchStatus.UNMATCHED  # type: ignore[attr-defined]
        med.confirmed_at = datetime.now(config.TIMEZONE)
        med.is_active = True
        if med.start_date is None:
            med.start_date = today()
        med.end_date = self._end_date(med)  # type: ignore[assignment]
        # OCR이 읽은 이름과 실제 약 이름이 다르면 별칭으로 저장 → 다음 매칭 때 활용
        if med.drug_id and med.input_method == InputMethod.OCR:  # type: ignore[attr-defined]
            normalized = normalize_name(med.raw_name)
            drug = await Drug.get(id=med.drug_id)  # type: ignore[attr-defined]
            if normalized != normalize_name(drug.item_name):
                await DrugAlias.get_or_create(
                    drug=drug,
                    alias_normalized=normalized[:200],
                    defaults={"alias": med.raw_name[:200], "alias_type": AliasType.USER_CORRECTED},
                )

    @staticmethod
    def _end_date(med: Medication) -> date | None:
        if med.start_date and med.total_days:
            return med.start_date + timedelta(days=med.total_days - 1)
        return None

    @staticmethod
    async def _get_drug(drug_id: int) -> Drug:
        drug = await Drug.get_or_none(id=drug_id)
        if drug is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="의약품을 찾을 수 없습니다.")
        return drug

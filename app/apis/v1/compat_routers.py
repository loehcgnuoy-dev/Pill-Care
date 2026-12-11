"""프론트엔드(frontend/js/api.js, 1주차 API 명세서) 호환 API.

통합 브랜치에서 프론트 코드를 고치지 않고 백엔드에 연결하기 위한 얇은 계층.
기능은 기존 서비스(Auth·Document·Medication·Guide·Consultation)를 그대로 호출하고 응답 모양만 맞춘다.
이미 같은 주소로 맞는 API(/drugs/*, /analysis/driving-cautions, /chatbot/*)는 여기서 다시 만들지 않는다.
"""

import datetime as dt
import json
import time
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from tortoise.transactions import in_transaction

from app.apis.v1.auth_routers import _token_response
from app.core import config
from app.core.utils.security import hash_password
from app.dependencies.security import get_request_user
from app.dtos.auth import ConsentItem, LoginRequest
from app.dtos.users import LifeProfileRequest
from app.models.documents import DocType, Document
from app.models.drugs import Drug
from app.models.enums import JobStatus
from app.models.guides import Guide
from app.models.medications import Medication
from app.models.users import REQUIRED_CONSENTS, AlcoholFrequency, DrivingFrequency, User, UserLifeProfile
from app.repositories.user_repository import UserRepository
from app.services.auth import AuthService
from app.services.compat import (
    IMAGE_RETENTION_POLICY,
    doc_type_check,
    guide_spec_fields,
    now_iso,
    ocr_item,
    profile_dict,
    questionnaire_spec,
    record_dict,
)
from app.services.consultations import ConsultationService, render_card_html
from app.services.documents import DocumentService, process_documents
from app.services.guides import GuideService
from app.services.medications import MedicationService
from app.services.ocr_client import get_ocr_client
from app.services.users import UserManageService

compat_router = APIRouter(tags=["frontend-compat"])

UserDep = Annotated[User, Depends(get_request_user)]


# ================= 회원 =================
class CompatSignupRequest(BaseModel):
    email: Annotated[EmailStr, Field(max_length=255)]
    password: Annotated[str, Field(min_length=8, max_length=64)]
    nickname: Annotated[str, Field(min_length=1, max_length=50)]
    driver_type: str | None = None
    consents: list[ConsentItem] = Field(default_factory=list)


class CompatLoginRequest(BaseModel):
    login_type: Literal["EMAIL"] = "EMAIL"
    email: EmailStr
    password: Annotated[str, Field(min_length=1)]


@compat_router.post("/accounts/signup", status_code=status.HTTP_201_CREATED)
async def compat_signup(body: CompatSignupRequest) -> dict[str, Any]:
    """필수 동의(이용약관·개인정보·민감정보·AI 안내·만 14세 이상)를 받아 user_consents에 기록한다."""
    agreed = {c.consent_type for c in body.consents if c.agreed}
    if missing := sorted(REQUIRED_CONSENTS - agreed):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"필수 동의 항목에 동의해야 합니다: {', '.join(missing)}"
        )
    repo = UserRepository()
    email = str(body.email).lower()
    if await repo.exists_by_email(email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="이미 사용 중인 이메일입니다.")
    async with in_transaction():
        user = await repo.create_user(email=email, password_hash=hash_password(body.password), name=body.nickname)
        await repo.create_consents(user, [(c.consent_type, c.agreed) for c in body.consents])
    return {"user_id": user.id, "detail": "회원가입이 완료되었습니다."}


@compat_router.post("/accounts/login")
async def compat_login(
    body: CompatLoginRequest, auth_service: Annotated[AuthService, Depends(AuthService)]
) -> JSONResponse:
    """기존 /auth/login과 같은 처리(refresh 쿠키 포함)에 명세서의 expires_in만 더한다."""
    user = await auth_service.authenticate(LoginRequest(email=body.email, password=body.password))
    response = _token_response(await auth_service.issue_tokens(user), is_demo=False, status_code=status.HTTP_200_OK)
    data = json.loads(response.body)
    data["expires_in"] = config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    response.body = response.render(data)
    response.headers["content-length"] = str(len(response.body))
    return response


# ================= 생활정보 =================
class CompatProfileRequest(BaseModel):
    occupation: Annotated[str | None, Field(None, max_length=50)]
    work_start_time: dt.time | None = None
    work_end_time: dt.time | None = None
    daily_driving_hours: Annotated[float | None, Field(None, ge=0, le=24)]
    driving_frequency: DrivingFrequency | None = None
    alcohol_frequency: AlcoholFrequency | None = None
    discomfort_symptoms: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=10)
    supplements: list[Annotated[str, Field(max_length=100)]] = Field(default_factory=list, max_length=10)
    consent_to_use: bool = False


@compat_router.get("/drivers/profile")
async def compat_get_profile(
    user: UserDep, profile_id: Annotated[str | None, Query(description="비로그인용 (세션 토큰으로 대체)")] = None
) -> dict[str, Any]:
    del profile_id  # 비로그인도 X-Session-Token으로 사용자를 찾으므로 쓰지 않음
    profile = await UserLifeProfile.get_or_none(user_id=user.id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="저장된 생활정보가 없습니다.")
    return profile_dict(profile)


@compat_router.put("/drivers/profile")
async def compat_put_profile(body: CompatProfileRequest, user: UserDep) -> dict[str, Any]:
    """UserManageService.upsert_profile 사용: 생활정보 활용 동의(LIFE_INFO_USE)를 함께 기록."""
    data = LifeProfileRequest(
        occupation=body.occupation,
        work_start_time=body.work_start_time,
        work_end_time=body.work_end_time,
        driving_hours_per_day=Decimal(str(body.daily_driving_hours)) if body.daily_driving_hours is not None else None,
        driving_frequency=body.driving_frequency,
        alcohol_frequency=body.alcohol_frequency,
        discomfort_symptoms=body.discomfort_symptoms,
        supplements=body.supplements,
        consent_to_use=body.consent_to_use,
    )
    return profile_dict(await UserManageService().upsert_profile(user, data))


# ================= OCR =================
async def _session_meds(user: User, group_id: UUID) -> list[Medication]:
    """인식 세션의 복약 항목. 사진 여러 장은 동시에 처리되므로 (문서, 생성 순)으로 정렬해 순번(item_index)을 고정."""
    meds = await MedicationService().list_for_user(user, upload_group_id=group_id)
    return sorted(meds, key=lambda m: (m.document_id, m.id))  # type: ignore[attr-defined]


async def _group_documents(user: User, session_id: str) -> tuple[UUID, list[Document]]:
    try:
        group_id = UUID(session_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="인식 세션을 찾을 수 없습니다.") from exc
    documents = await Document.filter(user_id=user.id, upload_group_id=group_id, deleted_at__isnull=True).order_by("id")
    if not documents:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="인식 세션을 찾을 수 없습니다.")
    return group_id, documents


@compat_router.post("/ocr/prescriptions")
async def compat_upload_ocr(
    user: UserDep,
    images: Annotated[list[UploadFile], File(description="처방전·약봉투 이미지 (최대 5장)")],
    document_type: Annotated[DocType, Form()] = DocType.PRESCRIPTION,
) -> dict[str, Any]:
    """명세서 형식(동기): 업로드 → OCR → 처방 항목 정리 → 약 매칭까지 끝낸 뒤 결과를 바로 반환."""
    service = DocumentService()
    group_id, documents, contents = await service.upload(user, images, document_type)
    started = time.perf_counter()
    await process_documents(contents, get_ocr_client())
    total_ms = int((time.perf_counter() - started) * 1000)

    documents = await Document.filter(upload_group_id=group_id).order_by("id").prefetch_related("ocr_results")
    if all(d.status == JobStatus.FAILED for d in documents):
        return JSONResponse(  # type: ignore[return-value]
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"error_detail": "이미지 인식(OCR)에 실패했습니다. 사진을 보면서 직접 입력해 주세요."},
        )
    results = [r for d in documents for r in d.ocr_results if r.error_message is None]  # type: ignore[attr-defined]
    confidences = [float(r.avg_confidence) for r in results if r.avg_confidence is not None]
    ocr_ms = sum(r.ocr_ms or 0 for r in results)
    meds = await _session_meds(user, group_id)
    # 문서별 parsed_json 항목과 그 문서에서 만든 복약 항목은 같은 순서 (create_from_parsed)
    parsed_items: dict[int, dict[str, Any]] = {}
    notices: list[str] = []
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    for d in documents:
        parsed = next((r.parsed_json for r in d.ocr_results if r.parsed_json), None) or {}  # type: ignore[attr-defined]
        doc_meds = [m for m in meds if m.document_id == d.id]  # type: ignore[attr-defined]
        parsed_items.update({m.id: p for m, p in zip(doc_meds, parsed.get("items", []), strict=False)})
        notices += parsed.get("notices") or []
        reasons += parsed.get("review_reasons") or []
        if parsed.get("detected_doc_type"):
            checks.append(doc_type_check(d.doc_type, parsed["detected_doc_type"]))
    mismatch = next((c for c in checks if c["mismatch"]), None)
    low = any(d.quality_status == "LOW_QUALITY" for d in documents)
    first = next((d for d in documents if d.institution_name or d.issued_date), None)
    message = "글자가 잘 보이지 않아요. 밝은 곳에서 문서 전체가 보이게 다시 촬영해 주세요." if low else ""
    return {
        "session_id": str(group_id),
        "image_quality": {
            "status": "LOW_QUALITY" if low else "OK",
            "retake_recommended": low,
            "message": message or (mismatch["message"] if mismatch else ""),
        },
        "extracted_metadata": {
            "hospital_name": first.institution_name if first else None,
            "prescribed_date": first.issued_date.isoformat() if first and first.issued_date else None,
            "ocr_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
        },
        "extracted_items": [ocr_item(i, m, parsed_items.get(m.id)) for i, m in enumerate(meds)],
        "document_type_checks": checks,
        "document_notices": list(dict.fromkeys(notices)),
        "review_reasons": list(dict.fromkeys(reasons)),
        "latency_ms": {"ocr_ms": ocr_ms, "matching_ms": max(total_ms - ocr_ms, 0)},
        "image_retention_policy": IMAGE_RETENTION_POLICY,
    }


class PrescribedDosage(BaseModel):
    dose_per_time: float | None = None
    dose_per_time_max: float | None = None
    dose_unit: str | None = None
    times_per_day: int | None = None
    times_per_day_max: int | None = None
    route: str | None = None
    total_days: int | None = None
    condition_text: str | None = None


class ConfirmedItem(BaseModel):
    item_index: int | None = None
    selected_item_seq: str | None = None
    drug_name: Annotated[str, Field(min_length=1, max_length=200)]
    prescribed_dosage: PrescribedDosage = Field(default_factory=PrescribedDosage)
    user_confirmed: bool = True


class ConfirmRequest(BaseModel):
    hospital_name: Annotated[str | None, Field(None, max_length=100)]
    prescribed_date: dt.date | None = None
    confirmed_items: list[ConfirmedItem]


async def _drug_id(item_seq: str | None) -> int | None:
    if not item_seq:
        return None
    drug = await Drug.get_or_none(item_seq=item_seq)
    if drug is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"의약품({item_seq})을 찾을 수 없습니다.")
    return drug.id


@compat_router.patch("/ocr/sessions/{session_id}/items")
async def compat_confirm_items(session_id: str, body: ConfirmRequest, user: UserDep) -> dict[str, Any]:
    """1차 확인 결과 저장: 고친 값은 medication_corrections에 남기고 복약 항목을 확정(is_active)한다."""
    group_id, documents = await _group_documents(user, session_id)
    service = MedicationService()
    meds = await _session_meds(user, group_id)
    confirmed: list[Medication] = []
    async with in_transaction():
        for doc in documents:
            if body.hospital_name is not None:
                doc.institution_name = body.hospital_name
            if body.prescribed_date is not None:
                doc.issued_date = body.prescribed_date
            await doc.save(update_fields=["institution_name", "issued_date"])
        for item in body.confirmed_items:
            if not item.user_confirmed:
                continue
            dosage = item.prescribed_dosage.model_dump()
            for key in ("dose_per_time", "dose_per_time_max"):
                if dosage[key] is not None:
                    dosage[key] = Decimal(str(dosage[key]))
            data: dict[str, Any] = {
                "raw_name": item.drug_name,
                "drug_id": await _drug_id(item.selected_item_seq),
                **dosage,
            }
            index = item.item_index
            if index is not None and 0 <= index < len(meds):
                confirmed.append(await service.update(user, meds[index].id, data, confirm=True))
            else:
                if body.prescribed_date:
                    data["start_date"] = body.prescribed_date
                confirmed.append(await service.create_manual(user, data))
    return {
        "session_id": str(group_id),
        "all_confirmed": all(m.drug_id for m in confirmed),  # type: ignore[attr-defined]
        "confirmed_items": body.model_dump(mode="json")["confirmed_items"],
        "medication_ids": [m.id for m in confirmed],
    }


# ================= 가이드 =================
class ConfirmedMedication(BaseModel):
    item_seq: str
    prescribed_dosage_raw: str | None = None
    duration_days: int | None = None


class CompatGuideRequest(BaseModel):
    session_id: str | None = None
    analysis_id: str | None = None
    hospital_name: Annotated[str | None, Field(None, max_length=100)]
    prescribed_date: dt.date | None = None
    confirmed_medications: Annotated[list[ConfirmedMedication], Field(min_length=1)]
    driver_profile_id: str | None = None


async def _guide_medications(user: User, body: CompatGuideRequest) -> list[int]:
    """요청한 약(item_seq)마다 확정된 복약 항목을 찾고, 없으면 검색 추가 항목으로 만든다."""
    # 같은 인식 세션의 약을 먼저, 없으면 확정된 다른 복약 항목(직접 추가 포함)에서 최신 것을 쓴다
    active = await (
        Medication.filter(user_id=user.id, is_active=True, drug_id__isnull=False)
        .order_by("-id")
        .prefetch_related("drug", "document")
    )
    session = body.session_id or ""
    in_session = [m for m in active if m.document and str(m.document.upload_group_id) == session]
    by_seq: dict[str, int] = {}
    for med in [*in_session, *active]:
        by_seq.setdefault(med.drug.item_seq, med.id)  # type: ignore[union-attr]
    ids: list[int] = []
    service = MedicationService()
    for m in body.confirmed_medications:
        if m.item_seq in by_seq:
            ids.append(by_seq[m.item_seq])
            continue
        data: dict[str, Any] = {"drug_id": await _drug_id(m.item_seq), "total_days": m.duration_days}
        if body.prescribed_date:
            data["start_date"] = body.prescribed_date
        med = await service.create_manual(user, data)
        if m.prescribed_dosage_raw:
            med.prescription_text = m.prescribed_dosage_raw[:300]
            await med.save(update_fields=["prescription_text"])
        by_seq[m.item_seq] = med.id
        ids.append(med.id)
    return list(dict.fromkeys(ids))


def _spec_guide(guide: Guide) -> dict[str, Any]:
    return {
        "guide_id": str(guide.id),
        "status": guide.status,
        "latency_ms": guide.latency_ms,
        **guide_spec_fields(guide),
    }


@compat_router.post("/guides/generate")
async def compat_generate_guide(
    body: CompatGuideRequest,
    user: UserDep,
    service: Annotated[GuideService, Depends(GuideService)],
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """명세서 형식(동기): 가이드를 바로 만들어 반환. 같은 입력이면 저장된 가이드를 재사용."""
    med_ids = await _guide_medications(user, body)
    guide, created = await service.request(user, med_ids, regenerate=False)
    if created:
        # 템플릿 가이드를 바로 돌려주고, LLM 쉬운 설명은 응답 뒤에 채움 (프론트는 ai_pending이면 다시 조회)
        if await service.generate_fast(guide.id):
            background_tasks.add_task(service.enhance_with_llm, guide.id)
        guide = await service.get(user, guide.id)
    if guide.status != JobStatus.DONE or not guide.content:
        return JSONResponse(  # type: ignore[return-value]
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"error_detail": f"가이드를 만들지 못했습니다. ({guide.error_message or guide.status})"},
        )
    summary = guide.content.setdefault("prescription_summary", {})
    if body.hospital_name:
        summary["hospital_name"] = body.hospital_name
    if body.prescribed_date:
        summary["prescribed_date"] = body.prescribed_date.isoformat()
    await guide.save(update_fields=["content"])
    return _spec_guide(guide)


# ================= 상담 질문지 =================
class CompatQuestionRequest(BaseModel):
    driver_profile_id: str | None = None
    guide_id: str | None = None
    existing_medications: list[Annotated[str, Field(max_length=100)]] | None = None
    user_concern: Annotated[str | None, Field(None, max_length=300)]


@compat_router.post("/consultations/questions/generate")
async def compat_generate_questions(
    body: CompatQuestionRequest,
    user: UserDep,
    service: Annotated[ConsultationService, Depends(ConsultationService)],
) -> dict[str, Any]:
    others = ", ".join(body.existing_medications or []) or None
    return questionnaire_spec(await service.create(user, body.user_concern, others))


def _int_id(value: str, what: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what}을 찾을 수 없습니다.") from exc


@compat_router.get("/consultations/questions/{question_id}/export")
async def compat_export_questions(
    question_id: str,
    user: UserDep,
    service: Annotated[ConsultationService, Depends(ConsultationService)],
    fmt: Annotated[str, Query(alias="format", pattern="^(png|pdf|html)$")] = "pdf",
) -> Response:
    """PNG·PDF 변환은 아직 없어 인쇄용 HTML 파일로 내려준다 (브라우저에서 열어 'PDF로 저장')."""
    q = await service.get(user, _int_id(question_id, "상담 질문지"))
    del fmt  # 형식과 관계없이 HTML
    return Response(
        content=render_card_html(q.card_content or {}),
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="consultation_card_{q.id}.html"'},
    )


# ================= 복약 기록 (가이드 저장) =================
class RecordRequest(BaseModel):
    guide_id: str
    hospital_name: Annotated[str | None, Field(None, max_length=100)]
    prescribed_date: dt.date | None = None
    record_title: Annotated[str | None, Field(None, max_length=100)]
    consent_to_store: bool = False


async def _user_guide(user: User, guide_id: str) -> Guide:
    guide = await Guide.get_or_none(id=_int_id(guide_id, "가이드"), user_id=user.id)
    if guide is None or not guide.content:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="가이드를 찾을 수 없습니다.")
    return guide


@compat_router.get("/records")
async def compat_list_records(
    user: UserDep,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    guides = await Guide.filter(user_id=user.id, status=JobStatus.DONE).order_by("-id")
    saved = [g for g in guides if (g.content or {}).get("record")]
    saved.sort(key=lambda g: g.content["record"].get("saved_at") or "", reverse=True)
    start = (page - 1) * size
    return {"total_count": len(saved), "page": page, "records": [record_dict(g) for g in saved[start : start + size]]}


@compat_router.post("/records", status_code=status.HTTP_201_CREATED)
async def compat_save_record(body: RecordRequest, user: UserDep) -> dict[str, Any]:
    if not body.consent_to_store:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="기록 저장에 동의해야 합니다.")
    guide = await _user_guide(user, body.guide_id)
    content = dict(guide.content)
    summary = dict(content.get("prescription_summary") or {})
    if body.hospital_name:
        summary["hospital_name"] = body.hospital_name
    if body.prescribed_date:
        summary["prescribed_date"] = body.prescribed_date.isoformat()
    content["prescription_summary"] = summary
    content["record"] = {"title": body.record_title or "복약 기록", "saved_at": now_iso()}
    guide.content = content
    await guide.save(update_fields=["content"])
    return record_dict(guide)


@compat_router.delete("/records/{record_id}")
async def compat_delete_record(record_id: str, user: UserDep) -> dict[str, Any]:
    """기록 표시만 지운다. 가이드 자체와 피드백은 그대로 둔다."""
    guide = await _user_guide(user, record_id)
    content = dict(guide.content)
    if content.pop("record", None) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="저장된 기록이 아닙니다.")
    guide.content = content
    await guide.save(update_fields=["content"])
    return {"deleted_id": record_id, "detail": "삭제되었습니다."}

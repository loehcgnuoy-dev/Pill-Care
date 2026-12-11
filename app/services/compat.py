"""프론트엔드(frontend/, 1주차 API 명세서 기준) 응답 형식으로 바꿔 주는 변환 함수.

프론트 코드를 고치지 않고 백엔드와 연결하기 위한 통합 브랜치용 계층이다.
데이터는 백엔드 테이블(guides·medications·documents 등)을 그대로 쓰고, 응답 모양만 맞춘다.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

from app.core import config
from app.models.guides import ConsultQuestionnaire, Guide
from app.models.medications import MatchStatus, Medication
from app.models.users import UserLifeProfile
from app.services.driving_warning import summary_plain
from app.services.drug_matching import strength_of
from app.services.guides import BASE_SYMPTOM_CHECKLIST

IMAGE_RETENTION_POLICY = "원본 이미지는 인식 직후 메모리에서 파기되며 서버에 저장하지 않습니다."
PRIVACY_NOTICE = "이 질문지에는 생활정보가 들어 있어요. 저장·공유는 직접 선택해 주세요."

_DOSAGE_KEYS = (
    "dose_per_time",
    "dose_per_time_max",
    "dose_unit",
    "times_per_day",
    "times_per_day_max",
    "route",
    "total_days",
    "condition_text",
)


def _num(value: Any) -> Any:
    return float(value) if isinstance(value, Decimal) else value


# ---------- OCR ----------
def unconfirmed_fields(med: Medication, parsed: dict[str, Any] | None = None) -> list[str]:
    fields = [k for k in ("dose_per_time", "times_per_day", "total_days") if getattr(med, k) is None]
    flagged = (parsed or {}).get("unconfirmed_fields") or []
    for key in ("strength", "drug_name"):
        if key in flagged or (
            key == "strength" and med.match_status == MatchStatus.NEEDS_CONFIRM and not strength_of(med.raw_name)
        ):
            fields.insert(0, key)
    return list(dict.fromkeys(fields))


def ocr_item(index: int, med: Medication, parsed: dict[str, Any] | None = None) -> dict[str, Any]:
    """parsed: 같은 순서의 ocr_results.parsed_json 항목 (OCR v9.7 신뢰도·중복 의심 포함)."""
    candidates = [dict(c) for c in (med.match_candidates or [])]
    drug = med.drug
    if drug is not None and not any(c.get("item_seq") == drug.item_seq for c in candidates):
        candidates.insert(
            0,
            {
                "drug_id": drug.id,
                "item_seq": drug.item_seq,
                "item_name": drug.item_name,
                "entp_name": drug.entp_name,
                "similarity_score": _num(med.match_score),
            },
        )
    for c in candidates:
        c.setdefault("strength", strength_of(str(c.get("item_name", ""))))
    parsed = parsed or {}
    return {
        "item_index": index,
        "medication_id": med.id,
        "raw_ocr_text": med.prescription_text,
        "drug_name": med.raw_name,
        "strength": strength_of(med.raw_name),
        "prescribed_dosage": {k: _num(getattr(med, k)) for k in _DOSAGE_KEYS},
        "unconfirmed_fields": unconfirmed_fields(med, parsed),
        "ocr_confidence": parsed.get("ocr_confidence"),
        "possible_repeat": bool(parsed.get("possible_repeat")),
        "match_status": med.match_status,
        "requires_user_confirmation": med.match_status != MatchStatus.AUTO_MATCHED,
        "candidates": candidates,
    }


_DOC_KIND = {"PRESCRIPTION": "prescription", "PILL_ENVELOPE": "medicine_bag", "DRUG_PACKAGE": "packaging"}
_DOC_LABEL = {"prescription": "처방전", "medicine_bag": "약봉투", "packaging": "의약품 포장지"}


def doc_type_check(selected: str, detected: str | None) -> dict[str, Any]:
    """사용자가 고른 문서 종류와 OCR v9.7 자동 분류 비교."""
    expected = _DOC_KIND.get(selected)
    mismatch = bool(expected and detected in _DOC_LABEL and detected != expected)
    return {
        "selected": selected,
        "detected": detected,
        "mismatch": mismatch,
        "message": f"선택한 문서 종류와 달리 {_DOC_LABEL[detected]}로 보여요. 인식 결과를 한 번 더 확인해 주세요."
        if mismatch and detected
        else "",
    }


# ---------- 가이드 ----------
def guide_spec_fields(guide: Guide) -> dict[str, Any]:
    """GET /guides/{id}, POST /guides/generate 응답에 붙는 명세서 형식 필드."""
    content = guide.content or {}
    meds = content.get("medication_guides", [])
    medication_guides = []
    for m in meds:
        driving = m.get("driving") or {}
        code = driving.get("caution_code", "DW-04")
        sentences = driving.get("sentences") or []
        medication_guides.append(
            {
                "medication_id": m.get("medication_id"),
                "item_seq": m.get("item_seq"),
                "item_name": m.get("item_name"),
                "source_labels": ["OCR_TEXT", "OFFICIAL_DATA", *(["AI_GENERATED"] if m.get("ai_generated") else [])],
                "dosage_card": m.get("dosage_card"),
                "driving_caution_code": code,
                # LLM 문장이 검증을 통과했으면 그것을, 아니면 DW 코드별 기본 문장
                "driving_guide_plain": m.get("driving_tip") or summary_plain(code),
                "easy_summary": m.get("easy_summary"),
                "official_caution_raw": " ".join(sentences) or None,
                "driving_symptoms": m.get("driving_symptoms", []),
                "side_effects": m.get("side_effects", []),
                "cautions": m.get("cautions", []),
                "source": m.get("source"),
            }
        )
    return {
        "prescription_summary": content.get("prescription_summary") or {},
        "safety_disclaimer": content.get("safety_disclaimer"),
        "driving_overall": content.get("driving_overall"),
        "medication_guides": medication_guides,
        "life_guides": content.get("life_guides", []),
        "overall_summary": content.get("overall_summary"),
        "generation": content.get("generation", {"engine": "template"}),
        # v1 가이드(부작용 데이터 반영 전)는 기본 문구만
        "symptom_safety_checklist": content.get("symptom_checklist", BASE_SYMPTOM_CHECKLIST) if content else [],
        "grounding_verified": bool(meds) and all(m.get("source") for m in meds),
    }


def record_dict(guide: Guide) -> dict[str, Any]:
    content = guide.content or {}
    record = content.get("record") or {}
    summary = content.get("prescription_summary") or {}
    return {
        "record_id": str(guide.id),
        "guide_id": str(guide.id),
        "hospital_name": summary.get("hospital_name"),
        "prescribed_date": summary.get("prescribed_date"),
        "max_duration_days": summary.get("max_duration_days"),
        "record_title": record.get("title"),
        "drug_names": [m.get("item_name") for m in content.get("medication_guides", [])],
        "overall_caution_code": (content.get("driving_overall") or {}).get("caution_code"),
        "saved_at": record.get("saved_at"),
    }


def now_iso() -> str:
    return datetime.now(config.TIMEZONE).isoformat()


# ---------- 생활정보 ----------
def profile_dict(profile: UserLifeProfile) -> dict[str, Any]:
    return {
        "profile_id": str(profile.id),
        "occupation": profile.occupation,
        "work_start_time": profile.work_start_time.strftime("%H:%M") if profile.work_start_time else None,
        "work_end_time": profile.work_end_time.strftime("%H:%M") if profile.work_end_time else None,
        "daily_driving_hours": _num(profile.driving_hours_per_day),
        "driving_frequency": profile.driving_frequency,
        "alcohol_frequency": profile.alcohol_frequency,
        "discomfort_symptoms": list(profile.discomfort_symptoms or []),
        "supplements": list(profile.supplements or []),
        "consent_to_use": True,
    }


# ---------- 상담 질문지 ----------
def questionnaire_spec(q: ConsultQuestionnaire) -> dict[str, Any]:
    card = q.card_content or {}
    profile = card.get("patient_context") or {}
    situation = [
        f"직업·운전 형태: {profile['occupation']}" if profile.get("occupation") else None,
        f"근무 시간: {profile['work_start_time']}~{profile['work_end_time']}"
        if profile.get("work_start_time") and profile.get("work_end_time")
        else None,
    ]
    meds = [f"{m['name']} {m.get('dosage') or ''}".strip() for m in card.get("medications", [])]
    slides = []
    if any(situation):
        slides.append({"title": "저의 상황", "body": " / ".join(s for s in situation if s)})
    if meds:
        slides.append({"title": "복용 중인 약", "body": ", ".join(meds)})
    slides += [{"title": "여쭤보고 싶은 것", "body": question} for question in q.questions or []]
    return {
        "question_id": str(q.id),
        "safety_verified": q.safety_passed,
        "privacy_notice": PRIVACY_NOTICE,
        "card_news_slides": [{"slide_no": i, **s} for i, s in enumerate(slides, start=1)],
        "full_question_text": " ".join(q.questions or []),
        "notice": card.get("notice"),
    }

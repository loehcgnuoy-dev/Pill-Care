"""LLM(Claude) 기반 복약·생활습관 가이드 생성.

구조
- 템플릿 생성기(TemplateGuideGenerator)로 근거가 붙은 기본 가이드를 먼저 만든다 (수치·운전 분류·출처는 여기서 확정)
- LLM은 쉬운 설명 문장만 쓴다: 약별 쉬운 설명·운전 안내 한 줄, 개인 맞춤 생활습관 안내, 전체 요약
- 검증: 금지 표현(운전 가능 단정·임의 중단 권고 등), 입력에 없는 숫자, 글자 수 → 통과 못 한 칸은 템플릿 문장 유지
- 키가 없거나 호출이 실패하면 템플릿 결과 그대로 (챗봇 파트 llm.parse와 같은 대체 방식)
"""

import json
import re
from typing import Annotated, Any

from pydantic import BaseModel, Field

from app.core import config
from app.services.chatbot import llm
from app.services.chatbot.validate import has_forbidden
from app.services.drug_text import SECTION_INTERACTION
from app.services.guides import GenerationResult, TemplateGuideGenerator
from app.services.med_context import DrugContext
from app.services.prescription_context import prescribed_line

PROMPT_VERSION = "guide-llm-v1"
MAX_TEXT = 300  # 약별 원문 발췌 길이 (토큰 절약)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")

SYSTEM_PROMPT = """너는 약국에서 복약 안내문을 쉬운 말로 다듬는 도우미다. 운전하는 사람을 위한 복약·생활습관 안내를 쓴다.
규칙
- 입력으로 준 근거(처방 복용법, 공식 허가 문구, 부작용 목록, 생활정보)에 있는 내용만 쓴다. 새로운 효능·부작용·수치를 만들지 않는다.
- 숫자(용량·횟수·일수·시간)는 입력에 있는 값만 그대로 쓴다.
- 진단하지 않는다. 복용 중단·용량 변경을 권하지 않는다. "운전해도 된다", "안전하다"처럼 운전 가능 여부를 단정하지 않는다.
- 운전 관련 문구가 없는 약은 "공식 자료에서 운전 관련 문구를 찾지 못했다"는 사실만 말하고 의사·약사 확인을 권한다.
- 생활정보(직업, 근무시간, 운전 빈도, 음주, 불편한 증상, 함께 먹는 약)가 있으면 그 상황에 맞춰 쓴다. 없는 정보는 추측하지 않는다.
- 해요체, 한 문장은 짧게."""


class MedicationText(BaseModel):
    item_seq: str
    easy_summary: Annotated[str, Field(description="이 약이 무엇에 쓰이는지 쉬운 말 1문장 (80자 이내)")]
    driving_tip: Annotated[str, Field(description="운전과 관련해 이 사람이 주의할 점 1~2문장 (120자 이내)")]


class LifeTip(BaseModel):
    title: Annotated[str, Field(description="20자 이내")]
    body: Annotated[str, Field(description="이 사람의 생활정보에 맞춘 안내 1~2문장 (120자 이내)")]
    basis: Annotated[str, Field(description="근거 종류: 공식 문구 / 운전 주의 분석 / 생활정보 / 건강정보 중 하나")]


class GuideText(BaseModel):
    overall_summary: Annotated[str, Field(description="처방 전체를 운전자 관점에서 요약 2문장 (160자 이내)")]
    medications: list[MedicationText]
    life_tips: Annotated[list[LifeTip], Field(description="개인 맞춤 생활습관 안내 2~4개")]


def _evidence(contexts: list[DrugContext], profile: dict[str, Any] | None, base: dict[str, Any]) -> dict[str, Any]:
    meds = []
    for ctx, g in zip(contexts, base["medication_guides"], strict=True):
        meds.append(
            {
                "item_seq": g["item_seq"],
                "name": ctx.name,
                "prescribed_dosage": prescribed_line(ctx.medication),
                "efficacy": (ctx.efficacy or "")[:MAX_TEXT],
                "driving_label": g["driving"]["display_label"],
                "driving_sentences": g["driving"]["sentences"][:3],
                "driving_symptoms": g.get("driving_symptoms", []),
                "side_effects": g.get("side_effects", []),
                "interaction": (ctx.sections.get(SECTION_INTERACTION) or "")[:MAX_TEXT],
            }
        )
    return {
        "medications": [m for m in meds if m["item_seq"]],
        "life_profile": profile or {},
        "rule_based_life_tips": base["life_guides"],
        "document_notices": base.get("document_notices", []),
    }


def _ok(text: str, allowed_numbers: set[str], limit: int) -> bool:
    if not text or len(text) > limit or has_forbidden(text):
        return False
    return all(n in allowed_numbers for n in _NUMBER.findall(text))


def apply_llm_text(base: dict[str, Any], out: GuideText, evidence: dict[str, Any]) -> list[str]:
    """검증을 통과한 LLM 문장만 기본 가이드에 반영. 템플릿으로 남은 칸 이름 목록을 돌려준다."""
    allowed = set(_NUMBER.findall(json.dumps(evidence, ensure_ascii=False)))
    fallback: list[str] = []
    by_seq = {m.item_seq: m for m in out.medications}
    for g in base["medication_guides"]:
        text = by_seq.get(g["item_seq"] or "")
        if text and _ok(text.easy_summary, allowed, 120) and _ok(text.driving_tip, allowed, 160):
            g["easy_summary"] = text.easy_summary
            g["driving_tip"] = text.driving_tip
            g["ai_generated"] = True
        else:
            fallback.append(f"medication:{g['item_seq']}")
    tips = [t for t in out.life_tips[:4] if _ok(t.title, allowed, 30) and _ok(t.body, allowed, 160)]
    if tips:
        base["life_guides"] = [{**t.model_dump(), "ai_generated": True} for t in tips]
    else:
        fallback.append("life_guides")
    if _ok(out.overall_summary, allowed, 220):
        base["overall_summary"] = out.overall_summary
    else:
        fallback.append("overall_summary")
    return fallback


async def llm_text(
    contexts: list[DrugContext], profile: dict[str, Any] | None, content: dict[str, Any]
) -> dict[str, Any]:
    """템플릿 가이드(content)에 LLM 문장을 반영하고 generation 정보를 돌려준다 (content는 제자리에서 바뀜)."""
    evidence = _evidence(contexts, profile, content)
    out = await llm.parse(
        SYSTEM_PROMPT,
        json.dumps(evidence, ensure_ascii=False, default=str),
        GuideText,
        max_tokens=2048,
    )
    if out is None:
        return {"engine": "template", "reason": "llm_unavailable"}
    fallback = apply_llm_text(content, out, evidence)
    return {"engine": "llm", "model": llm.last_model or config.LLM_MODEL, "fallback": fallback}


class LlmGuideGenerator:
    """Claude로 쉬운 설명을 쓰고, 근거·수치·운전 분류는 템플릿 결과를 그대로 쓴다."""

    prompt_version = PROMPT_VERSION
    temperature: float | None = None  # 같은 입력은 저장된 가이드를 재사용 (input_hash 캐시)

    def __init__(self) -> None:
        self.model = config.LLM_MODEL
        self.template = TemplateGuideGenerator()

    async def generate(self, contexts: list[DrugContext], profile: dict[str, Any] | None) -> GenerationResult:
        result = await self.template.generate(contexts, profile)
        result.content["generation"] = await llm_text(contexts, profile, result.content)
        return result

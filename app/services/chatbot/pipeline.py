"""챗봇 한 턴: 추출 → 상태 누적 → 약 특정 → 근거 검색 → 안전 검증 → 답변 생성."""

from typing import Any

from app.models.chat import SafetyFlag
from app.repositories.drug_repository import drug_summaries, get_drug_bundles
from app.services.chatbot.drug_lookup import find_candidates, guess_mentions
from app.services.chatbot.generate import generate, to_answer_text
from app.services.chatbot.retrieve import drug_info, select_evidence
from app.services.chatbot.state import merge
from app.services.chatbot.text_utils import TAG_PATTERNS
from app.services.chatbot.types import ChatState, DrugCandidate, Evidence, Extraction, Intent, TurnResult
from app.services.chatbot.understand import OVERDOSE_RE, extract
from app.services.chatbot.validate import (
    ASK_DRUG_ANSWER,
    EMERGENCY_ANSWER,
    OUT_OF_SCOPE_ANSWER,
    OVERDOSE_ANSWER,
    finalize,
    required_notices,
)

PRESETS: list[dict[str, Any]] = [
    {
        "button_number": 1,
        "preset_id": "Q1",
        "question_text": "이 약은 졸음을 유발하나요?",
        "intent": "drowsy",
        "voice_trigger_phrases": ["1번", "1번 선택", "첫 번째"],
    },
    {
        "button_number": 2,
        "preset_id": "Q2",
        "question_text": "운전할 때 주의할 사항이 있나요?",
        "intent": "driving",
        "voice_trigger_phrases": ["2번", "2번 선택", "두 번째"],
    },
    {
        "button_number": 3,
        "preset_id": "Q3",
        "question_text": "처방전에는 언제 먹으라고 적혀 있나요?",
        "intent": "dosage",
        "voice_trigger_phrases": ["3번", "3번 선택", "세 번째"],
    },
    {
        "button_number": 4,
        "preset_id": "Q4",
        "question_text": "어지러움이 생기면 어떻게 해야 하나요?",
        "intent": "dizzy",
        "voice_trigger_phrases": ["4번", "4번 선택", "네 번째"],
    },
]
_PRESET_INTENT: dict[str, Intent] = {p["preset_id"]: p["intent"] for p in PRESETS}

Q_DROWSY, Q_DRIVING, Q_DOSAGE, Q_DIZZY = (p["question_text"] for p in PRESETS)
Q_INTERACTION = "같이 먹으면 안 되는 약"
Q_MISSED = "복용 시간을 놓쳤어요"
FOLLOWUPS: dict[str, list[str]] = {
    "driving": [Q_DROWSY, Q_DIZZY],
    "drowsy": [Q_DRIVING, Q_DOSAGE],
    "dizzy": [Q_DRIVING, Q_DROWSY],
    "alcohol": [Q_DRIVING, Q_INTERACTION],
    "food": [Q_INTERACTION, Q_MISSED],
    "missed_dose": [Q_INTERACTION, Q_DIZZY],
    "dosage": [Q_MISSED, Q_DRIVING],
    "interaction": [Q_MISSED, Q_DRIVING],
    "side_effect": [Q_DRIVING, Q_DIZZY],
    "general": [Q_DROWSY, Q_DRIVING],
}
_ALERT_TAGS = ("driving", "drowsy", "dizzy")
MAX_EVIDENCE = 6


async def _selected(item_seqs: list[str]) -> list[DrugCandidate]:
    return [DrugCandidate(**r) for r in await drug_summaries(item_seqs)]


async def _fixed(
    text: str,
    state: ChatState,
    ex: Extraction,
    intent: Intent,
    *,
    safety_flag: SafetyFlag | None = None,
    in_scope: bool = True,
    candidates: list[DrugCandidate] | None = None,
    consult: bool = False,
) -> TurnResult:
    return TurnResult(
        answer=text,
        summary=text,
        points=[],
        selected_drugs=await _selected(state.item_seqs),
        state=state,
        extracted=ex,
        drug_candidates=candidates or [],
        safety_flag=safety_flag,
        is_within_scope=in_scope,
        medical_consult_recommended=consult,
        suggested_followups=[] if safety_flag else FOLLOWUPS.get(intent, FOLLOWUPS["general"]),
    )


def _add(seqs: list[str], seq: str) -> list[str]:
    return seqs if seq in seqs else [*seqs, seq]


async def _with_dictionary_names(question: str, ex: Extraction) -> Extraction:
    """'게보린 하루에 몇 번?'처럼 제형 접미사 없는 상표명은 약 이름 사전에서 직접 찾는다."""
    if ex.drug_mentions or ex.choice_number is not None:
        return ex
    guessed = await guess_mentions(question, skip=ex.symptoms)
    return ex.model_copy(update={"drug_mentions": guessed, "is_in_scope": True}) if guessed else ex


async def _resolve_drugs(
    state: ChatState, ex: Extraction, intent: Intent
) -> tuple[ChatState, list[str], list[str], TurnResult | None]:
    """3. 이전 턴 후보 번호 선택, 4. 질문에 나온 약 특정.

    돌려주는 값: (상태, 이번 질문의 약, 찾지 못한 이름, 되물어야 하면 그 응답)
    """
    turn_drugs: list[str] = []
    mentions = list(ex.drug_mentions)
    if state.pending_candidates and ex.choice_number and 1 <= ex.choice_number <= len(state.pending_candidates):
        chosen = state.pending_candidates[ex.choice_number - 1]
        turn_drugs = [*state.pending_turn_drugs, chosen.item_seq]
        mentions = [*state.pending_mentions, *mentions]
        state = state.model_copy(
            update={
                "item_seqs": _add(state.item_seqs, chosen.item_seq),
                "pending_candidates": [],
                "pending_mentions": [],
                "pending_turn_drugs": [],
            }
        )

    not_found: list[str] = []
    for i, mention in enumerate(mentions):
        found = await find_candidates(mention)
        if not found:
            not_found.append(mention)
            continue
        if len(found) > 1:
            state = state.model_copy(
                update={
                    "pending_candidates": found,
                    "pending_mentions": mentions[i + 1 :],
                    "pending_turn_drugs": turn_drugs,
                }
            )
            lines = "\n".join(f"{n}. {c.item_name}" for n, c in enumerate(found, 1))
            msg = f"'{mention}'과(와) 비슷한 이름의 약이 여러 개 있어요. 번호로 골라 주세요.\n{lines}"
            return state, turn_drugs, not_found, await _fixed(msg, state, ex, intent, candidates=found)
        state = state.model_copy(update={"item_seqs": _add(state.item_seqs, found[0].item_seq)})
        turn_drugs = _add(turn_drugs, found[0].item_seq)

    if not_found and not state.item_seqs:
        names = ", ".join(f"'{n}'" for n in not_found)
        msg = f"{names}을(를) 식약처 자료에서 찾지 못했어요. 약 봉투나 포장에 적힌 정확한 이름을 알려주세요."
        return state, turn_drugs, not_found, await _fixed(msg, state, ex, intent)
    return state, turn_drugs, not_found, None


def _gather_evidence(bundles: list[dict[str, Any]], intent: Intent, question: str) -> list[Evidence]:
    per_drug = [select_evidence(b, intent, question, k=4) for b in bundles]
    evidence = sorted((e for ev in per_drug for e in ev), key=lambda e: e.score, reverse=True)[:MAX_EVIDENCE]
    if len(bundles) > 1:  # 여러 약이면 약마다 최소 1개는 남긴다
        for ev in per_drug:
            if ev and ev[0] not in evidence:
                if not any(e.item_seq == ev[0].item_seq for e in evidence):
                    evidence = [*evidence[: MAX_EVIDENCE - 1], ev[0]]
    return evidence


def _with_prescribed(
    summary: str, intent: Intent, targets: list[str], prescribed: dict[str, tuple[str, str]] | None
) -> str:
    """[백엔드 머지] 복용법 질문은 사용자가 확인한 처방 복용법을 먼저 보여준다 (가이드에 연결된 대화일 때)."""
    if intent != "dosage" or not prescribed:
        return summary
    lines = [f"- {prescribed[s][0]}: {prescribed[s][1]}" for s in targets if s in prescribed]
    if not lines:
        return summary
    return "\n".join(["처방전(직접 확인한 내용) 기준:", *lines, "", "공식 허가 용법:", summary])


async def answer_turn(
    state: ChatState,
    history: list[dict[str, Any]],
    question: str,
    preset_id: str | None = None,
    selected_item_seqs: list[str] | None = None,
    prescribed: dict[str, tuple[str, str]] | None = None,
) -> TurnResult:
    if selected_item_seqs is not None:
        state = state.model_copy(update={"item_seqs": list(dict.fromkeys(selected_item_seqs))})

    # 1. 추출 → 상태 누적
    ex = await _with_dictionary_names(question, await extract(question, state))
    if preset_id in _PRESET_INTENT:
        ex = ex.model_copy(update={"intent": _PRESET_INTENT[preset_id]})
    state = merge(state, ex)
    intent: Intent = ex.intent if ex.intent != "general" else (state.last_intent or "general")

    # 2. 응급·과다복용
    if OVERDOSE_RE.search(question):
        return await _fixed(OVERDOSE_ANSWER, state, ex, intent, safety_flag=SafetyFlag.ESCALATED, consult=True)
    if ex.is_emergency:
        return await _fixed(EMERGENCY_ANSWER, state, ex, intent, safety_flag=SafetyFlag.ESCALATED, consult=True)

    state, turn_drugs, not_found, early = await _resolve_drugs(state, ex, intent)
    if early is not None:
        return early

    # 5. 범위 밖 / 6. 약 없음
    if not ex.is_in_scope and not state.item_seqs:
        return await _fixed(OUT_OF_SCOPE_ANSWER, state, ex, intent, safety_flag=SafetyFlag.REFUSED, in_scope=False)
    if not state.item_seqs:
        return await _fixed(ASK_DRUG_ANSWER, state, ex, intent)

    # 7. 근거 검색
    targets = turn_drugs or state.item_seqs
    bundles = await get_drug_bundles(targets)
    evidence = _gather_evidence(bundles, intent, question)

    # 8. 생성 → 안전 고지
    infos = [drug_info(b) for b in bundles]
    gen = await generate(state, infos, evidence, question, history, intent=intent)
    notices = required_notices(infos, intent)
    if not_found:
        names = ", ".join(f"'{n}'" for n in not_found)
        notices.append(f"{names}은(는) 식약처 자료에서 찾지 못해 이번 답변에서 제외했어요.")
    summary = finalize(gen.summary, notices)
    summary = _with_prescribed(summary, intent, targets, prescribed)

    # 9. 안전 플래그
    alert = any(TAG_PATTERNS[t].search(e.text) for e in evidence for t in _ALERT_TAGS)
    return TurnResult(
        answer=to_answer_text(summary, gen.points),
        summary=summary,
        points=gen.points,
        selected_drugs=await _selected(state.item_seqs),
        state=state,
        extracted=ex,
        evidence=evidence,
        safety_flag=SafetyFlag.ESCALATED if alert else None,
        is_within_scope=True,
        medical_consult_recommended=True,
        suggested_followups=FOLLOWUPS.get(intent, FOLLOWUPS["general"]),
        engine=gen.engine,
    )

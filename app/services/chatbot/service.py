"""챗봇 API 서비스: 세션 소유 확인, 파이프라인 실행, 대화·근거 저장."""

import time

from app.dtos.chatbot import (
    ChatMessageRequest,
    ChatMessageResponse,
    Citation,
    DrugItem,
    Extracted,
    FeedbackRequest,
    FeedbackResponse,
    HistoryMessage,
    HistoryResponse,
    NumberedDrug,
)
from app.models.chat import ChatMessage, ChatRole, ChatSession
from app.models.guides import SourceType
from app.models.users import User
from app.repositories.chat_repository import ChatRepository
from app.repositories.drug_repository import drug_summaries
from app.services.chatbot.pipeline import answer_turn
from app.services.chatbot.types import ChatState, Evidence
from app.services.chatbot.validate import DRIVING_SAFETY_NOTICE, SOURCE_NAME
from app.services.prescription_context import owned_guide, prescribed_dosages

SESSION_NOT_FOUND = "해당 챗봇 대화 세션을 찾을 수 없습니다."
MESSAGE_NOT_FOUND = "피드백을 남길 챗봇 메시지를 찾을 수 없습니다."
FEEDBACK_EXISTS = "이미 피드백을 남긴 메시지입니다."


class ChatbotError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _owns(user: User, session: ChatSession) -> bool:
    return session.user_id == user.id  # type: ignore[attr-defined]


def _source_type(e: Evidence) -> SourceType:
    if e.dosage_id:
        return SourceType.DOSAGE
    if e.text_id:
        return SourceType.DRUG_TEXT
    return SourceType.DRUG  # 정형 데이터 요약(부작용 목록, 처치 등)


class ChatbotService:
    def __init__(self) -> None:
        self.repo = ChatRepository()

    async def _owned_session(self, user: User, session_id: int) -> ChatSession:
        session = await self.repo.get_session(session_id)
        if session is None or not _owns(user, session):
            raise ChatbotError(404, SESSION_NOT_FOUND)
        return session

    async def send(self, user: User, req: ChatMessageRequest) -> ChatMessageResponse:
        started = time.perf_counter()
        if req.chat_session_id:
            session = await self._owned_session(user, req.chat_session_id)
        else:
            session = await self.repo.create_session(user.id)

        # [백엔드 머지] 가이드에 연결된 대화: chat_sessions.guide 기록 + 처방 복용법 전달
        guide = await owned_guide(user, req.guide_id)
        if guide is not None and session.guide_id != guide.id:  # type: ignore[attr-defined]
            session.guide = guide
        recent = await self.repo.recent_messages(session)
        history = [{"role": m.role.value.lower(), "content": m.content} for m in recent]
        result = await answer_turn(
            ChatState.model_validate(session.state or {}),
            history,
            req.question,
            preset_id=req.preset_id,
            selected_item_seqs=req.item_seqs,
            prescribed=await prescribed_dosages(guide),
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        await self.repo.create_message(
            session,
            role=ChatRole.USER,
            input_type=req.input_mode,
            content=req.question,
            extracted={"preset_id": req.preset_id, "guide_id": req.guide_id} if req.preset_id or req.guide_id else None,
        )
        message = await self.repo.create_message(
            session,
            role=ChatRole.ASSISTANT,
            content=result.answer,
            safety_flag=result.safety_flag,
            extracted={
                "extraction": result.extracted.model_dump(),
                "summary": result.summary,
                "points": result.points,
                "is_within_scope": result.is_within_scope,
            },
            model=result.engine[:50],
            latency_ms=latency_ms,
        )
        await self.repo.add_sources(
            message,
            [
                {
                    "source_type": _source_type(e),
                    "item_seq": e.item_seq,
                    "text_id": e.text_id,
                    "dosage_id": e.dosage_id,
                    "excerpt": e.text,
                }
                for e in result.evidence
            ],
        )
        state = result.state.model_dump()
        if req.guide_id:  # 가이드 FK는 chat_sessions.guide에 기록 (state 값은 기존 호환용으로 유지)
            state["guide_id"] = req.guide_id
        session.state = state
        if not session.title:
            session.title = req.question[:30]
        await session.save()

        ex = result.extracted
        return ChatMessageResponse(
            chat_session_id=session.id,
            message_id=message.id,
            answer=result.answer,
            summary=result.summary,
            points=result.points,
            selected_drugs=[DrugItem(**d.model_dump()) for d in result.selected_drugs],
            is_within_scope=result.is_within_scope,
            safety_flag=result.safety_flag,
            citations=[
                Citation(item_name=e.item_name, source_name=SOURCE_NAME, excerpt=e.text) for e in result.evidence
            ],
            suggested_followups=result.suggested_followups,
            medical_consult_recommended=result.medical_consult_recommended,
            driving_safety_notice=DRIVING_SAFETY_NOTICE,
            latency_ms=latency_ms,
            extracted=Extracted(
                symptoms=ex.symptoms,
                driving_planned=ex.driving_planned,
                driving_time=ex.driving_time,
                drug_names=ex.drug_mentions,
                intent=ex.intent,
            ),
            drug_candidates=[NumberedDrug(number=i, **c.model_dump()) for i, c in enumerate(result.drug_candidates, 1)],
        )

    async def history(self, user: User, session_id: int) -> HistoryResponse:
        session = await self._owned_session(user, session_id)
        messages = await self.repo.all_messages(session)
        state = ChatState.model_validate(session.state or {})
        return HistoryResponse(
            chat_session_id=session.id,
            guide_id=(session.state or {}).get("guide_id"),
            title=session.title,
            summary=session.summary,
            selected_drugs=[DrugItem(**d) for d in await drug_summaries(state.item_seqs)],
            messages=[self._history_message(m) for m in messages],
        )

    @staticmethod
    def _history_message(m: ChatMessage) -> HistoryMessage:
        extra = m.extracted or {}
        return HistoryMessage(
            message_id=m.id,
            role=m.role,
            input_type=m.input_type,
            content=m.content,
            summary=extra.get("summary"),
            points=extra.get("points") or [],
            safety_flag=m.safety_flag,
            citations=[
                Citation(item_name=s.drug.item_name if s.drug else "", source_name=SOURCE_NAME, excerpt=s.excerpt or "")
                for s in m.source_links  # type: ignore[attr-defined]
            ],
            created_at=m.created_at,
        )

    async def feedback(self, user: User, message_id: int, req: FeedbackRequest) -> FeedbackResponse:
        message = await self.repo.get_message(message_id)
        if message is None or not _owns(user, message.session):
            raise ChatbotError(404, MESSAGE_NOT_FOUND)
        if await self.repo.feedback_exists(message, user.id):
            raise ChatbotError(409, FEEDBACK_EXISTS)
        fb = await self.repo.create_feedback(
            message, user.id, rating=req.rating, reason=req.reason, comment=req.comment
        )
        return FeedbackResponse(
            feedback_id=fb.id, message_id=message.id, rating=fb.rating, reason=fb.reason, created_at=fb.created_at
        )

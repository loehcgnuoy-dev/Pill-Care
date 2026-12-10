"""음성 번호 명령 (FR-052~055, NFR-013 평가용 로그).

STT는 클라이언트(브라우저)에서 하고, 인식된 문장('3번', '삼 번', '세 번째')을 받아
챗봇 파트의 추천 질문(PRESETS)으로 연결한 뒤 챗봇 서비스로 답변한다. 결과는 voice_command_logs에 남긴다.
챗봇 파트 코드(app/services/chatbot)는 수정하지 않고 그대로 호출만 한다.
"""

import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import ORJSONResponse as Response
from pydantic import BaseModel, Field

from app.dependencies.security import get_request_user
from app.dtos.chatbot import ChatMessageRequest
from app.models.chat import ChatInputType, ChatMessage, ChatSession, VoiceCommandLog, VoiceResult
from app.models.users import User
from app.services.chatbot.pipeline import PRESETS
from app.services.chatbot.service import ChatbotError, ChatbotService
from app.services.chatbot.validate import DRIVING_SAFETY_NOTICE

voice_router = APIRouter(prefix="/chatbot", tags=["chatbot"])

_KOREAN_NUMBERS = {
    "하나": 1, "일": 1, "첫": 1, "둘": 2, "이": 2, "두": 2, "셋": 3, "삼": 3, "세": 3,
    "넷": 4, "사": 4, "네": 4, "다섯": 5, "오": 5, "여섯": 6, "육": 6,
}  # fmt: skip


class VoiceCommandRequest(BaseModel):
    recognized_text: Annotated[str, Field(min_length=1, max_length=100, description="STT 결과 (예: '3번')")]
    chat_session_id: int | None = None
    item_seqs: list[Annotated[str, Field(max_length=20)]] | None = None
    guide_id: str | None = Field(None, description="가이드에 연결된 대화면 처방 복용법을 함께 사용")


def parse_number(text: str) -> int | None:
    if m := re.search(r"(\d+)\s*(번|번째)?", text):
        return int(m.group(1))
    if m := re.search(r"(하나|다섯|여섯|첫|둘|두|셋|세|넷|네|일|이|삼|사|오|육)\s*(번|번째)", text):
        return _KOREAN_NUMBERS[m.group(1)]
    return None


def find_preset(text: str) -> tuple[dict[str, Any] | None, int | None]:
    compact = re.sub(r"\s", "", text)
    for preset in PRESETS:
        if any(re.sub(r"\s", "", phrase) == compact for phrase in preset.get("voice_trigger_phrases", [])):
            return preset, int(preset["button_number"])
    number = parse_number(text)
    matched: dict[str, Any] | None = None
    if number is not None:
        matched = next((p for p in PRESETS if p["button_number"] == number), None)
    return matched, number


@voice_router.post("/voice-commands")
async def voice_command(
    body: VoiceCommandRequest,
    user: Annotated[User, Depends(get_request_user)],
    service: Annotated[ChatbotService, Depends(ChatbotService)],
) -> Response:
    preset, number = find_preset(body.recognized_text)
    if preset is None:
        result = VoiceResult.NOT_RECOGNIZED if number is None else VoiceResult.INVALID_NUMBER
        session = (
            await ChatSession.get_or_none(id=body.chat_session_id, user_id=user.id) if body.chat_session_id else None
        )
        await VoiceCommandLog.create(
            user=user, session=session, recognized_text=body.recognized_text[:100], parsed_number=number, result=result
        )
        return Response(
            {
                "result": result,
                "parsed_number": number,
                "answer": None,
                "guide_text": f"1~{len(PRESETS)}번 중에서 다시 말씀해 주세요. 예: '1번'",
                "driving_safety_notice": DRIVING_SAFETY_NOTICE,
            }
        )
    try:
        answer = await service.send(
            user,
            ChatMessageRequest(
                chat_session_id=body.chat_session_id,
                question=preset["question_text"],
                preset_id=preset["preset_id"],
                input_mode=ChatInputType.VOICE,
                item_seqs=body.item_seqs,
                guide_id=body.guide_id,
            ),
        )
    except ChatbotError as e:
        return Response({"error_detail": e.message}, status_code=e.status_code)
    await VoiceCommandLog.create(
        user=user,
        session_id=answer.chat_session_id,
        message=await ChatMessage.get_or_none(id=answer.message_id),
        recognized_text=body.recognized_text[:100],
        parsed_number=number,
        result=VoiceResult.MATCHED,
    )
    return Response(
        {
            "result": VoiceResult.MATCHED,
            "parsed_number": number,
            "preset_id": preset["preset_id"],
            "answer": answer.model_dump(mode="json"),
            "guide_text": None,
            "driving_safety_notice": DRIVING_SAFETY_NOTICE,
        }
    )

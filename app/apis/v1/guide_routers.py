from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.dependencies.security import get_request_user
from app.models.guides import FeedbackReason, Guide, RatingType
from app.models.users import User
from app.services.compat import guide_spec_fields
from app.services.guides import GuideService

guide_router = APIRouter(prefix="/guides", tags=["guides"])


class GuideRequest(BaseModel):
    medication_ids: list[int] | None = Field(None, description="비우면 확인된(복용 중) 약 전체")
    regenerate: bool = Field(False, description="같은 입력이어도 새로 생성")


class FeedbackRequest(BaseModel):
    rating: RatingType
    reason: FeedbackReason | None = None
    comment: Annotated[str | None, Field(None, max_length=500)]


def guide_dict(g: Guide, *, with_content: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "guide_id": g.id,
        "status": g.status,
        "regenerated_from_id": g.regenerated_from_id,  # type: ignore[attr-defined]
        "model": g.model,
        "prompt_version": g.prompt_version,
        "latency_ms": g.latency_ms,
        "error_message": g.error_message,
        "created_at": g.created_at,
    }
    if with_content:
        data["content"] = g.content
        if g.content:
            data.update(guide_spec_fields(g))  # 프론트엔드 화면용 필드 (prescription_summary, medication_guides 등)
    return data


@guide_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def request_guide(
    body: GuideRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_request_user)],
    service: Annotated[GuideService, Depends(GuideService)],
) -> JSONResponse:
    """가이드 생성 요청. 새로 만들면 202 + guide_id(백그라운드 생성), 같은 입력의 기존 가이드가 있으면 200 + 결과."""
    guide, created = await service.request(user, body.medication_ids, body.regenerate)
    if created:
        background_tasks.add_task(service.generate, guide.id)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"guide_id": guide.id, "status": guide.status, "cached": False},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content=jsonable_encoder({**guide_dict(guide), "cached": True}))


@guide_router.get("")
async def list_guides(
    user: Annotated[User, Depends(get_request_user)],
    service: Annotated[GuideService, Depends(GuideService)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[dict[str, Any]]:
    """가이드 이력 (저장된 복약 기록 조회 대체)."""
    return [guide_dict(g, with_content=False) for g in await service.list_for_user(user, limit)]


@guide_router.get("/{guide_id}")
async def get_guide(
    guide_id: int,
    user: Annotated[User, Depends(get_request_user)],
    service: Annotated[GuideService, Depends(GuideService)],
) -> dict[str, Any]:
    return guide_dict(await service.get(user, guide_id))


@guide_router.post("/{guide_id}/feedback", status_code=status.HTTP_201_CREATED)
async def guide_feedback(
    guide_id: int,
    body: FeedbackRequest,
    user: Annotated[User, Depends(get_request_user)],
    service: Annotated[GuideService, Depends(GuideService)],
) -> dict[str, Any]:
    fb = await service.add_feedback(user, guide_id, body.rating, body.reason, body.comment)
    return {"feedback_id": fb.id, "detail": "피드백이 저장되었습니다."}

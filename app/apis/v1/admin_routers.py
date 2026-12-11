from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.core import config
from app.dependencies.security import get_admin_user
from app.models.chat import ChatMessage, ChatRole, MessageFeedback
from app.models.documents import OcrResult
from app.models.drugs import AliasType, DrugAlias
from app.models.guides import Guide, GuideFeedback, RatingType
from app.models.logs import DataSyncLog, ExternalApiLog
from app.models.users import User

admin_router = APIRouter(prefix="/admin", tags=["admin"])


def _p95(values: list[int]) -> int | None:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    return values[min(len(values) - 1, int(len(values) * 0.95))]


@admin_router.get("/health")
async def health(_: Annotated[User, Depends(get_admin_user)]) -> dict[str, Any]:
    """최근 24시간 외부 API 상태와 단계별 응답시간 P95 (평가 5-1 근거)."""
    since = datetime.now(config.TIMEZONE) - timedelta(hours=24)
    api_logs = await ExternalApiLog.filter(created_at__gte=since)
    providers: dict[str, dict[str, Any]] = {}
    for log in api_logs:
        p = providers.setdefault(log.provider, {"calls": 0, "success": 0, "latencies": []})
        p["calls"] += 1
        p["success"] += int(log.success)
        p["latencies"].append(log.latency_ms)
    ocr: list[Any] = await OcrResult.filter(created_at__gte=since).values_list("ocr_ms", "parse_ms")
    guide_ms: list[Any] = await Guide.filter(created_at__gte=since).values_list("latency_ms", flat=True)
    chat_ms: list[Any] = await ChatMessage.filter(created_at__gte=since, role=ChatRole.ASSISTANT).values_list(
        "latency_ms", flat=True
    )
    return {
        "window": "24h",
        "external_apis": {
            k: {
                "calls": v["calls"],
                "success_rate": round(v["success"] / v["calls"], 3),
                "p95_ms": _p95(v["latencies"]),
            }
            for k, v in providers.items()
        },
        "stages_p95_ms": {
            "ocr": _p95([o for o, _ in ocr]),
            "parse": _p95([p for _, p in ocr]),
            "guide_generation": _p95([int(x) for x in guide_ms if x is not None]),
            "chat_answer": _p95([int(x) for x in chat_ms if x is not None]),
        },
        "counts": {"ocr": len(ocr), "guides": len(guide_ms), "chat_answers": len(chat_ms)},
    }


@admin_router.get("/drugs/sync-logs")
async def sync_logs(_: Annotated[User, Depends(get_admin_user)]) -> list[dict[str, Any]]:
    """의약품 데이터 적재 이력 (적재는 의약품 DB 파트의 scripts/load_e_yak.py로 실행)."""
    logs = await DataSyncLog.all().order_by("-id").limit(20)
    return [
        {
            "sync_log_id": x.id,
            "source_name": x.source_name,
            "status": x.status,
            "rows_upserted": x.rows_upserted,
            "rows_failed": x.rows_failed,
            "started_at": x.started_at,
            "finished_at": x.finished_at,
        }
        for x in logs
    ]


def _rate_rows(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    """(모델, 프롬프트 버전)별 👍/👎 수·비율·👎 이유 집계."""
    groups: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in rows:
        key = tuple(r.get(k) for k in keys)
        g = groups.setdefault(key, {**dict(zip(keys, key, strict=True)), "up": 0, "down": 0, "down_reasons": {}})
        if r["rating"] == RatingType.UP:
            g["up"] += 1
        else:
            g["down"] += 1
            reason = r.get("reason") or "NONE"
            g["down_reasons"][reason] = g["down_reasons"].get(reason, 0) + 1
    for g in groups.values():
        total = g["up"] + g["down"]
        g["total"] = total
        g["up_rate"] = round(g["up"] / total, 3) if total else None
    return sorted(groups.values(), key=lambda g: -g["total"])


@admin_router.get("/feedback/summary")
async def feedback_summary(_: Annotated[User, Depends(get_admin_user)]) -> dict[str, Any]:
    """사용자 피드백 → 개선 근거 (평가 3-4).
    - 가이드: 모델·프롬프트 버전별 만족도 → 프롬프트 수정 전후 비교
    - 챗봇: 모델(LLM/규칙)별 만족도
    - '내용이 달라요' 피드백이 달린 가이드 목록 → 근거 데이터·규칙 점검 대상
    - 사용자 수정으로 학습된 약 이름 별칭 수 (OCR 매칭 개선)"""
    guide_rows = await GuideFeedback.all().values("rating", "reason", "model", "prompt_version")
    chat_rows = await MessageFeedback.all().values("rating", "reason", "model")
    wrong = (
        await GuideFeedback.filter(reason="WRONG_INFO", guide_id__isnull=False)
        .order_by("-id")
        .limit(20)
        .values("guide_id", "model", "prompt_version", "created_at")
    )
    return {
        "guides": _rate_rows(guide_rows, ("model", "prompt_version")),
        "chatbot": _rate_rows(chat_rows, ("model",)),
        "wrong_info_guides": wrong,
        "learned_aliases": await DrugAlias.filter(alias_type=AliasType.USER_CORRECTED).count(),
    }

"""서버 재시작으로 멈춘 OCR·가이드 작업 정리.

백그라운드 작업은 요청을 받은 워커 프로세스 안에서 돌기 때문에, 워커가 재시작되면 진행 중이던 작업이 사라지고
상태가 PENDING/PROCESSING으로 남는다. 일정 시간이 지난 작업은 실패로 바꿔 사용자가 다시 시도할 수 있게 한다.
- OCR: 원본 이미지를 저장하지 않으므로 서버가 다시 처리할 수 없음 → 다시 업로드 안내
- 가이드: 같은 입력으로 다시 요청하면 새로 생성됨 (실패한 가이드는 재사용하지 않음)
"""

from datetime import datetime, timedelta

from app.core import config, default_logger
from app.models.documents import Document, OcrResult
from app.models.enums import JobStatus
from app.models.guides import Guide

# 정상 처리는 수십 초 안에 끝남. 다른 워커에서 아직 처리 중인 작업을 건드리지 않도록 여유를 둔다
STALE_AFTER = timedelta(minutes=10)
DOCUMENT_STALE_MESSAGE = "서버 재시작 등으로 인식이 중단되었습니다. 사진을 다시 올려 주세요."
GUIDE_STALE_MESSAGE = "서버 재시작 등으로 생성이 중단되었습니다. 다시 요청해 주세요."
_RUNNING = (JobStatus.PENDING, JobStatus.PROCESSING)


def _cutoff(now: datetime | None = None) -> datetime:
    return (now or datetime.now(config.TIMEZONE)) - STALE_AFTER


async def fail_stale_documents(now: datetime | None = None, **filters: object) -> int:
    stale = await Document.filter(status__in=_RUNNING, created_at__lt=_cutoff(now), **filters)
    for document in stale:
        await OcrResult.create(document=document, engine="-", error_message=DOCUMENT_STALE_MESSAGE)
        document.status = JobStatus.FAILED
        await document.save(update_fields=["status"])
    return len(stale)


async def fail_stale_guides(now: datetime | None = None, **filters: object) -> int:
    return await Guide.filter(status__in=_RUNNING, created_at__lt=_cutoff(now), **filters).update(
        status=JobStatus.FAILED, error_message=GUIDE_STALE_MESSAGE
    )


async def recover_stale_jobs() -> None:
    """서버 시작 시 1회 실행."""
    documents, guides = await fail_stale_documents(), await fail_stale_guides()
    if documents or guides:
        default_logger.warning("멈춘 작업 실패 처리: 문서 %s건, 가이드 %s건", documents, guides)

from datetime import datetime, timedelta

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.core import config
from app.main import app
from app.models.documents import DocType, Document
from app.models.enums import JobStatus
from app.models.guides import Guide
from app.models.users import User
from app.services.recovery import DOCUMENT_STALE_MESSAGE, GUIDE_STALE_MESSAGE, recover_stale_jobs

GUEST = {"X-Session-Token": "sess_recovery1234"}


async def _jobs(user: User, minutes_ago: int) -> tuple[Document, Guide]:
    doc = await Document.create(
        user=user,
        upload_group_id="00000000-0000-0000-0000-000000000001",
        doc_type=DocType.PRESCRIPTION,
        mime_type="image/png",
        file_size=10,
        status=JobStatus.PROCESSING,
    )
    guide = await Guide.create(
        user=user, input_hash="x", input_snapshot={"medications": []}, model="m", prompt_version="v"
    )
    past = datetime.now(config.TIMEZONE) - timedelta(minutes=minutes_ago)
    await Document.filter(id=doc.id).update(created_at=past)
    await Guide.filter(id=guide.id).update(created_at=past)
    return doc, guide


class TestRecovery(TestCase):
    async def test_startup_recovery_skips_recent_jobs(self):
        user = await User.create(name="u", is_demo=True)
        old_doc, old_guide = await _jobs(user, 30)
        new_doc, new_guide = await _jobs(user, 1)
        await recover_stale_jobs()
        assert (await Document.get(id=old_doc.id)).status == JobStatus.FAILED
        assert (await Guide.get(id=old_guide.id)).error_message == GUIDE_STALE_MESSAGE
        # 다른 워커에서 아직 처리 중일 수 있는 최근 작업은 그대로
        assert (await Document.get(id=new_doc.id)).status == JobStatus.PROCESSING
        assert (await Guide.get(id=new_guide.id)).status == JobStatus.PENDING

    async def test_lazy_recovery_on_read(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/api/v1/records", headers=GUEST)  # 세션 사용자 생성
            user = await User.get(email__startswith="sess_recovery1234")
            doc, guide = await _jobs(user, 30)
            body = (await client.get(f"/api/v1/documents/{doc.id}", headers=GUEST)).json()
            assert body["status"] == "FAILED"
            assert body["ocr_result"]["error_message"] == DOCUMENT_STALE_MESSAGE
            g = (await client.get(f"/api/v1/guides/{guide.id}", headers=GUEST)).json()
            assert g["status"] == "FAILED"

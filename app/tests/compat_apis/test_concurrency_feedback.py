import asyncio
import time

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.main import app
from app.models.users import User, UserRole
from app.services.auth import AuthService
from app.services.documents import process_documents
from app.services.ocr_client import STUB_PRESCRIPTION_TEXT, OcrOutput
from app.tests.helpers import PNG_BYTES, seed_sample

GUEST = {"X-Session-Token": "sess_feedback1234"}


class SlowOcr:
    engine = "STUB"

    async def recognize(self, content: bytes, mime_type: str) -> OcrOutput:
        await asyncio.sleep(0.3)  # 외부 API 대기 흉내
        return OcrOutput(engine=self.engine, full_text=STUB_PRESCRIPTION_TEXT, avg_confidence=0.99)


class TestConcurrencyAndFeedback(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed_sample()

    async def test_multiple_images_processed_concurrently(self):
        from app.models.documents import DocType, Document

        user = await User.create(name="u", is_demo=True)
        docs = [
            await Document.create(
                user=user,
                upload_group_id="00000000-0000-0000-0000-000000000009",
                doc_type=DocType.PRESCRIPTION,
                mime_type="image/png",
                file_size=10,
            )
            for _ in range(3)
        ]
        contents = {d.id: PNG_BYTES for d in docs}
        started = time.perf_counter()
        await process_documents(contents, SlowOcr())
        elapsed = time.perf_counter() - started
        assert elapsed < 0.8  # 순차면 0.9초 이상
        assert contents == {}  # 처리 후 이미지 바이트 파기
        statuses = [(await Document.get(id=d.id)).status for d in docs]
        assert statuses == ["DONE"] * 3

    async def test_admin_feedback_summary(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            g = (
                await client.post(
                    "/api/v1/guides/generate",
                    headers=GUEST,
                    json={"confirmed_medications": [{"item_seq": "SAMPLE0003"}]},
                )
            ).json()
            await client.post(f"/api/v1/guides/{g['guide_id']}/feedback", headers=GUEST, json={"rating": "UP"})
            await client.post(
                f"/api/v1/guides/{g['guide_id']}/feedback",
                headers=GUEST,
                json={"rating": "DOWN", "reason": "WRONG_INFO"},
            )
            admin = await User.create(name="관리자", email="admin@example.com", role=UserRole.ADMIN)
            token = (await AuthService().issue_tokens(admin)).access_token
            denied = await client.get("/api/v1/admin/feedback/summary", headers=GUEST)
            assert denied.status_code == 403
            res = await client.get("/api/v1/admin/feedback/summary", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 200, res.text
        body = res.json()
        row = body["guides"][0]
        assert (row["up"], row["down"], row["up_rate"]) == (1, 1, 0.5)
        assert row["down_reasons"] == {"WRONG_INFO": 1}
        assert body["wrong_info_guides"][0]["guide_id"] == int(g["guide_id"])

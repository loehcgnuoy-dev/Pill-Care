"""가이드 서비스가 만든 가이드 ↔ 챗봇 연결 계약 테스트.

챗봇은 guides.input_snapshot.medications[].drug_id로 가이드의 약을 찾는다(chat_repository.guide_item_seqs).
이 스냅샷은 가이드 서비스(med_context.DrugContext.snapshot)가 만든다. 챗봇 테스트의 make_guide는 스냅샷을
직접 만들어서 형식이 바뀌어도 걸리지 않으므로, 여기서는 실제 업로드 → 확인 → 가이드 생성으로 만든 가이드를 쓴다.
스냅샷 형식을 바꿔 이 테스트가 깨지면 chat_repository.guide_item_seqs도 같이 맞춰야 한다.
"""

from unittest.mock import AsyncMock

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.main import app
from app.models.chat import ChatSession
from app.models.guides import Guide
from app.models.medications import Medication
from app.repositories.chat_repository import ChatRepository
from app.services.chatbot import llm
from app.tests.helpers import demo_headers, seed_sample, upload_prescription


class TestGuideChatContract(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed_sample()
        self._orig_parse = llm.parse
        llm.parse = AsyncMock(return_value=None)  # 규칙 기반 답변으로 고정

    async def asyncTearDown(self) -> None:
        llm.parse = self._orig_parse
        await super().asyncTearDown()

    async def test_chatbot_reads_drugs_from_service_made_guide(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = await demo_headers(client)
            upload = await upload_prescription(client, headers)
            doc_id = upload["documents"][0]["id"]
            meds = (await client.get("/api/v1/medications", headers=headers, params={"document_id": doc_id})).json()
            # 약 연결 안 된 직접 입력 항목도 하나 넣어 둠 (챗봇은 건너뛰어야 함)
            manual = await client.post("/api/v1/medications", headers=headers, json={"raw_name": "이름모를약"})
            assert manual.status_code == 201, manual.text
            await client.post(
                "/api/v1/medications/confirm", headers=headers, json={"medication_ids": [m["id"] for m in meds]}
            )

            created = await client.post("/api/v1/guides", headers=headers, json={})
            assert created.status_code in (200, 202), created.text
            guide_id = created.json()["guide_id"]
            guide = await Guide.get(id=guide_id)
            assert guide.status == "DONE"

            # 가이드에 들어간 약 = 확인된 복약 항목 중 약이 연결된 것 (입력 순서 유지)
            active = (
                await Medication.filter(user_id=guide.user_id, is_active=True).order_by("id").prefetch_related("drug")
            )  # type: ignore[attr-defined]
            expected = list(dict.fromkeys(m.drug.item_seq for m in active if m.drug))
            assert expected, "샘플 처방전에서 약이 하나 이상 연결돼야 함"
            assert await ChatRepository().guide_item_seqs(guide.id) == expected

            # guide_id만 보내도 가이드의 약 기준으로 상담 시작
            res = await client.post(
                "/api/v1/chatbot/messages",
                headers=headers,
                json={"guide_id": guide_id, "question": "운전할 때 주의할 사항이 있나요?", "preset_id": "Q2"},
            )
            assert res.status_code == 200, res.text
            assert [d["item_seq"] for d in res.json()["selected_drugs"]] == expected
            session = await ChatSession.get(id=res.json()["chat_session_id"])
            assert session.guide_id == guide.id  # type: ignore[attr-defined]

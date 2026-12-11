"""LLM 가이드 생성: 검증 통과 문장만 반영, 실패 시 템플릿, 같은 입력 재사용."""

from unittest.mock import AsyncMock, patch

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.main import app
from app.services.guide_llm import GuideText, LifeTip, MedicationText
from app.tests.helpers import seed_sample

GUEST = {"X-Session-Token": "sess_llmguide1234"}
SEQS = ["SAMPLE0001", "SAMPLE0003"]


def llm_out(amlo_tip: str = "어지러움이 느껴지면 운전을 미루고 의사·약사와 상의하세요.") -> GuideText:
    return GuideText(
        overall_summary="처방받은 약 중 코메키나캡슐에 운전 회피 안내가 있어요. 복용 기간 동안 운전 일정을 조절해 보세요.",
        medications=[
            MedicationText(item_seq="SAMPLE0001", easy_summary="혈압을 낮추는 약이에요.", driving_tip=amlo_tip),
            MedicationText(
                item_seq="SAMPLE0003",
                easy_summary="감기 증상을 줄이는 약이에요.",
                driving_tip="졸음이 올 수 있다는 공식 안내가 있어요. 복용 후에는 운전을 피하세요.",
            ),
        ],
        life_tips=[
            LifeTip(title="야간 운전 전 확인", body="야간 근무 전에 졸음이 있는지 먼저 확인하세요.", basis="생활정보")
        ],
    )


async def make_guide(client: AsyncClient) -> dict:
    await client.put(
        "/api/v1/drivers/profile",
        headers=GUEST,
        json={
            "occupation": "야간 택시 기사",
            "discomfort_symptoms": ["감기약 먹고 졸음"],
            "supplements": ["오메가3"],
            "consent_to_use": True,
        },
    )
    res = await client.post(
        "/api/v1/guides/generate", headers=GUEST, json={"confirmed_medications": [{"item_seq": s} for s in SEQS]}
    )
    assert res.status_code == 200, res.text
    # 응답은 템플릿 가이드(바로 반환), LLM 문장은 응답 뒤 백그라운드에서 채움 → 다시 조회
    return (await client.get(f"/api/v1/guides/{res.json()['guide_id']}", headers=GUEST)).json()


class TestGuideLlm(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed_sample()

    async def test_llm_text_applied_and_cached(self):
        parse = AsyncMock(return_value=llm_out())
        with (
            patch("app.services.chatbot.llm.is_available", return_value=True),
            patch("app.services.chatbot.llm.parse", parse),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                g = await make_guide(client)
                again = await make_guide(client)
        assert g["generation"]["engine"] == "llm"
        assert g["generation"]["fallback"] == []
        assert "llm_ms" in g["generation"]
        amlo = next(m for m in g["medication_guides"] if m["item_seq"] == "SAMPLE0001")
        assert amlo["easy_summary"] == "혈압을 낮추는 약이에요."
        assert amlo["driving_guide_plain"].startswith("어지러움이 느껴지면")
        assert "AI_GENERATED" in amlo["source_labels"]
        assert amlo["driving_caution_code"] == "DW-03"  # 분류는 LLM이 아니라 규칙 결과
        assert g["life_guides"][0]["ai_generated"] is True
        assert g["overall_summary"].startswith("처방받은 약 중")
        # LLM 입력에 생활정보(불편한 증상·함께 먹는 약)가 들어감
        sent = parse.call_args.args[1]
        assert "감기약 먹고 졸음" in sent and "오메가3" in sent
        # 같은 입력이면 저장된 가이드 재사용 (LLM 재호출 없음 → 결과 편차 없음)
        assert again["guide_id"] == g["guide_id"]
        assert again["medication_guides"] == g["medication_guides"]
        assert parse.await_count == 1

    async def test_unsafe_or_ungrounded_text_falls_back(self):
        # 운전 가능 단정 + 입력에 없는 숫자(5번) → 그 약만 템플릿 문장 유지
        bad = llm_out(amlo_tip="하루 5번 먹어도 운전해도 됩니다.")
        with (
            patch("app.services.chatbot.llm.is_available", return_value=True),
            patch("app.services.chatbot.llm.parse", AsyncMock(return_value=bad)),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                g = await make_guide(client)
        assert g["generation"]["fallback"] == ["medication:SAMPLE0001"]
        amlo = next(m for m in g["medication_guides"] if m["item_seq"] == "SAMPLE0001")
        assert "운전해도 됩니다" not in amlo["driving_guide_plain"]
        assert "AI_GENERATED" not in amlo["source_labels"]
        comekina = next(m for m in g["medication_guides"] if m["item_seq"] == "SAMPLE0003")
        assert "AI_GENERATED" in comekina["source_labels"]

    async def test_llm_failure_uses_template(self):
        with (
            patch("app.services.chatbot.llm.is_available", return_value=True),
            patch("app.services.chatbot.llm.parse", AsyncMock(return_value=None)),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                g = await make_guide(client)
        assert g["generation"]["engine"] == "template"
        assert g["generation"]["reason"] == "llm_unavailable"
        titles = [t["title"] for t in g["life_guides"]]
        # 템플릿도 생활정보 반영
        assert "함께 먹는 약 확인" in titles and "불편한 증상 기록" in titles

    async def test_profile_extra_fields_saved(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await make_guide(client)
            profile = (await client.get("/api/v1/drivers/profile", headers=GUEST)).json()
        assert profile["discomfort_symptoms"] == ["감기약 먹고 졸음"]
        assert profile["supplements"] == ["오메가3"]

    async def test_first_response_is_template_then_enhanced(self):
        with (
            patch("app.services.chatbot.llm.is_available", return_value=True),
            patch("app.services.chatbot.llm.parse", AsyncMock(return_value=llm_out())),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                res = await client.post(
                    "/api/v1/guides/generate",
                    headers=GUEST,
                    json={"confirmed_medications": [{"item_seq": s} for s in SEQS]},
                )
                first = res.json()
                later = (await client.get(f"/api/v1/guides/{first['guide_id']}", headers=GUEST)).json()
        assert first["generation"] == {"engine": "template", "ai_pending": True}
        assert first["medication_guides"][0]["driving_caution_code"]  # 템플릿만으로도 화면 완성
        assert later["generation"]["engine"] == "llm"

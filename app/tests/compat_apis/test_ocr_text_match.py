"""제품명이 없는 포장 면(성분표·효능·용법) 텍스트 매칭.

실사진: 자이데나정200밀리그램 상자의 성분표 면 (원료약품 및 분량, 효능·효과, 용법·용량, 저장방법만 있고 제품명 없음).
"""

import json
from pathlib import Path
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.main import app
from app.models.drugs import Drug, DrugText, TextSection, TextSource
from app.services import ocr_text_match, ocr_yejin
from app.services.drug_text import normalize_name
from app.services.ocr_client import output_from_payload
from app.tests.helpers import PNG_BYTES

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
EFFICACY = "발기부전의 치료"
DOSAGE = (
    "성인남성에서 예상되는 성행위 약 30분에서 12시간 전에 100mg을 1회 복용합니다. 최대 권장 투여회수는 1일 1회입니다. "
    "200mg으로의 증량은 100mg에 대한 이상반응 등을 충분히 확인한 후, 신중히 고려하여야 합니다."
)
PRODUCTS = [
    ("T0030", "자이데나정200밀리그램(유데나필)", EFFICACY, DOSAGE),
    ("T0031", "자이데나정100밀리그램(유데나필)", EFFICACY, DOSAGE),
    ("T0032", "코푸시럽", "기침, 가래", "1회 15mL를 1일 3회 복용합니다."),
]


def clova(name: str) -> dict:
    return json.loads((FIXTURES / "clova" / f"{name}.json").read_text(encoding="utf-8"))


async def seed() -> None:
    for seq, name, eff, dos in PRODUCTS:
        drug = await Drug.create(
            item_seq=seq, item_name=name, item_name_normalized=normalize_name(name), is_prescription=True
        )
        for section, text in ((TextSection.EFFICACY, eff), (TextSection.DOSAGE, dos)):
            await DrugText.create(drug=drug, section=section, source=TextSource.MFDS_PERMIT, raw_text=text)


def test_sections_and_ingredients():
    secs = ocr_text_match.sections("【효능·효과】 발기부전의 치료 【용법 · 용량】 1일 1회 [저장방법] 실온보관")
    assert secs["eff"].strip().startswith("발기부전") and "1일 1회" in secs["dos"] and "실온" in secs["store"]
    assert ocr_text_match.ingredients_of("오구멘틴정375밀리그램(아목시실린·클라불란산칼륨(2:1))") == [
        "아목시실린",
        "클라불란산칼륨",
    ]


class TestTextMatch(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed()

    async def test_back_panel_without_name(self):
        payload = clova("zydena_back")
        hits, info = await ocr_text_match.text_candidates(ocr_yejin.pages_from_payload(payload))
        assert info["ingredients"] == ["유데나필"]
        assert [h["item_seq"] for h in hits] == ["T0030", "T0031"]  # 사진 함량 200mg → 200mg 제품이 1순위
        assert hits[0]["strength_status"] == "matched" and hits[0]["score"] < 1.0  # 자동 확정 안 됨

    async def test_upload_back_panel_needs_confirm(self):
        class FakeClova:
            engine = "CLOVA"

            async def recognize(self, content: bytes, mime_type: str):
                return output_from_payload(self.engine, clova("zydena_back"))

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with patch("app.apis.v1.compat_routers.get_ocr_client", return_value=FakeClova()):
                res = await client.post(
                    "/api/v1/ocr/prescriptions",
                    headers={"X-Session-Token": "sess_textmatch1234"},
                    data={"document_type": "DRUG_PACKAGE"},
                    files=[("images", ("back.jpg", PNG_BYTES, "image/png"))],
                )
        assert res.status_code == 200, res.text
        items = res.json()["extracted_items"]
        assert len(items) == 1 and "유데나필" in items[0]["drug_name"]
        assert items[0]["match_status"] == "NEEDS_CONFIRM"
        assert items[0]["candidates"][0]["item_seq"] == "T0030"

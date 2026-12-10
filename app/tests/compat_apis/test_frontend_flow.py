"""frontend/js/api.js가 호출하는 주소·요청 형식 그대로 전체 흐름을 확인한다."""

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.main import app
from app.models.medications import MedicationCorrection
from app.models.users import User
from app.services import ocr_v97
from app.services.ocr_client import output_from_payload
from app.tests.helpers import PNG_BYTES, seed_sample

GUEST = {"X-Session-Token": "sess_0123456789abcdef"}


def clova_payload(lines: list[str]) -> dict:
    fields, y = [], 10
    for line in lines:
        x = 20
        for word in line.split():
            w = len(word) * 12
            box = [{"x": x, "y": y}, {"x": x + w, "y": y}, {"x": x + w, "y": y + 16}, {"x": x, "y": y + 16}]
            fields.append({"inferText": word, "inferConfidence": 0.98, "boundingPoly": {"vertices": box}})
            x += w + 10
        y += 30
    return {"images": [{"inferResult": "SUCCESS", "fields": fields}]}


class TestFrontendFlow(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed_sample()

    async def test_guest_scan_confirm_guide_record(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 비로그인: 같은 세션 토큰이면 같은 임시 사용자
            upload = await client.post(
                "/api/v1/ocr/prescriptions",
                headers=GUEST,
                data={"document_type": "PRESCRIPTION"},
                files=[("images", ("rx.png", PNG_BYTES, "image/png"))],
            )
            assert upload.status_code == 200, upload.text
            body = upload.json()
            assert body["extracted_metadata"]["hospital_name"] == "○○내과의원"
            assert body["extracted_metadata"]["prescribed_date"] == "2026-11-24"
            items = {i["drug_name"]: i for i in body["extracted_items"]}
            amlo = items["아모디핀정 5mg"]
            assert amlo["match_status"] == "AUTO_MATCHED"
            assert amlo["candidates"][0]["item_seq"] == "SAMPLE0001"
            assert amlo["prescribed_dosage"]["times_per_day"] == 2
            assert items["메트포르민정 5OOmg"]["requires_user_confirmation"] is True
            assert await User.filter(is_demo=True).count() == 1

            # 1차 확인: 메트포르민 함량 수정 + 후보 선택, 약 1개 직접 추가
            session_id = body["session_id"]
            confirmed_items = []
            for it in body["extracted_items"]:
                name = "메트포르민정 500mg" if it["drug_name"].startswith("메트포르민") else it["drug_name"]
                confirmed_items.append(
                    {
                        "item_index": it["item_index"],
                        "selected_item_seq": it["candidates"][0]["item_seq"],
                        "drug_name": name,
                        "prescribed_dosage": it["prescribed_dosage"],
                        "user_confirmed": True,
                    }
                )
            confirmed_items.append(
                {"item_index": None, "selected_item_seq": "SAMPLE0005", "drug_name": "타이레놀", "user_confirmed": True}
            )
            patch = await client.patch(
                f"/api/v1/ocr/sessions/{session_id}/items",
                headers=GUEST,
                json={
                    "hospital_name": "○○내과의원",
                    "prescribed_date": "2026-11-24",
                    "confirmed_items": confirmed_items,
                },
            )
            assert patch.status_code == 200, patch.text
            assert patch.json()["all_confirmed"] is True
            assert len(patch.json()["medication_ids"]) == 4
            assert await MedicationCorrection.filter(field="raw_name", after_value="메트포르민정 500mg").exists()
            # 처방 수치를 그대로 보냈으면 수정 이력이 생기지 않아야 함 (float → Decimal 비교)
            assert not await MedicationCorrection.filter(field="dose_per_time").exists()

            seqs = [c["selected_item_seq"] for c in confirmed_items]
            analysis = await client.post(
                "/api/v1/analysis/driving-cautions", headers=GUEST, json={"session_id": session_id, "item_seqs": seqs}
            )
            assert analysis.status_code == 200, analysis.text

            guide_req = {
                "session_id": session_id,
                "hospital_name": "○○내과의원",
                "prescribed_date": "2026-11-24",
                "confirmed_medications": [{"item_seq": s, "prescribed_dosage_raw": None} for s in seqs],
            }
            guide = await client.post("/api/v1/guides/generate", headers=GUEST, json=guide_req)
            assert guide.status_code == 200, guide.text
            g = guide.json()
            assert g["prescription_summary"]["hospital_name"] == "○○내과의원"
            assert g["prescription_summary"]["total_drug_count"] == 4
            codes = {m["item_seq"]: m["driving_caution_code"] for m in g["medication_guides"]}
            assert codes["SAMPLE0003"] == "DW-01"
            assert codes["SAMPLE0005"] == "DW-04"
            assert g["medication_guides"][0]["dosage_card"]["dose_per_intake"]
            assert g["symptom_safety_checklist"]
            # 같은 입력이면 같은 가이드 재사용 (추가 생성 없음)
            again = await client.post("/api/v1/guides/generate", headers=GUEST, json=guide_req)
            assert again.json()["guide_id"] == g["guide_id"]

            fetched = (await client.get(f"/api/v1/guides/{g['guide_id']}", headers=GUEST)).json()
            assert fetched["medication_guides"] == g["medication_guides"]
            assert fetched["prescription_summary"]["prescribed_date"] == "2026-11-24"

            # 챗봇은 기존 /chatbot 그대로 (세션 토큰으로 인증)
            presets = await client.get("/api/v1/chatbot/presets", headers=GUEST, params={"guide_id": g["guide_id"]})
            assert presets.status_code == 200

            # 기록 저장·목록·삭제
            no_consent = await client.post("/api/v1/records", headers=GUEST, json={"guide_id": g["guide_id"]})
            assert no_consent.status_code == 400
            saved = await client.post(
                "/api/v1/records", headers=GUEST, json={"guide_id": g["guide_id"], "consent_to_store": True}
            )
            assert saved.status_code == 201, saved.text
            records = (await client.get("/api/v1/records", headers=GUEST)).json()
            assert records["total_count"] == 1
            assert records["records"][0]["overall_caution_code"] == "DW-01"
            assert len(records["records"][0]["drug_names"]) == 4
            deleted = await client.delete(f"/api/v1/records/{saved.json()['record_id']}", headers=GUEST)
            assert deleted.status_code == 200
            assert (await client.get("/api/v1/records", headers=GUEST)).json()["total_count"] == 0
            # 다른 세션 토큰은 다른 사용자 → 가이드 조회 불가
            other = await client.get(f"/api/v1/guides/{g['guide_id']}", headers={"X-Session-Token": "sess_other1234"})
            assert other.status_code == 404

    async def test_profile_and_consultation(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/api/v1/drivers/profile", headers=GUEST)).status_code == 404
            no_consent = await client.put("/api/v1/drivers/profile", headers=GUEST, json={"occupation": "택시 기사"})
            assert no_consent.status_code == 400
            put = await client.put(
                "/api/v1/drivers/profile",
                headers=GUEST,
                json={
                    "occupation": "야간 택시 기사",
                    "work_start_time": "22:00",
                    "work_end_time": "06:00",
                    "daily_driving_hours": 8,
                    "driving_frequency": "DAILY",
                    "consent_to_use": True,
                },
            )
            assert put.status_code == 200, put.text
            profile = (await client.get("/api/v1/drivers/profile", headers=GUEST)).json()
            assert profile["work_start_time"] == "22:00"
            assert profile["daily_driving_hours"] == 8

            q = await client.post(
                "/api/v1/consultations/questions/generate",
                headers=GUEST,
                json={"driver_profile_id": profile["profile_id"], "user_concern": "졸음이 와요"},
            )
            assert q.status_code == 200, q.text
            data = q.json()
            assert data["card_news_slides"][0]["title"] == "저의 상황"
            assert "졸음이 와요" in data["full_question_text"]
            exported = await client.get(
                f"/api/v1/consultations/questions/{data['question_id']}/export",
                headers=GUEST,
                params={"format": "pdf"},
            )
            assert exported.status_code == 200
            assert "attachment" in exported.headers["content-disposition"]

    async def test_accounts_signup_login(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            body = {
                "consents": [
                    {"consent_type": t, "agreed": True}
                    for t in ["TERMS", "PRIVACY", "SENSITIVE_HEALTH_INFO", "AI_NOTICE", "AGE_14_PLUS"]
                ],
                "email": "front@example.com",
                "password": "Password123!",
                "nickname": "프론트",
                "driver_type": "PRIVATE",
            }
            no_consent = await client.post("/api/v1/accounts/signup", json={**body, "consents": body["consents"][:4]})
            assert no_consent.status_code == 400
            assert (await client.post("/api/v1/accounts/signup", json=body)).status_code == 201
            from app.models.users import UserConsent

            assert await UserConsent.filter(user__email="front@example.com").count() == 5
            assert (await client.post("/api/v1/accounts/signup", json=body)).status_code == 409
            login = await client.post(
                "/api/v1/accounts/login",
                json={"login_type": "EMAIL", "email": "front@example.com", "password": "Password123!"},
            )
            assert login.status_code == 200, login.text
            assert login.json()["expires_in"] > 0
            me = await client.get(
                "/api/v1/users/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}
            )
            assert me.status_code == 200

    async def test_bad_session_token(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bad = await client.get("/api/v1/records", headers={"X-Session-Token": "x"})
            assert bad.status_code == 401
            assert (await client.get("/api/v1/records")).status_code == 401


class TestOcrV97Adapter(TestCase):
    def test_v97_module_loads(self):
        assert ocr_v97.load_v97() is not None

    def test_to_item(self):
        item = ocr_v97.to_item(
            {
                "drug_name": "코메키나캡슐",
                "dose_per_time": "1캡슐",
                "times_per_day": "3회",
                "days": "3일",
                "timing": "식후30분",
            }
        )
        assert item is not None
        assert item.dose_per_time == 1
        assert item.dose_unit == "캡슐"
        assert item.times_per_day == 3
        assert item.total_days == 3
        assert item.route == "식후30분"
        assert ocr_v97.to_item({"drug_name": ""}) is None

    def test_output_from_payload(self):
        output = output_from_payload("CLOVA", clova_payload(["처방전", "교부일 2026-11-24", "코메키나캡슐 1일 3회"]))
        assert output.avg_confidence == 0.98
        assert "코메키나캡슐" in output.full_text
        assert output.raw_response["v97"]["schema_version"] == "ocr_v9.7"

    async def test_v97_parser_keeps_rule_metadata(self):
        result = {"medications": [{"drug_name": "아모디핀정5밀리그램", "dose_per_time": "1정", "times_per_day": "2회"}]}
        parsed = await ocr_v97.V97PrescriptionParser(result).parse("○○내과의원\n교부일 2026-11-24")
        assert parsed.institution_name == "○○내과의원"
        assert str(parsed.issued_date) == "2026-11-24"
        assert parsed.items[0].raw_name == "아모디핀정5밀리그램"
        empty = await ocr_v97.V97PrescriptionParser({"medications": []}).parse("코메키나캡슐 1일 3회 1캡슐 3일분")
        assert empty.items[0].raw_name == "코메키나캡슐"  # v9.7 후보가 없으면 규칙 파서 결과


class FakeV97Client:
    """CLOVA 대신 v9.7 결과를 돌려주는 OCR 클라이언트 (약봉투 사진 가정)."""

    engine = "CLOVA"

    async def recognize(self, content: bytes, mime_type: str):
        from app.services.ocr_client import OcrOutput

        v97 = {
            "detected_type": "medicine_bag",
            "classification_requires_review": False,
            "medications": [
                {
                    "drug_name": "코메키나캡슐",
                    "dose_per_time": "1캡슐",
                    "times_per_day": "3회",
                    "days": "3일",
                    "ocr_confidence_min": 0.97,
                },
                {
                    "drug_name": "아모디핀정 5mg",
                    "dose_per_time": "1정",
                    "times_per_day": "2회",
                    "days": "30일",
                    "ocr_confidence_min": 0.41,
                    "possible_repeat": True,
                },
            ],
            "notices": [{"text": "졸음이 올 수 있으니 운전에 주의하세요 010-1234-5678"}],
            "warnings": [{"reason": "no_aligned_numeric_table_headers"}],
        }
        text = (
            "○○약국\n조제일 2026-11-24\n환자 김지민\n코메키나캡슐 1캡슐 3회 3일\n졸음이 올 수 있으니 운전에 주의하세요"
        )
        return OcrOutput(engine=self.engine, full_text=text, avg_confidence=0.9, raw_response={"v97": v97})


class TestIntegrationUpgrades(TestCase):
    """통합 브랜치 보강: OCR v9.7 정보 활용, 의약품 DB 부작용·성분 활용, 챗봇 처방 복용법."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        await seed_sample()
        from app.models.drugs import Drug, DrugAction, DrugIngredient, DrugSideEffect, TextSection

        comekina = await Drug.get(item_seq="SAMPLE0003")
        for seq, (effect, easy) in enumerate([("졸음", "졸림"), ("구역", "메스꺼움"), ("어지러움", None)], 1):
            await DrugSideEffect.create(drug=comekina, seq=seq, kind="부작용", effect=effect, easy_term=easy)
        await DrugIngredient.create(drug=comekina, ingredient_name="메틸에페드린염산염", amount=25, unit="mg")
        await DrugAction.create(
            drug=comekina, seq=1, section=TextSection.INTERACTION, target="다른 감기약", action_type="함께 복용 금지"
        )

    async def test_v97_metadata_in_ocr_response_and_guide(self):
        from unittest.mock import patch

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with patch("app.apis.v1.compat_routers.get_ocr_client", return_value=FakeV97Client()):
                upload = await client.post(
                    "/api/v1/ocr/prescriptions",
                    headers=GUEST,
                    data={"document_type": "PRESCRIPTION"},
                    files=[("images", ("bag.png", PNG_BYTES, "image/png"))],
                )
            assert upload.status_code == 200, upload.text
            body = upload.json()
            items = {i["drug_name"]: i for i in body["extracted_items"]}
            # 약 이름 인식 신뢰도가 낮으면 '미확인' + 자동 연결 금지
            amlo = items["아모디핀정 5mg"]
            assert amlo["ocr_confidence"] == 0.41
            assert amlo["unconfirmed_fields"][0] == "drug_name"
            assert amlo["match_status"] == "NEEDS_CONFIRM"
            assert amlo["possible_repeat"] is True
            assert items["코메키나캡슐"]["match_status"] == "AUTO_MATCHED"
            # 처방전을 골랐는데 약봉투로 분류 → 확인 문구
            assert body["document_type_checks"][0]["mismatch"] is True
            assert "약봉투" in body["image_quality"]["message"]
            # 주의문구는 개인정보(전화번호)를 가린 채로
            assert body["document_notices"] == ["졸음이 올 수 있으니 운전에 주의하세요 010-****-5678"]
            assert body["review_reasons"] == []  # requires_review 없는 경고는 사유로 올리지 않음

            confirmed = [
                {
                    "item_index": i["item_index"],
                    "selected_item_seq": i["candidates"][0]["item_seq"],
                    "drug_name": i["drug_name"],
                    "prescribed_dosage": i["prescribed_dosage"],
                }
                for i in body["extracted_items"]
            ]
            patch_res = await client.patch(
                f"/api/v1/ocr/sessions/{body['session_id']}/items", headers=GUEST, json={"confirmed_items": confirmed}
            )
            assert patch_res.status_code == 200, patch_res.text
            seqs = [c["selected_item_seq"] for c in confirmed]
            guide = await client.post(
                "/api/v1/guides/generate",
                headers=GUEST,
                json={"session_id": body["session_id"], "confirmed_medications": [{"item_seq": s} for s in seqs]},
            )
            g = guide.json()
            checklist = g["symptom_safety_checklist"]
            # 의약품 DB 부작용 데이터 → 운전 관련 증상만 골라 약별 안내
            assert checklist[0].startswith("코메키나캡슐: 알려진 부작용 중 졸음, 어지러움")
            assert "약봉투 안내: 졸음이 올 수 있으니 운전에 주의하세요 010-****-5678" in checklist
            comekina = next(m for m in g["medication_guides"] if m["item_seq"] == "SAMPLE0003")
            assert comekina["side_effects"] == ["졸음(졸림)", "구역(메스꺼움)", "어지러움"]

            # 챗봇 Q3: 처방 복용법을 먼저 보여주고, 세션을 가이드에 연결
            chat = await client.post(
                "/api/v1/chatbot/messages",
                headers=GUEST,
                json={
                    "guide_id": g["guide_id"],
                    "item_seqs": ["SAMPLE0003"],
                    "preset_id": "Q3",
                    "question": "처방전에는 언제 먹으라고 적혀 있나요?",
                    "input_mode": "BUTTON",
                },
            )
            assert chat.status_code == 200, chat.text
            answer = chat.json()["answer"]
            assert answer.startswith("처방전(직접 확인한 내용) 기준:")
            assert "코메키나캡슐: 1회 1캡슐, 하루 3번, 3일분" in answer
            from app.models.chat import ChatSession

            session = await ChatSession.get(id=chat.json()["chat_session_id"])
            assert str(session.guide_id) == g["guide_id"]  # type: ignore[attr-defined]
            # 다른 사용자의 가이드 번호를 보내면 연결하지 않음
            other = await client.post(
                "/api/v1/chatbot/messages",
                headers={"X-Session-Token": "sess_other1234"},
                json={
                    "guide_id": g["guide_id"],
                    "item_seqs": ["SAMPLE0003"],
                    "preset_id": "Q3",
                    "question": "처방전에는 언제 먹으라고 적혀 있나요?",
                },
            )
            assert not other.json()["answer"].startswith("처방전(직접 확인한 내용)")

    async def test_drug_detail_uses_ingredients_and_actions(self):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            detail = (await client.get("/api/v1/drugs/SAMPLE0003", headers=GUEST)).json()
            assert detail["main_ingredients"] == ["메틸에페드린염산염"]
            assert detail["strength"] == "25mg"
            assert detail["dur_info"] == ["다른 감기약: 함께 복용 금지"]
            plain = (await client.get("/api/v1/drugs/SAMPLE0005", headers=GUEST)).json()
            assert plain["dur_info"] == []

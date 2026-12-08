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
                "email": "front@example.com",
                "password": "Password123!",
                "nickname": "프론트",
                "driver_type": "PRIVATE",
            }
            assert (await client.post("/api/v1/accounts/signup", json=body)).status_code == 201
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

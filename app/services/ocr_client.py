"""OCR 엔진 연결부.

CLOVA_OCR_URL·CLOVA_OCR_SECRET이 있으면 ClovaOcrClient(CLOVA General OCR V2 + OCR 파트 v9.7 파서),
없으면 개발용 StubOcrClient를 쓴다. 백엔드 흐름(상태 변경·결과 저장)은 documents.process_document.
"""

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core import config
from app.services import ocr_v97


@dataclass(frozen=True)
class OcrOutput:
    engine: str
    full_text: str
    avg_confidence: float | None = None
    raw_response: dict[str, Any] = field(default_factory=dict)


class OcrClient(Protocol):
    engine: str

    async def recognize(self, content: bytes, mime_type: str) -> OcrOutput: ...


# 개발용 고정 OCR 결과: 샘플 의약품(app/scripts/sample_data.py)과 연결되도록 작성. 2번째 줄은 OCR 오인식(5OOmg) 예시
STUB_PRESCRIPTION_TEXT = """처 방 전
교부일 2026-11-24
환자명 김지민   ○○내과의원
아모디핀정 5mg 1일 2회 1정 식후 30분 30일분
메트포르민정 5OOmg 1일 1회 1정 저녁 식사 직후 30일분
코메키나캡슐 1일 3회 1캡슐 식후 30분 3일분
조제 시 참고사항 없음"""


class StubOcrClient:
    """CLOVA 연동 전 개발·테스트용. 업로드 → 상태 조회 흐름을 프론트에서 먼저 붙여볼 수 있게 고정 결과를 반환."""

    engine = "STUB"

    async def recognize(self, content: bytes, mime_type: str) -> OcrOutput:
        return OcrOutput(
            engine=self.engine,
            full_text=STUB_PRESCRIPTION_TEXT,
            avg_confidence=0.99,
            raw_response={"stub": True, "bytes": len(content), "mime_type": mime_type},
        )


_CLOVA_FORMATS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "png", "application/pdf": "pdf"}


class ClovaOcrClient:
    """CLOVA General OCR V2 호출. 요청 형식은 OCR/scripts/11_clova_v9_7_incoming.py와 같음.
    raw_response는 v9.7 파싱에만 쓰고 DB에는 저장하지 않는다 (documents.process_document)."""

    engine = "CLOVA"

    def __init__(self, url: str, secret: str, timeout: float = 60.0):
        self.url = url
        self.secret = secret
        self.timeout = timeout

    async def recognize(self, content: bytes, mime_type: str) -> OcrOutput:
        fmt = _CLOVA_FORMATS.get(mime_type, "jpg")
        message = {
            "version": "V2",
            "requestId": str(uuid.uuid4()),
            "timestamp": int(time.time() * 1000),
            "images": [{"format": fmt, "name": "upload"}],
        }
        started = time.perf_counter()
        status_code: int | None = None
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                reply = await client.post(
                    self.url,
                    headers={"X-OCR-SECRET": self.secret},
                    data={"message": json.dumps(message)},
                    files={"file": (f"upload.{fmt}", content, mime_type)},
                )
            status_code = reply.status_code
            reply.raise_for_status()
            payload = reply.json()
        except Exception as exc:
            await _log_call(started, False, status_code, f"{type(exc).__name__}")
            raise
        await _log_call(started, True, status_code, None)
        images = payload.get("images") or []
        if not images or any(img.get("inferResult") != "SUCCESS" for img in images):
            raise ValueError("CLOVA OCR inferResult가 SUCCESS가 아닙니다.")
        return output_from_payload(self.engine, payload)


async def _log_call(started: float, success: bool, status_code: int | None, error: str | None) -> None:
    """외부 API 호출 기록 (관리자 /admin/health의 CLOVA 성공률·P95 근거). 기록 실패는 무시."""
    from app.models.logs import ApiProvider, ExternalApiLog

    try:
        await ExternalApiLog.create(
            provider=ApiProvider.CLOVA_OCR,
            endpoint="general",
            success=success,
            status_code=status_code,
            latency_ms=int((time.perf_counter() - started) * 1000),
            error_message=error,
        )
    except Exception:  # noqa: BLE001, S110 - 로그 기록 실패가 OCR을 막지 않게
        pass


def output_from_payload(engine: str, payload: dict[str, Any]) -> OcrOutput:
    fields_ = [f for img in payload.get("images", []) for f in img.get("fields", [])]
    confidences = [float(f["inferConfidence"]) for f in fields_ if isinstance(f.get("inferConfidence"), int | float)]
    v97 = ocr_v97.parse_payload(payload)
    text = ocr_v97.lines_text(v97) if v97 else " ".join(f.get("inferText", "") for f in fields_)
    return OcrOutput(
        engine=engine,
        full_text=text,
        avg_confidence=round(sum(confidences) / len(confidences), 3) if confidences else None,
        raw_response={"clova": payload, "v97": v97},
    )


def get_ocr_client() -> OcrClient:
    if config.CLOVA_OCR_URL and config.CLOVA_OCR_SECRET:
        return ClovaOcrClient(config.CLOVA_OCR_URL, config.CLOVA_OCR_SECRET)
    return StubOcrClient()

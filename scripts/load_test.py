"""주요 API 응답시간 P95 측정 (평가 5-1 근거). 서버를 띄운 뒤 실행한다.

사용법:
    uv run python scripts/load_test.py --base http://localhost:8000 --requests 50 --concurrency 10
    uv run python scripts/load_test.py --base https://배포주소 --image Claude\\ outputs/test_prescription.png --out p95.md
- 비로그인 세션 토큰으로 실행 (임시 사용자 1명 생성)
- 측정 API: 약 검색·상세, 운전 주의 분석, 가이드 생성(같은 입력 재사용)·조회, 챗봇 추천 질문·답변, (선택) OCR 업로드
- 약은 DB에서 검색되는 품목을 자동으로 골라 쓴다 (--keyword로 검색어 변경)
"""

import argparse
import asyncio
import statistics
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


async def timed(results: dict[str, list[float]], errors: dict[str, int], name: str, call: Any) -> Any:
    started = time.perf_counter()
    try:
        res = await call
        ok = res.status_code < 400
    except httpx.HTTPError:
        res, ok = None, False
    results[name].append((time.perf_counter() - started) * 1000)
    if not ok:
        errors[name] += 1
    return res


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--requests", type=int, default=50, help="API별 요청 수")
    ap.add_argument("--concurrency", type=int, default=10)
    ap.add_argument("--keyword", default="타이레놀", help="2자 이상")
    ap.add_argument("--image", type=Path, help="OCR 업로드까지 측정할 처방전 이미지")
    ap.add_argument("--out", type=Path, help="결과 표(markdown) 저장 경로")
    args = ap.parse_args()

    headers = {"X-Session-Token": "sess_" + uuid.uuid4().hex[:16]}
    results: dict[str, list[float]] = defaultdict(list)
    errors: dict[str, int] = defaultdict(int)
    async with httpx.AsyncClient(base_url=args.base, headers=headers, timeout=60) as client:
        found = (await client.get("/api/v1/drugs/search", params={"keyword": args.keyword, "size": 3})).json()
        seqs = [d["item_seq"] for d in found.get("items", [])][:3]
        if not seqs:
            raise SystemExit(f"'{args.keyword}'로 검색되는 약이 없습니다. --keyword를 바꿔 주세요.")
        guide = (
            await client.post(
                "/api/v1/guides/generate", json={"confirmed_medications": [{"item_seq": s} for s in seqs]}
            )
        ).json()
        guide_id = guide["guide_id"]
        image = args.image.read_bytes() if args.image else None

        calls = {
            "GET /drugs/search": lambda: client.get("/api/v1/drugs/search", params={"keyword": args.keyword}),
            "GET /drugs/{item_seq}": lambda: client.get(f"/api/v1/drugs/{seqs[0]}"),
            "POST /analysis/driving-cautions": lambda: client.post(
                "/api/v1/analysis/driving-cautions", json={"item_seqs": seqs}
            ),
            "POST /guides/generate (재사용)": lambda: client.post(
                "/api/v1/guides/generate", json={"confirmed_medications": [{"item_seq": s} for s in seqs]}
            ),
            "GET /guides/{id}": lambda: client.get(f"/api/v1/guides/{guide_id}"),
            "GET /chatbot/presets": lambda: client.get("/api/v1/chatbot/presets"),
            "POST /chatbot/messages": lambda: client.post(
                "/api/v1/chatbot/messages",
                json={
                    "guide_id": guide_id,
                    "item_seqs": seqs,
                    "preset_id": "Q2",
                    "question": "운전할 때 주의할 사항이 있나요?",
                },
            ),
        }
        if image:
            calls["POST /ocr/prescriptions"] = lambda: client.post(
                "/api/v1/ocr/prescriptions",
                data={"document_type": "PRESCRIPTION"},
                files=[("images", (args.image.name, image, "image/png"))],
            )

        semaphore = asyncio.Semaphore(args.concurrency)

        async def one(name: str) -> None:
            async with semaphore:
                await timed(results, errors, name, calls[name]())

        for name in calls:
            await asyncio.gather(*(one(name) for _ in range(args.requests)))
            print(f"{name}: P95 {p95(results[name]):.0f}ms")

    lines = [
        f"# API 응답시간 (요청 {args.requests}회/API, 동시 {args.concurrency})",
        "",
        "| API | 평균(ms) | P95(ms) | 최대(ms) | 오류 | 3초 이내 |",
        "|---|---|---|---|---|---|",
    ]
    for name, values in results.items():
        lines.append(
            f"| {name} | {statistics.mean(values):.0f} | {p95(values):.0f} | {max(values):.0f} | {errors[name]} | "
            f"{'O' if p95(values) <= 3000 else 'X'} |"
        )
    report = "\n".join(lines)
    print("\n" + report)
    if args.out:
        args.out.write_text(report + "\n", encoding="utf-8")
        print(f"저장: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())

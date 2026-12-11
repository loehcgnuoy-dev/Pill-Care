"""OCR 동시 처리 효과 측정 (평가 3-2·5-5 근거). 실제 CLOVA 키(.env)로 순차 vs 동시 호출 시간을 비교한다.

사용법 (프로젝트 폴더에서):
    uv run python scripts/bench_ocr.py 사진1.png 사진2.png 사진3.png --runs 3
결과: 회차별 순차·동시 소요 시간(ms), 평균, 개선율. --out 결과.md 로 표 저장.
원본 이미지는 메모리에서만 쓰고 저장하지 않는다.
"""

import argparse
import asyncio
import statistics
import time
from pathlib import Path

from app.core import config
from app.services.ocr_client import ClovaOcrClient

MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}


async def recognize_all(client: ClovaOcrClient, files: list[tuple[bytes, str]], concurrent: bool) -> int:
    started = time.perf_counter()
    if concurrent:
        await asyncio.gather(*(client.recognize(data, mime) for data, mime in files))
    else:
        for data, mime in files:
            await client.recognize(data, mime)
    return int((time.perf_counter() - started) * 1000)


async def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="+", type=Path)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if not (config.CLOVA_OCR_URL and config.CLOVA_OCR_SECRET):
        raise SystemExit(".env에 CLOVA_OCR_URL, CLOVA_OCR_SECRET이 필요합니다.")
    client = ClovaOcrClient(config.CLOVA_OCR_URL, config.CLOVA_OCR_SECRET)
    files = [(p.read_bytes(), MIME.get(p.suffix.lower(), "image/jpeg")) for p in args.images]

    rows = []
    for i in range(1, args.runs + 1):
        seq = await recognize_all(client, files, concurrent=False)
        con = await recognize_all(client, files, concurrent=True)
        rows.append((i, seq, con))
        print(f"{i}회: 순차 {seq}ms / 동시 {con}ms")
    seq_mean = statistics.mean(r[1] for r in rows)
    con_mean = statistics.mean(r[2] for r in rows)
    summary = f"사진 {len(files)}장, {args.runs}회 평균: 순차 {seq_mean:.0f}ms → 동시 {con_mean:.0f}ms ({(1 - con_mean / seq_mean) * 100:.0f}% 감소)"
    print(summary)
    if args.out:
        table = ["| 회차 | 순차(ms) | 동시(ms) |", "|---|---|---|", *[f"| {i} | {s} | {c} |" for i, s, c in rows]]
        args.out.write_text(
            "\n".join([f"# OCR 동시 처리 측정 ({len(files)}장)", "", *table, "", summary, ""]), encoding="utf-8"
        )
        print(f"저장: {args.out}")


if __name__ == "__main__":
    asyncio.run(main())

"""Unknown-type user images -> cached CLOVA general OCR responses.

Only calls CLOVA for uncached images; requires .env CLOVA_OCR_URL/SECRET.
Dry-run first: python scripts/11_clova_v9_7_incoming.py --all --dry-run
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import uuid
import io
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / 'images' / 'incoming'
OUTPUT = ROOT / 'results' / 'clova_incoming'
FORMATS = {'.jpg':'jpg','.jpeg':'jpeg','.png':'png','.tif':'tiff','.tiff':'tiff','.webp':'png'}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    x = ap.add_mutually_exclusive_group()
    x.add_argument('--all', action='store_true')
    x.add_argument('--limit', type=int)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--delay', type=float, default=1.5)
    ap.add_argument('--timeout', type=int, default=60)
    args = ap.parse_args()
    images = sorted(p for p in IMAGES.iterdir() if p.is_file() and p.suffix.lower() in FORMATS) if IMAGES.exists() else []
    if not args.all:
        images = images[:args.limit or 10]
    pending = []
    for image in images:
        # Same image content is cached even if renamed. Different content never collides.
        digest = hashlib.sha256(image.read_bytes()).hexdigest()[:16]
        target = OUTPUT / (digest + '_ocr.json')
        if not target.exists():
            pending.append((image, target, digest))
    print(f'전체 {len(images)}, 신규 API 호출 대상 {len(pending)}')
    if args.dry_run:
        for src, _, _ in pending[:30]:
            print('NEW',src.name)
        return
    if not pending:
        return
    try:
        import requests
        from dotenv import load_dotenv
    except ImportError as exc:
        raise SystemExit('python -m pip install requests python-dotenv') from exc
    load_dotenv(ROOT / '.env')
    url = os.environ.get('CLOVA_OCR_URL','').strip()
    secret = os.environ.get('CLOVA_OCR_SECRET','').strip()
    if not url or not secret:
        raise SystemExit('Missing CLOVA_OCR_URL/CLOVA_OCR_SECRET in .env')
    session = requests.Session()
    for index, (src, dest, digest) in enumerate(pending,1):
        msg = {'version':'V2','requestId':str(uuid.uuid4()),
               'timestamp':int(time.time()*1000),
               'images':[{'format':FORMATS[src.suffix.lower()], 'name':digest}]}
        try:
            if src.suffix.lower() == '.webp':
                try:
                    from PIL import Image
                except ImportError as exc:
                    raise SystemExit('WEBP 입력은 python -m pip install pillow 필요') from exc
                with Image.open(src) as photo:
                    mem = io.BytesIO()
                    photo.convert('RGB').save(mem, format='PNG')
                    data = mem.getvalue()
                attachment = (src.stem+'.png', data, 'image/png')
            else:
                attachment = (src.name, src.read_bytes())
            reply = session.post(url, headers={'X-OCR-SECRET':secret},
                                 data={'message':json.dumps(msg)},
                                 files={'file':attachment},timeout=args.timeout)
            reply.raise_for_status()
            payload = reply.json()
            if not payload.get('images') or any(z.get('inferResult')!='SUCCESS' for z in payload['images']):
                raise ValueError('OCR inferResult not SUCCESS')
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix('.tmp')
            tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
            tmp.replace(dest)
            print(f'[{index}/{len(pending)}] OK {src.name}')
        except (OSError, ValueError, requests.RequestException) as exc:
            print(f'FAIL {src.name}: {type(exc).__name__}')
            # Never automatically retry potentially billable API calls.
            break
        if index < len(pending):
            time.sleep(max(0,args.delay))


if __name__=='__main__':
    main()

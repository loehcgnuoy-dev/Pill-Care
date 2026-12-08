"""V9.7 source-agnostic cached OCR -> automatic document routing -> backend JSON.

No API calls. Never use source directory or filename when classifying.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from ocr_document_v9_7 import parse_file

ROOT = Path(__file__).resolve().parent.parent
KINDS = ('prescription', 'medicine_bag', 'packaging', 'mixed', 'unknown')


def collect(args: argparse.Namespace) -> list[Path]:
    if args.input:
        p = Path(args.input)
        if p.is_file():
            return [p]
        if not p.is_dir():
            raise SystemExit(f'입력 경로 없음: {p}')
        return sorted(p.rglob('*.json'))
    sources = (ROOT / 'results' / 'clova_incoming',
               ROOT / 'results' / 'clova_v9', ROOT / 'results' / 'clova_raw')
    found = []
    for source in sources:
        if source.exists():
            found.extend(p for p in source.rglob('*.json') if p.is_file())
    return sorted(set(found))


def offline_label(source: Path) -> str | None:
    """Known folder label for TEST REPORT ONLY; never pass to document parser."""
    parent = source.parent.name
    if parent in KINDS[:3]:
        return parent
    if 'clova_raw' in source.parts:
        return 'packaging'
    return None


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    # Fail safely if Excel has this file open; structured JSON remains intact.
    with path.open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', help='JSON file or directory; default searches cached OCR folders')
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument('--all', action='store_true')
    selection.add_argument('--limit', type=int, default=None)
    ap.add_argument('--overwrite', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--evaluate-legacy', action='store_true',
                    help='Compare auto-detected type with known old folder labels, evaluation only')
    args = ap.parse_args()
    files = collect(args)
    if not args.all:
        files = files[:args.limit or 10]
    if args.dry_run:
        print(f'선택 JSON {len(files)}건 (API 호출 없음)')
        for f in files[:30]:
            print(f)
        return

    outdir = ROOT / 'results' / 'structured_v9_7'
    evaluation = ROOT / 'results' / 'evaluation'
    evaluation.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    rows, med_rows, compare_rows = [], [], []
    for i, source in enumerate(files, 1):
        # Content-derived ID: two files with the same name cannot overwrite each other.
        try:
            digest = hashlib.sha256(source.read_bytes()).hexdigest()[:12]
            result_id = f'{source.stem}_{digest}'
            dst = outdir / (result_id + '_structured.json')
            if dst.exists() and not args.overwrite:
                result = json.loads(dst.read_text(encoding='utf-8'))
                counts['reused'] += 1
            else:
                # Deliberately NO document_type=... parameter.
                result = parse_file(source)
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
                counts['processed'] += 1
            kind = result['document_type']
            classif = result['classification']
            counts[f'type_{kind}'] += 1
            counts['medication_candidates'] += len(result.get('medications', []))
            counts['unresolved_rows'] += len(result.get('unresolved_prescription_rows', []))
            counts['review_required'] += int(classif['requires_review'])
            scores = classif['scores']
            rows.append({'file': source.name, 'result_id': result_id,
                         'detected_type': kind, 'classification_status': classif['status'],
                         'prescription_score': scores['prescription'],
                         'medicine_bag_score': scores['medicine_bag'],
                         'packaging_score': scores['packaging'],
                         'requires_review': classif['requires_review'],
                         'medication_candidates': len(result.get('medications', [])),
                         'unresolved_rows': len(result.get('unresolved_prescription_rows', [])),
                         'output_json': str(dst)})
            for med in result.get('medications', []):
                med_rows.append({'result_id': result_id, 'detected_type': kind,
                                 'drug_name': med.get('drug_name'),
                                 'dose_per_time': med.get('dose_per_time'),
                                 'times_per_day': med.get('times_per_day'),
                                 'days': med.get('days'),
                                 'verification': med.get('verification'),
                                 'source_field_ids': ';'.join(med.get('source_field_ids', []))})
            if args.evaluate_legacy:
                label = offline_label(source)
                if label:
                    compare_rows.append({'file': source.name, 'known_folder_label': label,
                                         'detected_type': kind, 'match': label == kind,
                                         'classification_status': classif['status']})
            print(f'[{i}/{len(files)}] {source.name} => {kind} ({classif["status"]})')
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            counts['failed'] += 1
            print(f'FAIL {source.name}: {type(exc).__name__}: {exc}')

    write_csv(evaluation / 'ocr_v9_7_classification.csv',
              ['file','result_id','detected_type','classification_status',
               'prescription_score','medicine_bag_score','packaging_score',
               'requires_review','medication_candidates','unresolved_rows','output_json'], rows)
    write_csv(evaluation / 'ocr_v9_7_medications.csv',
              ['result_id','detected_type','drug_name','dose_per_time',
               'times_per_day','days','verification','source_field_ids'], med_rows)
    if args.evaluate_legacy:
        write_csv(evaluation / 'ocr_v9_7_offline_comparison.csv',
                  ['file','known_folder_label','detected_type','match','classification_status'], compare_rows)
    summary = {'schema_version':'ocr_v9.7', 'selected':len(files),
               'processed':counts['processed'], 'reused':counts['reused'],
               'failed':counts['failed'],
               'detected_types': {k:counts[f'type_{k}'] for k in KINDS},
               'medication_candidates':counts['medication_candidates'],
               'unresolved_rows':counts['unresolved_rows'],
               'review_required':counts['review_required'],
               'offline_evaluation': {'labeled':len(compare_rows),
                                      'matched':sum(r['match'] for r in compare_rows)}
                                     if args.evaluate_legacy else None,
               'notes': 'Heuristic scores are not probabilities. Folder labels only used in optional offline evaluation.'}
    (evaluation / 'ocr_v9_7_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

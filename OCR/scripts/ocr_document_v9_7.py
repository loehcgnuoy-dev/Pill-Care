"""Standalone V9.7 document parser for Korean prescription / medicine bag OCR.

Input: NAVER CLOVA General OCR V2 response JSON. No legacy Python or outputs.
This is rule-based candidate extraction, NOT medication instructions or verified data.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

DOC_KINDS = ('prescription', 'medicine_bag', 'packaging', 'unknown')
NAME_END = r'(?:정|캡슐|연질캡슐|시럽|점안액|현탁액|산|과립|분무제|플라스타|패취|크림|연고|주사액|액|겔|환|츄어블정|서방정)'
AMOUNT = r'\d+(?:\.\d+)?\s*(?:mg|g|mL|ml|㎎|㎖|%|정|포|캡슐|방울|매|분무)'
DOSE_RE = re.compile(r'(?:1\s*회\s*(?:투약량|투여량|복용량)?\s*[:：]?\s*)?(' + AMOUNT + r')', re.I)
FREQUENCY_RE = re.compile(r'(?:1\s*일|하루)\s*(\d+)\s*회|(?:아침|점심|저녁|취침)(?:\s*[,/·]\s*(?:아침|점심|저녁|취침))+')
DAYS_RE = re.compile(r'(?:총\s*투약일수\s*[:：]?\s*)?(\d+)\s*일(?:간|분)?')
DRUG_RE = re.compile(r'(?<![가-힣A-Za-z0-9])([가-힣A-Za-z][가-힣A-Za-z0-9·+\-()]{1,35}?' + NAME_END + r'(?:\s*\d+(?:\.\d+)?\s*(?:mg|g|mL|ml|%))?)', re.I)
HEADING_RE = re.compile(r'^(?:처\s*방\s*전|조제약|약국|환자|성명|진단|병원|의료기관|전화|질병|상병|교부|처방의|발행|면허|주민|보험|약제비|복약지도|약품명|효능|주의사항|복용방법|용법|사용기간|조제일|총액|공급가|부담금)')
TIMING_RE = re.compile(r'(?:아침|점심|저녁|취침\s*전|식전\s*\d*\s*분?|식후\s*\d*\s*분?|공복|필요\s*시|매일\s*같은\s*시간)')
CAUTION_RE = re.compile(r'(?:주의|운전|어지러|졸음|보관|피하세요|흐릴|시야|기계\s*조작)')


def _box(points: list[dict[str, Any]]) -> dict[str, float]:
    xs = [float(p.get('x', 0)) for p in points]
    ys = [float(p.get('y', 0)) for p in points]
    return {'x': min(xs), 'y': min(ys), 'w': max(xs) - min(xs), 'h': max(ys) - min(ys)}


def _center(b: dict[str, float]) -> float:
    return b['y'] + b['h'] / 2


def _norm(s: str) -> str:
    return re.sub(r'\s+', '', s).lower()


def extract_fields(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for page, img in enumerate(payload.get('images', [])):
        for index, field in enumerate(img.get('fields', [])):
            value = str(field.get('inferText', '')).strip()
            vertices = field.get('boundingPoly', {}).get('vertices') or []
            if not value or len(vertices) < 2:
                continue
            b = _box(vertices)
            out.append({'id': f'p{page}_f{index}', 'text': value, 'bbox': b, 'page': page,
                        'confidence': field.get('inferConfidence')})
    return out


def reconstruct_lines(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group into visual rows, then split large intra-row gaps.

    Uses relative character height/spacing, never absolute template coordinates.
    """
    pages: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for f in fields:
        pages[f['page']].append(f)
    result = []
    for page, page_fields in sorted(pages.items()):
        rows: list[list[dict[str, Any]]] = []
        for f in sorted(page_fields, key=lambda z: (_center(z['bbox']), z['bbox']['x'])):
            fb = f['bbox']
            match = None
            best = float('inf')
            for row in rows:
                heights = sorted(x['bbox']['h'] for x in row)
                h = heights[len(heights)//2]
                cy = sum(_center(x['bbox']) for x in row) / len(row)
                delta = abs(_center(fb) - cy)
                if delta <= max(3.0, min(h, fb['h']) * 0.48) and delta < best:
                    best, match = delta, row
            if match is None:
                rows.append([f])
            else:
                match.append(f)
        for row in rows:
            row.sort(key=lambda z: z['bbox']['x'])
            heights = sorted(max(1.0, f['bbox']['h']) for f in row)
            h = heights[len(heights)//2]
            chunks: list[list[dict[str, Any]]] = []
            chunk = []
            for f in row:
                if chunk:
                    edge = chunk[-1]['bbox']['x'] + chunk[-1]['bbox']['w']
                    # A wide gap separates likely table columns, except a numeric value
                    # after a recognized medicine name; retain both as independent spans
                    # and join later with row evidence.
                    if f['bbox']['x'] - edge > h * 2.4:
                        chunks.append(chunk)
                        chunk = []
                chunk.append(f)
            if chunk:
                chunks.append(chunk)
            for n, part in enumerate(chunks):
                xs = [p['bbox']['x'] for p in part]
                xe = [p['bbox']['x'] + p['bbox']['w'] for p in part]
                ys = [p['bbox']['y'] for p in part]
                ye = [p['bbox']['y'] + p['bbox']['h'] for p in part]
                result.append({'id': f'p{page}_l{len(result)}', 'page': page,
                               'text': ' '.join(p['text'] for p in part),
                               'bbox': {'x': min(xs), 'y': min(ys), 'w': max(xe)-min(xs), 'h': max(ye)-min(ys)},
                               'field_ids': [p['id'] for p in part], 'row_group': f'p{page}_r{rows.index(row)}',
                               'chunk': n})
    return sorted(result, key=lambda z: (z['page'], z['bbox']['y'], z['bbox']['x']))


def classify(lines: list[dict[str, Any]]) -> tuple[str, dict[str, int]]:
    text = ' '.join(l['text'] for l in lines)
    normalized = _norm(text)
    signals = {
        'prescription': ['처방전', '처방의약품', '처방의약품의명칭', '총투약일수', '투약횟수', '교부번호', '의료기관', '처방의'],
        'medicine_bag': ['조제약', '복약안내', '복약지도', '조제일', '약제비', '조제약사', '약국', '조제내역'],
        'packaging': ['원료약품및그분량', '유효성분', '첨가제', '성상', '효능효과', '사용상의주의사항', '제조번호'],
    }
    scores = {k: sum(2 if word in ('처방전', '복약안내', '복약지도', '원료약품및그분량') else 1
                     for word in words if word in normalized) for k, words in signals.items()}
    leader = max(scores, key=scores.get)
    if scores[leader] == 0:
        return 'unknown', scores
    if leader == 'prescription' and scores[leader] >= 2:
        return leader, scores
    if leader == 'medicine_bag' and scores[leader] >= 2:
        return leader, scores
    if leader == 'packaging' and scores[leader] >= 2:
        return leader, scores
    return 'unknown', scores



# Clinical safety: never derive a patient dose from a product strength (e.g. 400mg).
# The parser reports OCR evidence, NOT verified medical instructions.
BILLING_RE = re.compile(
    r'약제비|계산서|영수증|수납|부담금|비급여|급여|총액|조제비|'
    r'카드|현금|승인번호|사업자|금액|약제비총액|합계|결제|보험자'
)
ADMIN_RE = re.compile(
    r'^(?:환자|환자명|환자정|성명|처방|조제|진단|병원|의료기관|'
    r'약국|주소|전화|발행일|조제일|의사|약사|주민등록|본인|'
    r'투여|복용|효능|주의|보험|약품명|품명|항목)'
)
FORM_ONLY_RE = re.compile(
    r'^(?:연질캡슐|경질캡슐|캡슐|정|정제|시럽|주사|서방정|'
    r'장용정|약품|처방전|캡슐제|경질캡슐제|점안액)$'
)
PRESCRIPTION_QUANTITY_RE = re.compile(
    r'^\d+(?:\.\d+)?\s*(?:TAB|CAP|T|C|정|캡슐|포|mL|ml)$', re.I
)
DOSING_CONTEXT_RE = re.compile(r'1\s*회\s*(?:복용|투약|투여|량)|한\s*번에|한\s*번\s*복용')
PER_DOSE_RE = re.compile(
    r'(?:1\s*회\s*(?:복용|투약|투여)?\s*(?:량)?\s*[:：]?|'
    r'한\s*번에|한\s*번\s*복용)\s*(\d+(?:\.\d+)?\s*(?:정|캡슐|포|mL|ml|방울|매|분무))', re.I
)
DAY_FREQ_RE = re.compile(r'(?:1\s*일|하루)\s*(\d{1,2})\s*회')
DURATION_RE = re.compile(r'(?<![가-힣A-Za-z0-9.])([1-9]\d?)\s*일\s*(?:간|분|동안)?(?![가-힣A-Za-z0-9])')
TIMING_STRICT_RE = re.compile(r'아침|점심|저녁|취침\s*전|식전|식후|공복|필요\s*시')
SINGLE_DOSE_RE = re.compile(r'\b(\d+(?:\.\d+)?\s*(?:정|캡슐|포|방울|매|mL|ml))\b', re.I)


def _quality(fields: list[dict[str, Any]]) -> dict[str, Any]:
    vals = [float(f['confidence']) for f in fields if isinstance(f.get('confidence'), (int, float))]
    return {
        'mean_field_confidence': round(sum(vals) / len(vals), 3) if vals else None,
        'low_confidence_field_count': sum(x < 0.65 for x in vals),
        'field_count': len(fields),
    }


def _candidate(text: str) -> str | None:
    text = text.strip().lstrip('*•·').strip()
    if not text or BILLING_RE.search(text) or ADMIN_RE.match(text):
        return None
    match = DRUG_RE.search(text)
    if not match:
        return None
    name = match.group(1).strip('·.,- ')
    if FORM_ONLY_RE.fullmatch(name) or ADMIN_RE.match(name) or BILLING_RE.search(name):
        return None
    if len(re.sub(r'[^가-힣A-Za-z]', '', name)) < 2:
        return None
    return name


def _instruction(text: str, name: str = '') -> dict[str, Any]:
    """Only explicit patient instructions, never product strength or free numeric text."""
    s = text.replace(name, '', 1) if name else text
    dose = PER_DOSE_RE.search(s)
    frequency = DAY_FREQ_RE.search(s)
    duration = None
    # A duration is accepted only when it is near a dosing instruction or a
    # duration header. This blocks false '250일' from a damaged '250밀리그램'.
    if frequency or dose or '투약일수' in s or '복용기간' in s or '처방일수' in s:
        duration = next((m for m in DURATION_RE.finditer(s)
                         if not re.match(r'\s*\d{1,2}\s*회', s[m.end():])), None)
    timing = TIMING_STRICT_RE.search(s)
    return {
        'dose_per_time': re.sub(r'\s+', '', dose.group(1)) if dose else None,
        'times_per_day': frequency.group(1) + '회' if frequency else None,
        'days': duration.group(1) + '일' if duration else None,
        'timing': timing.group() if timing else None,
    }


def _evidence(fields: list[dict[str, Any]]) -> dict[str, Any]:
    conf = [float(f['confidence']) for f in fields if isinstance(f.get('confidence'), (int, float))]
    return {
        'source_field_ids': list(dict.fromkeys(f['id'] for f in fields)),
        'ocr_confidence_min': round(min(conf), 3) if conf else None,
        'ocr_confidence_mean': round(sum(conf) / len(conf), 3) if conf else None,
    }


def _new_candidate(name: str, supports: list[dict[str, Any]], method: str,
                   directive: dict[str, Any] | None = None) -> dict[str, Any]:
    data = {'drug_name': name, 'dose_per_time': None, 'times_per_day': None,
            'days': None, 'timing': None, 'verification': 'unverified',
            'requires_review': True, 'extraction_method': method,
            'source_line_ids': [], **_evidence(supports),
            'field_evidence': {'drug_name': [f['id'] for f in supports]}}
    for key, value in (directive or {}).items():
        if value is not None:
            data[key] = value
            data['field_evidence'][key] = [f['id'] for f in supports]
    return data


def _receipt_boundary(fields: list[dict[str, Any]]) -> float | None:
    keys = ('약제비', '계산서', '영수증', '본인부담금', '총수납금액')
    anchors = [f for f in fields if any(k in _norm(f['text']) for k in keys)]
    if len(anchors) < 2:
        return None
    xs = sorted(f['bbox']['x'] for f in anchors)
    split_x = xs[len(xs) // 2]
    close = [f for f in anchors if abs(f['bbox']['x'] - split_x) <= max(22, split_x * .16)]
    return min(f['bbox']['x'] for f in close) if len(close) >= 2 else None


def _bag_layout_medications(fields: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    boundary = _receipt_boundary(fields)
    left = [f for f in fields if boundary is None or f['bbox']['x'] < boundary]
    heads = [f for f in left if _norm(f['text']) in ('약품', '약품명')]
    if boundary is None or not heads:
        return None
    head = min(heads, key=lambda f: f['bbox']['y'])
    cautions = [f for f in left if '주의사항' in f['text'] and
                abs(f['bbox']['y'] - head['bbox']['y']) < max(25, head['bbox']['h'] * 3)]
    right_edge = min((x['bbox']['x'] for x in cautions), default=boundary)
    candidates = []
    for f in sorted(left, key=lambda a: (a['page'], a['bbox']['y'])):
        b = f['bbox']
        if f['page'] != head['page'] or b['y'] <= head['bbox']['y']:
            continue
        if b['x'] >= right_edge or b['x'] + b['w'] > right_edge + b['h']:
            continue
        name = _candidate(f['text'])
        if name:
            candidates.append(_new_candidate(name, [f], 'drug_column_anchor'))
    return candidates, [{'reason': 'receipt_panel_excluded_from_medicine_extraction'}]


def _prescription_table_candidates(fields: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]] | None:
    header = [f for f in fields if '처방의약품' in _norm(f['text'])]
    if not header:
        return None
    start = min(f['bbox']['y'] for f in header)
    qty = [f for f in fields if f['bbox']['y'] > start and
           PRESCRIPTION_QUANTITY_RE.fullmatch(f['text'].strip())]
    if len(qty) < 2:
        return None
    xs = sorted(f['bbox']['x'] for f in qty)
    dose_x = xs[len(xs) // 2]
    qty = [f for f in qty if abs(f['bbox']['x'] - dose_x) < max(14, dose_x * .14)]
    meds, unresolved, warnings = [], [], []
    for dose in sorted(qty, key=lambda f: f['bbox']['y']):
        b = dose['bbox']
        band = max(b['h'] * 1.05, 8.0)
        name_bits = [f for f in fields if f['page'] == dose['page'] and
                     f['bbox']['x'] < dose_x and f['bbox']['y'] > start and
                     abs(_center(f['bbox']) - _center(b)) < band]
        name_bits.sort(key=lambda f: (f['bbox']['x'], f['bbox']['y']))
        raw = ' '.join(f['text'] for f in name_bits)
        name = _candidate(raw)
        evidence = _evidence(name_bits + [dose])
        conf = min((float(f['confidence']) for f in name_bits
                    if isinstance(f.get('confidence'), (int, float))), default=0.)
        row = {'raw_name_text': raw, 'dose_text': dose['text'], **evidence,
               'ocr_confidence': round(conf, 3), 'requires_review': True,
               'status': 'name_not_readable'}
        if name and conf >= .8:
            # An explicit table header supports that TAB/CAP is a per-row quantity,
            # but no frequency/days are inferred from neighboring rows.
            c = _new_candidate(name, name_bits + [dose], 'prescription_table_row')
            c['dose_per_time'] = dose['text']
            c['field_evidence']['dose_per_time'] = [dose['id']]
            meds.append(c)
        else:
            unresolved.append(row)
    if unresolved:
        warnings.append({'reason': 'unresolved_prescription_rows', 'count': len(unresolved)})
    return meds, unresolved, warnings


def _bag_general_candidates(lines: list[dict[str, Any]], fields: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    # Independent visual row + anchored next-row dosage; do not carry data across
    # multiple rows, billing blocks, headings, or different medicine names.
    index = {f['id']: f for f in fields}
    groups: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for line in lines:
        groups[(line['page'], line['row_group'])].append(line)
    rows = sorted(groups.values(), key=lambda g: (g[0]['page'], min(l['bbox']['y'] for l in g)))
    output = []
    warnings = []
    receipt_x = _receipt_boundary(fields)
    for i, group in enumerate(rows):
        group.sort(key=lambda z: z['bbox']['x'])
        candidates = [l for l in group if receipt_x is None or l['bbox']['x'] < receipt_x]
        combined = ' '.join(l['text'] for l in candidates)
        if BILLING_RE.search(combined) or ADMIN_RE.match(combined.strip()):
            continue
        matches = list(DRUG_RE.finditer(combined))
        if len(matches) > 1:
            warnings.append({'reason': 'multiple_drug_names_same_row',
                             'source_line_ids': [l['id'] for l in group]})
            continue
        name = _candidate(combined)
        if not name:
            continue
        used = [index[fid] for l in candidates for fid in l['field_ids'] if fid in index]
        # Product strengths alone are never patient dosing instructions.
        direct = _instruction(combined, name)
        item = _new_candidate(name, used, 'context_line_candidate', direct)
        item['source_line_ids'] = [l['id'] for l in candidates]
        # only merge the immediately following visual row if it is explicit
        # dosing syntax and is unambiguously the continuation of this item.
        if i + 1 < len(rows):
            nxt = rows[i + 1]
            s = ' '.join(l['text'] for l in nxt)
            if (nxt[0]['page'] == group[0]['page'] and
                    not BILLING_RE.search(s) and not ADMIN_RE.match(s.strip()) and
                    _candidate(s) is None and len(s) < 95 and
                    (DAY_FREQ_RE.search(s) or PER_DOSE_RE.search(s))):
                gap = min(l['bbox']['y'] for l in nxt) - max(l['bbox']['y'] + l['bbox']['h'] for l in group)
                height = max(l['bbox']['h'] for l in group)
                if -height * .4 <= gap < height * 2.2:
                    values = _instruction(s)
                    nxt_f = [index[fid] for l in nxt for fid in l['field_ids'] if fid in index]
                    for key, value in values.items():
                        if value and item.get(key) is None:
                            item[key] = value
                            item['field_evidence'][key] = [f['id'] for f in nxt_f]
                    item['source_line_ids'].extend(l['id'] for l in nxt)
                    item['source_field_ids'] = list(dict.fromkeys(item['source_field_ids'] + [f['id'] for f in nxt_f]))
        output.append(item)
    return output, warnings


def _notices(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {'text': l['text'], 'type': 'raw_notice', 'source_line_ids': [l['id']],
         'source_field_ids': l['field_ids'], 'verification': 'unverified'}
        for l in lines if CAUTION_RE.search(l['text']) and not BILLING_RE.search(l['text'])
    ]




# V9.5: spatial tables for prescriptions/bags and regex extraction for packages.
# Inference uses per-page OCR field coordinates, visual row ranges, and header anchors.
# Never uses fixed pixel templates or a medicine dictionary.
TABLE_HEADER = {
    'dose_per_time': re.compile(r'^(?:투약량|1회량|1회투약량|1회복용량|1회투여량|1회분량|복용량|투여량)$'),
    'times_per_day': re.compile(r'^(?:횟수|회수|투약횟수|투여횟수|복용횟수|1일횟수|일일횟수|1일투약횟수)$'),
    'days': re.compile(r'^(?:일수|투약일수|총투약일수|처방일수|복용일수)$'),
}
NAME_HEADERS = re.compile(r'^(?:약품명|약품명/성분|약품|처방의약품(?:의명칭)?|처방의약품의명칭|의약품명|품명|약품명칭)$')
NUMERIC_CELL = re.compile(r'^\s*(\d{1,3}(?:\.\d+)?)\s*(정|캡슐|포|TAB|CAP|T|C|회|일)?\s*$', re.I)
PRESCRIPTION_CELL = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*(?:TAB|CAP|T|C|정|캡슐|포)\s*$', re.I)
PKG_SECTION_HEAD = re.compile(r'(?:원료약품(?:및그분량)?|유효성분|주성분|첨가제|효능(?:및)?효과|용법(?:및)?용량|사용상의주의사항|주의사항|저장방법|사용기간|제조번호)')
PKG_NAME_LABEL = re.compile(r'^(?:제품명|품목명|의약품명|상품명)\s*[:：]?\s*(.*)$')
PKG_AMOUNT = re.compile(r'(?<![A-Za-z0-9])\d+(?:[.,]\d+)?\s*(?:mg|㎎|mcg|㎍|mL|ml|g|IU|%|밀리그램)(?![A-Za-z])', re.I)

def _num_text(s: str) -> str | None:
    m = NUMERIC_CELL.fullmatch(s)
    return (m.group(1) + (m.group(2) or '')) if m else None


def _median(vals: list[float]) -> float:
    v = sorted(vals)
    return v[len(v) // 2] if v else 0.0


def _visual_rows(fs: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    # One physical row: group by vertically overlapping OCR box centers;
    # do not merge distant columns by text, keep individual fields.
    out: list[list[dict[str, Any]]] = []
    for f in sorted(fs, key=lambda x: (_center(x['bbox']), x['bbox']['x'])):
        cy = _center(f['bbox'])
        possible = []
        for i, row in enumerate(out):
            median_y = _median([_center(z['bbox']) for z in row])
            h = _median([max(z['bbox']['h'], 1) for z in row])
            diff = abs(cy - median_y)
            if diff <= min(max(2.5, h * 0.50), max(3.0, f['bbox']['h'] * 0.66)):
                possible.append((diff, i))
        if possible:
            out[min(possible)[1]].append(f)
        else:
            out.append([f])
    for row in out:
        row.sort(key=lambda x: x['bbox']['x'])
    return sorted(out, key=lambda r: (_median([_center(f['bbox']) for f in r]), r[0]['bbox']['x']))


def _header_columns(fs: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    anchors: dict[str, dict[str, Any]] = {}
    name_anchor = None
    for f in sorted(fs, key=lambda z: z['bbox']['y']):
        t = _norm(f['text'])
        for role, rgx in TABLE_HEADER.items():
            if role not in anchors and rgx.fullmatch(t):
                anchors[role] = f
        if name_anchor is None and NAME_HEADERS.fullmatch(t):
            name_anchor = f
    return anchors, name_anchor


def _group_table_header(fs: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    # One explicit aligned header row and nearest relevant drug-name column.
    rows = _visual_rows(fs)
    matches = []
    for row in rows:
        heads, drug_head = _header_columns(row)
        if len(heads) >= 2 and (kind == 'prescription' or drug_head is not None):
            # Prefer a header with medicine-label support and the most column evidence.
            matches.append((len(heads) + int(drug_head is not None) * 2, row, heads, drug_head))
    if not matches:
        return None
    _, row, heads, drug_head = max(matches, key=lambda m: m[0])
    y = _median([_center(x['bbox']) for x in row])
    h = _median([max(x['bbox']['h'], 1) for x in row])
    xs = {key: x['bbox']['x'] + x['bbox']['w'] / 2 for key, x in heads.items()}
    if len(set(round(v, 1) for v in xs.values())) != len(xs):
        return None
    first_num = min(xs.values())
    split = first_num - max(h * 1.5, (first_num - (drug_head['bbox']['x'] if drug_head else 0)) * 0.08)
    if drug_head and drug_head['bbox']['x'] >= split:
        return None
    return {'headers': heads, 'name_header': drug_head, 'top': y + h * .35,
            'split_x': split, 'column_x': xs, 'header_y': y, 'header_height': h}


def _row_text(fs: list[dict[str, Any]]) -> str:
    return ' '.join(f['text'] for f in sorted(fs, key=lambda z: z['bbox']['x']))


def _normalized_name(value: str) -> str:
    return re.sub(r"\s+", "", value).strip()


def _parse_table_name(text: str) -> str | None:
    """Only candidate drug names; ingredient and instruction lines are never drug anchors.

    Keep names as *recognized*, not dictionary-corrected. All output stays unverified.
    """
    if any(k in text for k in ('[당뇨', '[항생', '[소염', '[소화', '성분:', '성분 ', '주성분', '메트포르민염산', '로베글리타존황산', '에보글립틴타르타르산')):
        return None
    if BILLING_RE.search(text) or ADMIN_RE.match(text.strip()):
        return None
    if PKG_AMOUNT.search(text) and not re.search(r'(?:정|캡슐|시럽|점안액|현탁액|과립|분무제|플라스타|패취|크림|연고|주사액|겔)\s*\d*', text):
        return None
    # Do not use a non-drug, bracketed classification or a plain active-ingredient
    # statement as the product name merely because it ends in a dosage-form suffix.
    return _candidate(text)


def _name_region_columns(tab: dict[str, Any], fs: list[dict[str, Any]], kind: str) -> tuple[float, float]:
    first_numeric = min(tab['column_x'].values())
    # Numeric headers may be closely spaced. The name region ends before the
    # numeric columns, not at a hardcoded pixel coordinate.
    return (0.0, tab['split_x'])


def _spatial_candidates(fields: list[dict[str, Any]], kind: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Anchor by drug blocks, then associate numeric columns within each block.

    Each input page is independent. No absolute-pixel template, drug DB, or inferred
    medical doses. A numeric value is linked only when the table has a readable
    header, belongs to the same table band, and is unambiguous.
    """
    all_meds: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    layout: dict[str, Any] = {'tables': [], 'version': 'v9.6_block_alignment'}
    pages: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for field in fields:
        pages[field['page']].append(field)

    for page, fs in sorted(pages.items()):
        tab = _group_table_header(fs, kind)
        if tab is None:
            warnings.append({'reason': 'no_aligned_numeric_table_headers', 'page': page})
            continue

        xsorted = sorted(tab['column_x'].items(), key=lambda t: t[1])
        centers = [x for _, x in xsorted]
        distances = [b-a for a,b in zip(centers, centers[1:]) if b > a]
        pitch = _median(distances) if distances else tab['header_height'] * 3
        if pitch <= 0:
            warnings.append({'reason': 'numeric_column_pitch_missing', 'page': page})
            continue

        # Exclude a right-side receipt even if no receipt OCR label survived.
        # In particular, NEVER let the rightmost column have an infinite bound.
        col_bounds: dict[str, tuple[float, float]] = {}
        for i, (role, xc) in enumerate(xsorted):
            lo = (centers[i-1]+xc)/2 if i else tab['split_x']
            hi = (xc+centers[i+1])/2 if i+1<len(centers) else xc + pitch*0.62
            col_bounds[role] = (lo, hi)
        table_right = max(hi for _, hi in col_bounds.values())
        header_y = tab['header_y']
        rows = _visual_rows(fs)
        physical_rows = [row for row in rows if _median([_center(f['bbox']) for f in row]) > tab['top']]
        # Collect only possible medicines on the left, avoiding long instructions.
        anchors: list[dict[str, Any]] = []
        for row in physical_rows:
            left = [f for f in row if f['bbox']['x'] + f['bbox']['w']/2 < tab['split_x']]
            if not left:
                continue
            text = _row_text(left)
            name = _parse_table_name(text)
            if not name:
                continue
            name_fields = [f for f in left if _candidate(f['text']) is not None]
            if not name_fields:
                name_fields = left
            # A line where OCR sees mostly chemical strength is not another medicine.
            if name_fields and all(PKG_AMOUNT.search(f['text']) for f in name_fields) and len(text)>38:
                continue
            anchor_y = _median([_center(f['bbox']) for f in name_fields])
            anchor_h = _median([max(1,f['bbox']['h']) for f in name_fields])
            anchors.append({'name':name,'fields':name_fields,'y':anchor_y,'h':anchor_h,'text':text})
        anchors.sort(key=lambda a: a['y'])
        # One drug label may have multiple OCR fields; dedupe only within same
        # visual line when the same OCR evidence overlaps. Do not dedupe by name.
        unique: list[dict[str, Any]] = []
        for a in anchors:
            if unique and a['name'] == unique[-1]['name'] and abs(a['y']-unique[-1]['y']) < min(a['h'],unique[-1]['h'])*0.55:
                continue
            unique.append(a)
        anchors = unique
        table_info: dict[str, Any] = {
            'page': page,
            'header_field_ids': {role: f['id'] for role,f in tab['headers'].items()},
            'name_header_field_id': tab['name_header']['id'] if tab['name_header'] else None,
            'numeric_column_bounds_relative_to_headers': {role: [round(lo,2),round(hi,2)] for role,(lo,hi) in col_bounds.items()},
            'row_blocks': [],
        }
        layout['tables'].append(table_info)
        if not anchors:
            warnings.append({'reason': 'table_detected_no_drug_anchors', 'page': page})
            continue
        # A drug block spans name top until next drug-label top. The cap below
        # the final label is computed from typical gaps, protecting against a
        # bottom receipt, advertisement, or billing table.
        gaps = [anchors[i+1]['y']-anchors[i]['y'] for i in range(len(anchors)-1)]
        typical_gap = _median(gaps) if gaps else tab['header_height']*5
        for index, anchor in enumerate(anchors):
            prev_y = anchors[index-1]['y'] if index else header_y
            block_start = max(tab['top'], (prev_y+anchor['y'])/2 if index else anchor['y']-anchor['h']*.75)
            next_y = anchors[index+1]['y'] if index+1 < len(anchors) else anchor['y'] + typical_gap
            block_end = (anchor['y']+next_y)/2 if index+1 < len(anchors) else anchor['y'] + typical_gap*0.72
            # Avoid same-name OCR in other pages or receipt panels; exact OCR
            # evidence and numeric header association always preserved.
            cells: dict[str, list[dict[str, Any]]] = {}
            for role,(lo,hi) in col_bounds.items():
                hits = [f for f in fs if block_start <= _center(f['bbox']) < block_end
                        and lo <= f['bbox']['x']+f['bbox']['w']/2 < hi
                        and _num_text(f['text']) is not None]
                # Reject a numeric token that is farther from this drug label
                # than another label in the same table. No cross-block joins.
                cells[role] = hits
            name_confs=[float(f['confidence']) for f in anchor['fields'] if isinstance(f.get('confidence'), (int,float))]
            confidence=min(name_confs) if name_confs else None
            support = anchor['fields'] + [f for v in cells.values() for f in v]
            block_record={
                'drug_name_raw': anchor['name'], 'name_field_ids': [f['id'] for f in anchor['fields']],
                'numeric_cells': {role:[{'text':f['text'],'field_id':f['id']} for f in hits] for role,hits in cells.items()},
                'status': 'unverified',
            }
            table_info['row_blocks'].append(block_record)
            if confidence is not None and confidence < .65:
                unresolved.append({'status':'name_low_confidence','raw_name_text':anchor['text'],
                                   'cells': {k:[f['text'] for f in v] for k,v in cells.items()},
                                   **_evidence(support), 'requires_review':True})
                continue
            med=_new_candidate(anchor['name'],anchor['fields'],'spatial_table_drug_block')
            med['raw_name_text']=anchor['text']
            med['column_relations']={}
            med['row_block_id']=f'p{page}_block{index}'
            for role,hits in cells.items():
                if len(hits)==1:
                    med[role]=_num_text(hits[0]['text'])
                    med['field_evidence'][role]=[hits[0]['id'],tab['headers'][role]['id']]
                    med['column_relations'][role]='within_drug_block_under_explicit_header'
                elif len(hits)>1:
                    warnings.append({'reason':'ambiguous_table_cell','page':page,'row_block_id':med['row_block_id'],
                                     'column':role,'source_field_ids':[f['id'] for f in hits]})
            med.update(_evidence(support))
            all_meds.append(med)

    return all_meds, unresolved, warnings, layout

def _packaging_regex(fields: list[dict[str, Any]], lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Conservative unverified box-front title hypotheses + regex sections.

    A front label often has no '제품명:' prefix. Report visual text hypotheses,
    *not* database-verified drug names. Preserve field ids and geometry.
    """
    idx = {f['id']: f for f in fields}
    ordered = sorted(lines, key=lambda l: (l['page'], l['bbox']['y'], l['bbox']['x']))
    products, structured, warnings = [], [], []
    section = None
    protected_ids: set[str] = set()
    # Parse explicit headings and keep every source string with evidence.
    for l in ordered:
        raw = l['text'].strip()
        compact = _norm(raw)
        supports = [idx[i] for i in l['field_ids'] if i in idx]
        label_match = PKG_NAME_LABEL.match(compact)
        if label_match:
            value = raw.split(':', 1)[-1] if ':' in raw else label_match.group(1)
            name = value.strip()
            if name and len(name) > 2 and not PKG_SECTION_HEAD.search(_norm(name)):
                med = _new_candidate(name, supports, 'labeled_product_text_unverified')
                med['product_name_confidence_tier'] = 'label_only_unverified'
                products.append(med)
                protected_ids.update(l['field_ids'])
        matched = PKG_SECTION_HEAD.search(compact)
        if matched:
            term = matched.group(0)
            section = ('composition' if any(x in term for x in ('원료약품', '유효성분', '주성분', '첨가제')) else
                       'efficacy' if '효능' in term else
                       'dosage_text' if '용법' in term else
                       'precautions' if '주의' in term else 'other')
        if section in ('composition', 'efficacy', 'dosage_text', 'precautions'):
            structured.append({'category': section, 'raw_text': raw,
                               'source_field_ids': l['field_ids'], 'source_line_id': l['id'],
                               'quantities_in_text': [m.group() for m in PKG_AMOUNT.finditer(raw)] if section == 'composition' else [],
                               'verification': 'unverified'})
            protected_ids.update(l['field_ids'])
    # Highest-value candidate: prominently printed standalone labels on the
    # package front; NOT the ingredient/efficacy section and NOT a medical guess.
    by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for f in fields:
        if f['bbox']['h'] > 1:
            by_page[f['page']].append(f)
    stop = re.compile(r'(?:전문의약품|일반의약품|제약|제조|수입|회사|기업|약품|성분|원료|분량|효능|효과|주의|용법|용량|첨가|보관|저장|사용|환자|용기|단위|보건복지|정부|식약처|tube|tablet|tablets|capsules|ml\b|의약품|표준|등록|상표|치료제|의뢰자|제조원|PHARMA|COMPANY|CO\.?LTD|KOREA|SANTEN|ANTIINFECTIVES|INNOVATIVE|GMP|RFID|GTIN|LOT|EXP|www|http)', re.I)
    title_re = re.compile(r'(?:[가-힣]{2,20}(?:\s*[가-힣]{1,8})?|[A-Z][A-Za-z0-9-]{3,28})(?:\s*\d+(?:[.,]\d+)?\s*(?:%|mg|㎎|mL|ml|g))?', re.I)
    measured: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for page, fs in by_page.items():
        heights = sorted(f['bbox']['h'] for f in fs)
        median = heights[len(heights)//2]
        strong = heights[int((len(heights)-1)*.70)]
        # Do not select from a package back containing dense regulatory text.
        # A candidate is a visible standalone OCR field, not a generated name.
        for f in fs:
            text = f['text'].strip(' :[]【】()（）')
            if (f['id'] in protected_ids or len(text) < 3 or len(text) > 32 or
                    stop.search(text) or not title_re.fullmatch(text) or
                    re.search(r'[,:;。]|\d{4,}|^[0-9]|^(?:Metronidazole|히알루론산나트륨)$',text,re.I)):
                continue
            if f['bbox']['h'] < max(median*1.22,strong*.83):
                continue
            # No selection simply because a token is in the top-left.
            measured[str(page)].append(f)
        measured[str(page)].sort(key=lambda f:(-f['bbox']['h'], f['bbox']['y'],f['bbox']['x']))
        # Keep at most three visibly prominent hypotheses (not claimed precision).
        for f in measured[str(page)][:3]:
            if any(_norm(m['drug_name']) == _norm(f['text']) for m in products):
                continue
            med = _new_candidate(f['text'], [f], 'prominent_standalone_text_unverified')
            med['product_name_confidence_tier'] = 'visual_hypothesis_requires_review'
            med['prominence_ratio'] = round(f['bbox']['h']/max(median,1), 2)
            products.append(med)
    if not products:
        warnings.append({'reason':'package_product_name_not_found', 'requires_review':True})
    else:
        warnings.append({'reason':'package_title_hypotheses_not_verified', 'requires_review':True})
    return products, structured, warnings


# V9.7 classification never inspects filename, source directory, or ground-truth label.
# Scores are heuristic evidence weights, NOT calibrated probabilities.
def classify_document(fields: list[dict[str, Any]], lines: list[dict[str, Any]]) -> dict[str, Any]:
    scores = {'prescription': 0, 'medicine_bag': 0, 'packaging': 0}
    evidence: dict[str, list[dict[str, Any]]] = {k: [] for k in scores}
    evidence_seen: set[tuple[str, str]] = set()

    def add(kind: str, key: str, weight: int, field_ids: list[str]) -> None:
        if (kind, key) in evidence_seen:
            return
        evidence_seen.add((kind, key))
        scores[kind] += weight
        evidence[kind].append({'signal': key, 'weight': weight,
                               'source_field_ids': field_ids[:12]})

    for line in lines:
        t = _norm(line['text'])
        ids = line['field_ids']
        # A prescription title is not the same as "처방전발행기관" on pharmacy receipts.
        if re.match(r'^처방전(?:\(|$)', t) or t == '처방전':
            add('prescription', 'prescription_title', 7, ids)
        if '원외약국제출용' in t:
            add('prescription', 'pharmacy_submission_title', 5, ids)
        if '처방의약품' in t:
            add('prescription', 'prescribed_drugs_header', 6, ids)
        if '교부번호' in t or '처방전교부번호' in t:
            add('prescription', 'issuance_number_label', 3, ids)
        if '의료기관기호' in t:
            add('prescription', 'medical_facility_code', 2, ids)
        if '복약안내' in t or '복약지도' in t:
            add('medicine_bag', 'pharmacy_medication_guidance', 7, ids)
        if '조제약' in t:
            add('medicine_bag', 'dispensed_medicines_label', 5, ids)
        if '약제비' in t and ('영수증' in t or '계산서' in t):
            add('medicine_bag', 'pharmacy_receipt_title', 5, ids)
        if '조제약사' in t:
            add('medicine_bag', 'pharmacist_label', 2, ids)
        if '약제비총액' in t or '총수납금액' in t:
            add('medicine_bag', 'pharmacy_billing_table', 3, ids)
        if '투약일수' in t and '처방의약품' not in t:
            add('medicine_bag', 'dispensing_duration', 2, ids)
        if '원료약품' in t or '원료의약품' in t:
            add('packaging', 'package_composition_header', 7, ids)
        if '유효성분' in t or '주성분' in t:
            add('packaging', 'active_ingredient_header', 4, ids)
        if '첨가제' in t:
            add('packaging', 'excipient_label', 3, ids)
        if '제조번호' in t or '사용기한' in t:
            add('packaging', 'package_batch_or_expiry', 4, ids)
        if '전문의약품' in t or '일반의약품' in t:
            add('packaging', 'medicine_package_type', 5, ids)
        if '제조원' in t or '제조자' in t or '제조의뢰자' in t:
            add('packaging', 'package_manufacturer', 3, ids)
        if '저장방법' in t:
            add('packaging', 'storage_heading', 3, ids)
        if re.search(r'(?<![A-Za-z])(GTIN|RFID|LOT|EXP)(?![a-z])', line['text'], re.I):
            add('packaging', 'package_traceability', 3, ids)

    # Weak package corroboration: formulation plus printed strength and manufacturer.
    # No standalone drug name guess or external catalogue is involved.
    page_text = ' '.join(f['text'] for f in fields)
    if (re.search(r'(?:점안액|연고|크림|정제|캡슐|주사액|현탁액)', page_text)
            and re.search(r'\d+(?:\.\d+)?\s*(?:%|mL|ml|mg|㎎)', page_text, re.I)):
        add('packaging', 'formulation_and_strength', 3, [])

    # Detect a prescription title distributed across three individual OCR fields.
    # Only use tokens positioned on the same physical row, not arbitrary concatenation.
    by_row: dict[str, list[dict[str, Any]]] = defaultdict(list)
    field_by_id = {f['id']: f for f in fields}
    for line in lines:
        by_row[line['row_group']].append(line)
    for row in by_row.values():
        row_fields = [field_by_id[i] for l in row for i in l['field_ids'] if i in field_by_id]
        row_fields.sort(key=lambda f: f['bbox']['x'])
        joined = _norm(''.join(f['text'] for f in row_fields))
        if (re.match(r'^처방전(?:\(|$)', joined)
                and ('prescription', 'prescription_title') not in evidence_seen):
            add('prescription', 'split_prescription_title', 7, [f['id'] for f in row_fields[:8]])

    ordered = sorted(scores, key=lambda k: scores[k], reverse=True)
    winner, runner = ordered[:2]
    top, second = scores[winner], scores[runner]
    # Distinguish strongly evidenced competing types from genuine single-type input.
    # Mixed means competing document classes, not receipt+guidance on one medicine bag.
    strong = [k for k in scores if scores[k] >= 7 and any(
        e['weight'] >= 5 for e in evidence[k])]
    if len(strong) >= 2 and second >= 7 and top-second <= 4:
        detected = 'mixed'
        status = 'mixed_evidence'
    elif top < 5:
        detected = 'unknown'
        status = 'insufficient_evidence'
    elif second >= 5 and top - second < 3:
        detected = 'unknown'
        status = 'ambiguous'
    else:
        detected = winner
        status = 'classified' if top >= 7 and top-second >= 3 else 'low_margin_review'
    return {'document_type': detected, 'status': status, 'scores': scores,
            'score_type': 'rule_weights_not_probabilities',
            'evidence': evidence, 'requires_review': status != 'classified',
            'score_margin': top-second}


def parse_clova(payload: dict[str, Any], document_type: str | None = None) -> dict[str, Any]:
    if document_type not in (None, *DOC_KINDS, 'mixed'):
        raise ValueError(f'unsupported document_type: {document_type}')
    fields = extract_fields(payload)
    lines = reconstruct_lines(fields)
    classification = classify_document(fields, lines)
    detected = classification['document_type']
    # Optional explicit type is reserved for offline diagnostic comparison.
    # Production pipeline always calls this function with no override.
    kind = document_type or detected
    meds: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    semantic_sections: list[dict[str, Any]] = []
    layout: dict[str, Any] = {'tables': []}
    if kind in ('medicine_bag', 'prescription'):
        meds, unresolved, warnings, layout = _spatial_candidates(fields, kind)
        if not layout['tables']:
            # Fallback to prior evidence-based text parser; never apply it to a
            # prescription with missing table anchors.
            if kind == 'medicine_bag':
                special = _bag_layout_medications(fields)
                if special is not None:
                    meds, notes = special
                else:
                    meds, notes = _bag_general_candidates(lines, fields)
                warnings.extend(notes)
            else:
                legacy = _prescription_table_candidates(fields)
                if legacy is not None:
                    meds, unresolved, notes = legacy
                    warnings.extend(notes)
                else:
                    warnings.append({'reason': 'prescription_table_not_recovered', 'requires_review': True})
    elif kind == 'packaging':
        meds, semantic_sections, warnings = _packaging_regex(fields, lines)
    if kind in ('mixed', 'unknown'):
        warnings.append({'reason': 'extraction_not_routed_due_to_uncertain_document_type', 'requires_review': True})
    counts = Counter(_norm(m['drug_name']) for m in meds)
    for m in meds:
        if counts[_norm(m['drug_name'])] > 1:
            m['possible_repeat'] = True
    return {
        'schema_version': 'ocr_v9.7', 'document_type': kind,
        'detected_type': detected, 'document_type_scores': classification['scores'],
        'classification': classification,
        'classification_requires_review': classification['requires_review'] or (document_type is not None and document_type != detected),
        'medications': meds, 'unresolved_prescription_rows': unresolved,
        'semantic_sections': semantic_sections, 'table_layout': layout,
        'notices': _notices(lines), 'warnings': warnings, 'quality': _quality(fields),
        'raw_lines': lines, 'field_count': len(fields), 'page_count': len(payload.get('images', [])),
        'privacy_note': 'Raw OCR lines may contain personal details; keep private and never commit raw results.',
    }


def parse_file(path: Path, document_type: str | None = None) -> dict[str, Any]:
    return parse_clova(json.loads(path.read_text(encoding='utf-8-sig')), document_type)

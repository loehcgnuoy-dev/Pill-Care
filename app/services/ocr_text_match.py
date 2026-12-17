"""제품명이 찍히지 않은 포장 사진(성분표·효능·용법 면)의 약 후보 찾기.

약 이름 엔진(ocr_yejin)이 후보를 하나도 못 찾은 포장 사진에만 쓴다. 사진 글자에서 아래 근거를 뽑아
drugs·drug_texts(허가정보 효능·용법)와 맞춰 보고 일치율이 높은 제품을 후보로 낸다.

- 유효성분: '원료약품 및 분량 / 유효성분' 구간의 성분명 → 제품명 괄호 속 성분이 같은 제품
- 효능·효과, 용법·용량: 글자 3개 단위 일치율 (사진 문장이 허가 원문에 얼마나 들어 있는지)
- 함량, 제형, 전문/일반 구분, 업체명(있는 제품만)
- 성분을 못 찾으면 효능·용법 문장 조각으로 허가 원문 전체에서 찾는다

같은 성분의 복제약은 허가 원문이 거의 같아 하나로 좁히지 못하는 경우가 많다. 그래서 점수는 1.0 미만으로 두고
항상 사용자 확인(NEEDS_CONFIRM)으로 넘긴다. 업체명 데이터가 채워지면 정확도가 오른다.
"""

import asyncio
import bisect
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from app.core import default_logger
from app.models.drugs import Drug, DrugText, TextSection
from app.services.ocr_engine import product_index

MODEL = "TEXT_MATCH_V1"
MATCH_TYPE = "text_similarity_unconfirmed"
MAX_SCORE = 0.95  # 자동 확정되지 않게 (engine_match는 점수 1.0 이상 + 함량 일치만 자동 연결)
MAX_CANDIDATES = 5
_UNIT_WORDS = {"밀리그램", "밀리그람", "마이크로그램", "그램", "밀리리터"}
_FORMS = sorted(
    (
        "필름코팅정 서방정 장용정 구강붕해정 츄어블정 연질캡슐 경질캡슐 캡슐 시럽 현탁액 점안현탁액 점안액 안연고 "
        "점이액 점비액 크림 연고 로션 겔 외용액 질정 좌제 패치 주사 정"
    ).split(),
    key=len,
    reverse=True,
)
_HEADERS = [
    ("eff", r"효\s*능\s*[·.,ㆍ\s]*\s*효\s*과"),
    ("dos", r"용\s*법\s*[·.,ㆍ\s]*\s*용\s*량"),
    ("pre", r"사용상의?\s*주의\s*사항|주의\s*사항"),
    ("store", r"저\s*장\s*방\s*법|보\s*관\s*방\s*법"),
    ("look", r"성\s*상"),
    ("ing", r"원료\s*약품|유효\s*성분"),
    ("comp", r"제조\s*의뢰\s*자|제조\s*자|제조\s*원|판매\s*원|수입\s*자|본\s*사|공\s*장"),
]
_WEIGHTS = {"eff": 0.30, "dos": 0.30, "strength": 0.15, "form": 0.10, "type": 0.05, "company": 0.10}


def _nz(text: str | None) -> str:
    return re.sub(r"[^가-힣A-Za-z0-9%.]", "", text or "").lower()


def _grams(text: str, n: int = 3) -> set[str]:
    return {text[i : i + n] for i in range(len(text) - n + 1)}


def ingredients_of(name: str) -> list[str]:
    """제품명 괄호 속 성분명 (예: '자이데나정200밀리그램(유데나필)' → ['유데나필'])."""
    out: list[str] = []
    for group in re.findall(r"\(([^()]*(?:\([^()]*\))?[^()]*)\)", name):
        group = re.sub(r"\(.*?\)", "", group)
        if "수출명" in group or "1회용" in group:
            continue
        for part in re.split(r"[·,/+]", group):
            word = re.sub(r"[\s\d.%]", "", part)
            if re.fullmatch(r"[가-힣]{3,}", word) and word not in _UNIT_WORDS:
                out.append(word)
    return out


def form_of(name: str) -> str:
    base = re.sub(r"\(.*", "", name.replace(" ", ""))
    return next((f for f in _FORMS if f in base), "")


def sections(text: str) -> dict[str, str]:
    """사진 글자를 머리말(효능·효과, 용법·용량, 저장방법, 원료약품 등) 기준으로 나눈다."""
    marks = sorted((m.start(), m.end(), key) for key, pattern in _HEADERS for m in re.finditer(pattern, text))
    out: dict[str, str] = defaultdict(str)
    for i, (_, end, key) in enumerate(marks):
        nxt = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        out[key] += " " + re.sub(r"^[\s:：\-·】\]【\[■]+|[\s:：\-·】\]【\[■]+$", "", text[end:nxt])
    return dict(out)


@dataclass
class _Doc:
    item_seq: str
    name: str
    prescription: bool | None
    permit_status: str
    company: str
    efficacy: str
    dosage: str


@dataclass
class TextIndex:
    docs: list[_Doc]
    by_ingredient: dict[str, list[int]] = field(default_factory=dict)
    vocab: list[str] = field(default_factory=list)
    big: str = ""
    starts: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        by_ing: dict[str, list[int]] = defaultdict(list)
        parts: list[str] = []
        pos = 0
        for i, doc in enumerate(self.docs):
            for word in set(ingredients_of(doc.name)):
                by_ing[word].append(i)
            text = _nz(doc.efficacy) + "|" + _nz(doc.dosage)
            self.starts.append(pos)
            parts.append(text)
            pos += len(text) + 1
        self.by_ingredient = dict(by_ing)
        self.vocab = sorted(by_ing, key=len, reverse=True)
        self.big = "\x00".join(parts)

    def _by_ingredients(self, text: str, secs: dict[str, str]) -> tuple[list[int], list[str]]:
        segment = re.sub(r"\s", "", secs.get("ing") or text)
        if "ing" in secs:
            segment = segment.split("첨가제")[0]
        found: list[str] = []
        for word in self.vocab:
            if word in segment and not any(word in f for f in found):
                found.append(word)
                if len(found) >= 3:
                    break
        if not found:
            return [], found
        cands = [i for i in self.by_ingredient[found[0]] if all(w in self.docs[i].name.replace(" ", "") for w in found)]
        return cands or list(self.by_ingredient[found[0]]), found

    def _by_text(self, segment: str, limit: int = 50, size: int = 8, step: int = 5) -> list[int]:
        """효능·용법 문장 조각(8글자)이 허가 원문에 나오는 제품. 너무 흔한 조각(400개 제품 이상)은 무시."""
        s = _nz(segment)
        chunks = {s[i : i + size] for i in range(0, max(0, len(s) - size + 1), step)}
        chunks = {c for c in list(chunks)[:80] if not re.fullmatch(r"[\d.%]+", c)}
        votes: Counter[int] = Counter()
        for chunk in chunks:
            hits: set[int] = set()
            pos = self.big.find(chunk)
            while pos != -1 and len(hits) < 400:
                hits.add(bisect.bisect_right(self.starts, pos) - 1)
                pos = self.big.find(chunk, pos + 1)
            if len(hits) < 400:
                votes.update(hits)
        need = max(2, len(chunks) // 10)
        return [i for i, v in votes.most_common(limit) if v >= need]

    def _score(self, i: int, secs: dict[str, str], text: str, strengths: set[str], rx: bool | None) -> dict[str, Any]:
        doc = self.docs[i]
        parts: dict[str, float] = {}
        for key, ref in (("eff", doc.efficacy), ("dos", doc.dosage)):
            observed = _grams(_nz(secs.get(key)))
            if len(observed) >= 8:
                parts[key] = len(observed & _grams(_nz(ref))) / len(observed)
        doc_strengths = set(product_index.strength(doc.name))
        parts["strength"] = 1.0 if doc_strengths and doc_strengths <= strengths else 0.0
        compact = re.sub(r"\s", "", text)
        form = form_of(doc.name)
        tablet = form == "정" and re.search(r"\d+정|정제", compact)
        parts["form"] = 1.0 if form and (form in compact or tablet) else 0.0
        if rx is not None:
            parts["type"] = 1.0 if doc.prescription is rx else 0.0
        company = _nz(re.sub(r"\(주\)|주식회사", "", doc.company))
        parts["company"] = 1.0 if company and company in _nz(text) else 0.0
        used = [k for k in _WEIGHTS if k in parts]
        score = sum(_WEIGHTS[k] * parts[k] for k in used) / sum(_WEIGHTS[k] for k in used)
        if doc.permit_status != "정상":
            score -= 0.02
        return {"score": round(min(score, MAX_SCORE), 4), "parts": parts}

    def match(self, text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """사진 글자 → (후보 목록, 근거 요약). 후보는 ocr_yejin.brief()와 같은 모양."""
        secs = sections(text)
        rx = True if "전문의약품" in text else False if "일반의약품" in text else None
        strengths = set(product_index.strength(_nz(text)))
        cands, found = self._by_ingredients(text, secs)
        via = "ingredient"
        segment = f"{secs.get('eff', '')} {secs.get('dos', '')}"
        if not cands and len(_nz(segment)) >= 20:
            cands, via = self._by_text(segment), "text"
        scored = sorted(((self._score(i, secs, text, strengths, rx), i) for i in cands), key=lambda x: -x[0]["score"])
        hits = []
        for result, i in scored[:MAX_CANDIDATES]:
            doc = self.docs[i]
            hits.append(
                {
                    "item_seq": doc.item_seq,
                    "name": doc.name,
                    "score": result["score"],
                    "match_type": MATCH_TYPE,
                    "strength_status": "matched" if result["parts"].get("strength") else "unverified",
                    "observed_strengths": sorted(strengths)[:5],
                    "selection_blocked": False,
                    "permit_status": doc.permit_status,
                }
            )
        summary = {"ingredients": found, "via": via, "candidate_count": len(cands), "sections": sorted(secs)}
        return hits, summary


@dataclass
class _Cache:
    key: tuple[int, str] | None = None
    index: TextIndex | None = None


_cache = _Cache()
_lock = asyncio.Lock()


async def get_index() -> TextIndex:
    """drugs가 바뀌면(개수·최종 수정 시각) 다시 만든다. 효능·용법 원문 전체를 읽으므로 처음 한 번은 수 초 걸린다."""
    count = await Drug.all().count()
    latest = await Drug.all().order_by("-updated_at").limit(1).values_list("updated_at", flat=True)
    key = (count, str(latest[0] if latest else None))
    async with _lock:
        if _cache.index is not None and _cache.key == key:
            return _cache.index
        drugs = await Drug.all().values("id", "item_seq", "item_name", "is_prescription", "cancel_status", "entp_name")
        texts: dict[tuple[int, str], str] = {}
        rows = (
            await DrugText.filter(section__in=[TextSection.EFFICACY, TextSection.DOSAGE])
            .order_by("id")
            .values("drug_id", "section", "raw_text")
        )
        for row in rows:
            texts.setdefault((row["drug_id"], str(row["section"])), row["raw_text"])
        docs = [
            _Doc(
                item_seq=str(d["item_seq"]),
                name=d["item_name"],
                prescription=d["is_prescription"],
                permit_status=d["cancel_status"] if d["cancel_status"] and "정상" not in d["cancel_status"] else "정상",
                company=d["entp_name"] or "",
                efficacy=texts.get((d["id"], str(TextSection.EFFICACY)), ""),
                dosage=texts.get((d["id"], str(TextSection.DOSAGE)), ""),
            )
            for d in drugs
            if d["item_name"]
        ]
        _cache.index = await asyncio.to_thread(TextIndex, docs)
        _cache.key = key
        default_logger.info("OCR 텍스트 매칭 색인 준비: 제품 %s개", len(docs))
        return _cache.index


async def text_candidates(pages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """ocr_yejin.pages_from_payload 결과(복원 글자)로 후보 찾기. 실패하면 빈 목록."""
    try:
        text = "\n".join(p.get("reconstructed_text") or p.get("native_text") or "" for p in pages)
        index = await get_index()
        return index.match(text)
    except Exception:
        default_logger.exception("OCR 텍스트 매칭 실패")
        return [], {}

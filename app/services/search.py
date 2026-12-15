"""Semantic Creative Search: семантический поиск + обычные фильтры, понимание запросов на естественном языке."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..embeddings import cosine, embed
from ..models import Approach, Creative
from .creatives import GEO_CODES, creative_dict, refresh_embedding

LANG_WORDS = {
    "pt": ["португал", "portugu", "бразильск"], "es": ["испан", "spanish", "españ"], "en": ["англ", "english"],
    "ru": ["русск", "russian"], "it": ["итальян"], "de": ["немец"], "fr": ["француз"], "tr": ["турец"],
}
GEO_WORDS = {"BR": ["бразил", "brazil", "brasil"], "MX": ["мексик", "mexic"], "PT": ["португали"],
             "AR": ["аргентин"], "CL": ["чили"], "CO": ["колумби"], "PE": ["перу"], "ES": ["испани"],
             "IT": ["итали"], "DE": ["германи"], "PL": ["польш"], "TR": ["турци"], "KZ": ["казахст"], "IN": ["инди"]}
KIND_WORDS = {"video": ["видео", "ролик", "video"], "image": ["картинк", "изображен", "статик", "баннер", "image"],
              "script": ["сценари", "script"], "text": ["текст"]}
FORMAT_WORDS = {"interview": ["интервью", "interview", "entrevista"], "ugc": ["ugc", "юджиси"],
                "news": ["новост", "news", "репортаж"], "podcast": ["подкаст", "podcast"],
                "testimonial": ["отзыв", "testimonial", "депоз"], "slideshow": ["слайдшоу", "slideshow"]}
NUM_WORDS = {"одн": 1, "дву": 2, "две": 2, "два": 2, "тр": 3, "четыр": 4, "пят": 5, "десят": 10}


def _num(tok: str) -> float | None:
    tok = tok.lower()
    if re.fullmatch(r"\d+(?:[.,]\d+)?", tok):
        return float(tok.replace(",", "."))
    for k, v in NUM_WORDS.items():
        if tok.startswith(k):
            return float(v)
    return None


def parse_query(q: str) -> dict:
    """Разобрать запрос на фильтры + остаточный смысловой текст. Без LLM, детерминированно."""
    text = q.lower()
    f: dict = {}
    for code, words in LANG_WORDS.items():
        if any(w in text for w in words):
            f["language"] = code
            break
    for code, words in GEO_WORDS.items():
        if any(w in text for w in words):
            f["geo"] = code
            break
    m = re.search(r"\b([A-Z]{2})[_\-]?(\d{2,4})\b", q)
    if m and m.group(1) in GEO_CODES:
        f["ref_code"] = f"{m.group(1)}_{m.group(2)}"
    for kind, words in KIND_WORDS.items():
        if any(w in text for w in words):
            f["kind"] = kind
            break
    for fmt, words in FORMAT_WORDS.items():
        if any(w in text for w in words):
            f["format_hint"] = fmt
            break
    m = re.search(r"(до|меньше|короче|не длиннее)\s+(\S+)\s+(минут|мин|секунд|сек)", text)
    if m:
        n = _num(m.group(2))
        if n:
            f["max_duration"] = n * (60 if m.group(3).startswith("мин") else 1)
    m = re.search(r"(от|больше|длиннее|дольше)\s+(\S+)\s+(минут|мин|секунд|сек)", text)
    if m:
        n = _num(m.group(2))
        if n:
            f["min_duration"] = n * (60 if m.group(3).startswith("мин") else 1)
    if re.search(r"похож|similar|аналогичн", text):
        f["similar"] = True
    m = re.search(r"исполнител[ья]\s+([A-Za-zА-Яа-яЁё][\w\-]+)", q)
    if m and m.group(1).lower() not in {"этот", "этого", "данный"}:
        f["performer"] = m.group(1)
    return f


def search_creatives(db: Session, query: str = "", *, filters: dict | None = None, limit: int = 20,
                     include_archived: bool = False) -> dict:
    parsed = parse_query(query) if query else {}
    f = {**parsed, **{k: v for k, v in (filters or {}).items() if v not in (None, "")}}
    qset = db.query(Creative)
    if not include_archived:
        qset = qset.filter(Creative.status == "active")
    for key in ("geo", "language", "kind", "performer"):
        if f.get(key):
            qset = qset.filter(getattr(Creative, key) == (f[key].upper() if key == "geo" else f[key]))
    if f.get("approach_id"):
        qset = qset.filter(Creative.approach_id == int(f["approach_id"]))
    if f.get("max_duration"):
        qset = qset.filter(Creative.duration_sec <= float(f["max_duration"]))
    if f.get("min_duration"):
        qset = qset.filter(Creative.duration_sec >= float(f["min_duration"]))
    if f.get("is_test") is not None and f.get("is_test") != "":
        qset = qset.filter(Creative.is_test == bool(f["is_test"]))
    candidates = qset.all()

    ref = None
    if f.get("ref_code"):
        ref = db.query(Creative).filter_by(code=f["ref_code"]).first()
    if ref is not None and f.get("similar"):
        refresh_embedding(ref)
        qvec = ref.embedding
        candidates = [c for c in candidates if c.id != ref.id]
        mode = f"похожие на {ref.code}"
    elif ref is not None and not f.get("similar"):
        # «варианты этого креатива/подхода»: версии и креативы того же подхода
        root_id = ref.parent_id or ref.id
        candidates = [c for c in candidates if c.id == root_id or c.parent_id == root_id or
                      (ref.approach_id and c.approach_id == ref.approach_id)]
        qvec = ref.embedding
        mode = f"версии и тот же подход, что у {ref.code}"
    else:
        semantic = query
        if f.get("format_hint"):
            semantic += " " + f["format_hint"]
        qvec = embed(semantic, "query") if semantic.strip() else None
        mode = "семантический" if qvec else "фильтры"

    results = []
    for c in candidates:
        if c.embedding is None:
            refresh_embedding(c)
        score = cosine(qvec, c.embedding) if qvec else 0.0
        if f.get("format_hint"):
            hay = " ".join([c.format or "", c.title, str((c.analysis or {}).get("description", {}).get("format", ""))]).lower()
            if any(w in hay for w in FORMAT_WORDS[f["format_hint"]]):
                score += 0.35  # явное совпадение формата важнее смысловой близости
        results.append((c, score))
    results.sort(key=lambda x: (-x[1], x[0].code))
    if qvec is not None and f.get("format_hint"):
        results = [r for r in results if r[1] > 0.3] or results
    out = [{**creative_dict(c), "score": round(s, 3)} for c, s in results[:limit]]
    return {"mode": mode, "applied_filters": {k: v for k, v in f.items() if k not in {"similar"}},
            "total_candidates": len(candidates), "results": out}


def search_approaches(db: Session, query: str, limit: int = 10) -> list[dict]:
    qv = embed(query, "query")
    items = db.query(Approach).filter(Approach.status == "active").all()
    scored = sorted(((a, cosine(qv, a.embedding)) for a in items), key=lambda x: -x[1])[:limit]
    return [{"id": a.id, "name": a.name, "description": a.description[:300], "geos": a.geos, "score": round(s, 3)}
            for a, s in scored]

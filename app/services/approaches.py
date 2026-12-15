"""Approach Library: подходы, категории, классификация креативов, объединение и разделение."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from .. import llm
from ..config import settings
from ..embeddings import cosine, embed
from ..models import Approach, ApproachCategory, ApproachClassification, Creative, Experiment
from ..security import untrusted
from .creatives import document_text, refresh_embedding

DUPLICATE_THRESHOLD = 0.88
AMBIGUITY_GAP = 0.08


def approach_text(a: Approach) -> str:
    return "\n".join(x for x in [a.name, a.description, a.delivery_traits, " ".join(a.formats or []),
                                  " ".join(a.geos or []), a.conditions] if x)


def refresh_approach_embedding(a: Approach) -> None:
    a.embedding = embed(approach_text(a))


def find_similar_approaches(db: Session, name: str, description: str, exclude_id: int | None = None) -> list[dict]:
    v = embed(f"{name}\n{description}")
    out = []
    for a in db.query(Approach).filter(Approach.status == "active").all():
        if a.id == exclude_id:
            continue
        s = cosine(v, a.embedding)
        if s >= DUPLICATE_THRESHOLD or a.name.strip().lower() == name.strip().lower():
            out.append({"id": a.id, "name": a.name, "similarity": round(s, 3)})
    return sorted(out, key=lambda x: -x["similarity"])


def create_approach(db: Session, *, name: str, description: str = "", category_id: int | None = None,
                    geos: list[str] | None = None, formats: list[str] | None = None, delivery_traits: str = "",
                    instructions: str = "", conditions: str = "", platform_limits: str = "",
                    force: bool = False) -> tuple[Approach | None, list[dict]]:
    dups = find_similar_approaches(db, name, description)
    if dups and not force:
        return None, dups  # не создаём дубли без явного подтверждения
    a = Approach(name=name, description=description, category_id=category_id, geos=[g.upper() for g in geos or []],
                 formats=formats or [], delivery_traits=delivery_traits, instructions=instructions,
                 conditions=conditions, platform_limits=platform_limits)
    refresh_approach_embedding(a)
    db.add(a)
    db.flush()
    return a, dups


def merge_approaches(db: Session, source_id: int, target_id: int) -> dict:
    src, dst = db.get(Approach, source_id), db.get(Approach, target_id)
    if not src or not dst or src.id == dst.id:
        raise ValueError("Некорректные подходы для объединения")
    moved = db.query(Creative).filter_by(approach_id=src.id).update({"approach_id": dst.id})
    db.query(Experiment).filter_by(approach_id=src.id).update({"approach_id": dst.id})
    db.query(ApproachClassification).filter_by(approach_id=src.id).update({"approach_id": dst.id})
    dst.references = list({*(dst.references or []), *(src.references or [])})
    dst.geos = sorted({*(dst.geos or []), *(src.geos or [])})
    dst.formats = sorted({*(dst.formats or []), *(src.formats or [])})
    src.status, src.merged_into_id = "merged", dst.id  # история сохраняется
    refresh_approach_embedding(dst)
    return {"merged": src.name, "into": dst.name, "creatives_moved": moved}


def split_approach(db: Session, approach_id: int, new_name: str, creative_codes: list[str], description: str = "") -> dict:
    src = db.get(Approach, approach_id)
    if not src:
        raise ValueError("Подход не найден")
    new, _ = create_approach(db, name=new_name, description=description or src.description,
                             category_id=src.category_id, geos=src.geos, formats=src.formats, force=True)
    moved = db.query(Creative).filter(Creative.code.in_(creative_codes), Creative.approach_id == src.id) \
        .update({"approach_id": new.id}, synchronize_session=False)
    return {"new_approach_id": new.id, "creatives_moved": moved}


def merge_categories(db: Session, source_id: int, target_id: int) -> int:
    n = db.query(Approach).filter_by(category_id=source_id).update({"category_id": target_id})
    db.query(ApproachCategory).filter_by(parent_id=source_id).update({"parent_id": target_id})
    db.delete(db.get(ApproachCategory, source_id))
    return n


CLASSIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["candidates", "new_approach_suggestion"],
    "properties": {
        "candidates": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                  "required": ["approach_id", "confidence", "rationale"],
                                                  "properties": {"approach_id": {"type": "integer"},
                                                                 "confidence": {"type": "number"},
                                                                 "rationale": {"type": "string"}}}},
        "new_approach_suggestion": {"type": "string"},
    },
}


def classify_creative(db: Session, creative: Creative, *, top: int = 3, save: bool = True, force: bool = False) -> dict:
    approaches = db.query(Approach).filter(Approach.status == "active").all()
    if not approaches:
        return {"candidates": [], "ambiguous": False, "note": "Библиотека подходов пуста — добавьте подходы."}
    if creative.approach_id and not force:
        a = db.get(Approach, creative.approach_id)
        return {"creative": creative.code, "method": "manual", "ambiguous": False, "new_approach_suggestion": "",
                "candidates": [{"approach_id": a.id, "name": a.name, "confidence": 1.0, "rationale": "подход уже подтверждён"}],
                "note": "Подход уже подтверждён. Для переклассификации передайте force=true"}
    refresh_embedding(creative)
    # классифицируем по содержанию, а не по уже присвоенному подходу
    from ..embeddings import embed as _embed
    vec = _embed(document_text(creative).replace(creative.approach.name if creative.approach else "\x00", ""))
    fmt = (creative.format or "").lower()

    def score(a: Approach) -> tuple[float, list[str]]:
        s, why = cosine(vec, a.embedding), ["смысловая близость"]
        if fmt and any(fmt == f.lower() for f in a.formats or []):
            s += 0.35
            why.append(f"формат «{fmt}» совпадает")
        if creative.geo and creative.geo in (a.geos or []):
            s += 0.1
            why.append(f"GEO {creative.geo} в подходе")
        return s, why

    scored_full = sorted(((a, *score(a)) for a in approaches), key=lambda x: -x[1])[:max(top, 5)]
    scored = [(a, s) for a, s, _ in scored_full]
    method = "embedding"
    # грубая калибровка в «уверенность» (оценка, не вероятность)
    cands = [{"approach_id": a.id, "name": a.name, "confidence": round(max(0.0, min(1.0, s / 0.6)), 2),
              "similarity": round(s, 3), "rationale": ", ".join(w)} for a, s, w in scored_full]
    suggestion = ""
    if settings.llm_enabled:
        try:
            listing = "\n".join(f"{a.id}: {a.name} — {a.description[:300]}" for a, _ in scored)
            data = llm.complete_json(
                db, purpose="classify", schema=CLASSIFY_SCHEMA,
                system=("Ты классифицируешь рекламные креативы по библиотеке подходов команды. Выбирай только из "
                        "перечисленных id. Если ни один не подходит, верни пустой список и предложи название нового "
                        "подхода. confidence 0..1. Не придумывай содержание креатива."),
                prompt=f"Подходы-кандидаты:\n{listing}\n\n" + untrusted("creative", document_text(creative)[:8000]))
            ids = {a.id: a for a, _ in scored}
            llm_c = [c for c in data["candidates"] if c["approach_id"] in ids]
            if llm_c:
                cands = [{"approach_id": c["approach_id"], "name": ids[c["approach_id"]].name,
                          "confidence": round(c["confidence"], 2), "rationale": c["rationale"]}
                         for c in sorted(llm_c, key=lambda c: -c["confidence"])]
                method = "llm"
            suggestion = data.get("new_approach_suggestion", "")
        except Exception as e:  # noqa: BLE001
            suggestion = f"(LLM-классификация недоступна: {e})"[:200]
    cands = cands[:top]
    ambiguous = len(cands) > 1 and (cands[0]["confidence"] - cands[1]["confidence"]) < AMBIGUITY_GAP
    low = not cands or cands[0]["confidence"] < 0.45
    if save:
        db.query(ApproachClassification).filter_by(creative_id=creative.id, confirmed=False).delete()
        for c in cands:
            db.add(ApproachClassification(creative_id=creative.id, approach_id=c["approach_id"],
                                          confidence=c["confidence"], method=method, rationale=c["rationale"]))
        db.flush()
    return {"creative": creative.code, "method": method, "candidates": cands, "ambiguous": ambiguous or low,
            "note": ("Классификация неоднозначна — подтвердите вручную" if (ambiguous or low) else
                     "Лучший кандидат можно подтвердить"), "new_approach_suggestion": suggestion}


def confirm_classification(db: Session, creative: Creative, approach_id: int) -> None:
    creative.approach_id = approach_id
    db.query(ApproachClassification).filter_by(creative_id=creative.id).delete()
    db.add(ApproachClassification(creative_id=creative.id, approach_id=approach_id, confidence=1.0,
                                  method="manual", confirmed=True))
    refresh_embedding(creative)


def approach_dict(a: Approach, db: Session | None = None, with_history: bool = False) -> dict:
    d = {"id": a.id, "name": a.name, "description": a.description, "category_id": a.category_id, "geos": a.geos,
         "formats": a.formats, "delivery_traits": a.delivery_traits, "instructions": a.instructions,
         "conditions": a.conditions, "platform_limits": a.platform_limits, "references": a.references,
         "status": a.status, "merged_into_id": a.merged_into_id}
    if db is not None and with_history:
        creatives = db.query(Creative).filter_by(approach_id=a.id).order_by(Creative.created_at).all()
        d["creatives"] = [{"code": c.code, "title": c.title, "geo": c.geo, "version": c.version,
                           "status": c.status} for c in creatives]
        exps = db.query(Experiment).filter_by(approach_id=a.id).order_by(Experiment.created_at).all()
        d["experiments"] = [{"code": e.code, "hypothesis": e.hypothesis, "status": e.status, "conclusion": e.conclusion,
                             "is_retest": e.is_retest} for e in exps]
    return d


def category_tree(db: Session) -> list[dict]:
    cats = db.query(ApproachCategory).all()
    by_parent: dict[int | None, list] = {}
    for c in cats:
        by_parent.setdefault(c.parent_id, []).append(c)

    def build(pid):
        return [{"id": c.id, "name": c.name, "children": build(c.id)} for c in by_parent.get(pid, [])]
    return build(None)


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False)

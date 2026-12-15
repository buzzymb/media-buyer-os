"""Creative Comparison: сравнение материалов с разделением фактов, гипотез и возможных объяснений."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from .. import llm
from ..config import settings
from ..models import Creative
from ..security import untrusted
from . import stats


def _desc_val(c: Creative, key: str):
    v = ((c.analysis or {}).get("description") or {}).get(key)
    return v.get("value") if isinstance(v, dict) else v


def facts_table(db: Session, creatives: list[Creative]) -> list[dict]:
    rows = []
    for c in creatives:
        st = stats.creative_stats(db, c.code)
        m = st.get("metrics", {}) if st.get("has_data") else {}
        rows.append({
            "code": c.code, "title": c.title, "kind": c.kind, "geo": c.geo, "language": c.language,
            "format": c.format or _desc_val(c, "format"), "approach": c.approach.name if c.approach else None,
            "version": c.version, "duration_sec": c.duration_sec, "hook": _desc_val(c, "hook"),
            "cta": _desc_val(c, "cta"), "structure": [b.get("name") for b in ((c.analysis or {}).get("description") or {}).get("blocks", [])],
            "visual_style": _desc_val(c, "visual_style"), "editing_pace": _desc_val(c, "editing_pace"),
            "scenes": ((c.analysis or {}).get("scene_stats") or {}).get("count"),
            "transcript_excerpt": ((c.transcript or {}).get("text") or c.text_content or "")[:400],
            "landings": [l.ref for l in c.links if l.kind == "landing"],
            "test_period": [st.get("first_day"), st.get("last_day")] if st.get("has_data") else None,
            "stats": {k: m.get(k) for k in ("spend", "impressions", "ctr", "link_ctr", "cpc", "hook_rate", "hold_p50",
                                             "leads", "registrations", "ftd", "cpl", "cpa_ftd", "roi")} if m else None,
            "data_sources": st.get("sources"), "mapping": st.get("mapping"),
        })
    return rows


COMPARE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["facts", "hypotheses", "possible_explanations", "limitations", "next_test"],
    "properties": {"facts": {"type": "array", "items": {"type": "string"}},
                   "hypotheses": {"type": "array", "items": {"type": "string"}},
                   "possible_explanations": {"type": "array", "items": {"type": "string"}},
                   "limitations": {"type": "array", "items": {"type": "string"}},
                   "next_test": {"type": "string"}},
}


def compare(db: Session, codes: list[str]) -> dict:
    creatives = db.query(Creative).filter(Creative.code.in_(codes)).all()
    missing = sorted(set(codes) - {c.code for c in creatives})
    table = facts_table(db, creatives)
    limitations = []
    with_stats = [r for r in table if r["stats"]]
    if len(with_stats) < len(table):
        limitations.append("Не у всех материалов есть статистика — сравнение эффективности неполное")
    for r in with_stats:
        conv = (r["stats"].get("ftd") or 0) + (r["stats"].get("registrations") or 0)
        if conv < 30:
            limitations.append(f"{r['code']}: мало конверсий ({conv:.0f}) — различия могут быть случайными")
    periods = {tuple(r["test_period"]) for r in with_stats if r["test_period"]}
    if len(periods) > 1:
        limitations.append("Материалы тестировались в разные периоды — условия запуска различаются")
    limitations.append("Без контролируемого эксперимента нельзя утверждать, что конкретный элемент вызвал разницу в конверсии")
    summary = {"facts": [], "hypotheses": [], "possible_explanations": [], "limitations": limitations,
               "next_test": "", "method": "heuristic"}
    if settings.llm_enabled and table:
        try:
            data = llm.complete_json(
                db, purpose="compare", schema=COMPARE_SCHEMA,
                system=("Ты аналитик креативов. Раздели вывод на: факты (только то, что прямо есть в данных), гипотезы, "
                        "возможные объяснения и ограничения. Не утверждай причинно-следственную связь без корректного "
                        "эксперимента. Учитывай размер выборки и разные периоды. Предложи следующий корректный A/B-тест. По-русски."),
                prompt=untrusted("comparison_table", json.dumps(table, ensure_ascii=False))
                + f"\nИзвестные ограничения: {limitations}")
            summary = {**data, "limitations": sorted(set(limitations + data["limitations"])), "method": "llm"}
        except Exception as e:  # noqa: BLE001
            summary["note"] = f"LLM недоступен: {e}"[:200]
    if summary["method"] == "heuristic":
        for r in table:
            s = r["stats"] or {}
            summary["facts"].append(f"{r['code']}: формат {r['format'] or '—'}, длительность {r['duration_sec'] or '—'} с, "
                                    f"CTR {s.get('ctr')}, CPA FTD {s.get('cpa_ftd')}, FTD {s.get('ftd')}")
    return {"compared": [r["code"] for r in table], "missing": missing, "table": table, "summary": summary}

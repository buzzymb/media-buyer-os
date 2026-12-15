"""Experiment Engine (минимальная версия для MVP): учёт экспериментов, поиск и предупреждение о повторах."""
from __future__ import annotations

from datetime import date

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import Approach, Experiment


def config_key(geo, approach_id, creative_code, creative_version, landing_code, landing_version, structure) -> str:
    return "|".join(str(x or "-").strip().lower() for x in
                    (geo, approach_id, creative_code, creative_version, landing_code, landing_version, structure))


def find_similar(db: Session, *, geo=None, approach_id=None, creative_code=None, landing_code=None) -> list[Experiment]:
    q = db.query(Experiment)
    if geo:
        q = q.filter(Experiment.geo == geo.upper())
    if approach_id:
        q = q.filter(Experiment.approach_id == approach_id)
    if creative_code:
        q = q.filter(Experiment.creative_code == creative_code)
    if landing_code:
        q = q.filter(Experiment.landing_code == landing_code)
    return q.order_by(Experiment.created_at.desc()).all()


def prepare(db: Session, *, hypothesis: str, geo: str | None = None, approach_id: int | None = None,
            creative_code: str | None = None, creative_version: int | None = None, landing_code: str | None = None,
            landing_version: int | None = None, campaign_structure: str = "", launch_conditions: str = "",
            primary_metric: str = "cpa_ftd", secondary_metrics: list[str] | None = None, planned_sample: str = "",
            save: bool = False) -> dict:
    key = config_key(geo, approach_id, creative_code, creative_version, landing_code, landing_version, campaign_structure)
    repeats = db.query(Experiment).filter(Experiment.config_key == key).all()
    related = find_similar(db, geo=geo, approach_id=approach_id, creative_code=creative_code)[:10]
    warning = None
    if repeats:
        warning = ("Такая конфигурация уже тестировалась: " + ", ".join(f"{e.code} ({e.status}, вывод: {e.conclusion or '—'})"
                                                                     for e in repeats) +
                   ". Повторный тест допустим (рынок меняется) и будет отмечен как повторная проверка.")
    draft = {"hypothesis": hypothesis, "geo": (geo or "").upper() or None, "approach_id": approach_id,
             "creative_code": creative_code, "creative_version": creative_version, "landing_code": landing_code,
             "landing_version": landing_version, "campaign_structure": campaign_structure,
             "launch_conditions": launch_conditions, "primary_metric": primary_metric,
             "secondary_metrics": secondary_metrics or [], "planned_sample": planned_sample or
             "не менее 30 конверсий основной метрики на вариант или заранее заданный бюджет",
             "is_retest": bool(repeats)}
    out = {"draft": draft, "repeat_warning": warning,
           "related_history": [experiment_dict(e) for e in related]}
    if save:
        n = (db.query(func.count(Experiment.id)).scalar() or 0) + 1
        e = Experiment(code=f"EXP-{n:04d}", config_key=key, **{k: v for k, v in draft.items()})
        db.add(e)
        db.flush()
        out["experiment"] = experiment_dict(e)
    return out


def update(db: Session, code: str, **fields) -> Experiment:
    e = db.query(Experiment).filter_by(code=code).first()
    if not e:
        raise ValueError("Эксперимент не найден")
    for k in ("status", "result", "conclusion", "start_date", "end_date", "planned_sample"):
        if fields.get(k) is not None:
            v = fields[k]
            if k.endswith("_date") and isinstance(v, str):
                v = date.fromisoformat(v)
            setattr(e, k, v)
    return e


def experiment_dict(e: Experiment) -> dict:
    return {"code": e.code, "hypothesis": e.hypothesis, "geo": e.geo, "approach_id": e.approach_id,
            "creative_code": e.creative_code, "creative_version": e.creative_version, "landing_code": e.landing_code,
            "landing_version": e.landing_version, "campaign_structure": e.campaign_structure,
            "primary_metric": e.primary_metric, "secondary_metrics": e.secondary_metrics,
            "planned_sample": e.planned_sample, "result": e.result, "conclusion": e.conclusion, "status": e.status,
            "is_retest": e.is_retest, "start_date": e.start_date.isoformat() if e.start_date else None,
            "end_date": e.end_date.isoformat() if e.end_date else None}


def history(db: Session, *, geo=None, approach: str | None = None, creative_code=None, query: str | None = None) -> list[dict]:
    q = db.query(Experiment)
    if geo:
        q = q.filter(Experiment.geo == geo.upper())
    if approach:
        a = db.query(Approach).filter(Approach.name.ilike(f"%{approach}%")).first()
        if a:
            q = q.filter(Experiment.approach_id == a.id)
    if creative_code:
        q = q.filter(Experiment.creative_code == creative_code)
    if query:
        q = q.filter(Experiment.hypothesis.ilike(f"%{query}%") | Experiment.conclusion.ilike(f"%{query}%"))
    return [experiment_dict(e) for e in q.order_by(Experiment.created_at.desc()).limit(100).all()]

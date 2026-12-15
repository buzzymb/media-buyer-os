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
    if fields.get("status") == "running" and not e.start_date:
        e.start_date = date.today()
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


def evaluate(db: Session, code: str) -> dict:
    """Подвести итог по данным: цифры креатива/лендинга эксперимента за период теста против остальных в том же GEO."""
    import statistics as st
    from datetime import date as _d

    from . import stats

    e = db.query(Experiment).filter_by(code=code).first()
    if not e:
        raise ValueError("Эксперимент не найден")
    if not e.start_date:
        return {"verdict": "не запущен", "explanation": ["Сначала отметь запуск: тогда программа знает, за какие дни считать"]}
    by, key = ("creative", e.creative_code) if e.creative_code else (("landing", e.landing_code) if e.landing_code else (None, None))
    if not by:
        return {"verdict": "нечего считать", "explanation": ["В эксперименте не указан ни креатив, ни лендинг"]}
    g = stats.grouped(db, by=by, geo=e.geo, date_from=e.start_date, date_to=e.end_date or _d.today())["items"]
    mine = next((i for i in g if i["key"] == key), None)
    metric = e.primary_metric or "cpa_ftd"
    label, direction = stats.PRIMARY_METRICS.get(metric, (metric, "lower"))
    if not mine:
        return {"verdict": "нет данных", "explanation": [f"За период теста нет статистики по {key}. Загрузи отчёт за эти дни"]}
    m = mine["metrics"]
    conv_key = "ftd" if metric in {"cpa_ftd", "roi", "profit", "roas"} else ("leads" if metric == "cpl" else "registrations")
    conv = m.get(conv_key) or 0
    val = m.get(metric)
    others = [i["metrics"].get(metric) for i in g if i["key"] != key and i["metrics"].get(metric) is not None]
    base = st.median(others) if others else None
    why = [f"{label}: {val if val is not None else '—'}" + (f" против медианы остальных {base:.2f}" if base is not None else ""),
           f"конверсий ({conv_key}): {conv:.0f}, расход: {m.get('spend') or 0:.0f}, дней с данными: {mine['days']}"]
    if mine["has_test_data"]:
        why.append("в данных есть ТЕСТОВЫЕ строки")
    if conv < 30:
        verdict = "мало данных"
        why.append(f"для уверенного вывода нужно хотя бы 30 конверсий, сейчас {conv:.0f}")
    elif val is None or base is None:
        verdict = "не с чем сравнить"
        why.append("в том же GEO за тот же период нет других креативов/лендов для сравнения")
    else:
        better = val < base if direction == "lower" else val > base
        diff = abs(val - base) / base * 100 if base else 0
        if diff < 10:
            verdict = "на уровне остальных"
        else:
            verdict = "лучше остальных" if better else "хуже остальных"
        why.append(f"разница с медианой: {diff:.0f}%")
    return {"verdict": verdict, "metric": metric, "metric_label": label, "value": val, "baseline": base, "conversions": conv,
            "explanation": why, "suggested_result": "; ".join(why)}


def complete(db: Session, code: str, conclusion: str, *, save_to_kb: bool = True) -> Experiment:
    from datetime import date as _d

    from . import knowledge as kb

    e = db.query(Experiment).filter_by(code=code).first()
    if not e:
        raise ValueError("Эксперимент не найден")
    ev = evaluate(db, code)
    e.status, e.conclusion = "completed", conclusion or ev.get("verdict", "")
    e.end_date = e.end_date or _d.today()
    e.result = ev.get("suggested_result") or e.result
    if save_to_kb:
        kb.add_entry(db, kind="result", title=f"{e.code}: {e.hypothesis[:120]}",
                     body=f"Вывод: {e.conclusion}\nДанные: {e.result}\nGEO: {e.geo or '—'}, креатив: {e.creative_code or '—'}, ленд: {e.landing_code or '—'}",
                     source_type="experiment", source_ref=e.code)
    db.flush()
    return e

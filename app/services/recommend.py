"""Recommendation Engine: советы на основе твоих же данных. Каждый совет — с цифрами, на которых он построен,
и с действием (поставить задачу / завести эксперимент). Без LLM работает на правилах; советы, построенные на
ТЕСТОВЫХ данных, помечаются. Рекомендации не меняют расходы и не публикуют рекламу."""
from __future__ import annotations

import hashlib
import statistics as st
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..models import AppSetting, Creative, Experiment, Landing
from . import stats

PRIORITY = {"high": 0, "medium": 1, "low": 2}


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _dismissed(db: Session) -> set[str]:
    row = db.get(AppSetting, "reco_dismissed")
    return set(row.value or []) if row else set()


def dismiss(db: Session, rid: str) -> None:
    d = _dismissed(db)
    d.add(rid)
    db.merge(AppSetting(key="reco_dismissed", value=sorted(d)))
    db.flush()


def build(db: Session, *, days: int = 30, geo: str | None = None) -> dict:
    date_from = date.today() - timedelta(days=days)
    out: list[dict] = []
    rk = stats.rank_creatives(db, geo=geo, date_from=date_from)
    label = rk["primary_label"]
    creatives = {c.code: c for c in db.query(Creative).all()}

    def cinfo(code):
        c = creatives.get(code)
        return (c.geo if c else None), (c.approach.name if c and c.approach else None), (c.format if c else None)

    for i in rk["items"]:
        code, cat, s = i["creative"], i["category"], i["scores"]
        g, appr, fmt = cinfo(code)
        test = any("ТЕСТ" in x for x in i["explanation"])
        base = {"subject": code, "test_data": test}
        if cat == "confirmed":
            out.append({**base, "id": _id("scale", code), "type": "scale", "priority": "high",
                        "title": f"Масштабировать {code}: сделать вариации",
                        "why": [f"{label} = {i['primary_value']}, лучше медианы", f"{i['conversions']:.0f} конверсий за {i['days']} дн."] + i["explanation"][:1],
                        "action": {"kind": "task", "request": f"Поставь таск на 3 вариации креатива {code}" + (f" под {g}" if g else "") + (f" в формате {fmt}" if fmt else ""), "task_kind": "creative_video", "geo": g}})
        elif cat == "promising":
            out.append({**base, "id": _id("more", code), "type": "collect", "priority": "medium",
                        "title": f"Добрать данных по {code}: похоже, заходит",
                        "why": i["explanation"][:2],
                        "action": {"kind": "experiment", "hypothesis": f"{code} даёт {label} лучше медианы при достаточной выборке",
                                   "creative_code": code, "geo": g}})
        elif cat == "retest":
            out.append({**base, "id": _id("retest", code), "type": "retest", "priority": "medium",
                        "title": f"Перепроверить {code}: раньше был хорош", "why": i["explanation"][:2],
                        "action": {"kind": "experiment", "hypothesis": f"{code} по-прежнему даёт хороший {label}", "creative_code": code, "geo": g}})
        elif cat == "failed":
            out.append({**base, "id": _id("stop", code), "type": "stop", "priority": "medium",
                        "title": f"Не тратить на {code}: не зашёл", "why": i["explanation"][:2] + ["не повторять без существенных изменений"],
                        "action": None})
        if s.get("fatigue") and s["fatigue"] > 30 and cat in {"confirmed", "promising"}:
            out.append({**base, "id": _id("fatigue", code), "type": "refresh", "priority": "high",
                        "title": f"{code} выгорает: нужна новая версия",
                        "why": [f"CTR упал на {s['fatigue']:.0f}% от начала открутки"],
                        "action": {"kind": "task", "request": f"Поставь таск на новую версию креатива {code}: новый хук, тот же подход", "task_kind": "adaptation", "geo": g}})

    # подходы × GEO: где подход хорош, а креативов мало; где он хорош в одном GEO и не пробовался в другом
    ag = stats.grouped(db, by="approach_geo", date_from=date_from)["items"]
    metric = rk["primary_metric"]
    direction = stats.PRIMARY_METRICS[metric][1]
    vals = [x["metrics"].get(metric) for x in ag if x["metrics"].get(metric) is not None]
    if len(vals) >= 2:
        med = st.median(vals)
        tested = {(x["key"].split("|")[0], x["key"].split("|")[1]) for x in ag}
        geos = {gg for _, gg in tested}
        for x in ag:
            v = x["metrics"].get(metric)
            if v is None:
                continue
            appr, gg = x["key"].split("|", 1)
            good = v < med if direction == "lower" else v > med
            n_cr = sum(1 for c in creatives.values() if c.approach and c.approach.name == appr and c.geo == gg)
            if good and n_cr < 5:
                out.append({"id": _id("more_appr", appr, gg), "type": "approach", "priority": "medium", "subject": f"{appr} / {gg}",
                            "test_data": x["has_test_data"], "title": f"Сделать больше креативов в подходе «{appr}» для {gg}",
                            "why": [f"{stats.PRIMARY_METRICS[metric][0]} = {v:.2f} лучше медианы по подходам ({med:.2f})", f"креативов в этом подходе для {gg}: {n_cr}"],
                            "action": {"kind": "task", "request": f"Поставь таск на 3 креатива под {gg} в подходе {appr}", "task_kind": "creative_video", "geo": gg}})
            if good:
                for other in sorted(geos - {gg}):
                    if (appr, other) not in tested:
                        out.append({"id": _id("try_appr", appr, other), "type": "approach", "priority": "low", "subject": f"{appr} → {other}",
                                    "test_data": x["has_test_data"], "title": f"Попробовать подход «{appr}» в {other}",
                                    "why": [f"в {gg} он даёт {stats.PRIMARY_METRICS[metric][0]} {v:.2f} (лучше медианы)", f"в {other} этот подход ещё не тестировали"],
                                    "action": {"kind": "experiment", "hypothesis": f"Подход «{appr}», хорошо работающий в {gg}, сработает и в {other}", "geo": other}})

    # лендинги
    lr = stats.rank_landings(db, geo=geo, date_from=date_from)["items"]
    leader = next((x for x in lr if x["verdict"] == "лидер"), None)
    for x in lr:
        if x["verdict"] == "хуже лидера" and leader:
            out.append({"id": _id("lp_worse", x["landing"]), "type": "landing", "priority": "medium", "subject": x["landing"], "test_data": x["has_test_data"],
                        "title": f"Ленд {x['landing']} проигрывает {leader['landing']}",
                        "why": x["explanation"][:2],
                        "action": {"kind": "experiment", "hypothesis": f"Перевод трафика с {x['landing']} на {leader['landing']} улучшит конверсию клик→рега", "landing_code": leader["landing"]}})
    from .monitor import last_check
    for l in db.query(Landing).all():
        c = last_check(db, l.id)
        if c and c.alerts:
            out.append({"id": _id("lp_alert", l.code, c.checked_at), "type": "landing_fix", "priority": "high" if not c.ok else "medium",
                        "subject": l.code, "test_data": l.is_test, "title": f"Ленд {l.code}: проблемы при автопроверке", "why": c.alerts[:3],
                        "action": {"kind": "task", "request": f"Подготовь задачу на исправление проблем лендинга {l.code}", "task_kind": "landing_fix", "landing_code": l.code}})

    f = stats.funnel_totals(db, geo=geo, date_from=date_from)
    if f.get("weakest_step"):
        step = next(s for s in f["steps"] if s["name"] == f["weakest_step"])
        out.append({"id": _id("funnel", f["weakest_step"], days), "type": "funnel", "priority": "low", "subject": "воронка", "test_data": f["has_test_data"],
                    "title": f"Узкое место воронки: {f['weakest_step'].lower()}",
                    "why": [f"с прошлого шага доходит {step['from_prev_pct']}%", "смотри разбивку по лендам и креативам на экране «Воронка»"], "action": None})

    # эксперименты
    for e in db.query(Experiment).filter(Experiment.status == "running").all():
        if e.start_date and (date.today() - e.start_date).days > 14:
            out.append({"id": _id("exp_long", e.code), "type": "experiment", "priority": "medium", "subject": e.code, "test_data": False,
                        "title": f"Эксперимент {e.code} идёт {(date.today() - e.start_date).days} дн.: подведи итог",
                        "why": [e.hypothesis[:150]], "action": {"kind": "open_experiment", "code": e.code}})

    dismissed = _dismissed(db)
    seen, items = set(), []
    for r in out:
        if r["id"] in dismissed or r["id"] in seen:
            continue
        seen.add(r["id"])
        items.append(r)
    items.sort(key=lambda r: (PRIORITY[r["priority"]], r["type"]))
    return {"items": items, "period_days": days,
            "note": "Советы построены по правилам на твоих данных. Решение за тобой: программа сама ничего не включает и не выключает."}

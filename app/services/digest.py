"""Утренняя сводка: что важно сегодня. Только факты из базы — ничего не придумывается.
Текст в HTML-разметке Telegram (<b>, <i>), её же показываем в вебе."""
from __future__ import annotations

from datetime import date, timedelta
from html import escape

from sqlalchemy.orm import Session

from ..models import Experiment, Landing, StatRow, WeeekTask
from . import recommend, stats, weeek
from .monitor import last_check


def _fmt(x, nd=0):
    if x is None:
        return "—"
    return f"{x:,.{nd}f}".replace(",", " ")


def build(db: Session, *, user_weeek_id: str | None = None) -> dict:
    today = date.today()
    y = today - timedelta(days=1)
    sections: list[tuple[str, list[str]]] = []
    hidden = weeek.hidden_ids(db)
    names = weeek.member_names(db)
    me = user_weeek_id or weeek.my_user_id(db)

    # задачи
    open_tasks = [t for t in db.query(WeeekTask).filter(WeeekTask.completed.is_(False)).all() if t.weeek_id not in hidden]
    overdue = [t for t in open_tasks if t.due and str(t.due)[:10] < today.isoformat()]
    due_today = [t for t in open_tasks if t.due and str(t.due)[:10] == today.isoformat()]
    lines = []
    if me:
        mine_over = [t for t in overdue if me in (t.assignees or [])]
        mine_today = [t for t in due_today if me in (t.assignees or [])]
        lines.append(f"Твои: просрочено <b>{len(mine_over)}</b>, на сегодня <b>{len(mine_today)}</b>")
        lines += [f"🔴 {escape(t.title)}" for t in mine_over[:5]] + [f"🟡 {escape(t.title)}" for t in mine_today[:5]]
    by_person: dict[str, int] = {}
    for t in overdue:
        for a in t.assignees or ["—"]:
            by_person[a] = by_person.get(a, 0) + 1
    if by_person:
        lines.append("Просрочки по команде: " + ", ".join(f"{escape(names.get(a, 'без исполнителя'))} — {n}" for a, n in sorted(by_person.items(), key=lambda x: -x[1])[:6]))
    if not lines:
        lines.append("Просрочек нет 👌")
    sections.append(("📋 Задачи", lines))

    # цифры за вчера и 7 дней
    g1 = stats.grouped(db, by="all", date_from=y, date_to=y)["items"]
    g7 = stats.grouped(db, by="all", date_from=y - timedelta(days=6), date_to=y)["items"]
    if g7:
        m1 = g1[0]["metrics"] if g1 else {}
        m7 = g7[0]["metrics"]
        lines = [f"Вчера: расход <b>{_fmt(m1.get('spend'))}</b>, реги <b>{_fmt(m1.get('registrations'))}</b>, депы <b>{_fmt(m1.get('ftd'))}</b>, цена депа <b>{_fmt(m1.get('cpa_ftd'), 2)}</b>",
                 f"7 дней: расход {_fmt(m7.get('spend'))}, депы {_fmt(m7.get('ftd'))}, цена депа {_fmt(m7.get('cpa_ftd'), 2)}, ROI {_fmt(m7.get('roi'))}%"]
    else:
        lines = ["За последние 7 дней статистики нет — загрузи отчёт"]
    sections.append(("📈 Цифры", lines))

    # креативы
    rk = stats.rank_creatives(db, date_from=y - timedelta(days=6))["items"]
    good = [r for r in rk if r["category"] in {"confirmed", "promising"}][:3]
    bad = [r for r in rk if r["category"] == "failed"][:3]
    tired = [r for r in rk if (r["scores"].get("fatigue") or 0) > 30][:3]
    lines = []
    if good:
        lines.append("Заходят: " + ", ".join(f"<b>{escape(r['creative'])}</b>" for r in good))
    if tired:
        lines.append("Выгорают: " + ", ".join(escape(r["creative"]) for r in tired))
    if bad:
        lines.append("Не зашли: " + ", ".join(escape(r["creative"]) for r in bad))
    if lines:
        sections.append(("🎬 Креативы (7 дней)", lines))

    # ленды
    lines = []
    for l in db.query(Landing).all():
        c = last_check(db, l.id)
        if c and c.alerts:
            lines.append(f"{'🔴' if not c.ok else '🟠'} <b>{escape(l.code)}</b>: {escape(c.alerts[0])}")
    if lines:
        sections.append(("🧭 Лендинги", lines[:8]))

    # эксперименты
    lines = []
    for e in db.query(Experiment).filter(Experiment.status == "running").all():
        d = (today - e.start_date).days if e.start_date else None
        lines.append(f"{escape(e.code)}: {escape(e.hypothesis[:80])}" + (f" — идёт {d} дн." if d is not None else ""))
    for e in db.query(Experiment).filter(Experiment.status == "completed", Experiment.end_date >= y).all():
        lines.append(f"✅ {escape(e.code)} завершён: {escape((e.conclusion or '')[:100])}")
    if lines:
        sections.append(("🧪 Эксперименты", lines[:6]))

    # рекомендации
    rec = recommend.build(db, days=14)["items"][:3]
    if rec:
        sections.append(("💡 Что сделать сегодня", [f"{escape(r['title'])}" for r in rec]))

    test = db.query(StatRow.id).filter(StatRow.is_test.is_(True)).first() is not None
    head = f"<b>Сводка на {today.strftime('%d.%m.%Y')}</b>"
    if test:
        head += "\n<i>⚠ В базе есть ТЕСТОВЫЕ данные — это не результаты реальных кампаний</i>"
    text = head + "\n\n" + "\n\n".join(f"<b>{t}</b>\n" + "\n".join(ls) for t, ls in sections)
    return {"text": text, "sections": [{"title": t, "lines": ls} for t, ls in sections], "has_test_data": test}

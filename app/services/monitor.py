"""Автопроверка лендингов: жив ли, как быстро открывается, не сломались ли картинки/ссылки,
не поменялся ли текст, одинаково ли видят страницу пользователь и рекламный краулер.

Проверка только читает страницу (GET/HEAD), формы не отправляются. Новая версия в библиотеке
создаётся, только когда меняется видимый текст (а не служебный код страницы), чтобы не плодить версии.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Landing, LandingCheck
from . import landings as ld

log = logging.getLogger(__name__)


def _text_hash(html: str) -> str:
    return hashlib.sha256(ld._text_of(BeautifulSoup(html, "html.parser")).encode()).hexdigest()


def last_check(db: Session, landing_id: int) -> LandingCheck | None:
    return db.query(LandingCheck).filter_by(landing_id=landing_id).order_by(LandingCheck.checked_at.desc(), LandingCheck.id.desc()).first()


def check_landing(db: Session, landing: Landing, *, trigger: str = "manual") -> LandingCheck:
    prev = last_check(db, landing.id)
    chk = LandingCheck(landing_id=landing.id, trigger=trigger, alerts=[])
    alerts: list[str] = []
    try:
        main = ld.fetch(landing.url, ld.BROWSER_UA)
    except Exception as e:  # noqa: BLE001
        chk.ok = False
        alerts.append(f"Лендинг не открывается: {str(e)[:150]}")
        chk.alerts = alerts
        db.add(chk)
        db.flush()
        return chk
    chk.status, chk.load_time_sec, chk.final_url = main["status"], main["load_time_sec"], main["final_url"]
    if main["status"] >= 400:
        chk.ok = False
        alerts.append(f"Лендинг отвечает ошибкой HTTP {main['status']}")
    if main["load_time_sec"] and main["load_time_sec"] > settings.landing_slow_sec:
        alerts.append(f"Медленно открывается: {main['load_time_sec']:.1f} с (порог {settings.landing_slow_sec:g} с)")
    if not main["https"]:
        alerts.append("Страница открывается без HTTPS")
    start_host, final_host = urlparse(landing.url).hostname, urlparse(main["final_url"]).hostname
    if prev and prev.final_url and urlparse(prev.final_url).hostname != final_host:
        alerts.append(f"Изменился адрес после редиректов: был {urlparse(prev.final_url).hostname}, стал {final_host}")
    elif not prev and start_host != final_host:
        alerts.append(f"Редирект на другой домен: {final_host}")

    if main["status"] < 400:
        chk.text_hash = _text_hash(main["html"])
        last_v = landing.versions[-1] if landing.versions else None
        base_hash = prev.text_hash if prev and prev.text_hash else None
        changed = bool(base_hash and base_hash != chk.text_hash)
        if changed or last_v is None:
            tech = {k: main[k] for k in ("final_url", "status", "redirect_chain", "load_time_sec", "size_bytes", "https", "content_type")}
            lv, created = ld.snapshot(db, landing, main["html"], source="url", tech=tech)
            if created:
                chk.new_version = lv.version
            if changed:
                chk.content_changed = True
                alerts.append(f"Текст на странице изменился (сохранена версия {lv.version})")
        try:
            res = ld.check_resources(ld.analyze_structure(main["html"], main["final_url"]))
            chk.broken_count = len(res.get("broken", []))
            if chk.broken_count:
                alerts.append(f"Битые картинки/ссылки: {chk.broken_count} из {res.get('checked', 0)} проверенных")
        except Exception as e:  # noqa: BLE001
            log.warning("check_resources %s: %s", landing.code, e)
        try:
            crawler = ld.fetch(landing.url, ld.AD_CRAWLER_UA)
            if _text_hash(crawler["html"]) != chk.text_hash or crawler["final_url"] != main["final_url"]:
                alerts.append("Рекламный краулер видит другую страницу, чем пользователь. Проверь: модерация считает это клоакингом")
        except Exception:  # noqa: BLE001
            pass
    chk.alerts = alerts
    db.add(chk)
    db.flush()
    return chk


def run_all(db: Session, *, trigger: str = "manual") -> dict:
    items = db.query(Landing).filter(Landing.url.isnot(None), Landing.url != "").all()
    done, problems = 0, 0
    for l in items:
        try:
            c = check_landing(db, l, trigger=trigger)
            db.commit()
            done += 1
            problems += 1 if c.alerts else 0
        except Exception as e:  # noqa: BLE001
            db.rollback()
            log.warning("Автопроверка %s упала: %s", l.code, e)
    return {"checked": done, "with_problems": problems, "skipped_without_url": db.query(Landing).count() - len(items)}


def check_dict(c: LandingCheck | None) -> dict | None:
    if c is None:
        return None
    return {"checked_at": c.checked_at.isoformat() if c.checked_at else None, "ok": c.ok, "status": c.status,
            "load_time_sec": c.load_time_sec, "final_url": c.final_url, "content_changed": c.content_changed,
            "new_version": c.new_version, "broken_count": c.broken_count, "alerts": c.alerts or [], "trigger": c.trigger}


def overview(db: Session) -> list[dict]:
    out = []
    for l in db.query(Landing).order_by(Landing.created_at.desc()):
        out.append({"code": l.code, "name": l.name, "url": l.url, "last": check_dict(last_check(db, l.id))})
    return out


# ---------- расписание ----------

_started = False


def start_scheduler(session_factory) -> None:
    """Фоновая автопроверка в том же процессе. Первый запуск — через 2 минуты после старта программы."""
    global _started
    if _started or settings.landing_monitor_hours <= 0:
        return
    _started = True
    interval = timedelta(hours=settings.landing_monitor_hours)

    def loop():
        time.sleep(120)
        while True:
            t0 = datetime.now(timezone.utc)
            try:
                with session_factory() as db:
                    res = run_all(db, trigger="schedule")
                    log.info("Автопроверка лендингов: %s", res)
            except Exception as e:  # noqa: BLE001
                log.warning("Автопроверка лендингов не удалась: %s", e)
            time.sleep(max(60.0, (t0 + interval - datetime.now(timezone.utc)).total_seconds()))

    threading.Thread(target=loop, name="landing-monitor", daemon=True).start()
    log.info("Автопроверка лендингов включена: раз в %s ч", settings.landing_monitor_hours)

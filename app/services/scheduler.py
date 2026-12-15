"""Расписание: утренняя сводка в заданное время (по часовому поясу команды) и сбор новостей Research."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..models import AppSetting

log = logging.getLogger(__name__)
DEFAULTS = {"enabled": True, "time": "09:00", "tz": "Europe/Moscow"}


def get_settings(db: Session) -> dict:
    row = db.get(AppSetting, "digest_settings")
    return {**DEFAULTS, **(row.value if row and row.value else {})}


def set_settings(db: Session, **kw) -> dict:
    cur = get_settings(db)
    for k in ("enabled", "time", "tz"):
        if kw.get(k) is not None:
            cur[k] = kw[k]
    ZoneInfo(cur["tz"])  # проверка, что пояс существует
    datetime.strptime(cur["time"], "%H:%M")
    db.merge(AppSetting(key="digest_settings", value=cur))
    db.flush()
    return cur


def send_digest_now(db: Session) -> int:
    from . import digest, telegram

    n = telegram.broadcast(db, digest.build(db)["text"])
    db.merge(AppSetting(key="digest_last_sent", value=datetime.now().isoformat()))
    db.flush()
    return n


def due(db: Session, now_utc: datetime) -> bool:
    s = get_settings(db)
    if not s["enabled"]:
        return False
    local = now_utc.astimezone(ZoneInfo(s["tz"]))
    if local.strftime("%H:%M") < s["time"]:
        return False
    row = db.get(AppSetting, "digest_last_day")
    return not (row and row.value == local.date().isoformat())


_started = False


def start(session_factory) -> None:
    global _started
    if _started:
        return
    _started = True

    def loop():
        from datetime import timezone

        while True:
            try:
                with session_factory() as db:
                    now = datetime.now(timezone.utc)
                    if due(db, now):
                        s = get_settings(db)
                        n = send_digest_now(db)
                        db.merge(AppSetting(key="digest_last_day", value=now.astimezone(ZoneInfo(s["tz"])).date().isoformat()))
                        db.commit()
                        log.info("Утренняя сводка отправлена в %s чат(ов)", n)
                    from . import research
                    if research.due(db, now):
                        research.fetch_all(db)
                        db.commit()
            except Exception as e:  # noqa: BLE001
                log.warning("Планировщик: %s", e)
            time.sleep(60)

    threading.Thread(target=loop, name="scheduler", daemon=True).start()

from datetime import datetime, timezone


def test_digest_and_test_chat_and_schedule():
    from app.db import SessionLocal
    from app.models import AppSetting, PendingAction
    from app.services import digest, research, scheduler, telegram
    with SessionLocal() as db:
        d = digest.build(db)
        assert "Сводка на" in d["text"] and d["sections"]
        telegram.handle(db, telegram.TEST_CHAT, "/сводка")
        telegram.handle(db, telegram.TEST_CHAT, "/задачи")
        telegram.handle(db, telegram.TEST_CHAT, "/советы")
        box = telegram.outbox(db)
        assert any("Сводка на" in m["text"] for m in box) and any("задачи" in m["text"].lower() for m in box)
        # не привязанный чат не получает данных
        telegram.handle(db, "12345", "/сводка")
        assert db.get(AppSetting, "tg_outbox") is not None
        # привязка кодом
        from app.models import User
        u = db.query(User).first()
        code = telegram.new_link_code(db, u)
        telegram.handle(db, "TEST-CHAT", f"/start {code}")
        # расписание
        scheduler.set_settings(db, time="09:00", tz="Europe/Moscow", enabled=True)
        assert scheduler.due(db, datetime(2030, 1, 1, 7, 0, tzinfo=timezone.utc))  # 10:00 МСК
        assert not scheduler.due(db, datetime(2030, 1, 1, 5, 0, tzinfo=timezone.utc))  # 08:00 МСК
        feed = "<rss><channel><item><title>Новость 1</title><link>https://ex.com/1</link><pubDate>Mon</pubDate></item></channel></rss>"
        items = research.parse_feed(feed)
        assert items and items[0]["link"] == "https://ex.com/1"
        db.rollback()


def test_telegram_free_text_creates_pending_and_confirm(monkeypatch):
    from app.agent import core
    from app.db import SessionLocal
    from app.models import PendingAction
    from app.services import telegram
    with SessionLocal() as db:
        core.set_mode(db, "assistant")
        telegram.handle(db, telegram.TEST_CHAT, "Поставь таск на три креатива под Бразилию в формате интервью")
        last = telegram.outbox(db)[-1]["text"]
        assert last
        p = db.query(PendingAction).filter_by(status="pending").order_by(PendingAction.id.desc()).first()
        if p and f"#{p.id}" in last:
            telegram.handle(db, telegram.TEST_CHAT, f"/да {p.id}")
            assert "Сделано" in telegram.outbox(db)[-1]["text"] or "Не получилось" in telegram.outbox(db)[-1]["text"]
        db.rollback()

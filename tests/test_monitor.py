from app.services import landings as ld, monitor


def test_monitor_detects_change_and_down(monkeypatch):
    pages = {"html": "<html><body><h1>Привет</h1></body></html>", "status": 200}

    def fake_fetch(url, ua=None):
        if pages["status"] is None:
            raise ld.LandingError("timeout")
        return {"final_url": url, "status": pages["status"], "redirect_chain": [], "load_time_sec": 0.2, "size_bytes": 10,
                "https": True, "html": pages["html"], "content_type": "text/html"}

    monkeypatch.setattr(ld, "fetch", fake_fetch)
    monkeypatch.setattr(ld, "check_resources", lambda s, limit=25: {"checked": 0, "broken": []})
    from app.db import SessionLocal
    with SessionLocal() as db:
        l, _ = ld.create_landing(db, name="mon", url="https://example.com/lp", geo="BR")
        c1 = monitor.check_landing(db, l)
        assert c1.ok and not c1.alerts and c1.new_version == 1
        pages["html"] = "<html><body><h1>Новый текст</h1></body></html>"
        db.refresh(l)
        c2 = monitor.check_landing(db, l)
        assert c2.content_changed and c2.new_version == 2
        pages["status"] = None
        c3 = monitor.check_landing(db, l)
        assert not c3.ok and "не открывается" in c3.alerts[0]
        db.rollback()

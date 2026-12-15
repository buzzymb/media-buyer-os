import httpx2

from app.services.weeek import LiveWeeek


class _R:
    status_code = 200
    content = b"1"

    def json(self):
        return {"success": True, "tasks": [{"id": 1, "title": "x"}], "hasMore": False}


def test_live_tasks_sends_laravel_booleans(monkeypatch):
    seen = {}

    def fake(method, url, params=None, **kw):
        seen.update(params)
        return _R()

    monkeypatch.setattr(httpx2, "request", fake)
    assert len(LiveWeeek("t", "https://api.weeek.net/public/v1").tasks()) == 1
    assert seen["all"] == 1 and "completed" not in seen
    LiveWeeek("t", "https://x").tasks(completed=False)
    assert seen["completed"] == 0


def test_onboarding_detect():
    from app.services.weeek import is_onboarding
    assert is_onboarding("Создайте проект") and is_onboarding("Пригласите команду")
    assert not is_onboarding("2 BR Pablo M")


def test_stats_reupload_and_xlsx(client_db=None):
    import io
    from openpyxl import Workbook
    from app.db import SessionLocal
    from app.models import StatRow
    from app.services import stats
    csv_text = "Дата,Название объявления,Расход,Депозиты\n2026-12-01,ZZ_901 test,10,1\n2026-12-02,ZZ_901 test,20,2\n"
    with SessionLocal() as db:
        stats.import_csv(db, csv_text.encode(), source="tracker", filename="aio.csv")
        r = stats.import_csv(db, csv_text.encode(), source="tracker", filename="aio.csv")
        assert r["replaced"] == 2
        assert db.query(StatRow).filter_by(creative_code="ZZ_901").count() == 2
        wb = Workbook(); ws = wb.active
        ws.append(["Отчёт AIO"]); ws.append(["Дата", "Название объявления", "Расход", "Депозиты"]); ws.append(["2026-12-03", "ZZ_901 x", 5, 0])
        buf = io.BytesIO(); wb.save(buf)
        r = stats.import_csv(db, buf.getvalue(), source="tracker", filename="aio.xlsx")
        assert r["rows"] == 1 and db.query(StatRow).filter_by(creative_code="ZZ_901").count() == 3
        db.rollback()

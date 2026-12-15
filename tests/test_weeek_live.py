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

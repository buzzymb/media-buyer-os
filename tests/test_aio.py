import httpx2

from app.config import settings
from app.services import aio


class _R:
    def __init__(self, code, js=None, text=""):
        self.status_code, self._js, self.text = code, js, text

    def json(self):
        return self._js


def test_aio_sync_and_errors(monkeypatch):
    monkeypatch.setattr(settings, "aio_token", "SECRET123")
    monkeypatch.setattr(settings, "aio_tenant_id", "tenant-1")
    seen = []

    def fake(url, params=None, headers=None, timeout=None):
        seen.append((url, params, headers))
        if url.endswith("/campaigns"):
            return _R(200, {"rows": [{"uuid": "u1", "human_id": 1043, "name": "FR nutra push", "is_archived": False,
                                       "countries": ["FR"], "languages": ["fr"], "active_dependencies": {"landings": [{"name": "LP quiz v3"}]},
                                       "owner": {"name": "Ivan P."}, "created_at": {"timestamp": 1, "string": "2026-06-25T09:32:33Z"}}]})
        if url.endswith("/landings"):
            return _R(500, {"error": "Table access denied"}, '{"error": "Table access denied"} SECRET123')
        return _R(200, {"rows": []})

    monkeypatch.setattr(httpx2, "get", fake)
    from app.db import SessionLocal
    with SessionLocal() as db:
        r = aio.sync(db)
        assert r["counts"]["campaigns"] == 1 and "landings" in r["errors"]
        assert "SECRET123" not in r["errors"]["landings"]
        c = aio.stored(db, "campaigns")[0]
        assert c["id"] == 1043 and c["landings"] == ["LP quiz v3"] and c["owner"] == "Ivan P."
        db.rollback()
    assert seen[0][1]["token"] == "SECRET123" and seen[0][2]["X-Tenant-Id"] == "tenant-1"

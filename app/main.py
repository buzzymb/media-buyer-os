"""Точка входа: `uvicorn app.main:app`."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .config import settings
from .db import SessionLocal, init_db
from .security import ensure_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
WEB = Path(__file__).parent / "web"


def create_app() -> FastAPI:
    init_db()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    (settings.storage_dir / "inbox").mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        ensure_admin(db)
    app = FastAPI(title="Media Buyer OS — Brain", version="0.1.0")
    app.include_router(router)

    @app.on_event("startup")
    def _start_monitor():
        from .services import monitor, scheduler, telegram
        monitor.start_scheduler(SessionLocal)
        if settings.landing_monitor_hours > 0:  # в тестах фоновые задачи выключены той же настройкой
            scheduler.start(SessionLocal)
            telegram.start_polling(SessionLocal)

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        # Версия в ссылках на JS/CSS, чтобы браузер после обновления не брал старые файлы из кэша.
        ver = str(int(max((WEB / f).stat().st_mtime for f in ("app.js", "style.css"))))
        html = (WEB / "index.html").read_text(encoding="utf-8")
        html = html.replace("/static/app.js", f"/static/app.js?v={ver}").replace("/static/style.css", f"/static/style.css?v={ver}")
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()

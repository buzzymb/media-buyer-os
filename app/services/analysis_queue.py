"""Фоновая очередь анализа креативов: массовая загрузка не ждёт, пока каждый ролик проанализируется.
Анализ идёт по одному ролику за раз (FFmpeg и LLM не перегружаются). Очередь живёт в памяти процесса:
после перезапуска непроанализированные креативы можно поставить в очередь снова кнопкой."""
from __future__ import annotations

import logging
import queue
import threading
from datetime import datetime, timezone

log = logging.getLogger(__name__)

_q: "queue.Queue[tuple[str, int]]" = queue.Queue()
_state: dict[str, dict] = {}
_lock = threading.Lock()
_worker: threading.Thread | None = None


def _set(code: str, **kw) -> None:
    with _lock:
        _state.setdefault(code, {}).update(kw, updated_at=datetime.now(timezone.utc).isoformat())


def enqueue(code: str, user_id: int) -> None:
    with _lock:
        if _state.get(code, {}).get("status") in {"queued", "running"}:
            return
    _set(code, status="queued", error=None)
    _q.put((code, user_id))
    _ensure_worker()


def status() -> dict:
    with _lock:
        items = dict(_state)
    counts = {s: sum(1 for x in items.values() if x.get("status") == s) for s in ("queued", "running", "done", "error")}
    return {"counts": counts, "items": items}


def _ensure_worker() -> None:
    global _worker
    if _worker and _worker.is_alive():
        return
    _worker = threading.Thread(target=_run, name="creative-analysis", daemon=True)
    _worker.start()


def _run() -> None:
    from ..agent import tools as T
    from ..db import SessionLocal
    from ..models import User

    while True:
        code, user_id = _q.get()
        _set(code, status="running")
        try:
            with SessionLocal() as db:
                user = db.get(User, user_id)
                out = T.run_tool(T.ToolContext(db=db, user=user, mode="operator", actor="user"), "analyze_creative", {"code": code})
                db.commit()
            if "error" in out:
                _set(code, status="error", error=str(out["error"])[:300])
            else:
                _set(code, status="done")
        except Exception as e:  # noqa: BLE001
            log.warning("Анализ %s не удался: %s", code, e)
            _set(code, status="error", error=str(e)[:300])
        finally:
            _q.task_done()

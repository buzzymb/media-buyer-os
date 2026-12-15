"""Подготовка к локальному запуску: создаёт .env с паролем администратора и заполняет демо-данными при первом запуске."""
import secrets
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
env = ROOT / ".env"
if not env.exists():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    text = text.replace("ADMIN_TOKEN=\n", f"ADMIN_TOKEN=mbb-{secrets.token_urlsafe(12)}\n", 1)
    env.write_text(text, encoding="utf-8")
    print("Создан файл настроек .env")
sys.path.insert(0, str(ROOT))
from app.db import SessionLocal, init_db  # noqa: E402
from app.models import Creative  # noqa: E402

init_db()
with SessionLocal() as db:
    empty = db.query(Creative.id).first() is None
if empty and not (ROOT / "data" / ".demo_skipped").exists():
    if shutil.which("ffmpeg"):
        print("Загружаю демо-примеры (помечены «ТЕСТ»)...")
        import runpy
        runpy.run_path(str(ROOT / "scripts" / "seed_demo.py"), run_name="__main__")
    else:
        print("Демо-примеры пропущены: нужен ffmpeg.")

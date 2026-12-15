"""Проверка подключения к WEEEK Public API на живом токене (только чтение).

Запуск на сервере, где в .env задан WEEEK_API_TOKEN:
    python scripts/weeek_check.py
Скрипт вызывает только GET-эндпоинты из app/services/weeek.py::ENDPOINTS и печатает, какие ответили,
чтобы сверить пути и поля с актуальной документацией https://developers.weeek.net/. Задачи не создаются.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.services.weeek import ENDPOINTS, LiveWeeek, WeeekError  # noqa: E402

if not settings.weeek_api_token:
    sys.exit("WEEEK_API_TOKEN не задан в .env")
api = LiveWeeek(settings.weeek_api_token, settings.weeek_base_url)
for name, (method, path) in ENDPOINTS.items():
    if method != "GET" or "{id}" in path:
        continue
    try:
        data = api._req(name, params={"perPage": 1} if name == "tasks" else None)
        keys = list(data.keys()) if isinstance(data, dict) else type(data).__name__
        print(f"OK   {method} {path:22} ключи ответа: {keys}")
    except WeeekError as e:
        print(f"FAIL {method} {path:22} {e}")

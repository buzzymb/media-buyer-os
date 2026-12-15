"""Конфигурация приложения. Все секреты читаются только из окружения (.env) на сервере."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Минимальный загрузчик .env без внешних зависимостей. Не перезаписывает уже заданные переменные."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


BASE_DIR = Path(__file__).resolve().parent.parent
_load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    """Пустое значение в .env трактуется как «не задано»."""
    v = os.environ.get(name, "")
    return v if v.strip() else default


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # Режим работы. TEST_MODE=true — интеграции без ключей работают через явно помеченные заглушки.
    test_mode: bool = field(default_factory=lambda: _bool("TEST_MODE", True))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'brain.db'}"))
    storage_dir: Path = field(default_factory=lambda: Path(_env("STORAGE_DIR", str(BASE_DIR / "data" / "storage"))))
    # Разрешённые корни для импорта из локальных папок (через ':').
    import_roots: list[str] = field(default_factory=lambda: [p for p in _env("IMPORT_ROOTS", "").split(":") if p])

    admin_token: str = field(default_factory=lambda: _env("ADMIN_TOKEN", ""))

    # LLM (Anthropic Claude)
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY", ""))
    model_complex: str = field(default_factory=lambda: _env("LLM_MODEL_COMPLEX", "claude-opus-5-5"))
    model_cheap: str = field(default_factory=lambda: _env("LLM_MODEL_CHEAP", "claude-haiku-5-5"))
    llm_daily_budget_usd: float = field(default_factory=lambda: float(_env("LLM_DAILY_BUDGET_USD", "20")))
    llm_max_agent_steps: int = field(default_factory=lambda: int(_env("LLM_MAX_AGENT_STEPS", "12")))

    # Embeddings: local (хэш-векторизация, без сети) | voyage
    embeddings_provider: str = field(default_factory=lambda: _env("EMBEDDINGS_PROVIDER", "local"))
    voyage_api_key: str = field(default_factory=lambda: _env("VOYAGE_API_KEY", ""))
    voyage_model: str = field(default_factory=lambda: _env("VOYAGE_MODEL", "voyage-3.5"))

    # Speech-to-text: none | openai_whisper | local_whisper
    stt_provider: str = field(default_factory=lambda: _env("STT_PROVIDER", "none"))
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY", ""))
    stt_model: str = field(default_factory=lambda: _env("STT_MODEL", "whisper-1"))
    ocr_enabled: bool = field(default_factory=lambda: _bool("OCR_ENABLED", False))

    # WEEEK Public API
    pagespeed_api_key: str = field(default_factory=lambda: _env("PAGESPEED_API_KEY"))
    weeek_api_token: str = field(default_factory=lambda: _env("WEEEK_API_TOKEN", ""))
    weeek_base_url: str = field(default_factory=lambda: _env("WEEEK_BASE_URL", "https://api.weeek.net/public/v1"))
    weeek_app_url: str = field(default_factory=lambda: _env("WEEEK_APP_URL", "https://app.weeek.net"))
    weeek_workspace_id: str = field(default_factory=lambda: _env("WEEEK_WORKSPACE_ID", ""))
    # Шаблон ссылки на задачу; сверить с адресом задачи в браузере и при необходимости поменять в .env
    weeek_task_url_template: str = field(default_factory=lambda: _env(
        "WEEEK_TASK_URL_TEMPLATE", "https://app.weeek.net/ws/{workspace_id}/task/{task_id}"))

    # AIO Data API (токен передаётся GET-параметром token, тенант — заголовком X-Tenant-Id)
    aio_token: str = field(default_factory=lambda: _env("AIO_TOKEN", ""))
    aio_tenant_id: str = field(default_factory=lambda: _env("AIO_TENANT_ID", ""))
    aio_base_url: str = field(default_factory=lambda: _env("AIO_BASE_URL", "https://app.aio.tech/api/v1/data"))

    # Media Buyer OS
    mbos_api_url: str = field(default_factory=lambda: _env("MBOS_API_URL", ""))
    mbos_api_token: str = field(default_factory=lambda: _env("MBOS_API_TOKEN", ""))

    # Telegram (этап 6)
    telegram_bot_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN", ""))

    # Лендинги
    # Автопроверка лендингов: раз в N часов (0 — выключено)
    landing_monitor_hours: float = field(default_factory=lambda: float(_env("LANDING_MONITOR_HOURS", "6")))
    landing_slow_sec: float = field(default_factory=lambda: float(_env("LANDING_SLOW_SEC", "3")))
    landing_fetch_timeout: float = field(default_factory=lambda: float(_env("LANDING_FETCH_TIMEOUT", "20")))
    landing_allowed_domains: list[str] = field(default_factory=lambda: [d.strip().lower() for d in _env("LANDING_ALLOWED_DOMAINS", "").split(",") if d.strip()])

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def weeek_live(self) -> bool:
        return bool(self.weeek_api_token)


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings

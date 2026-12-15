"""Клиент языковой модели (Anthropic Claude): выбор модели по типу задачи, кэш, учёт токенов и лимиты расходов."""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from .config import settings
from .models import LLMCache, LLMUsage

log = logging.getLogger(__name__)

# $ за 1M токенов (input, output). Обновляйте при изменении прайса.
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}
CACHE_READ_FACTOR = 0.1

# Экономичная модель — классификация/извлечение/теги/простые отчёты; мощная — сложный анализ и многошаговые задачи.
CHEAP_PURPOSES = {"classify", "extract", "tag", "simple_report", "translate", "template_extract", "parse_request"}


class LLMUnavailable(RuntimeError):
    pass


def daily_budget(db) -> float:
    """Суточный лимит: из Настроек (если задан там), иначе LLM_DAILY_BUDGET_USD из .env."""
    from .models import AppSetting
    row = db.get(AppSetting, "llm_daily_budget")
    try:
        return float(row.value) if row and row.value is not None else settings.llm_daily_budget_usd
    except (TypeError, ValueError):
        return settings.llm_daily_budget_usd


class BudgetExceeded(RuntimeError):
    pass


def model_for(purpose: str) -> str:
    return settings.model_cheap if purpose in CHEAP_PURPOSES else settings.model_complex


def _client():
    if not settings.llm_enabled:
        raise LLMUnavailable("ANTHROPIC_API_KEY не задан — LLM-функции недоступны (работает эвристический режим).")
    import anthropic

    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def spent_today(db: Session) -> float:
    since = datetime.now(timezone.utc) - timedelta(days=1)
    return float(db.query(func.coalesce(func.sum(LLMUsage.cost_usd), 0.0)).filter(LLMUsage.ts >= since).scalar() or 0.0)


def check_budget(db: Session) -> None:
    limit = daily_budget(db)
    if spent_today(db) >= limit:
        raise BudgetExceeded(f"Достигнут суточный лимит расходов на AI ({limit}$). Его можно поднять в Настройках.")


def record_usage(db: Session, model: str, purpose: str, usage: Any, cached_locally: bool = False) -> float:
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    pin, pout = PRICES.get(model, (4.0, 20.0))
    cost = (inp * pin + out * pout + cr * pin * CACHE_READ_FACTOR) / 1_000_000
    db.add(LLMUsage(model=model, purpose=purpose, input_tokens=inp, output_tokens=out,
                    cache_read_tokens=cr, cost_usd=cost, cached_locally=cached_locally))
    db.flush()
    return cost


def _cache_key(purpose: str, model: str, system: str, prompt: str, schema: dict | None) -> str:
    h = hashlib.sha256()
    for part in (purpose, model, system, prompt, json.dumps(schema or {}, sort_keys=True)):
        h.update(part.encode())
        h.update(b"\x00")
    return h.hexdigest()


def _text_of(response) -> str:
    return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")


def complete_json(db: Session, *, purpose: str, system: str, prompt: str, schema: dict,
                  images: list[tuple[str, str]] | None = None, use_cache: bool = True,
                  effort: str | None = None) -> dict:
    """Один запрос со структурированным JSON-ответом. Результаты кэшируются: неизменившиеся материалы
    повторно не анализируются."""
    model = model_for(purpose)
    key = _cache_key(purpose, model, system, prompt + "".join(i[1][:64] for i in images or []), schema)
    if use_cache:
        hit = db.get(LLMCache, key)
        if hit is not None:
            db.add(LLMUsage(model=model, purpose=purpose, cached_locally=True))
            return hit.response  # type: ignore[return-value]
    check_budget(db)
    client = _client()
    content: list[dict] = []
    for media_type, b64 in images or []:
        content.append({"type": "image", "source": {"type": "base64", "media_type": media_type, "data": b64}})
    content.append({"type": "text", "text": prompt})
    kwargs: dict[str, Any] = dict(
        model=model, max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"format": {"type": "json_schema", "schema": schema}, **({"effort": effort} if effort else {})},
    )
    response = _create(client, kwargs)
    record_usage(db, model, purpose, response.usage)
    if response.stop_reason == "refusal":
        raise LLMUnavailable("Модель отклонила запрос.")
    data = json.loads(_text_of(response))
    if use_cache:
        db.merge(LLMCache(key=key, purpose=purpose, response=data))
    return data


def _create(client, kwargs: dict):
    """Вызов Messages API. Для моделей с поддержкой включаем серверный fallback при отказе."""
    import anthropic

    if kwargs["model"] in {"claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-2"}:
        try:
            return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        except anthropic.BadRequestError as e:  # fallback недоступен для аккаунта — обычный запрос
            log.warning("fallback unavailable: %s", e.message)
    return client.messages.create(**kwargs)


def agent_turn(db: Session, *, system: list[dict], messages: list[dict], tools: list[dict]):
    """Один шаг агентного цикла (ручной цикл — нужен контроль разрешений и журнал по каждому инструменту)."""
    check_budget(db)
    client = _client()
    model = settings.model_complex
    kwargs = dict(model=model, max_tokens=16000, system=system, messages=messages, tools=tools,
                  output_config={"effort": "medium"}, cache_control={"type": "ephemeral"})
    response = _create(client, kwargs)
    record_usage(db, model, "agent", response.usage)
    return response


def usage_summary(db: Session, days: int = 30) -> dict:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (db.query(LLMUsage.model, LLMUsage.purpose, func.count(), func.sum(LLMUsage.input_tokens),
                     func.sum(LLMUsage.output_tokens), func.sum(LLMUsage.cost_usd),
                     func.sum(case((LLMUsage.cached_locally, 1), else_=0)))
            .filter(LLMUsage.ts >= since).group_by(LLMUsage.model, LLMUsage.purpose).all())
    items = [dict(model=r[0], purpose=r[1], calls=r[2], input_tokens=r[3] or 0, output_tokens=r[4] or 0,
                  cost_usd=round(r[5] or 0, 4), local_cache_hits=int(r[6] or 0)) for r in rows]
    return {"days": days, "spent_24h_usd": round(spent_today(db), 4), "daily_budget_usd": daily_budget(db),
            "items": items, "llm_enabled": settings.llm_enabled}

"""AIO Data API (https://app.aio.tech/api/v1/data), по документации из интерфейса AIO.

- Токен передаётся GET-параметром `token` (не заголовком), тенант — заголовком `X-Tenant-Id`.
- Ответ: {"rows": [...]} ; пагинация page (с 1) и limit (1..1000); сортировка всегда created_at DESC.
- Видимость: не-админ видит только то, что ему расшарено / чем он владеет. Нет доступа к таблице → HTTP 500
  {"error": "Table access denied"}; нет доступа к колонкам → 403.
- Публичного эндпоинта со статистикой (расход, клики, конверсии по дням) в документации нет: статистику
  загружаем выгрузками отчётов (CSV/Excel). Через API забираем справочники: кампании, лендинги, источники и т.д.
Токен никогда не пишется в логи и сообщения об ошибках.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting

log = logging.getLogger(__name__)

ENTITIES = {
    "campaigns": "Кампании", "landings": "Лендинги", "sources": "Источники", "destinations": "Назначения (офферы)",
    "domains": "Домены", "metrics": "Метрики", "landing-types": "Типы лендингов", "users": "Пользователи",
    "advertisers": "Рекламодатели", "advertiser-types": "Типы рекламодателей",
}
SYNC = ["campaigns", "landings", "sources", "destinations"]


class AioError(RuntimeError):
    pass


def configured() -> bool:
    return bool(settings.aio_token)


def _hide(text: str) -> str:
    return text.replace(settings.aio_token, "***") if settings.aio_token else text


def get(entity: str, *, page: int = 1, limit: int = 100) -> list[dict]:
    import httpx2 as httpx

    if not configured():
        raise AioError("AIO не подключён: впиши AIO_TOKEN (и AIO_TENANT_ID) в файл .env")
    if entity not in ENTITIES:
        raise AioError(f"Неизвестный раздел AIO: {entity}")
    headers = {"Accept": "application/json"}
    if settings.aio_tenant_id:
        headers["X-Tenant-Id"] = settings.aio_tenant_id
    try:
        r = httpx.get(f"{settings.aio_base_url.rstrip('/')}/{entity}",
                      params={"token": settings.aio_token, "page": page, "limit": limit}, headers=headers, timeout=30)
    except Exception as e:  # noqa: BLE001
        raise AioError(_hide(f"AIO недоступен: {type(e).__name__}")) from None
    body = _hide(r.text[:300])
    if r.status_code == 401:
        raise AioError("AIO не пустил (401): проверь токен и AIO_TENANT_ID")
    if r.status_code == 403:
        raise AioError("Нет прав на часть колонок (403)")
    if r.status_code >= 500 and "access denied" in body.lower():
        raise AioError("Нет доступа к этой таблице в AIO (нужны права у админа)")
    if r.status_code >= 400:
        raise AioError(f"AIO ответил ошибкой HTTP {r.status_code}: {body}")
    data = r.json()
    rows = data.get("rows") if isinstance(data, dict) else data
    return rows or []


def get_all(entity: str, *, max_pages: int = 50, limit: int = 1000) -> list[dict]:
    out: list[dict] = []
    for page in range(1, max_pages + 1):
        rows = get(entity, page=page, limit=limit)
        out.extend(rows)
        if len(rows) < limit:
            break
    return out


def check() -> list[dict]:
    """Пробуем каждый раздел по одной записи: что доступно и какие там поля."""
    res = []
    for ent, name in ENTITIES.items():
        try:
            rows = get(ent, limit=1)
            res.append({"entity": ent, "name": name, "ok": True, "fields": sorted(rows[0].keys()) if rows else []})
        except AioError as e:
            res.append({"entity": ent, "name": name, "ok": False, "error": str(e)})
    return res


def _created(v) -> str | None:
    if isinstance(v, dict):
        return v.get("string") or (datetime.fromtimestamp(v["timestamp"], timezone.utc).isoformat() if v.get("timestamp") else None)
    return v


def normalize_campaign(c: dict) -> dict:
    deps = (c.get("active_dependencies") or {}).get("landings") or []
    return {"uuid": c.get("uuid"), "id": c.get("human_id"), "name": c.get("name") or "", "archived": bool(c.get("is_archived")),
            "country": c.get("detected_country"), "countries": c.get("countries") or [], "languages": c.get("languages") or [],
            "landings": [d.get("name") for d in deps if isinstance(d, dict)], "owner": (c.get("owner") or {}).get("name"),
            "created_at": _created(c.get("created_at"))}


def sync(db: Session) -> dict:
    counts, errors = {}, {}
    for ent in SYNC:
        try:
            rows = get_all(ent)
        except AioError as e:
            errors[ent] = str(e)
            continue
        if ent == "campaigns":
            rows = [normalize_campaign(r) for r in rows]
        db.merge(AppSetting(key=f"aio_{ent}", value=rows))
        counts[ent] = len(rows)
    db.merge(AppSetting(key="aio_synced_at", value=datetime.now(timezone.utc).isoformat()))
    db.flush()
    return {"counts": counts, "errors": errors}


def stored(db: Session, entity: str) -> list[dict]:
    row = db.get(AppSetting, f"aio_{entity}")
    return row.value if row and row.value else []


def synced_at(db: Session) -> str | None:
    row = db.get(AppSetting, "aio_synced_at")
    return row.value if row else None

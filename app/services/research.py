"""Research: сбор новостей и событий по GEO из источников, которые добавила команда (RSS/Atom-ленты).
Агент НИЧЕГО не придумывает: в базу знаний попадают только заголовки и ссылки из реальных лент,
с пометкой источника и «не проверено». С ключом Claude позже добавится краткая выжимка по каждому GEO."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from ..models import AppSetting, KnowledgeEntry
from . import knowledge as kb
from .landings import _guard_url

log = logging.getLogger(__name__)
INTERVAL = timedelta(hours=12)


def sources(db: Session) -> list[dict]:
    row = db.get(AppSetting, "research_sources")
    return row.value if row and row.value else []


def add_source(db: Session, *, url: str, geo: str, name: str = "") -> list[dict]:
    _guard_url(url)
    lst = [s for s in sources(db) if s["url"] != url]
    lst.append({"url": url, "geo": (geo or "").upper()[:8], "name": name or url})
    db.merge(AppSetting(key="research_sources", value=lst))
    db.flush()
    return lst


def remove_source(db: Session, url: str) -> None:
    db.merge(AppSetting(key="research_sources", value=[s for s in sources(db) if s["url"] != url]))
    db.flush()


def parse_feed(xml: str) -> list[dict]:
    soup = BeautifulSoup(xml, "html.parser")
    out = []
    for it in soup.find_all(["item", "entry"])[:30]:
        title = it.find("title")
        link = it.find("link")
        href = (link.get("href") or link.get_text(strip=True)) if link else ""
        if not href and link and link.next_sibling:
            href = str(link.next_sibling).strip()
        date = it.find(["pubdate", "published", "updated", "dc:date"])
        out.append({"title": title.get_text(" ", strip=True) if title else "", "link": href.strip(),
                    "date": date.get_text(strip=True) if date else None})
    return [x for x in out if x["title"] and x["link"]]


def fetch_source(db: Session, src: dict) -> int:
    import httpx2 as httpx

    r = httpx.get(_guard_url(src["url"]), timeout=20, follow_redirects=True,
                  headers={"User-Agent": "MediaBuyerBrain-Research/1.0"})
    r.raise_for_status()
    n = 0
    for item in parse_feed(r.text):
        if db.query(KnowledgeEntry.id).filter_by(source_type="external", source_ref=item["link"]).first():
            continue
        kb.add_entry(db, kind="fact", title=item["title"][:290],
                     body=f"Источник: {src['name']}\nGEO: {src['geo'] or '—'}\nДата: {item['date'] or '—'}\nСсылка: {item['link']}\n"
                          "Не проверено командой: это заголовок из внешней ленты.",
                     source_type="external", source_ref=item["link"], tags=["research", src["geo"] or "—"], created_by="research")
        n += 1
    return n


def fetch_all(db: Session) -> dict:
    res = {}
    for s in sources(db):
        try:
            res[s["url"]] = {"new": fetch_source(db, s)}
        except Exception as e:  # noqa: BLE001
            res[s["url"]] = {"error": str(e)[:200]}
    db.merge(AppSetting(key="research_last", value=datetime.now(timezone.utc).isoformat()))
    db.flush()
    return res


def due(db: Session, now: datetime) -> bool:
    if not sources(db):
        return False
    row = db.get(AppSetting, "research_last")
    return not row or not row.value or datetime.fromisoformat(row.value) + INTERVAL <= now


def latest(db: Session, geo: str | None = None, limit: int = 60) -> list[dict]:
    q = db.query(KnowledgeEntry).filter(KnowledgeEntry.source_type == "external").order_by(KnowledgeEntry.created_at.desc())
    items = []
    for e in q.limit(400):
        if "research" not in (e.tags or []):
            continue
        if geo and geo.upper() not in (e.tags or []):
            continue
        items.append({"title": e.title, "link": e.source_ref, "geo": next((t for t in e.tags if t != "research"), None),
                      "added": e.created_at.isoformat() if e.created_at else None})
        if len(items) >= limit:
            break
    return items

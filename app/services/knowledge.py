"""Knowledge Base (RAG) и постоянная память агента."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..embeddings import cosine, embed
from ..models import KnowledgeEntry, MemoryItem
from ..security import contains_secret, scrub

KB_KINDS = {"fact", "hypothesis", "preference", "instruction", "rule", "decision", "mistake", "platform_rule",
            "naming", "requirement", "result"}
SOURCE_TYPES = {"creative", "experiment", "campaign", "landing", "weeek_task", "user", "external", "agent"}

MEMORY_CATEGORIES = {
    "preferences": "Пользовательские предпочтения", "workflows": "Рабочие процессы",
    "task_style": "Стиль постановки задач", "templates": "Предпочтительные шаблоны",
    "terminology": "Терминология команды", "geo": "GEO", "approaches": "Подходы",
    "assignment_rules": "Правила распределения задач", "decisions": "Принятые решения",
    "insights": "Аналитические выводы",
}


# ---------------- Knowledge Base ----------------

def add_entry(db: Session, *, kind: str, title: str, body: str, source_type: str, source_ref: str = "",
              verified: bool = False, tags: list[str] | None = None, created_by: str = "user") -> KnowledgeEntry:
    if kind not in KB_KINDS:
        raise ValueError(f"Неизвестный тип записи: {kind}")
    if source_type not in SOURCE_TYPES:
        raise ValueError(f"Неизвестный тип источника: {source_type}")
    if contains_secret(title + body):
        raise ValueError("Запись похожа на секрет/токен — такие данные в базу знаний не сохраняются")
    if created_by == "agent":
        verified = False  # ответ модели никогда не считается подтверждённым знанием автоматически
    e = KnowledgeEntry(kind=kind, title=title, body=scrub(body), source_type=source_type, source_ref=source_ref,
                       verified=verified, tags=tags or [], created_by=created_by)
    e.embedding = embed(f"{title}\n{e.body}")
    db.add(e)
    db.flush()
    return e


def update_entry(db: Session, e: KnowledgeEntry, **fields) -> KnowledgeEntry:
    for k, v in fields.items():
        if v is not None and hasattr(e, k) and k not in {"id", "embedding", "created_at"}:
            setattr(e, k, v)
    e.embedding = embed(f"{e.title}\n{e.body}")
    return e


def search_kb(db: Session, query: str, *, kinds: list[str] | None = None, limit: int = 8,
              verified_only: bool = False) -> list[dict]:
    qv = embed(query, "query")
    q = db.query(KnowledgeEntry).filter(KnowledgeEntry.status == "active")
    if kinds:
        q = q.filter(KnowledgeEntry.kind.in_(kinds))
    if verified_only:
        q = q.filter(KnowledgeEntry.verified.is_(True))
    scored = sorted(((e, cosine(qv, e.embedding)) for e in q.all()), key=lambda x: -x[1])[:limit]
    return [kb_dict(e) | {"score": round(s, 3)} for e, s in scored if s > 0.05]


def kb_dict(e: KnowledgeEntry) -> dict:
    status = "подтверждено" if e.verified and e.kind not in {"hypothesis", "preference"} else (
        "гипотеза" if e.kind == "hypothesis" else "предпочтение" if e.kind == "preference" else "не подтверждено")
    return {"id": e.id, "kind": e.kind, "title": e.title, "body": e.body, "source_type": e.source_type,
            "source_ref": e.source_ref, "verified": e.verified, "epistemic_status": status, "tags": e.tags,
            "created_by": e.created_by, "updated_at": e.updated_at.isoformat() if e.updated_at else None}


# ---------------- Memory ----------------

REMEMBER_RE = re.compile(r"^\s*(запомни|запомнить|remember|сохрани в памят\w*)[,:\s]+(.+)$", re.IGNORECASE | re.DOTALL)


def guess_category(text: str) -> str:
    t = text.lower()
    rules = [("templates", ["шаблон"]), ("task_style", ["задач", "тз", "таск", "оформля"]),
             ("terminology", ["называ", "термин", "означает"]), ("assignment_rules", ["назнача", "исполнител", "распредел"]),
             ("geo", ["гео", "geo", "бразил", "страна"]), ("approaches", ["подход"]),
             ("decisions", ["решили", "решение", "договорились"]), ("workflows", ["процесс", "сначала", "после"]),
             ("insights", ["вывод", "работает лучше", "конверт"])]
    for cat, words in rules:
        if any(w in t for w in words):
            return cat
    return "preferences"


def propose_memory(db: Session, text: str, *, user_id: int | None = None, category: str | None = None) -> dict:
    m = REMEMBER_RE.match(text)
    content = (m.group(2) if m else text).strip()
    if contains_secret(content):
        return {"saved": False, "error": "Похоже на секретный ключ или токен. Такие данные не сохраняются в памяти. "
                                         "Ключи задаются только в .env на сервере."}
    content = scrub(content)  # персональные данные клиентов в память не попадают
    item = MemoryItem(category=category if category in MEMORY_CATEGORIES else guess_category(content),
                      content=content, status="pending", source_message=scrub(text)[:2000], created_by=user_id)
    db.add(item)
    db.flush()
    return {"saved": False, "pending_id": item.id, "category": item.category, "content": item.content,
            "note": "Инструкция ожидает подтверждения пользователем"}


def confirm_memory(db: Session, item_id: int, approve: bool = True, content: str | None = None,
                   category: str | None = None) -> MemoryItem:
    item = db.get(MemoryItem, item_id)
    if not item:
        raise ValueError("Запись памяти не найдена")
    if content:
        if contains_secret(content):
            raise ValueError("Секреты в память не сохраняются")
        item.content = scrub(content)
    if category in MEMORY_CATEGORIES:
        item.category = category
    item.status = "confirmed" if approve else "rejected"
    item.confirmed_at = datetime.now(timezone.utc)
    return item


def confirmed_memory(db: Session) -> list[MemoryItem]:
    return db.query(MemoryItem).filter_by(status="confirmed").order_by(MemoryItem.category, MemoryItem.id).all()


def memory_prompt_block(db: Session) -> str:
    items = confirmed_memory(db)
    if not items:
        return "Подтверждённых инструкций в памяти пока нет."
    lines = [f"- [{MEMORY_CATEGORIES.get(i.category, i.category)}] {i.content}" for i in items]
    return "Подтверждённые инструкции команды (используй их в работе):\n" + "\n".join(lines)


def memory_dict(i: MemoryItem) -> dict:
    return {"id": i.id, "category": i.category, "category_name": MEMORY_CATEGORIES.get(i.category, i.category),
            "content": i.content, "status": i.status, "created_at": i.created_at.isoformat() if i.created_at else None}

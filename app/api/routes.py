from __future__ import annotations

import shutil
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, true as sa_true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import llm
from ..agent import core as agent
from ..agent import tools as T
from ..config import settings
from ..services import aio, analysis_queue, digest, monitor, recommend, research, scheduler, telegram
from ..db import get_db
from ..models import (AppSetting, AdCreativeMap, Approach, ApproachCategory, ApproachClassification, AssignmentRule, AuditLog,
                      Conversation, Creative, Experiment, ImportBatch, KnowledgeEntry, Landing, MemoryItem,
                      LandingCheck, PendingAction, StatRow, TaskDraft, TaskTemplate, User, WeeekTask)
from ..security import ROLES, audit, current_user, hash_token, new_token, require_role
from ..services import (approaches as appr, creatives as cr, experiments as exps, knowledge as kb, landings as ld,
                        search as srch, stats, tasks as tk, video, weeek)

router = APIRouter(prefix="/api")
viewer, creative_role, buyer, admin = (require_role(r) for r in ("viewer", "creative", "buyer", "admin"))


def ctx_for(db: Session, user: User) -> T.ToolContext:
    return T.ToolContext(db=db, user=user, mode="operator", actor="user")


def call(db: Session, user: User, name: str, args: dict) -> dict:
    out = T.run_tool(ctx_for(db, user), name, args)
    if "error" in out:
        db.commit()  # запись в журнале об ошибке сохраняется
        raise HTTPException(400, out)
    return out


# ---------------- Система ----------------

@router.get("/health")
def health():
    return {"ok": True}


@router.get("/status")
def status(db: Session = Depends(get_db), user: User = Depends(viewer)):
    import shutil as sh
    return {
        "test_mode": settings.test_mode,
        "integrations": {
            "llm": {"connected": settings.llm_enabled, "models": {"complex": settings.model_complex, "cheap": settings.model_cheap}},
            "embeddings": {"provider": settings.embeddings_provider if (settings.embeddings_provider != "voyage" or settings.voyage_api_key) else "local"},
            "stt": {"provider": settings.stt_provider},
            "ffmpeg": {"available": bool(sh.which("ffmpeg") and sh.which("ffprobe"))},
            "weeek": weeek.status(db),
            "meta": {"connected": False, "note": "Этап 4. Сейчас статистика Meta импортируется через CSV."},
            "tracker": {"connected": aio.configured(), "note": "AIO: справочники кампаний и лендингов через Data API; статистика — загрузкой отчётов CSV/Excel." if aio.configured() else "AIO не подключён (AIO_TOKEN в .env). Статистика загружается отчётами CSV/Excel."},
            "telegram": {"connected": bool(settings.telegram_bot_token), "note": "бот работает, сводка по расписанию" if settings.telegram_bot_token else "ТЕСТОВЫЙ РЕЖИМ: тестовый чат в разделе «Сводка и Telegram». Для настоящего бота нужен TELEGRAM_BOT_TOKEN"},
            "database": {"url": settings.database_url.split("@")[-1].split("///")[-1]},
        },
        "agent_mode": agent.get_mode(db), "pending_actions": T.count_pending(db),
        "user": {"name": user.name, "role": user.role},
    }


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"id": user.id, "name": user.name, "role": user.role}


class UserIn(BaseModel):
    name: str
    role: str = "viewer"
    weeek_user_id: str | None = None


@router.post("/users")
def create_user(body: UserIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    if body.role not in ROLES:
        raise HTTPException(400, f"Роли: {ROLES}")
    token = new_token()
    u = User(name=body.name, role=body.role, token_hash=hash_token(token), weeek_user_id=body.weeek_user_id)
    db.add(u)
    audit(db, "user:create", {"name": body.name, "role": body.role}, user=user)
    return {"id": u.id, "token": token, "note": "Токен показывается один раз. Передайте его сотруднику безопасным способом."}


@router.get("/users")
def list_users(db: Session = Depends(get_db), user: User = Depends(admin)):
    return [{"id": u.id, "name": u.name, "role": u.role, "weeek_user_id": u.weeek_user_id} for u in db.query(User).all()]


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(viewer)):
    rep = T.daily_report(db)
    insights = db.query(KnowledgeEntry).filter(KnowledgeEntry.kind.in_(["hypothesis", "result", "fact"])) \
        .order_by(KnowledgeEntry.updated_at.desc()).limit(6).all()
    ready = db.query(Creative).filter(Creative.status == "active").order_by(Creative.created_at.desc()).limit(8).all()
    return {
        "report": rep, "insights": [kb.kb_dict(e) for e in insights],
        "active_tasks": [{"id": t.weeek_id, "title": t.title, "due": t.due, "is_test": t.is_test}
                         for t in db.query(WeeekTask).filter_by(completed=False).filter(WeeekTask.is_test.is_(False) if settings.weeek_live else sa_true())
                         .filter(WeeekTask.weeek_id.notin_(weeek.hidden_ids(db) or {""})).order_by(WeeekTask.id.desc()).limit(10)],
        "recent_creatives": [cr.creative_dict(c) for c in ready],
        "experiments": [exps.experiment_dict(e) for e in db.query(Experiment).order_by(Experiment.created_at.desc()).limit(6)],
        "counts": {"creatives": db.query(func.count(Creative.id)).scalar(), "approaches": db.query(func.count(Approach.id)).scalar(),
                   "landings": db.query(func.count(Landing.id)).scalar(), "kb": db.query(func.count(KnowledgeEntry.id)).scalar(),
                   "stat_rows": db.query(func.count(StatRow.id)).scalar()},
    }


@router.get("/audit")
def audit_log(limit: int = 200, actor: str | None = None, db: Session = Depends(get_db), user: User = Depends(admin)):
    q = db.query(AuditLog)
    if actor:
        q = q.filter(AuditLog.actor == actor)
    rows = q.order_by(AuditLog.id.desc()).limit(min(limit, 1000)).all()
    return [{"ts": r.ts.isoformat(), "user_id": r.user_id, "actor": r.actor, "action": r.action, "params": r.params,
             "status": r.status, "detail": r.detail} for r in rows]


@router.get("/ai-usage")
def ai_usage(days: int = 30, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {**llm.usage_summary(db, days), "llm_enabled": settings.llm_enabled}


class BudgetIn(BaseModel):
    daily_budget_usd: float = Field(..., ge=0, le=10000)


@router.post("/ai-usage/budget")
def ai_budget(body: BudgetIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    db.merge(AppSetting(key="llm_daily_budget", value=body.daily_budget_usd))
    audit(db, "ai:budget", body.model_dump(), user=user)
    db.commit()
    return {"daily_budget_usd": body.daily_budget_usd}


# ---------------- Креативы ----------------

@router.get("/creatives")
def list_creatives(q: str = "", geo: str | None = None, kind: str | None = None, approach_id: int | None = None,
                   language: str | None = None, performer: str | None = None, include_archived: bool = False,
                   limit: int = 100, db: Session = Depends(get_db), user: User = Depends(viewer)):
    if q:
        return srch.search_creatives(db, q, filters={"geo": geo, "kind": kind, "approach_id": approach_id,
                                                      "language": language, "performer": performer},
                                     limit=limit, include_archived=include_archived)
    qs = db.query(Creative)
    if not include_archived:
        qs = qs.filter(Creative.status == "active")
    for k, v in (("geo", geo), ("kind", kind), ("approach_id", approach_id), ("language", language), ("performer", performer)):
        if v:
            qs = qs.filter(getattr(Creative, k) == v)
    return {"mode": "list", "results": [cr.creative_dict(c) for c in qs.order_by(Creative.created_at.desc()).limit(limit)]}


@router.post("/creatives/upload")
async def upload_creative(file: UploadFile | None = File(None), title: str = Form(""), kind: str = Form(""),
                          geo: str = Form(""), language: str = Form(""), format: str = Form(""), performer: str = Form(""),
                          offer: str = Form(""), text_content: str = Form(""), parent_code: str = Form(""),
                          rights_status: str = Form("unknown"), tags: str = Form(""), analyze: bool = Form(True),
                          queue_analysis: bool = Form(False),
                          db: Session = Depends(get_db), user: User = Depends(creative_role)):
    tmp = None
    if file is not None and file.filename:
        tmpdir = Path(tempfile.mkdtemp())
        tmp = tmpdir / Path(file.filename).name
        with open(tmp, "wb") as f:
            shutil.copyfileobj(file.file, f)
    if tmp is None and not text_content:
        raise HTTPException(400, "Нужен файл или текст")
    hints = cr.parse_filename(file.filename) if tmp else {}
    for attempt in range(4):  # при массовой загрузке параллельные запросы могут столкнуться на номере кода — пробуем ещё раз
        try:
            c, created = cr.create_creative(
                db, title=title or (Path(file.filename).stem if tmp else text_content[:60]), kind=kind or (cr.kind_for(tmp.name) if tmp else "script"),
                geo=geo or hints.get("geo"), language=language or None, fmt=format or None, performer=performer or None,
                offer=offer or None, source="manual", file_src=tmp, text_content=text_content or None, parent_code=parent_code or None,
                rights_status=rights_status, tags=[t.strip() for t in tags.split(",") if t.strip()], code=hints.get("code_hint"))
            db.commit()
            break
        except IntegrityError:
            db.rollback()
            if attempt == 3:
                raise HTTPException(409, "Не удалось сохранить креатив (конфликт кода), попробуй ещё раз")
    audit(db, "creative:upload", {"code": c.code, "created": created}, user=user)
    result: dict[str, Any] = {"creative": cr.creative_dict(c), "created": created}
    if created and queue_analysis and c.kind in {"video", "image"}:
        db.commit()
        analysis_queue.enqueue(c.code, user.id)
        result["queued"] = True
    elif created and analyze:
        out = T.run_tool(ctx_for(db, user), "analyze_creative", {"code": c.code})
        result["analysis"] = out
    if tmp:
        shutil.rmtree(tmp.parent, ignore_errors=True)
    return result


@router.get("/creatives/queue")
def creatives_queue(user: User = Depends(viewer)):
    return analysis_queue.status()


class QueueIn(BaseModel):
    codes: list[str]


@router.post("/creatives/queue")
def creatives_queue_add(body: QueueIn, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    for code in body.codes[:500]:
        if db.query(Creative).filter_by(code=code).first():
            analysis_queue.enqueue(code, user.id)
    return analysis_queue.status()["counts"]


class LocalImportIn(BaseModel):
    folder: str
    geo: str | None = None
    language: str | None = None
    format: str | None = None
    performer: str | None = None
    analyze: bool = True


@router.post("/creatives/import/local")
def import_local(body: LocalImportIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = cr.import_local_folder(db, body.folder, defaults=body.model_dump(exclude={"folder", "analyze"}))
    except (PermissionError, FileNotFoundError) as e:
        raise HTTPException(400, str(e))
    audit(db, "creative:import_local", {"folder": body.folder, "created": res["created"]}, user=user)
    if body.analyze:
        for it in res["items"]:
            if it["created"]:
                it["analysis"] = T.run_tool(ctx_for(db, user), "analyze_creative", {"code": it["code"]}).get("video", {}).get("status")
    return res


@router.get("/creatives/{code}")
def get_creative(code: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    out = call(db, user, "get_creative", {"code": code})
    c = db.query(Creative).filter_by(code=code).first()
    out["versions"] = [cr.creative_dict(v) for v in db.query(Creative).filter(
        (Creative.parent_id == (c.parent_id or c.id)) | (Creative.id == (c.parent_id or c.id))).order_by(Creative.version)]
    out["classifications"] = [{"approach_id": x.approach_id, "approach": db.get(Approach, x.approach_id).name,
                               "confidence": x.confidence, "method": x.method, "rationale": x.rationale, "confirmed": x.confirmed}
                              for x in db.query(ApproachClassification).filter_by(creative_id=c.id)]
    out["statistics"] = stats.creative_stats(db, code)
    return out


class CreativePatch(BaseModel):
    title: str | None = None
    geo: str | None = None
    language: str | None = None
    format: str | None = None
    performer: str | None = None
    offer: str | None = None
    rights_status: str | None = None
    rights_notes: str | None = None
    compliance_status: str | None = None
    first_launch_at: date | None = None
    tags: list[str] | None = None
    text_content: str | None = None


@router.patch("/creatives/{code}")
def patch_creative(code: str, body: CreativePatch, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(c, k, v.upper() if k == "geo" else v)
    cr.refresh_embedding(c)
    audit(db, "creative:update", {"code": code, **body.model_dump(exclude_none=True, mode="json")}, user=user)
    return cr.creative_dict(c, full=True)


class CommentIn(BaseModel):
    text: str


@router.post("/creatives/{code}/comments")
def comment_creative(code: str, body: CommentIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    c.comments = (c.comments or []) + [{"author": user.name, "text": body.text, "at": datetime.now(timezone.utc).isoformat()}]
    return {"comments": c.comments}


class LinkIn(BaseModel):
    kind: str
    ref: str
    note: str = ""


@router.post("/creatives/{code}/links")
def link_creative(code: str, body: LinkIn, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    cr.add_link(db, c, body.kind, body.ref, body.note)
    return {"ok": True}


@router.post("/creatives/{code}/archive")
def archive_creative(code: str, db: Session = Depends(get_db), user: User = Depends(buyer)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    c.status = "archived" if c.status == "active" else "active"
    audit(db, "creative:archive", {"code": code, "status": c.status}, user=user)
    return {"status": c.status}


class AnalyzeIn(BaseModel):
    force: bool = False
    product_facts: str = ""


@router.post("/creatives/{code}/analyze")
def analyze_creative(code: str, body: AnalyzeIn, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    return call(db, user, "analyze_creative", {"code": code, **body.model_dump()})


@router.post("/creatives/{code}/classify")
def classify(code: str, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    return appr.classify_creative(db, c, force=True)


class ConfirmApproachIn(BaseModel):
    approach_id: int


@router.post("/creatives/{code}/approach")
def set_approach(code: str, body: ConfirmApproachIn, db: Session = Depends(get_db), user: User = Depends(creative_role)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    db.get(Approach, body.approach_id) or _404("Подход")
    appr.confirm_classification(db, c, body.approach_id)
    audit(db, "creative:approach", {"code": code, "approach_id": body.approach_id}, user=user)
    return cr.creative_dict(c)


@router.get("/creatives/{code}/file")
def creative_file(code: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    c = db.query(Creative).filter_by(code=code).first() or _404("Креатив")
    if not c.file_path or not Path(c.file_path).exists():
        _404("Файл")
    return FileResponse(c.file_path, media_type=c.mime or "application/octet-stream")


@router.get("/creatives/{code}/keyframes/{name}")
def keyframe(code: str, name: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    p = (settings.storage_dir / "analysis" / code / "frames" / Path(name).name)
    if not p.exists():
        _404("Кадр")
    return FileResponse(p, media_type="image/jpeg")


class CompareIn(BaseModel):
    codes: list[str]


@router.post("/creatives/compare")
def compare(body: CompareIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return call(db, user, "compare_creatives", {"codes": body.codes})


# ---------------- Подходы ----------------

@router.get("/approaches")
def list_approaches(q: str = "", include_inactive: bool = False, db: Session = Depends(get_db), user: User = Depends(viewer)):
    if q:
        return {"results": srch.search_approaches(db, q, 30)}
    qs = db.query(Approach)
    if not include_inactive:
        qs = qs.filter(Approach.status == "active")
    counts = dict(db.query(Creative.approach_id, func.count(Creative.id)).group_by(Creative.approach_id).all())
    return {"results": [appr.approach_dict(a) | {"creatives": counts.get(a.id, 0)} for a in qs.order_by(Approach.name)],
            "categories": appr.category_tree(db)}


class ApproachIn(BaseModel):
    name: str
    description: str = ""
    category_id: int | None = None
    geos: list[str] = []
    formats: list[str] = []
    delivery_traits: str = ""
    instructions: str = ""
    conditions: str = ""
    platform_limits: str = ""
    references: list[str] = []
    force: bool = False


@router.post("/approaches")
def create_approach(body: ApproachIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    a, dups = appr.create_approach(db, **body.model_dump(exclude={"references"}))
    if a is None:
        return {"created": False, "possible_duplicates": dups,
                "note": "Похожие подходы уже есть. Повторите с force=true, если это действительно новый подход."}
    a.references = body.references
    audit(db, "approach:create", {"name": a.name}, user=user)
    return {"created": True, "approach": appr.approach_dict(a), "possible_duplicates": dups}


@router.get("/approaches/{approach_id}")
def get_approach(approach_id: int, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return call(db, user, "get_approach_history", {"approach_id": approach_id})


@router.patch("/approaches/{approach_id}")
def patch_approach(approach_id: int, body: ApproachIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    a = db.get(Approach, approach_id) or _404("Подход")
    for k, v in body.model_dump(exclude={"force"}).items():
        setattr(a, k, v)
    appr.refresh_approach_embedding(a)
    audit(db, "approach:update", {"id": approach_id}, user=user)
    return appr.approach_dict(a)


class MergeIn(BaseModel):
    source_id: int
    target_id: int


@router.post("/approaches/merge")
def merge(body: MergeIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    res = appr.merge_approaches(db, body.source_id, body.target_id)
    audit(db, "approach:merge", body.model_dump(), user=user)
    return res


class SplitIn(BaseModel):
    approach_id: int
    new_name: str
    creative_codes: list[str]
    description: str = ""


@router.post("/approaches/split")
def split(body: SplitIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    res = appr.split_approach(db, body.approach_id, body.new_name, body.creative_codes, body.description)
    audit(db, "approach:split", body.model_dump(), user=user)
    return res


class CategoryIn(BaseModel):
    name: str
    parent_id: int | None = None


@router.post("/approach-categories")
def create_category(body: CategoryIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    c = ApproachCategory(name=body.name, parent_id=body.parent_id)
    db.add(c)
    db.flush()
    return {"id": c.id, "name": c.name}


@router.post("/approach-categories/merge")
def merge_categories(body: MergeIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    return {"moved": appr.merge_categories(db, body.source_id, body.target_id)}


# ---------------- База знаний и память ----------------

@router.get("/knowledge")
def list_kb(q: str = "", kind: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    if q:
        return {"results": kb.search_kb(db, q, kinds=[kind] if kind else None, limit=30)}
    qs = db.query(KnowledgeEntry).filter(KnowledgeEntry.status == "active")
    if kind:
        qs = qs.filter(KnowledgeEntry.kind == kind)
    return {"results": [kb.kb_dict(e) for e in qs.order_by(KnowledgeEntry.updated_at.desc()).limit(300)]}


class KBIn(BaseModel):
    kind: str
    title: str
    body: str
    source_type: str = "user"
    source_ref: str = ""
    verified: bool = False
    tags: list[str] = []


@router.post("/knowledge")
def add_kb(body: KBIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        e = kb.add_entry(db, **body.model_dump(), created_by="user")
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    audit(db, "kb:create", {"id": e.id, "title": e.title}, user=user)
    return kb.kb_dict(e)


class KBPatch(BaseModel):
    kind: str | None = None
    title: str | None = None
    body: str | None = None
    source_type: str | None = None
    source_ref: str | None = None
    verified: bool | None = None
    tags: list[str] | None = None


@router.patch("/knowledge/{entry_id}")
def patch_kb(entry_id: int, body: KBPatch, db: Session = Depends(get_db), user: User = Depends(buyer)):
    e = db.get(KnowledgeEntry, entry_id) or _404("Запись")
    kb.update_entry(db, e, **body.model_dump())
    audit(db, "kb:update", {"id": entry_id}, user=user)
    return kb.kb_dict(e)


@router.delete("/knowledge/{entry_id}")
def delete_kb(entry_id: int, db: Session = Depends(get_db), user: User = Depends(buyer)):
    e = db.get(KnowledgeEntry, entry_id) or _404("Запись")
    e.status = "deleted"
    audit(db, "kb:delete", {"id": entry_id, "title": e.title}, user=user)
    return {"ok": True}


@router.get("/memory")
def list_memory(db: Session = Depends(get_db), user: User = Depends(viewer)):
    items = db.query(MemoryItem).filter(MemoryItem.status != "rejected").order_by(MemoryItem.id.desc()).all()
    return {"categories": kb.MEMORY_CATEGORIES, "items": [kb.memory_dict(i) for i in items]}


class MemoryIn(BaseModel):
    content: str
    category: str | None = None


@router.post("/memory")
def add_memory(body: MemoryIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    res = kb.propose_memory(db, body.content, user_id=user.id, category=body.category)
    if res.get("pending_id"):  # запись, созданная пользователем вручную, подтверждается сразу
        kb.confirm_memory(db, res["pending_id"], True)
        res.update({"saved": True, "note": "Сохранено"})
    return res


class MemoryConfirmIn(BaseModel):
    approve: bool = True
    content: str | None = None
    category: str | None = None


@router.post("/memory/{item_id}/confirm")
def confirm_memory(item_id: int, body: MemoryConfirmIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        i = kb.confirm_memory(db, item_id, body.approve, body.content, body.category)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, "memory:confirm", {"id": item_id, "approve": body.approve}, user=user)
    return kb.memory_dict(i)


@router.delete("/memory/{item_id}")
def delete_memory(item_id: int, db: Session = Depends(get_db), user: User = Depends(buyer)):
    i = db.get(MemoryItem, item_id) or _404("Запись")
    i.status = "rejected"
    audit(db, "memory:delete", {"id": item_id}, user=user)
    return {"ok": True}


# ---------------- Лендинги ----------------

@router.get("/landings")
def list_landings(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"results": [ld.landing_dict(l) for l in db.query(Landing).order_by(Landing.created_at.desc())]}


@router.post("/landings")
async def create_landing(name: str = Form(...), url: str = Form(""), geo: str = Form(""), language: str = Form(""),
                         page_type: str = Form(""), offer: str = Form(""), html_file: UploadFile | None = File(None),
                         fetch_now: bool = Form(True), db: Session = Depends(get_db), user: User = Depends(buyer)):
    html = (await html_file.read()).decode("utf-8", errors="replace") if html_file is not None and html_file.filename else None
    try:
        l, lv = ld.create_landing(db, name=name, url=url or None, html=html, geo=geo or None, language=language or None,
                                  page_type=page_type or None, offer=offer or None)
        out: dict[str, Any] = {"landing": ld.landing_dict(l)}
        if url and fetch_now and not html:
            try:
                out["refresh"] = ld.refresh_from_url(db, l)
            except Exception as e:  # noqa: BLE001
                out["fetch_error"] = str(e)[:300]
        db.refresh(l)
        if l.versions:
            out["analysis"] = ld.analyze_version(db, l, l.versions[-1])
    except ld.LandingError as e:
        raise HTTPException(400, str(e))
    audit(db, "landing:create", {"code": l.code, "url": url}, user=user)
    return out


@router.post("/landings/{code}/html")
async def landing_new_html(code: str, html_file: UploadFile = File(...), db: Session = Depends(get_db), user: User = Depends(buyer)):
    l = db.query(Landing).filter_by(code=code).first() or _404("Лендинг")
    html = (await html_file.read()).decode("utf-8", errors="replace")
    lv, created = ld.snapshot(db, l, html, source="html")
    return {"version": lv.version, "new_version": created, "analysis": ld.analyze_version(db, l, lv)}


class LandingAnalyzeIn(BaseModel):
    refresh: bool = False
    creative_code: str | None = None


@router.post("/landings/{code}/analyze")
def analyze_landing(code: str, body: LandingAnalyzeIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    return call(db, user, "analyze_landing", {"code": code, **body.model_dump()})


@router.get("/landings/monitor")
def landing_monitor(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"interval_hours": settings.landing_monitor_hours, "items": monitor.overview(db)}


@router.post("/landings/monitor/run")
def landing_monitor_run(db: Session = Depends(get_db), user: User = Depends(buyer)):
    res = monitor.run_all(db, trigger="manual")
    audit(db, "landing:monitor_run", res, user=user)
    db.commit()
    return res


@router.post("/landings/{code}/check")
def landing_check(code: str, db: Session = Depends(get_db), user: User = Depends(buyer)):
    l = db.query(Landing).filter_by(code=code).first() or _404("Лендинг")
    if not l.url:
        raise HTTPException(400, "У этого лендинга нет адреса (загружен как HTML-файл), проверять нечего")
    c = monitor.check_landing(db, l, trigger="manual")
    db.commit()
    return monitor.check_dict(c)


@router.get("/landings/{code}/checks")
def landing_checks(code: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    l = db.query(Landing).filter_by(code=code).first() or _404("Лендинг")
    rows = db.query(LandingCheck).filter_by(landing_id=l.id).order_by(LandingCheck.checked_at.desc()).limit(50).all()
    return [monitor.check_dict(c) for c in rows]


@router.get("/landings/{code}")
def get_landing(code: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    l = db.query(Landing).filter_by(code=code).first() or _404("Лендинг")
    d = ld.landing_dict(l, full=True)
    d["statistics"] = stats.landing_stats(db, code)
    return d


@router.get("/landings/{code}/versions/{version}/html")
def landing_html(code: str, version: int, db: Session = Depends(get_db), user: User = Depends(viewer)):
    l = db.query(Landing).filter_by(code=code).first() or _404("Лендинг")
    v = next((x for x in l.versions if x.version == version), None) or _404("Версия")
    return FileResponse(v.html_path, media_type="text/plain; charset=utf-8")  # отдаём как текст: внешний HTML не исполняется


class CompareLandingsIn(BaseModel):
    a: str
    b: str


@router.post("/landings/compare")
def compare_landings(body: CompareLandingsIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return call(db, user, "compare_landings", body.model_dump())


# ---------------- Статистика ----------------

@router.post("/stats/import")
async def import_stats(file: UploadFile = File(...), source: str = Form(...), is_test: bool = Form(False),
                       db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = stats.import_csv(db, await file.read(), source=source, filename=file.filename or "upload.csv", is_test=is_test)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, "stats:import", {"source": source, "rows": res["rows"], "file": file.filename}, user=user)
    return res


@router.get("/stats/batches")
def batches(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{"id": b.id, "source": b.source, "filename": b.filename, "rows": b.rows, "is_test": b.is_test,
             "created_at": b.created_at.isoformat()} for b in db.query(ImportBatch).order_by(ImportBatch.id.desc())]


@router.delete("/stats/batches/{batch_id}")
def delete_batch(batch_id: int, confirm: bool = Query(False), db: Session = Depends(get_db), user: User = Depends(admin)):
    b = db.get(ImportBatch, batch_id) or _404("Импорт")
    if not confirm:
        return {"requires_confirmation": True, "note": f"Будет удалено {b.rows} строк статистики ({b.filename}). Повторите с confirm=true."}
    db.query(StatRow).filter_by(batch_id=batch_id).delete()
    db.delete(b)
    audit(db, "stats:delete_batch", {"id": batch_id, "rows": b.rows}, user=user)
    return {"deleted": True}


def _period(days: int | None, date_from: str | None, date_to: str | None) -> tuple[date | None, date | None]:
    f = date.fromisoformat(date_from) if date_from else (date.today() - timedelta(days=days) if days else None)
    t = date.fromisoformat(date_to) if date_to else None
    return f, t


@router.get("/stats/grouped")
def grouped(by: str = "creative", geo: str | None = None, days: int | None = None, date_from: str | None = None,
            date_to: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    f, t = _period(days, date_from, date_to)
    return stats.grouped(db, by=by, geo=geo or None, date_from=f, date_to=t)


@router.get("/stats/ranking")
def ranking(primary: str | None = None, geo: str | None = None, days: int | None = None, date_from: str | None = None,
            date_to: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    f, t = _period(days, date_from, date_to)
    return stats.rank_creatives(db, primary=primary, geo=geo or None, date_from=f, date_to=t)


@router.get("/stats/landing-ranking")
def landing_ranking(geo: str | None = None, days: int | None = None, date_from: str | None = None, date_to: str | None = None,
                    db: Session = Depends(get_db), user: User = Depends(viewer)):
    f, t = _period(days, date_from, date_to)
    return stats.rank_landings(db, geo=geo or None, date_from=f, date_to=t)


@router.get("/stats/funnel")
def funnel(geo: str | None = None, days: int | None = None, date_from: str | None = None, date_to: str | None = None,
           db: Session = Depends(get_db), user: User = Depends(viewer)):
    f, t = _period(days, date_from, date_to)
    return stats.funnel_totals(db, geo=geo or None, date_from=f, date_to=t)


@router.get("/stats/filters")
def stat_filters(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return stats.available_filters(db)


class StatSettingsIn(BaseModel):
    primary_metric: str | None = None
    conversion_source: str | None = None


@router.get("/stats/settings")
def get_stat_settings(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"primary_metric": stats.get_primary_metric(db), "conversion_source": stats.conversion_source(db),
            "primary_options": {k: v[0] for k, v in stats.PRIMARY_METRICS.items()}}


@router.post("/stats/settings")
def set_stat_settings(body: StatSettingsIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    from ..models import AppSetting
    if body.primary_metric:
        stats.set_primary_metric(db, body.primary_metric)
    if body.conversion_source in {"tracker", "affiliate", "meta"}:
        db.merge(AppSetting(key="conversion_source", value=body.conversion_source))
    return get_stat_settings(db, user)


@router.get("/stats/admap")
def admap(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{"ad_id": m.ad_id, "creative_code": m.creative_code, "landing_code": m.landing_code, "method": m.method,
             "confirmed": m.confirmed} for m in db.query(AdCreativeMap).order_by(AdCreativeMap.confirmed, AdCreativeMap.ad_id)]


class AdMapIn(BaseModel):
    ad_id: str
    creative_code: str | None = None
    landing_code: str | None = None
    confirmed: bool = True


@router.post("/stats/admap")
def set_admap(body: AdMapIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    m = db.query(AdCreativeMap).filter_by(ad_id=body.ad_id).first() or AdCreativeMap(ad_id=body.ad_id)
    m.creative_code, m.landing_code, m.confirmed, m.method = body.creative_code, body.landing_code, body.confirmed, "manual"
    db.add(m)
    audit(db, "stats:admap", body.model_dump(), user=user)
    return {"ok": True}


@router.post("/stats/admap/confirm-all")
def confirm_admap(db: Session = Depends(get_db), user: User = Depends(buyer)):
    n = db.query(AdCreativeMap).filter_by(confirmed=False).update({"confirmed": True})
    audit(db, "stats:admap_confirm_all", {"count": n}, user=user)
    return {"confirmed": n}


# ---------------- WEEEK ----------------

@router.get("/weeek/status")
def weeek_status(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return weeek.status(db)


@router.get("/weeek/tree")
def weeek_tree(db: Session = Depends(get_db), user: User = Depends(viewer)):
    try:
        api = weeek.client(db)
        return {"test_mode": api.is_test, "projects": weeek.board_tree(db),
                "members": [{"id": str(m.get("id")), "name": weeek.member_name(m)} for m in api.members()]}
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))


@router.get("/weeek/members")
def weeek_members(db: Session = Depends(get_db), user: User = Depends(viewer)):
    try:
        names = weeek.refresh_members(db)
        db.commit()
        return [{"id": k, "name": v} for k, v in names.items()]
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))


class ImportTasksIn(BaseModel):
    project_id: str | None = None
    board_id: str | None = None


@router.post("/weeek/import")
def weeek_import(body: ImportTasksIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = weeek.import_tasks(db, project_id=body.project_id, board_id=body.board_id)
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))
    audit(db, "weeek:import", {**body.model_dump(), **res}, user=user)
    return res


def _task_out(t: WeeekTask, names: dict, hidden: set) -> dict:
    return {"id": t.weeek_id, "title": t.title, "column_id": t.column_id, "assignees": t.assignees,
            "assignee_names": [names.get(a, "неизвестный участник") for a in t.assignees or []], "due": t.due,
            "completed": t.completed, "by_agent": t.created_by_agent, "is_test": t.is_test, "hidden": t.weeek_id in hidden,
            "created_at": (t.raw or {}).get("createdAt") or (t.imported_at.isoformat() if t.imported_at else None)}


@router.get("/weeek/tasks")
def weeek_tasks(q: str = "", mine: bool = False, show_hidden: bool = False,
                db: Session = Depends(get_db), user: User = Depends(viewer)):
    qs = db.query(WeeekTask)
    if settings.weeek_live:
        qs = qs.filter(WeeekTask.is_test.is_(False))
    if q:
        qs = qs.filter(WeeekTask.title.ilike(f"%{q}%"))
    names, hidden = weeek.member_names(db), weeek.hidden_ids(db)
    me = weeek.my_user_id(db)
    out = []
    for t in qs.all():
        if t.weeek_id in hidden and not show_hidden:
            continue
        if mine and (not me or me not in (t.assignees or [])):
            continue
        out.append(_task_out(t, names, hidden))
    # Свежие сверху: по дате создания в WEEEK, при равенстве — по номеру задачи.
    out.sort(key=lambda x: (str(x["created_at"] or ""), int(x["id"]) if str(x["id"]).isdigit() else 0), reverse=True)
    return out[:1000]


@router.get("/weeek/tasks/{task_id}")
def weeek_task_detail(task_id: str, refresh: bool = False, db: Session = Depends(get_db), user: User = Depends(viewer)):
    t = db.query(WeeekTask).filter_by(weeek_id=task_id).first()
    if t is None:
        _404("Задача")
    note = None
    if refresh:
        try:
            api = weeek.client(db)
            raw = api.task(task_id)
            if raw:
                n = weeek.normalize_task(raw)
                t.title, t.description, t.assignees, t.due, t.completed = n["title"], n["description"], n["assignees"], n["due"], n["completed"]
                t.tags, t.priority, t.raw = n["tags"], n["priority"], raw
                db.commit()
        except weeek.WeeekError as e:
            note = f"Не получилось обновить из WEEEK, показана сохранённая версия: {e}"
    names, raw = weeek.member_names(db), t.raw or {}
    n = weeek.normalize_task(raw) if raw else {}
    try:
        url = weeek.client(db).task_url(raw or {"id": t.weeek_id})
    except weeek.WeeekError:
        url = None
    subtasks = [{"id": s.weeek_id, "title": s.title, "completed": s.completed, "due": s.due}
                for s in db.query(WeeekTask).all() if str((s.raw or {}).get("parentId") or "") == t.weeek_id]
    parent_id = str(raw.get("parentId")) if raw.get("parentId") else None
    parent = db.query(WeeekTask).filter_by(weeek_id=parent_id).first() if parent_id else None
    prio = {0: "низкий", 1: "средний", 2: "высокий", 3: "на паузе"}
    return {**_task_out(t, names, weeek.hidden_ids(db)), "description_text": weeek.html_to_text(t.description),
            "tags": t.tags, "priority": prio.get(t.priority) if t.priority is not None else None,
            "created_at": raw.get("createdAt"), "start": raw.get("startDate"),
            "author": names.get(str(raw.get("authorId") or raw.get("userId") or ""), None),
            "attachments": n.get("attachments", []), "subtasks": subtasks,
            "parent": {"id": parent.weeek_id, "title": parent.title} if parent else None,
            "url": url, "note": note,
            "comments_note": "Комментарии из WEEEK сюда не подтягиваются: публичный API WEEEK их не отдаёт. Смотри их в самом WEEEK по ссылке."}


class HideIn(BaseModel):
    hidden: bool = True


@router.post("/weeek/tasks/{task_id}/hide")
def weeek_hide(task_id: str, body: HideIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    weeek.set_hidden(db, task_id, body.hidden)
    audit(db, "weeek_hide_task", {"task_id": task_id, "hidden": body.hidden}, user=user)
    db.commit()
    return {"ok": True}


class MeIn(BaseModel):
    user_id: str | None = None


@router.get("/weeek/me")
def weeek_me_get(db: Session = Depends(get_db), user: User = Depends(viewer)):
    me = weeek.my_user_id(db)
    return {"user_id": me, "name": weeek.member_names(db).get(me) if me else None}


@router.post("/weeek/me")
def weeek_me_set(body: MeIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    weeek.set_my_user_id(db, body.user_id)
    db.commit()
    return {"ok": True}


@router.get("/weeek/tree")
def weeek_tree(db: Session = Depends(get_db), user: User = Depends(viewer)):
    try:
        api = weeek.client(db)
        return {"test_mode": api.is_test, "projects": weeek.board_tree(db),
                "members": [{"id": str(m.get("id")), "name": weeek.member_name(m)} for m in api.members()]}
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))


@router.get("/weeek/members")
def weeek_members(db: Session = Depends(get_db), user: User = Depends(viewer)):
    try:
        names = weeek.refresh_members(db)
        db.commit()
        return [{"id": k, "name": v} for k, v in names.items()]
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))


class ImportTasksIn(BaseModel):
    project_id: str | None = None
    board_id: str | None = None


@router.post("/weeek/import")
def weeek_import(body: ImportTasksIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = weeek.import_tasks(db, project_id=body.project_id, board_id=body.board_id)
    except weeek.WeeekError as e:
        raise HTTPException(502, str(e))
    audit(db, "weeek:import", {**body.model_dump(), **res}, user=user)
    return res


@router.get("/weeek/tasks")
def weeek_tasks(q: str = "", db: Session = Depends(get_db), user: User = Depends(viewer)):
    qs = db.query(WeeekTask)
    if settings.weeek_live:
        qs = qs.filter(WeeekTask.is_test.is_(False))
    if q:
        qs = qs.filter(WeeekTask.title.ilike(f"%{q}%"))
    return [{"id": t.weeek_id, "title": t.title, "column_id": t.column_id, "assignees": t.assignees, "due": t.due,
             "completed": t.completed, "by_agent": t.created_by_agent, "is_test": t.is_test}
            for t in qs.order_by(WeeekTask.id.desc()).limit(300)]


@router.post("/weeek/templates/build")
def build_templates(db: Session = Depends(get_db), user: User = Depends(buyer)):
    return tk.build_templates(db)


@router.get("/weeek/templates")
def list_templates(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{"id": t.id, "name": t.name, "kind": t.kind, "title_pattern": t.title_pattern, "sections": t.sections,
             "body": t.body, "notes": t.notes, "status": t.status, "sources": len(t.source_task_ids or [])}
            for t in db.query(TaskTemplate).filter(TaskTemplate.status != "rejected").order_by(TaskTemplate.id.desc())]


class TemplatePatch(BaseModel):
    name: str | None = None
    kind: str | None = None
    title_pattern: str | None = None
    sections: list[str] | None = None
    body: str | None = None
    status: str | None = Field(None, pattern="^(draft|approved|rejected)$")


@router.patch("/weeek/templates/{tid}")
def patch_template(tid: int, body: TemplatePatch, db: Session = Depends(get_db), user: User = Depends(buyer)):
    t = db.get(TaskTemplate, tid) or _404("Шаблон")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(t, k, v)
    audit(db, "template:update", {"id": tid, **body.model_dump(exclude_none=True)}, user=user)
    return {"ok": True, "status": t.status}


@router.get("/weeek/rules")
def list_rules(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{c.name: getattr(r, c.name) for c in AssignmentRule.__table__.columns} for r in db.query(AssignmentRule).all()]


class RuleIn(BaseModel):
    task_kind: str = "*"
    geo: str = "*"
    format: str = "*"
    assignee_weeek_id: str
    assignee_name: str
    project_id: str | None = None
    board_id: str | None = None
    column_id: str | None = None
    default_days: int = 3
    priority: int = 0
    auto_create: bool = False


@router.post("/weeek/rules")
def add_rule(body: RuleIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    r = AssignmentRule(**body.model_dump())
    db.add(r)
    db.flush()
    audit(db, "rule:create", body.model_dump(), user=user)
    return {"id": r.id}


@router.delete("/weeek/rules/{rid}")
def del_rule(rid: int, db: Session = Depends(get_db), user: User = Depends(buyer)):
    db.delete(db.get(AssignmentRule, rid) or _404("Правило"))
    audit(db, "rule:delete", {"id": rid}, user=user)
    return {"ok": True}


class PrepareTaskIn(BaseModel):
    request: str
    kind: str | None = None
    landing_code: str | None = None
    geo: str | None = None
    count: int | None = None
    format: str | None = None
    approach_id: int | None = None


@router.post("/tasks/prepare")
def prepare_task(body: PrepareTaskIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    if body.kind in {"landing", "landing_fix"} or body.landing_code:
        return call(db, user, "prepare_landing_task", {"request": body.request, "landing_code": body.landing_code})
    args = {k: v for k, v in body.model_dump(exclude={"kind", "landing_code"}).items() if v is not None}
    return call(db, user, "prepare_creative_task", args)


@router.get("/tasks/drafts")
def drafts(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{"id": d.id, "kind": d.kind, "title": d.payload.get("title"), "status": d.status, "weeek_task_id": d.weeek_task_id,
             "weeek_url": d.weeek_url, "is_test": d.is_test, "created_at": d.created_at.isoformat(), "error": d.error}
            for d in db.query(TaskDraft).order_by(TaskDraft.id.desc()).limit(100)]


@router.get("/tasks/drafts/{did}")
def draft(did: int, db: Session = Depends(get_db), user: User = Depends(viewer)):
    d = db.get(TaskDraft, did) or _404("Черновик")
    return {"id": d.id, "kind": d.kind, "request": d.request_text, "payload": d.payload, "status": d.status,
            "weeek_task_id": d.weeek_task_id, "weeek_url": d.weeek_url, "is_test": d.is_test}


class CreateTaskIn(BaseModel):
    assignee_id: str | None = None
    assignee_name: str | None = None
    project_id: str | None = None
    column_id: str | None = None
    due: str | None = None
    title: str | None = None
    description: str | None = None


@router.post("/tasks/drafts/{did}/create")
def create_task(did: int, body: CreateTaskIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    d = db.get(TaskDraft, did) or _404("Черновик")
    if body.description:
        d.payload = {**d.payload, "description": body.description}
    try:
        return call(db, user, "create_weeek_task", {"draft_id": did, **body.model_dump(exclude={"description"})})
    except HTTPException:
        raise


# ---------------- Эксперименты ----------------

@router.get("/experiments")
def list_experiments(geo: str | None = None, q: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return exps.history(db, geo=geo, query=q)


class ExperimentIn(BaseModel):
    hypothesis: str
    geo: str | None = None
    approach_id: int | None = None
    creative_code: str | None = None
    creative_version: int | None = None
    landing_code: str | None = None
    landing_version: int | None = None
    campaign_structure: str = ""
    launch_conditions: str = ""
    primary_metric: str = "cpa_ftd"
    secondary_metrics: list[str] = []
    planned_sample: str = ""
    save: bool = False


@router.post("/experiments")
def prepare_experiment(body: ExperimentIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    return exps.prepare(db, **body.model_dump())


class ExperimentPatch(BaseModel):
    status: str | None = None
    result: str | None = None
    conclusion: str | None = None
    start_date: str | None = None
    end_date: str | None = None


@router.get("/experiments/{code}/evaluate")
def evaluate_experiment(code: str, db: Session = Depends(get_db), user: User = Depends(viewer)):
    try:
        return exps.evaluate(db, code)
    except ValueError as ex:
        raise HTTPException(404, str(ex))


class CompleteIn(BaseModel):
    conclusion: str = ""
    save_to_kb: bool = True


@router.post("/experiments/{code}/complete")
def complete_experiment(code: str, body: CompleteIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        e = exps.complete(db, code, body.conclusion, save_to_kb=body.save_to_kb)
    except ValueError as ex:
        raise HTTPException(404, str(ex))
    audit(db, "experiment:complete", {"code": code}, user=user)
    db.commit()
    return exps.experiment_dict(e)


@router.get("/recommendations")
def recommendations(days: int = 30, geo: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return recommend.build(db, days=days, geo=geo or None)


@router.post("/recommendations/{rid}/dismiss")
def dismiss_recommendation(rid: str, db: Session = Depends(get_db), user: User = Depends(buyer)):
    recommend.dismiss(db, rid)
    db.commit()
    return {"ok": True}


@router.patch("/experiments/{code}")
def patch_experiment(code: str, body: ExperimentPatch, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        e = exps.update(db, code, **body.model_dump())
    except ValueError as ex:
        raise HTTPException(404, str(ex))
    audit(db, "experiment:update", {"code": code, **body.model_dump(exclude_none=True)}, user=user)
    return exps.experiment_dict(e)


# ---------------- Агент ----------------

class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: int | None = None


@router.post("/agent/chat")
def chat(body: ChatIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return agent.chat(db, user, body.message, conversation_id=body.conversation_id)


@router.get("/agent/conversations")
def conversations(db: Session = Depends(get_db), user: User = Depends(viewer)):
    qs = db.query(Conversation)
    if user.role != "admin":
        qs = qs.filter(Conversation.user_id == user.id)
    return [{"id": c.id, "title": c.title, "channel": c.channel, "created_at": c.created_at.isoformat()}
            for c in qs.order_by(Conversation.id.desc()).limit(100)]


@router.get("/agent/conversations/{cid}")
def conversation(cid: int, db: Session = Depends(get_db), user: User = Depends(viewer)):
    c = db.get(Conversation, cid) or _404("Диалог")
    if user.role != "admin" and c.user_id != user.id:
        raise HTTPException(403, "Чужой диалог")
    return agent.conversation_messages(db, cid)


class ModeIn(BaseModel):
    mode: str


@router.get("/agent/mode")
def get_mode(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"mode": agent.get_mode(db), "modes": T.MODES}


@router.post("/agent/mode")
def set_mode(body: ModeIn, db: Session = Depends(get_db), user: User = Depends(admin)):
    try:
        agent.set_mode(db, body.mode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    audit(db, "agent:mode", body.model_dump(), user=user)
    return {"mode": body.mode}


@router.get("/agent/tools")
def tools(user: User = Depends(viewer)):
    return [{"name": t.name, "description": t.description, "class": t.action_class, "min_role": t.min_role}
            for t in sorted(T.REGISTRY.values(), key=lambda t: t.name)]


@router.get("/agent/pending")
def pending(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return [{"id": p.id, "tool": p.tool, "summary": p.summary, "params": p.params, "status": p.status,
             "result": p.result, "created_at": p.created_at.isoformat()}
            for p in db.query(PendingAction).order_by(PendingAction.id.desc()).limit(50)]


class DecisionIn(BaseModel):
    approve: bool


@router.post("/agent/pending/{pid}")
def decide(pid: int, body: DecisionIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    p = db.get(PendingAction, pid) or _404("Действие")
    if not body.approve:
        p.status = "rejected"
        audit(db, f"reject:{p.tool}", p.params, user=user)
        return {"status": "rejected"}
    try:
        return {"status": "executed", "result": T.execute_pending(db, p, user)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@router.get("/team/workload")
def team_workload(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return call(db, user, "get_team_workload", {})


@router.get("/reports/daily")
def daily(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return T.daily_report(db)


def _404(what: str):
    raise HTTPException(404, f"{what} не найден")


# ---------------- AIO ----------------

@router.get("/aio/status")
def aio_status(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"configured": aio.configured(), "tenant_set": bool(settings.aio_tenant_id), "synced_at": aio.synced_at(db),
            "counts": {e: len(aio.stored(db, e)) for e in aio.SYNC}}


@router.post("/aio/check")
def aio_check(db: Session = Depends(get_db), user: User = Depends(buyer)):
    return aio.check()


@router.post("/aio/sync")
def aio_sync(db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = aio.sync(db)
    except aio.AioError as e:
        raise HTTPException(400, str(e))
    audit(db, "aio_sync", res["counts"], user=user)
    db.commit()
    return res


@router.get("/aio/campaigns")
def aio_campaigns(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return aio.stored(db, "campaigns")


# ---------------- Сводка, Telegram, расписание ----------------

@router.get("/digest")
def get_digest(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {**digest.build(db), "settings": scheduler.get_settings(db), "telegram_live": telegram.live(),
            "chats": telegram.chats(db)}


@router.post("/digest/send")
def digest_send(db: Session = Depends(get_db), user: User = Depends(buyer)):
    n = scheduler.send_digest_now(db)
    audit(db, "digest:send", {"chats": n}, user=user)
    db.commit()
    return {"sent_to": n, "test_mode": not telegram.live()}


class DigestSettingsIn(BaseModel):
    enabled: bool | None = None
    time: str | None = None
    tz: str | None = None


@router.post("/digest/settings")
def digest_settings(body: DigestSettingsIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = scheduler.set_settings(db, **body.model_dump())
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Неверное время или часовой пояс: {e}")
    db.commit()
    return res


@router.post("/telegram/link-code")
def tg_link_code(db: Session = Depends(get_db), user: User = Depends(viewer)):
    code = telegram.new_link_code(db, user)
    db.commit()
    return {"code": code, "expires_minutes": 15, "live": telegram.live()}


@router.delete("/telegram/chats/{chat_id}")
def tg_unlink(chat_id: str, db: Session = Depends(get_db), user: User = Depends(buyer)):
    telegram.unlink(db, chat_id)
    db.commit()
    return {"ok": True}


class TgSimIn(BaseModel):
    text: str


@router.post("/telegram/test-chat")
def tg_test_chat(body: TgSimIn, db: Session = Depends(get_db), user: User = Depends(viewer)):
    """Тестовый чат с ботом прямо в вебе (работает и без токена бота)."""
    telegram.handle(db, telegram.TEST_CHAT, body.text, name="тестовый чат")
    db.commit()
    return telegram.outbox(db)[-30:]


@router.get("/telegram/test-chat")
def tg_test_chat_get(db: Session = Depends(get_db), user: User = Depends(viewer)):
    return telegram.outbox(db)[-30:]


@router.get("/research")
def research_get(geo: str | None = None, db: Session = Depends(get_db), user: User = Depends(viewer)):
    return {"sources": research.sources(db), "items": research.latest(db, geo or None)}


class ResearchSourceIn(BaseModel):
    url: str
    geo: str = ""
    name: str = ""


@router.post("/research/sources")
def research_add(body: ResearchSourceIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    try:
        res = research.add_source(db, url=body.url, geo=body.geo, name=body.name)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))
    db.commit()
    return res


@router.post("/research/sources/remove")
def research_remove(body: ResearchSourceIn, db: Session = Depends(get_db), user: User = Depends(buyer)):
    research.remove_source(db, body.url)
    db.commit()
    return {"ok": True}


@router.post("/research/fetch")
def research_fetch(db: Session = Depends(get_db), user: User = Depends(buyer)):
    res = research.fetch_all(db)
    db.commit()
    return res

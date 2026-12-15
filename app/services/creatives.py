"""Creative Library: импорт, версии, метаданные, эмбеддинги."""
from __future__ import annotations

import hashlib
import mimetypes
import re
import shutil
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..embeddings import embed, text_hash
from ..models import Creative, CreativeLink

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
TEXT_EXT = {".txt", ".md", ".srt", ".vtt"}

GEO_CODES = {"BR", "PT", "MX", "AR", "CL", "CO", "PE", "ES", "IT", "DE", "FR", "PL", "RO", "TR", "IN", "ID", "PH",
             "TH", "VN", "KZ", "UZ", "RU", "UA", "US", "GB", "CA", "AU", "NG", "ZA", "EG", "SA", "AE"}
GEO_LANG = {"BR": "pt", "PT": "pt", "MX": "es", "AR": "es", "CL": "es", "CO": "es", "PE": "es", "ES": "es",
            "IT": "it", "DE": "de", "FR": "fr", "PL": "pl", "RO": "ro", "TR": "tr", "RU": "ru", "UA": "uk",
            "KZ": "ru", "US": "en", "GB": "en", "CA": "en", "AU": "en", "IN": "en", "ID": "id", "TH": "th", "VN": "vi"}


def kind_for(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in IMAGE_EXT:
        return "image"
    if ext in TEXT_EXT:
        return "script"
    return "source"


def next_code(db: Session, geo: str | None) -> str:
    prefix = (geo or "XX").upper()
    n = db.query(func.count(Creative.id)).filter(Creative.code.like(f"{prefix}\\_%", escape="\\")).scalar() or 0
    while True:
        n += 1
        code = f"{prefix}_{n:03d}"
        if not db.query(Creative.id).filter_by(code=code).first():
            return code


def parse_filename(name: str) -> dict:
    """Извлечь подсказки из имени файла: GEO, версия, код. Результат помечается как автоматический."""
    stem = Path(name).stem
    out: dict = {}
    m = re.search(r"(?<![A-Za-z])([A-Z]{2})[_\-](\d{2,4})(?!\d)", stem)
    if m and m.group(1) in GEO_CODES:
        out["geo"] = m.group(1)
        out["code_hint"] = f"{m.group(1)}_{m.group(2)}"
    else:
        for tok in re.split(r"[_\-\s.]+", stem):
            if tok.upper() in GEO_CODES and tok.isupper():
                out["geo"] = tok.upper()
                break
    v = re.search(r"(?i)(?:^|[_\-\s])v(\d{1,3})(?:$|[_\-\s])", stem)
    if v:
        out["version"] = int(v.group(1))
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def storage_path_for(code: str, filename: str) -> Path:
    d = settings.storage_dir / "creatives" / code
    d.mkdir(parents=True, exist_ok=True)
    return d / Path(filename).name


def create_creative(db: Session, *, title: str, kind: str, geo: str | None = None, language: str | None = None,
                    fmt: str | None = None, performer: str | None = None, offer: str | None = None,
                    source: str = "manual", source_ref: str | None = None, file_src: Path | None = None,
                    text_content: str | None = None, parent_code: str | None = None, rights_status: str = "unknown",
                    tags: list[str] | None = None, is_test: bool = False, code: str | None = None) -> tuple[Creative, bool]:
    """Создать креатив. Возвращает (creative, created). Дубликаты по SHA-256 файла не создаются."""
    sha = None
    if file_src is not None:
        sha = sha256_file(file_src)
        existing = db.query(Creative).filter_by(file_sha256=sha).first()
        if existing:
            return existing, False
    geo = (geo or "").upper() or None
    parent = db.query(Creative).filter_by(code=parent_code).first() if parent_code else None
    if parent and not code:
        code = _version_code(db, parent)
    if code and db.query(Creative.id).filter_by(code=code).first():
        code = None
    c = Creative(code=code or next_code(db, geo), title=title, kind=kind, geo=geo,
                 language=language or (GEO_LANG.get(geo) if geo else None), format=fmt, performer=performer,
                 offer=offer, source=source, source_ref=source_ref, text_content=text_content,
                 rights_status=rights_status, tags=tags or [], is_test=is_test,
                 analysis_status="pending" if kind == "video" else "not_applicable")
    if parent:
        c.parent_id = parent.id
        c.version = (db.query(func.max(Creative.version)).filter(
            (Creative.parent_id == parent.id) | (Creative.id == parent.id)).scalar() or 1) + 1
        c.approach_id = c.approach_id or parent.approach_id
        c.geo = c.geo or parent.geo
        c.language = c.language or parent.language
    db.add(c)
    db.flush()
    if file_src is not None:
        dst = storage_path_for(c.code, file_src.name)
        if file_src.resolve() != dst.resolve():
            shutil.copy2(file_src, dst)
        c.file_path = str(dst)
        c.file_sha256 = sha
        c.mime = mimetypes.guess_type(dst.name)[0]
    refresh_embedding(c)
    return c, True


def _version_code(db: Session, parent: Creative) -> str:
    root = db.get(Creative, parent.parent_id) if parent.parent_id else parent
    base = root.code
    n = db.query(func.count(Creative.id)).filter(Creative.parent_id == root.id).scalar() or 0
    while True:
        n += 1
        code = f"{base}_v{n + 1}"
        if not db.query(Creative.id).filter_by(code=code).first():
            return code


def import_local_folder(db: Session, folder: str, *, defaults: dict | None = None, is_test: bool = False) -> dict:
    """Импорт из локальной папки. Разрешены только каталоги из IMPORT_ROOTS (или STORAGE_DIR/inbox)."""
    root = Path(folder).expanduser().resolve()
    allowed = [Path(p).expanduser().resolve() for p in settings.import_roots] + [(settings.storage_dir / "inbox").resolve()]
    if not any(root == a or a in root.parents for a in allowed):
        raise PermissionError(f"Папка {root} не входит в разрешённые IMPORT_ROOTS")
    if not root.is_dir():
        raise FileNotFoundError(str(root))
    defaults = defaults or {}
    created, skipped, items = 0, 0, []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        kind = kind_for(p.name)
        if kind == "source" and p.suffix.lower() not in {".pdf", ".psd", ".ai", ".fig", ".zip"}:
            continue
        hints = parse_filename(p.name)
        text = p.read_text(encoding="utf-8", errors="ignore")[:200000] if kind == "script" else None
        c, was_created = create_creative(
            db, title=p.stem, kind=kind, geo=defaults.get("geo") or hints.get("geo"), language=defaults.get("language"),
            fmt=defaults.get("format"), performer=defaults.get("performer"), offer=defaults.get("offer"),
            source="local", source_ref=str(p), file_src=p, text_content=text, is_test=is_test,
            code=hints.get("code_hint"))
        if hints.get("version") and was_created:
            c.version = hints["version"]
        created += was_created
        skipped += not was_created
        items.append({"code": c.code, "file": p.name, "created": was_created})
    return {"created": created, "skipped_duplicates": skipped, "items": items}


def document_text(c: Creative) -> str:
    """Текст для эмбеддинга: метаданные + структурированное описание + транскрипция (без ПДн)."""
    a = c.analysis or {}
    desc = a.get("description") or {}
    parts = [c.title, c.code, c.kind, c.format or "", c.geo or "", c.language or "", c.offer or "",
             c.performer or "", " ".join(c.tags or []),
             c.approach.name if c.approach else ""]
    for k in ("format", "topic", "hook", "intro", "main", "arguments", "product_demo", "cta", "visual_style",
              "editing_pace", "subtitles"):
        v = desc.get(k)
        if isinstance(v, dict):
            v = v.get("value")
        if v:
            parts.append(str(v))
    tr = c.transcript or {}
    parts.append(tr.get("text", "")[:6000])
    parts.append(tr.get("translation_ru", "")[:3000])
    parts.append((c.text_content or "")[:6000])
    return "\n".join(p for p in parts if p)


def refresh_embedding(c: Creative) -> bool:
    doc = document_text(c)
    h = text_hash(doc)
    if c.embedding_hash == h and c.embedding:
        return False  # не пересчитываем неизменившиеся материалы
    c.embedding = embed(doc)
    c.embedding_hash = h
    return True


def add_link(db: Session, c: Creative, kind: str, ref: str, note: str = "") -> CreativeLink:
    existing = db.query(CreativeLink).filter_by(creative_id=c.id, kind=kind, ref=ref).first()
    if existing:
        return existing
    link = CreativeLink(creative_id=c.id, kind=kind, ref=ref, note=note)
    db.add(link)
    db.flush()
    return link


def creative_dict(c: Creative, full: bool = False) -> dict:
    d = {
        "id": c.id, "code": c.code, "title": c.title, "kind": c.kind, "geo": c.geo, "language": c.language,
        "format": c.format, "approach": c.approach.name if c.approach else None, "approach_id": c.approach_id,
        "performer": c.performer, "offer": c.offer, "version": c.version, "parent_id": c.parent_id,
        "duration_sec": c.duration_sec, "source": c.source, "rights_status": c.rights_status,
        "compliance_status": c.compliance_status, "analysis_status": c.analysis_status, "status": c.status,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "first_launch_at": c.first_launch_at.isoformat() if c.first_launch_at else None,
        "tags": c.tags, "is_test": c.is_test, "has_file": bool(c.file_path),
    }
    if full:
        d.update({
            "analysis": c.analysis, "transcript": c.transcript, "text_content": c.text_content,
            "rights_notes": c.rights_notes, "compliance_notes": c.compliance_notes, "comments": c.comments,
            "links": [{"kind": l.kind, "ref": l.ref, "note": l.note} for l in c.links],
            "source_ref": c.source_ref, "mime": c.mime, "width": c.width, "height": c.height,
        })
    return d

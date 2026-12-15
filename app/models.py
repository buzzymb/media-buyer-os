"""Схема БД Media Buyer Brain.

Работает на SQLite (локально/тестовый режим) и PostgreSQL (прод). Эмбеддинги хранятся в JSON;
на PostgreSQL можно включить pgvector (см. docs/ARCHITECTURE.md).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20), default="viewer")  # admin | buyer | creative | viewer
    token_hash: Mapped[str] = mapped_column(String(128), unique=True)
    weeek_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor: Mapped[str] = mapped_column(String(60), default="user")  # user | agent | scheduler
    action: Mapped[str] = mapped_column(String(80), index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | error | denied | pending
    detail: Mapped[str] = mapped_column(Text, default="")


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | list | str | int | float | None] = mapped_column(JSON, nullable=True)


# ---------------- Creative Library ----------------

class Creative(Base):
    __tablename__ = "creatives"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20), default="video")  # video|image|script|text|reference|source|ad
    geo: Mapped[str | None] = mapped_column(String(8), nullable=True, index=True)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    approach_id: Mapped[int | None] = mapped_column(ForeignKey("approaches.id"), nullable=True)
    format: Mapped[str | None] = mapped_column(String(60), nullable=True)
    offer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    performer: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("creatives.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual|local|mbos|meta|weeek|storage
    source_ref: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(700), nullable=True)
    file_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    mime: Mapped[str | None] = mapped_column(String(80), nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text_content: Mapped[str | None] = mapped_column(Text, nullable=True)  # сценарий/текст объявления
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    first_launch_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    rights_status: Mapped[str] = mapped_column(String(20), default="unknown")  # unknown|owned|licensed|restricted|expired
    rights_notes: Mapped[str] = mapped_column(Text, default="")
    compliance_status: Mapped[str] = mapped_column(String(20), default="not_checked")  # not_checked|ok|issues|needs_review
    compliance_notes: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    comments: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|archived (никогда не удаляется автоматически)
    analysis_status: Mapped[str] = mapped_column(String(30), default="pending")  # pending|running|done|partial|failed|not_applicable
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)  # структурированное описание + метаданные
    transcript: Mapped[dict] = mapped_column(JSON, default=dict)  # {language, segments:[{start,end,text}], translation_ru, provider}
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    embedding_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)

    approach = relationship("Approach", foreign_keys=[approach_id])
    links = relationship("CreativeLink", back_populates="creative", cascade="all, delete-orphan")


class CreativeLink(Base):
    __tablename__ = "creative_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    creative_id: Mapped[int] = mapped_column(ForeignKey("creatives.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # weeek_task|campaign|ad|landing|reference|experiment
    ref: Mapped[str] = mapped_column(String(300))
    note: Mapped[str] = mapped_column(Text, default="")
    creative = relationship("Creative", back_populates="links")


# ---------------- Approach Library ----------------

class ApproachCategory(Base):
    __tablename__ = "approach_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("approach_categories.id"), nullable=True)


class Approach(Base):
    __tablename__ = "approaches"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    category_id: Mapped[int | None] = mapped_column(ForeignKey("approach_categories.id"), nullable=True)
    geos: Mapped[list] = mapped_column(JSON, default=list)
    formats: Mapped[list] = mapped_column(JSON, default=list)
    delivery_traits: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    conditions: Mapped[str] = mapped_column(Text, default="")
    platform_limits: Mapped[str] = mapped_column(Text, default="")
    references: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|merged|archived
    merged_into_id: Mapped[int | None] = mapped_column(ForeignKey("approaches.id"), nullable=True)
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ApproachClassification(Base):
    __tablename__ = "approach_classifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    creative_id: Mapped[int] = mapped_column(ForeignKey("creatives.id"), index=True)
    approach_id: Mapped[int] = mapped_column(ForeignKey("approaches.id"))
    confidence: Mapped[float] = mapped_column(Float)
    method: Mapped[str] = mapped_column(String(30))  # embedding|llm|manual
    rationale: Mapped[str] = mapped_column(Text, default="")
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------------- Knowledge Base & Memory ----------------

class KnowledgeEntry(Base):
    __tablename__ = "knowledge"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # fact|hypothesis|preference|instruction|rule|decision|mistake|platform_rule|naming
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(30))  # creative|experiment|campaign|landing|weeek_task|user|external
    source_ref: Mapped[str] = mapped_column(String(500), default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="active")
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(60), default="user")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MemoryItem(Base):
    __tablename__ = "agent_memory"
    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(40))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|confirmed|rejected
    source_message: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------- Landings ----------------

class Landing(Base):
    __tablename__ = "landings"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(300), nullable=True)
    geo: Mapped[str | None] = mapped_column(String(8), nullable=True)
    language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    page_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    offer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    published_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    versions = relationship("LandingVersion", back_populates="landing", order_by="LandingVersion.version")


class LandingVersion(Base):
    __tablename__ = "landing_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    landing_id: Mapped[int] = mapped_column(ForeignKey("landings.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))
    html_path: Mapped[str] = mapped_column(String(700))
    text: Mapped[str] = mapped_column(Text, default="")
    structure: Mapped[dict] = mapped_column(JSON, default=dict)
    tech: Mapped[dict] = mapped_column(JSON, default=dict)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(20), default="html")  # html|url
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    landing = relationship("Landing", back_populates="versions")
    __table_args__ = (UniqueConstraint("landing_id", "version"),)


class LandingCheck(Base):
    """Результат автопроверки лендинга по расписанию (или по кнопке)."""
    __tablename__ = "landing_checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    landing_id: Mapped[int] = mapped_column(ForeignKey("landings.id"), index=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    load_time_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    text_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_changed: Mapped[bool] = mapped_column(Boolean, default=False)
    new_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broken_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    alerts: Mapped[list] = mapped_column(JSON, default=list)
    trigger: Mapped[str] = mapped_column(String(20), default="schedule")  # schedule|manual


# ---------------- Statistics ----------------

class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))  # meta|tracker|affiliate
    filename: Mapped[str] = mapped_column(String(300))
    rows: Mapped[int] = mapped_column(Integer, default=0)
    mapping: Mapped[dict] = mapped_column(JSON, default=dict)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StatRow(Base):
    """Строка статистики. Данные разных источников хранятся раздельно (поле source) и не смешиваются."""
    __tablename__ = "stat_rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), index=True)
    source: Mapped[str] = mapped_column(String(20), index=True)
    day: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    account: Mapped[str | None] = mapped_column(String(120), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    adset_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ad_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    ad_name: Mapped[str | None] = mapped_column(String(400), nullable=True)
    creative_code: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    landing_code: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    geo: Mapped[str | None] = mapped_column(String(8), nullable=True)
    device: Mapped[str | None] = mapped_column(String(30), nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)


class AdCreativeMap(Base):
    """Согласованное сопоставление рекламного объекта (ad_id) с креативом/лендингом без UTM."""
    __tablename__ = "ad_creative_map"
    id: Mapped[int] = mapped_column(primary_key=True)
    ad_id: Mapped[str] = mapped_column(String(120), unique=True)
    creative_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    landing_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    method: Mapped[str] = mapped_column(String(30), default="manual")  # manual|ad_name|mbos|meta_api
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------- WEEEK & Tasks ----------------

class WeeekTask(Base):
    __tablename__ = "weeek_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    weeek_id: Mapped[str] = mapped_column(String(64), unique=True)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    board_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    column_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    assignees: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    priority: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due: Mapped[str | None] = mapped_column(String(40), nullable=True)
    completed: Mapped[bool] = mapped_column(Boolean, default=False)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by_agent: Mapped[bool] = mapped_column(Boolean, default=False)
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class TaskTemplate(Base):
    __tablename__ = "task_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))  # creative_video|creative_image|adaptation|landing|landing_fix|other
    title_pattern: Mapped[str] = mapped_column(String(300), default="")
    sections: Mapped[list] = mapped_column(JSON, default=list)  # список разделов ТЗ
    body: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    source_task_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|approved|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AssignmentRule(Base):
    __tablename__ = "assignment_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_kind: Mapped[str] = mapped_column(String(30), default="*")
    geo: Mapped[str] = mapped_column(String(8), default="*")
    format: Mapped[str] = mapped_column(String(60), default="*")
    assignee_weeek_id: Mapped[str] = mapped_column(String(64))
    assignee_name: Mapped[str] = mapped_column(String(120))
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    board_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    column_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    default_days: Mapped[int] = mapped_column(Integer, default=3)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    auto_create: Mapped[bool] = mapped_column(Boolean, default=False)  # разрешить создание без подтверждения


class TaskDraft(Base):
    __tablename__ = "task_drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    request_text: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft|created|failed|cancelled
    weeek_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    weeek_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    is_test: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------------- Experiments ----------------

class Experiment(Base):
    __tablename__ = "experiments"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    hypothesis: Mapped[str] = mapped_column(Text)
    geo: Mapped[str | None] = mapped_column(String(8), nullable=True)
    approach_id: Mapped[int | None] = mapped_column(ForeignKey("approaches.id"), nullable=True)
    creative_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    creative_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    landing_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    landing_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    campaign_structure: Mapped[str] = mapped_column(Text, default="")
    launch_conditions: Mapped[str] = mapped_column(Text, default="")
    primary_metric: Mapped[str] = mapped_column(String(40), default="cpa_ftd")
    secondary_metrics: Mapped[list] = mapped_column(JSON, default=list)
    planned_sample: Mapped[str] = mapped_column(String(200), default="")
    result: Mapped[str] = mapped_column(Text, default="")
    conclusion: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="planned")  # planned|running|completed|cancelled
    is_retest: Mapped[bool] = mapped_column(Boolean, default=False)
    config_key: Mapped[str] = mapped_column(String(300), index=True, default="")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# ---------------- Agent ----------------

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channel: Mapped[str] = mapped_column(String(20), default="web")  # web|telegram
    title: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user|assistant
    text: Mapped[str] = mapped_column(Text, default="")
    api_content: Mapped[list | str | None] = mapped_column(JSON, nullable=True)  # полный контент для API (включая tool_use)
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PendingAction(Base):
    """Действия, требующие подтверждения пользователя (создание задач, изменение статусов и т.п.)."""
    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    tool: Mapped[str] = mapped_column(String(60))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|approved|rejected|executed|failed
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    requested_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LLMUsage(Base):
    __tablename__ = "llm_usage"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    model: Mapped[str] = mapped_column(String(60))
    purpose: Mapped[str] = mapped_column(String(60))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    cached_locally: Mapped[bool] = mapped_column(Boolean, default=False)


class LLMCache(Base):
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    purpose: Mapped[str] = mapped_column(String(60))
    response: Mapped[dict | list | str] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

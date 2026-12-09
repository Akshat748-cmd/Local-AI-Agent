"""SQLAlchemy ORM models for durable local SQLite persistence."""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class UTCDateTime(TypeDecorator[datetime]):
    """Store UTC datetimes in SQLite and always return timezone-aware UTC values."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all SQLite tables."""


class SchemaMigrationModel(Base):
    """Tracks applied schema migration versions."""

    __tablename__ = "schema_migrations"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    applied_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class ConversationModel(Base):
    """Persisted local chat conversation metadata."""

    __tablename__ = "conversations"

    conversation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)

    messages: Mapped[list["MessageModel"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class MessageModel(Base):
    """Persisted user and assistant chat messages."""

    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    message_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("conversations.conversation_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)

    conversation: Mapped[ConversationModel] = relationship(back_populates="messages")


class TaskModel(Base):
    """Primary persisted task record."""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_status_created", "status", "created_at"),
    )

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("conversations.conversation_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    current_plan_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    current_plan_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    user_instruction: Mapped[str] = mapped_column(Text, nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    risk_classification: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    approval_status: Mapped[str] = mapped_column(String(32), nullable=False)
    decision_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    plan_versions: Mapped[list["PlanVersionModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    approvals: Mapped[list["ApprovalModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    execution_runs: Mapped[list["ExecutionRunModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    events: Mapped[list["TaskEventModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    execution_logs: Mapped[list["ExecutionLogModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    artifacts: Mapped[list["ArtifactModel"]] = relationship(
        back_populates="task",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanVersionModel(Base):
    """Immutable snapshot of each generated or revised plan version."""

    __tablename__ = "plan_versions"
    __table_args__ = (
        UniqueConstraint("task_id", "plan_version", name="uq_plan_version_per_task"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    required_tools_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    missing_information_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    clarification_questions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    risk_classification: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    task: Mapped[TaskModel] = relationship(back_populates="plan_versions")
    steps: Mapped[list["PlanStepModel"]] = relationship(
        back_populates="plan_version_rel",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class PlanStepModel(Base):
    """Ordered steps belonging to a specific plan version."""

    __tablename__ = "plan_steps"
    __table_args__ = (
        UniqueConstraint("plan_version_id", "step_number", name="uq_step_per_plan_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_version_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("plan_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False)

    plan_version_rel: Mapped[PlanVersionModel] = relationship(back_populates="steps")


class ApprovalModel(Base):
    """Durable explicit human approval/rejection record bound to plan_version and arguments."""

    __tablename__ = "approvals"
    __table_args__ = (
        UniqueConstraint("task_id", "plan_version", name="uq_approval_per_task_version"),
    )

    approval_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_step_arguments_json: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    decided_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    task: Mapped[TaskModel] = relationship(back_populates="approvals")


class ExecutionRunModel(Base):
    """Execution run bound uniquely to a specific (task_id, plan_version)."""

    __tablename__ = "execution_runs"
    __table_args__ = (
        UniqueConstraint("task_id", "plan_version", name="uq_execution_run_per_plan_version"),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    plan_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    current_step_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    task: Mapped[TaskModel] = relationship(back_populates="execution_runs")
    step_results: Mapped[list["StepExecutionResultModel"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class StepExecutionResultModel(Base):
    """Persisted step execution state, timestamps, and structured tool output."""

    __tablename__ = "step_execution_results"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "plan_version",
            "step_number",
            name="uq_step_exec_per_version",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("execution_runs.run_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    step_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    arguments_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    run: Mapped[ExecutionRunModel] = relationship(back_populates="step_results")


class TaskEventModel(Base):
    """Persisted lifecycle audit events for tasks and approvals."""

    __tablename__ = "task_events"
    __table_args__ = (
        Index("ix_task_events_task_timestamp", "task_id", "timestamp"),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)

    task: Mapped[TaskModel] = relationship(back_populates="events")


class ExecutionLogModel(Base):
    """Persisted step-by-step execution log records."""

    __tablename__ = "execution_logs"
    __table_args__ = (
        Index("ix_execution_logs_task_timestamp", "task_id", "timestamp"),
    )

    log_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("execution_runs.run_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    step_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)

    task: Mapped[TaskModel] = relationship(back_populates="execution_logs")


class ArtifactModel(Base):
    """Metadata and local storage references for produced artifacts."""

    __tablename__ = "artifacts"

    artifact_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("execution_runs.run_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    step_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    artifact_type: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(500), nullable=False)
    metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    task: Mapped[TaskModel] = relationship(back_populates="artifacts")


class ProjectModel(Base):
    """Persisted marketing project representing a single business website."""

    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_status_created", "status", "created_at"),
        Index(
            "uq_projects_active_root_domain",
            "root_domain",
            unique=True,
            sqlite_where=text("status = 'active'"),
        ),
    )

    project_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    website_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    root_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_own_site: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default="active",
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)


class WebsiteAnalysisModel(Base):
    """Persisted Website Intelligence extractions and local AI reports."""

    __tablename__ = "website_analyses"
    __table_args__ = (
        Index("ix_website_analyses_created_at", "created_at"),
    )

    analysis_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    crawl_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("crawl_sessions.crawl_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    business_profile_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    analysis_scope: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="single_page",
        server_default="single_page",
    )
    requested_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    final_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    http_status: Mapped[int] = mapped_column(Integer, nullable=False)
    model_used: Mapped[str] = mapped_column(String(128), nullable=False)
    extraction_completeness: Mapped[str] = mapped_column(String(32), nullable=False)
    ai_analysis_status: Mapped[str] = mapped_column(String(32), nullable=False)
    ai_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    analysis_partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    truncation_disclosure: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_data_json: Mapped[str] = mapped_column(Text, nullable=False)
    seo_metrics_json: Mapped[str] = mapped_column(Text, nullable=False)
    ai_analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    findings: Mapped[list["WebsiteFindingModel"]] = relationship(
        back_populates="analysis",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class BusinessProfileModel(Base):
    """Persistent domain-keyed business intelligence profile across historical crawls."""

    __tablename__ = "business_profiles"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "root_domain",
            name="uq_business_profile_project_domain",
        ),
    )

    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    root_domain: Mapped[str] = mapped_column(
        String(255), nullable=False, index=True
    )
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(255), nullable=True)
    target_audience: Mapped[str | None] = mapped_column(Text, nullable=True)
    positioning_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    usps_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    products_services_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    brand_identity_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    contacts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    social_links_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tech_stack_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    latest_analysis_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("website_analyses.analysis_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)


class CrawlSessionModel(Base):
    """Persisted multi-page website crawl session metadata and progress counters."""

    __tablename__ = "crawl_sessions"
    __table_args__ = (
        Index("ix_crawl_sessions_domain_started", "root_domain", "started_at"),
    )

    crawl_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("tasks.task_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    seed_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    root_domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    crawl_mode: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="full",
        server_default="full",
    )
    current_concurrency: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    use_sitemap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    sitemap_found: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    urls_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_crawled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pages_unchanged: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    total_bytes_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    timings_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    links_summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    brand_kit_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    tech_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    pages: Mapped[list["CrawledPageModel"]] = relationship(
        back_populates="crawl_session",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class CrawledPageModel(Base):
    """Individual webpage fetched or evaluated during a CrawlSession."""

    __tablename__ = "crawled_pages"
    __table_args__ = (
        UniqueConstraint("crawl_id", "canonical_url", name="uq_crawled_page_per_session"),
        Index("ix_crawled_pages_crawl_fetched", "crawl_id", "fetched_at"),
    )

    page_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    crawl_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("crawl_sessions.crawl_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    requested_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    final_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    discovery_source: Mapped[str] = mapped_column(String(32), nullable=False, default="seed")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fetch_status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    meta_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    page_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_data_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    seo_metrics_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    etag: Mapped[str | None] = mapped_column(String(512), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(512), nullable=True)
    sitemap_lastmod: Mapped[str | None] = mapped_column(String(128), nullable=True)
    main_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    main_word_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    canonical_url_declared: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    robots_meta: Mapped[str | None] = mapped_column(String(256), nullable=True)
    noindex: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    nofollow: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    inlinks_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    outlinks_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    links_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    images_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    head_assets_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    crawl_session: Mapped[CrawlSessionModel] = relationship(back_populates="pages")


class PageLinkModel(Base):
    """Directed link edge found on a crawled page (internal and external)."""

    __tablename__ = "page_links"
    __table_args__ = (
        Index("ix_page_links_crawl_to", "crawl_id", "to_url"),
        Index("ix_page_links_crawl_from", "crawl_id", "from_page_id"),
    )

    link_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    crawl_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("crawl_sessions.crawl_id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    from_page_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("crawled_pages.page_id", ondelete="CASCADE"),
        nullable=False,
    )
    to_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    anchor_text: Mapped[str | None] = mapped_column(String(200), nullable=True)
    is_internal: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rel_nofollow: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    position: Mapped[str] = mapped_column(String(16), nullable=False, default="other")


class PageImageModel(Base):
    """Image referenced by a crawled page (not downloaded)."""

    __tablename__ = "page_images"
    __table_args__ = (
        UniqueConstraint("crawl_id", "page_id", "src", name="uq_page_image_per_page"),
        Index("ix_page_images_crawl", "crawl_id"),
    )

    image_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    crawl_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("crawl_sessions.crawl_id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("projects.project_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    page_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("crawled_pages.page_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    src: Mapped[str] = mapped_column(String(2048), nullable=False)
    alt: Mapped[str | None] = mapped_column(String(300), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    in_main_content: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_logo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source_page_type: Mapped[str | None] = mapped_column(String(32), nullable=True)


class WebsiteFindingModel(Base):
    """Normalized source-page-linked Website Intelligence finding."""

    __tablename__ = "website_findings"
    __table_args__ = (
        Index("ix_website_findings_analysis_section", "analysis_id", "section"),
    )

    finding_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("website_analyses.analysis_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    crawl_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("crawl_sessions.crawl_id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    page_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("crawled_pages.page_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    section: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    finding: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str] = mapped_column(String(16), nullable=False, default="low")
    basis: Mapped[str] = mapped_column(String(16), nullable=False, default="observed")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)

    analysis: Mapped[WebsiteAnalysisModel] = relationship(back_populates="findings")

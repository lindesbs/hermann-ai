"""Datenbankmodelle. Alle Modelle hier importieren, damit Alembic/metadata sie kennt."""
import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = _id()
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", order_by="Message.created_at", passive_deletes=True
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = _id()
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | tool
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(20))  # text | voice | None
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # z. B. {"sources": [...]} (Phase 4)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    @property
    def sources(self) -> list[dict[str, Any]]:
        return (self.meta or {}).get("sources", [])


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # SHA-256 hex
    created_at: Mapped[datetime] = _now()
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Approval(Base):
    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = _id()
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    tool: Mapped[str] = mapped_column(String(100))
    args: Mapped[dict[str, Any]] = mapped_column(JSONB)
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending | approved | rejected | executed | failed
    result: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[uuid.UUID] = _id()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    actor: Mapped[str] = mapped_column(String(100))  # Token-Name oder "system"
    action: Mapped[str] = mapped_column(String(50))  # z. B. tool.execute, approval.approve
    tool: Mapped[str | None] = mapped_column(String(100))
    args: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str | None] = mapped_column(String(20))
    result: Mapped[str | None] = mapped_column(Text)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))


class Connection(Base):
    """Zugang zu einem externen Dienst (ADR-0005). Verwaltung nur per CLI, Secret Fernet-verschlüsselt."""

    __tablename__ = "connections"

    id: Mapped[uuid.UUID] = _id()
    type: Mapped[str] = mapped_column(String(20), index=True)  # nextcloud | github | forgejo
    name: Mapped[str] = mapped_column(String(100), unique=True)
    base_url: Mapped[str] = mapped_column(String(500))
    username: Mapped[str | None] = mapped_column(String(200))
    secret_encrypted: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")  # unknown | ok | error


EMBEDDING_DIM = 1024  # qwen3-embedding:0.6b (ADR-0002)


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (
        Index(
            "ix_memories_embedding_hnsw", "embedding", postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = _id()
    category: Mapped[str] = mapped_column(String(30), index=True)  # ADR-0004
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(50)), default=list, server_default="{}")
    source: Mapped[str] = mapped_column(String(20))  # conversation | manual
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    message_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


# --- Wissensindex (Phase 4, ADR-0006) ---------------------------------------------------------------------------


class DataSource(Base):
    __tablename__ = "data_sources"

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str] = mapped_column(String(20))  # local | webdav
    path: Mapped[str] = mapped_column(String(1000))  # local: absoluter Pfad; webdav: Pfad im Benutzer-Root
    connection: Mapped[str | None] = mapped_column(String(100))  # Name der Connection (nur webdav)
    include: Mapped[list[str]] = mapped_column(ARRAY(String(200)), default=list, server_default="{}")
    exclude: Mapped[list[str]] = mapped_column(ARRAY(String(200)), default=list, server_default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")  # idle|queued|indexing|error
    last_indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("source_id", "path"),)

    id: Mapped[uuid.UUID] = _id()
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(1000))  # relativ zur Quelle, mit „/“
    title: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str | None] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    mtime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sha256: Mapped[str | None] = mapped_column(String(64))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentChunk(Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        Index(
            "ix_document_chunks_embedding_hnsw", "embedding", postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = _id()
    document_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ord: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(300))  # Dokumenttitel, für die Volltextspalte (generated column)
    heading: Mapped[str | None] = mapped_column(String(1000))  # „Kapitel › Abschnitt“
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    tsv: Mapped[str] = mapped_column(TSVECTOR, Computed(
        "setweight(to_tsvector('german'::regconfig, coalesce(title, '') || ' ' || coalesce(heading, '')), 'A') || "
        "setweight(to_tsvector('german'::regconfig, text), 'B')", persisted=True,
    ))


# --- Projekte (Phase 5, ADR-0007) -------------------------------------------------------------------------------


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    local_path: Mapped[str | None] = mapped_column(String(1000))  # absolut, Git-Arbeitsverzeichnis
    connection: Mapped[str | None] = mapped_column(String(100))  # Name der Connection (github|forgejo)
    repo: Mapped[str | None] = mapped_column(String(200))  # owner/name
    default_branch: Mapped[str | None] = mapped_column(String(200))
    knowledge_source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"))
    sync_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    # idle | queued | syncing | error | rate_limited
    sync_error: Mapped[str | None] = mapped_column(Text)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class ProjectSnapshot(Base):
    __tablename__ = "project_snapshots"
    __table_args__ = (Index("ix_project_snapshots_project_created", "project_id", "created_at"),)

    id: Mapped[uuid.UUID] = _id()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)  # Schema: docs/development/phase5-contract.md
    summary: Mapped[str] = mapped_column(Text)


class DependencyCache(Base):
    """Neueste stabile Version je Paket (Packagist/PyPI), 24 h gültig. latest NULL = unbekannt/nicht gefunden."""

    __tablename__ = "dependency_cache"

    ecosystem: Mapped[str] = mapped_column(String(20), primary_key=True)  # composer | pypi
    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    latest: Mapped[str | None] = mapped_column(String(100))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- Automatisierung (Phase 6, ADR-0008) ------------------------------------------------------------------------


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[uuid.UUID] = _id()
    kind: Mapped[str] = mapped_column(String(50))  # siehe app.services.automation.kinds
    name: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    schedule: Mapped[str] = mapped_column(String(100))  # Cron, 5 Felder, Europe/Berlin
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # bis hierhin hat der Scheduler-Tick geprüft (Fälligkeit = nächster Cron-Zeitpunkt danach)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (Index("ix_workflow_runs_workflow_started", "workflow_id", "started_at"),)

    id: Mapped[uuid.UUID] = _id()
    workflow_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workflows.id", ondelete="CASCADE"))
    trigger: Mapped[str] = mapped_column(String(20))  # schedule | manual
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | ok | error
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = _id()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp(),
                                                 index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)  # Markdown
    level: Mapped[str] = mapped_column(String(20), default="info")  # info | warning
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workflows.id", ondelete="SET NULL"))
    approval_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_error: Mapped[str | None] = mapped_column(Text)  # Zustellung per E-Mail/Nextcloud (ADR-0010)


class NotificationChannel(Base):
    """Zusätzlicher Zustellweg für Benachrichtigungen (ADR-0010). Secret (SMTP-Passwort) Fernet-verschlüsselt."""

    __tablename__ = "notification_channels"

    kind: Mapped[str] = mapped_column(String(20), primary_key=True)  # email | nextcloud
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    min_level: Mapped[str] = mapped_column(String(20), default="info", server_default="info")  # info | warning
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    secret_encrypted: Mapped[str | None] = mapped_column(Text)


class ToolPermission(Base):
    """Nur Abweichungen vom Standard „approval“ (kein Eintrag = Freigabe nötig)."""

    __tablename__ = "tool_permissions"

    tool: Mapped[str] = mapped_column(String(100), primary_key=True)
    mode: Mapped[str] = mapped_column(String(20))  # approval | auto


class McpServer(Base):
    """Externer MCP-Server (ADR-0012). env/Token Fernet-verschlüsselt; tools = zuletzt gefundene Werkzeuge."""

    __tablename__ = "mcp_servers"

    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(30), unique=True)  # Teil der Tool-Namen mcp_<name>_<tool>
    transport: Mapped[str] = mapped_column(String(10))  # stdio | http
    command: Mapped[str | None] = mapped_column(String(500))
    args: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    url: Mapped[str | None] = mapped_column(String(500))
    secret_encrypted: Mapped[str | None] = mapped_column(Text)  # JSON {"env": {...}, "token": "..."}
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    auto_tools: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")  # ohne Freigabe
    tools: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    status: Mapped[str] = mapped_column(String(20), default="unknown", server_default="unknown")  # unknown|ok|error
    last_error: Mapped[str | None] = mapped_column(Text)
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()

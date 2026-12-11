"""Tool Gateway: einziger Weg, auf dem Tools ausgeführt werden.

- Argumente werden serverseitig mit dem Pydantic-Modell des Tools validiert.
- Tools mit requires_approval werden NIE direkt ausgeführt, sondern erzeugen eine Freigabe (Approval, pending).
  Ausgeführt werden sie erst über execute_approval() (POST /approvals/{id}/approve).
  Ausnahme (Phase 6, ADR-0008): Aufrufe eines Workflows (actor „automation:…“, ohne Gespräch) führen das Tool
  direkt aus, wenn es in tool_permissions auf „auto“ steht. Für den Chat gilt das nie.
- Werkzeuge externer MCP-Server (mcp_<server>_<tool>, ADR-0012) laufen ebenfalls hier durch (get_spec).
- Jede Ausführung landet im AuditLog.
- Tools können zusätzliche SSE-Events melden (ToolContext.events, z. B. memory_saved); der Chat sendet sie weiter.
"""
import inspect
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Approval, AuditLog, Memory, ToolPermission
from app.services import memory as memory_service


@dataclass
class ToolContext:
    session: AsyncSession
    actor: str
    conversation_id: uuid.UUID | None
    message_id: uuid.UUID | None = None  # auslösende Benutzernachricht
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # zusätzliche SSE-Events
    sources: list[dict[str, Any]] = field(default_factory=list)  # Fundstellen der ganzen Antwort (knowledge_search)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    execute: Callable[[Any, ToolContext], Awaitable[str]]
    requires_approval: bool = False
    # lesbarer Satz für die Freigabe; als async-Funktion (args, ctx) darf sie Daten nachschlagen
    summarize: Callable[[Any], str] | Callable[[Any, "ToolContext"], Awaitable[str]] | None = None
    json_schema: dict[str, Any] | None = None  # statt args_model.model_json_schema() (MCP-Tools, ADR-0012)


@dataclass
class ToolOutcome:
    result: str
    approval: Approval | None = None  # gesetzt, wenn das Tool auf Freigabe wartet
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


# --- Tools -----------------------------------------------------------------------------------------------------


WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


class NoArgs(BaseModel):
    pass


async def _current_datetime(_: NoArgs, ctx: ToolContext) -> str:
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    return f"{WEEKDAYS[now.weekday()]}, {now:%d.%m.%Y %H:%M:%S} (Europe/Berlin)"


class NoteArgs(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Titel der Notiz")
    content: str = Field(max_length=100_000, description="Inhalt der Notiz (Markdown)")


def note_filename(title: str) -> str:
    """Sicherer Dateiname aus dem Titel: nur Buchstaben, Ziffern, '-', '_'; kein Pfadanteil."""
    name = re.sub(r"[^\w-]+", "-", title, flags=re.UNICODE).strip("-_.")[:80]
    return (name or "notiz") + ".md"


async def _create_note(args: NoteArgs, ctx: ToolContext) -> str:
    notes_dir = (settings.data_dir / "notes").resolve()
    notes_dir.mkdir(parents=True, exist_ok=True)
    base = note_filename(args.title)
    path = notes_dir / base
    n = 2
    while path.exists():
        path = notes_dir / f"{base[:-3]}-{n}.md"
        n += 1
    if path.resolve().parent != notes_dir:  # Sicherheitsnetz gegen Pfad-Ausbruch
        raise ValueError("Ungültiger Dateiname")
    path.write_text(f"# {args.title}\n\n{args.content}\n", encoding="utf-8")
    return f"Notiz gespeichert: {path.name}"


class MemorySaveArgs(BaseModel):
    category: memory_service.Category = Field(description="Kategorie, genau einer dieser Werte")
    title: str = Field(min_length=1, max_length=200, description="Kurzer Titel, z. B. „Kaffee“ oder „Maria Schulz“")
    content: str = Field(min_length=1, max_length=5000, description="Die Information als vollständiger Satz")
    tags: list[str] = Field(default=[], max_length=20, description="Optionale Schlagwörter")


class MemoryUpdateArgs(BaseModel):
    id: uuid.UUID = Field(description="ID des Memorys (aus memory_search oder dem Kontext)")
    category: memory_service.Category | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=20)


class MemorySearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="Suchtext oder Frage")


def _memory_event(ctx: ToolContext, m: Memory, action: Literal["created", "updated"]) -> None:
    ctx.events.append(("memory_saved", {"id": str(m.id), "category": m.category, "title": m.title, "action": action}))


async def _memory_save(args: MemorySaveArgs, ctx: ToolContext) -> str:
    m, action = await memory_service.create(
        ctx.session, **args.model_dump(), source="conversation" if ctx.conversation_id else "manual",
        conversation_id=ctx.conversation_id, message_id=ctx.message_id, dedupe=True,
    )
    _memory_event(ctx, m, action)
    verb = "Gespeichert" if action == "created" else "Vorhandenes ähnliches Memory aktualisiert"
    return f"{verb}: [{m.id}] {m.category}: {m.title}"


async def _memory_update(args: MemoryUpdateArgs, ctx: ToolContext) -> str:
    m = await ctx.session.get(Memory, args.id)
    if m is None:
        raise ValueError(f"Memory {args.id} nicht gefunden")
    fields = args.model_dump(exclude={"id"}, exclude_none=True)
    await memory_service.update(ctx.session, m, **fields)
    _memory_event(ctx, m, "updated")
    return f"Aktualisiert: [{m.id}] {m.category}: {m.title}"


async def _memory_search(args: MemorySearchArgs, ctx: ToolContext) -> str:
    hits = await memory_service.search(ctx.session, args.query, limit=10)
    if not hits:
        return "Keine passenden Memories gefunden."
    return "\n".join(f"- [{m.id}] {m.category}: {m.title} – {m.content} (Relevanz {s:.2f})" for m, s in hits)


TOOLS: dict[str, ToolSpec] = {
    t.name: t
    for t in [
        ToolSpec(
            name="get_current_datetime",
            description="Liefert das aktuelle Datum und die Uhrzeit (Europe/Berlin).",
            args_model=NoArgs,
            execute=_current_datetime,
        ),
        ToolSpec(
            name="create_note",
            description="Legt eine Markdown-Notiz mit Titel und Inhalt an. Erfordert Freigabe durch den Benutzer.",
            args_model=NoteArgs,
            execute=_create_note,
            requires_approval=True,
            summarize=lambda a: f"Notiz „{a.title}“ anlegen ({len(a.content)} Zeichen).",
        ),
        ToolSpec(
            name="memory_save",
            description=(
                "Speichert eine dauerhafte Information über den Benutzer im Langzeitgedächtnis "
                "(Personen, Projekte, Vorlieben, Fakten, Entscheidungen, Termine/Routinen). "
                "Ist ein sehr ähnliches Memory schon vorhanden, wird es automatisch aktualisiert."
            ),
            args_model=MemorySaveArgs,
            execute=_memory_save,
        ),
        ToolSpec(
            name="memory_update",
            description="Ändert ein vorhandenes Memory (per ID), z. B. wenn sich eine Information geändert hat.",
            args_model=MemoryUpdateArgs,
            execute=_memory_update,
        ),
        ToolSpec(
            name="memory_search",
            description="Durchsucht das Langzeitgedächtnis nach Informationen über den Benutzer.",
            args_model=MemorySearchArgs,
            execute=_memory_search,
        ),
    ]
}

from app.tools.automation import TOOLS as AUTOMATION_TOOLS
from app.tools.knowledge import TOOLS as KNOWLEDGE_TOOLS
from app.tools.nextcloud import TOOLS as NEXTCLOUD_TOOLS
from app.tools.projects import TOOLS as PROJECT_TOOLS

TOOLS.update({t.name: t for t in [*NEXTCLOUD_TOOLS, *KNOWLEDGE_TOOLS, *PROJECT_TOOLS, *AUTOMATION_TOOLS]})


# --- Gateway ---------------------------------------------------------------------------------------------------


def _audit(session: AsyncSession, **fields: Any) -> None:
    session.add(AuditLog(**fields))


async def _run(session: AsyncSession, spec: ToolSpec, args: BaseModel, ctx: ToolContext) -> tuple[str, str]:
    """Führt das Tool aus und schreibt den Audit-Eintrag. Gibt (status, result) zurück."""
    try:
        async with session.begin_nested():  # Savepoint: DB-Änderungen eines fehlgeschlagenen Tools verwerfen
            result, status = await spec.execute(args, ctx), "executed"
    except Exception as exc:  # noqa: BLE001 – Fehler des Tools landen im Ergebnis, nicht als 500
        result, status = f"Fehler: {exc}", "failed"
        ctx.events.clear()
    _audit(
        session, actor=ctx.actor, action="tool.execute", tool=spec.name, args=args.model_dump(mode="json"),
        status=status, result=result, conversation_id=ctx.conversation_id,
    )
    return status, result


async def get_spec(session: AsyncSession, name: str) -> ToolSpec:
    """Eingebautes Tool oder Werkzeug eines MCP-Servers (mcp_…). Wirft KeyError."""
    if name in TOOLS:
        return TOOLS[name]
    if name.startswith("mcp_"):
        from app.tools.mcp import mcp_specs

        if spec := (await mcp_specs(session, only_ok=False)).get(name):
            return spec
    raise KeyError(name)


AUTOMATION_ACTOR = "automation:"


async def tool_mode(session: AsyncSession, name: str) -> str:
    """approval (Standard) | auto."""
    perm = await session.get(ToolPermission, name)
    return perm.mode if perm else "approval"


async def _auto_allowed(session: AsyncSession, name: str, actor: str, conversation_id: uuid.UUID | None) -> bool:
    """Nur Workflows (Actor-Präfix UND kein Gespräch – der Chat hat immer eines) und nur bei Modus auto."""
    if not actor.startswith(AUTOMATION_ACTOR) or conversation_id is not None:
        return False
    return await tool_mode(session, name) == "auto"


async def call_tool(
    session: AsyncSession, name: str, raw_args: dict[str, Any], *, actor: str, conversation_id: uuid.UUID | None,
    message_id: uuid.UUID | None = None, sources: list[dict[str, Any]] | None = None,
) -> ToolOutcome:
    """Aufruf durch den Agenten. Wirft KeyError (unbekanntes Tool) bzw. pydantic.ValidationError.

    sources: Liste der Fundstellen dieser Antwort (wird vom Tool erweitert, für fortlaufende Nummern).
    """
    spec = await get_spec(session, name)
    args = spec.args_model.model_validate(raw_args)
    if not spec.requires_approval or await _auto_allowed(session, name, actor, conversation_id):
        ctx = ToolContext(session, actor, conversation_id, message_id, sources=sources if sources is not None else [])
        _, result = await _run(session, spec, args, ctx)
        await session.commit()
        return ToolOutcome(result, events=ctx.events)

    if spec.summarize is None:
        summary = f"{name} ausführen"
    elif inspect.iscoroutinefunction(spec.summarize):
        summary = await spec.summarize(args, ToolContext(session, actor, conversation_id, message_id))
    else:
        summary = spec.summarize(args)
    approval = Approval(
        conversation_id=conversation_id, tool=name, args=args.model_dump(mode="json"), summary=summary,
        status="pending",
    )
    session.add(approval)
    await session.flush()
    _audit(
        session, actor=actor, action="approval.request", tool=name, args=approval.args,
        status="pending", conversation_id=conversation_id,
    )
    await session.commit()
    return ToolOutcome(
        f"Zur Freigabe vorgelegt (ID {approval.id}). Die Aktion wird erst ausgeführt, wenn der Benutzer sie bestätigt.",
        approval,
    )


async def execute_approval(session: AsyncSession, approval: Approval, actor: str) -> None:
    """Führt ein freigegebenes Tool aus; setzt status executed|failed und result. Commit macht der Aufrufer."""
    approval.status = "approved"
    approval.decided_at = datetime.now(UTC)
    try:
        spec = await get_spec(session, approval.tool)
    except KeyError:  # z. B. MCP-Server inzwischen gelöscht
        approval.status, approval.result = "failed", f"Fehler: Werkzeug „{approval.tool}“ gibt es nicht mehr."
        _audit(session, actor=actor, action="approval.approve", tool=approval.tool, args=approval.args,
               status="failed", result=approval.result, conversation_id=approval.conversation_id)
        return
    _audit(
        session, actor=actor, action="approval.approve", tool=approval.tool, args=approval.args,
        status="approved", conversation_id=approval.conversation_id,
    )
    args = spec.args_model.model_validate(approval.args)  # erneut prüfen, DB-Inhalt ist keine Vertrauensquelle
    ctx = ToolContext(session, actor, approval.conversation_id)
    approval.status, approval.result = await _run(session, spec, args, ctx)

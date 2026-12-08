"""Tool Gateway: einziger Weg, auf dem Tools ausgeführt werden.

- Argumente werden serverseitig mit dem Pydantic-Modell des Tools validiert.
- Tools mit requires_approval werden NIE direkt ausgeführt, sondern erzeugen eine Freigabe (Approval, pending).
  Ausgeführt werden sie erst über execute_approval() (POST /approvals/{id}/approve).
- Jede Ausführung landet im AuditLog.
"""
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Approval, AuditLog


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    execute: Callable[[Any], Awaitable[str]]
    requires_approval: bool = False
    summarize: Callable[[Any], str] | None = None  # lesbarer Satz für die Freigabe


@dataclass
class ToolOutcome:
    result: str
    approval: Approval | None = None  # gesetzt, wenn das Tool auf Freigabe wartet


# --- Tools -----------------------------------------------------------------------------------------------------


WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]


class NoArgs(BaseModel):
    pass


async def _current_datetime(_: NoArgs) -> str:
    now = datetime.now(ZoneInfo("Europe/Berlin"))
    return f"{WEEKDAYS[now.weekday()]}, {now:%d.%m.%Y %H:%M:%S} (Europe/Berlin)"


class NoteArgs(BaseModel):
    title: str = Field(min_length=1, max_length=200, description="Titel der Notiz")
    content: str = Field(max_length=100_000, description="Inhalt der Notiz (Markdown)")


def note_filename(title: str) -> str:
    """Sicherer Dateiname aus dem Titel: nur Buchstaben, Ziffern, '-', '_'; kein Pfadanteil."""
    name = re.sub(r"[^\w-]+", "-", title, flags=re.UNICODE).strip("-_.")[:80]
    return (name or "notiz") + ".md"


async def _create_note(args: NoteArgs) -> str:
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
    ]
}


# --- Gateway ---------------------------------------------------------------------------------------------------


def _audit(session: AsyncSession, **fields: Any) -> None:
    session.add(AuditLog(**fields))


async def _run(session: AsyncSession, spec: ToolSpec, args: BaseModel, actor: str, conv_id: uuid.UUID | None):
    """Führt das Tool aus und schreibt den Audit-Eintrag. Gibt (status, result) zurück."""
    try:
        result, status = await spec.execute(args), "executed"
    except Exception as exc:  # noqa: BLE001 – Fehler des Tools landen im Ergebnis, nicht als 500
        result, status = f"Fehler: {exc}", "failed"
    _audit(
        session, actor=actor, action="tool.execute", tool=spec.name, args=args.model_dump(mode="json"),
        status=status, result=result, conversation_id=conv_id,
    )
    return status, result


async def call_tool(
    session: AsyncSession, name: str, raw_args: dict[str, Any], *, actor: str, conversation_id: uuid.UUID | None
) -> ToolOutcome:
    """Aufruf durch den Agenten. Wirft KeyError (unbekanntes Tool) bzw. pydantic.ValidationError."""
    spec = TOOLS[name]
    args = spec.args_model.model_validate(raw_args)
    if not spec.requires_approval:
        _, result = await _run(session, spec, args, actor, conversation_id)
        await session.commit()
        return ToolOutcome(result)

    approval = Approval(
        conversation_id=conversation_id, tool=name, args=args.model_dump(mode="json"),
        summary=spec.summarize(args) if spec.summarize else f"{name} ausführen", status="pending",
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
    spec = TOOLS[approval.tool]
    approval.status = "approved"
    approval.decided_at = datetime.now(UTC)
    _audit(
        session, actor=actor, action="approval.approve", tool=approval.tool, args=approval.args,
        status="approved", conversation_id=approval.conversation_id,
    )
    args = spec.args_model.model_validate(approval.args)  # erneut prüfen, DB-Inhalt ist keine Vertrauensquelle
    approval.status, approval.result = await _run(session, spec, args, actor, approval.conversation_id)

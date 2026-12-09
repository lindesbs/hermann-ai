"""Automation-Tools (Phase 6, ADR-0008): Workflows ansehen/starten/(de)aktivieren, Benachrichtigungen lesen."""
from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Notification, Workflow
from app.services import automation  # Attribute erst zur Laufzeit (zirkulärer Import über die Workflow-Arten)
from app.tools import NoArgs, ToolContext, ToolSpec
from app.tools.projects import TZ

STATUS = {"queued": "eingereiht", "running": "läuft", "ok": "erfolgreich", "error": "fehlgeschlagen"}
WORKFLOW = Field(min_length=1, max_length=100, description="Name des Workflows (Groß-/Kleinschreibung egal)")


class WorkflowArgs(BaseModel):
    name: str = WORKFLOW


class EnableArgs(BaseModel):
    name: str = WORKFLOW
    enabled: bool = Field(description="true = aktivieren, false = deaktivieren")


def _when(dt: datetime) -> str:
    return f"{dt.astimezone(TZ):%d.%m.%Y %H:%M}"


async def _list_workflows(_: NoArgs, ctx: ToolContext) -> str:
    items = list(await ctx.session.scalars(select(Workflow).order_by(Workflow.name)))
    if not items:
        return "Es sind keine Workflows angelegt."
    runs = await automation.last_runs(ctx.session, [w.id for w in items])
    lines = []
    for w in items:
        kind = automation.KINDS.get(w.kind)
        text = (f"- {w.name} ({kind.label if kind else w.kind}): {'aktiv' if w.enabled else 'inaktiv'}, "
                f"Zeitplan „{w.schedule}“")
        if (nxt := automation.next_run_at(w)) is not None:
            text += f", nächster Lauf {_when(nxt)}"
        if r := runs.get(w.id):
            text += f"; letzter Lauf {_when(r.started_at)}: {STATUS.get(r.status, r.status)}"
            if r.summary or r.error:
                text += f" – {r.error or r.summary}"
        else:
            text += "; noch nie gelaufen"
        lines.append(text)
    return "\n".join(lines)


async def _run_workflow(args: WorkflowArgs, ctx: ToolContext) -> str:
    from app import worker  # erst hier: worker importiert die Dienste, die wiederum app.tools brauchen

    found = await automation.find_workflow(ctx.session, args.name)
    if isinstance(found, str):
        return found
    async with SessionLocal() as session:  # eigene Session: der Lauf muss vor dem Einreihen committet sein
        wf = await session.get(Workflow, found.id)
        try:
            await automation.start_run(session, wf, "manual", worker.enqueue_workflow)
        except automation.Busy:
            return f"Workflow „{wf.name}“ ist bereits eingereiht oder läuft gerade."
        except automation.EnqueueFailed as exc:
            raise ValueError(str(exc)) from None
    return f"Workflow „{found.name}“ wurde gestartet. Das Ergebnis erscheint gleich als Benachrichtigung."


async def _set_workflow_enabled(args: EnableArgs, ctx: ToolContext) -> str:
    found = await automation.find_workflow(ctx.session, args.name)
    if isinstance(found, str):
        return found  # Name inzwischen nicht mehr eindeutig/vorhanden – Meldung als Ergebnis
    if args.enabled and not found.enabled:
        found.last_checked_at = datetime.now(UTC)  # verpasste Zeitpunkte nicht nachholen
    found.enabled = args.enabled
    await ctx.session.flush()
    return f"Workflow „{found.name}“ ist jetzt {'aktiv' if args.enabled else 'inaktiv'}."


async def _list_notifications(_: NoArgs, ctx: ToolContext) -> str:
    items = list(await ctx.session.scalars(select(Notification).where(Notification.read_at.is_(None))
                                           .order_by(Notification.created_at.desc()).limit(20)))
    if not items:
        return "Keine ungelesenen Benachrichtigungen."
    lines = []
    for n in items:
        body = n.body if len(n.body) <= 500 else n.body[:500] + " …"
        lines.append(f"- {_when(n.created_at)} – {n.title}" + (" (wartet auf Freigabe)" if n.approval_id else "")
                     + f":\n{body}")
    return "\n".join(lines)


TOOLS = [
    ToolSpec(
        name="list_workflows",
        description="Listet die Automatisierungs-Workflows mit Status (aktiv/inaktiv), Zeitplan, nächstem und letztem "
                    "Lauf.",
        args_model=NoArgs,
        execute=_list_workflows,
    ),
    ToolSpec(
        name="run_workflow",
        description="Startet einen Workflow sofort (nach Name). Das Ergebnis erscheint als Benachrichtigung.",
        args_model=WorkflowArgs,
        execute=_run_workflow,
    ),
    ToolSpec(
        name="set_workflow_enabled",
        description="Aktiviert oder deaktiviert einen Workflow (nach Name). Erfordert Freigabe durch den Benutzer.",
        args_model=EnableArgs,
        execute=_set_workflow_enabled,
        requires_approval=True,
        summarize=lambda a: f"Workflow „{a.name}“ {'aktivieren' if a.enabled else 'deaktivieren'}.",
    ),
    ToolSpec(
        name="list_notifications",
        description="Zeigt die ungelesenen Benachrichtigungen (Ergebnisse von Workflows, offene Freigaben).",
        args_model=NoArgs,
        execute=_list_notifications,
    ),
]

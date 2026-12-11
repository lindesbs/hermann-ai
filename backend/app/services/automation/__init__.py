"""Automatisierung (Phase 6, ADR-0008): Zeitplan, Läufe, Benachrichtigungen. Vertrag: docs/development/phase6-contract.md.

Ablauf: Der Worker-Cron ruft jede Minute tick() auf. Fällige Workflows bekommen einen WorkflowRun (queued) und
einen arq-Job `run_workflow` mit fester Job-ID je Workflow; der Job führt execute_run() aus. „Jetzt ausführen“
(API/Chat) nutzt start_run() mit demselben Job.
"""
import difflib
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, Workflow, WorkflowRun
from app.services.automation.kinds import KINDS, NO_NEWS, RunContext

log = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Berlin")
STALE_AFTER = timedelta(hours=2)  # queued/running älter als das gilt als abgebrochen (Worker-Neustart)
FIRST_RUN_WINDOW = timedelta(hours=24)
ACTIVE = ("queued", "running")
ENQUEUE_FAILED = "Workflow konnte nicht eingereiht werden (Redis bzw. Worker nicht erreichbar)."
INVALID_SCHEDULE = "Ungültiger Zeitplan: erwartet wird ein Cron-Ausdruck mit 5 Feldern, z. B. „0 7 * * *“."

Enqueue = Callable[[uuid.UUID, uuid.UUID], Awaitable[bool]]  # (workflow_id, run_id) → False = Job existiert schon


class Busy(Exception):
    """Workflow ist schon eingereiht oder läuft."""


class EnqueueFailed(Exception):
    pass


# --- Zeitplan --------------------------------------------------------------------------------------------------


def validate_schedule(expr: str) -> str:
    """Normalisierter Cron-Ausdruck (5 Felder) oder ValueError mit deutscher Meldung."""
    expr = " ".join(expr.split())
    if len(expr.split()) != 5 or not croniter.is_valid(expr):
        raise ValueError(INVALID_SCHEDULE)
    return expr


def next_run(expr: str, after: datetime) -> datetime:
    """Nächster Zeitpunkt (UTC) strikt nach `after`, ausgewertet in Europe/Berlin."""
    return croniter(expr, after.astimezone(TZ)).get_next(datetime).astimezone(UTC)


def is_due(expr: str, last_checked: datetime | None, now: datetime) -> bool:
    """Fällig, wenn seit der letzten Prüfung ein Cron-Zeitpunkt erreicht wurde (verpasste: höchstens ein Lauf)."""
    return last_checked is not None and next_run(expr, last_checked) <= now


def next_run_at(wf: Workflow, now: datetime | None = None) -> datetime | None:
    return next_run(wf.schedule, now or datetime.now(UTC)) if wf.enabled else None


# --- Läufe -----------------------------------------------------------------------------------------------------


async def active_run(session: AsyncSession, workflow_id: uuid.UUID) -> WorkflowRun | None:
    return await session.scalar(select(WorkflowRun).where(
        WorkflowRun.workflow_id == workflow_id, WorkflowRun.status.in_(ACTIVE),
        WorkflowRun.started_at > datetime.now(UTC) - STALE_AFTER).limit(1))


async def last_runs(session: AsyncSession, workflow_ids: list[uuid.UUID]) -> dict[uuid.UUID, WorkflowRun]:
    rows = await session.scalars(select(WorkflowRun).ext(distinct_on(WorkflowRun.workflow_id))
                                 .where(WorkflowRun.workflow_id.in_(workflow_ids))
                                 .order_by(WorkflowRun.workflow_id, WorkflowRun.started_at.desc()))
    return {r.workflow_id: r for r in rows}


async def start_run(session: AsyncSession, wf: Workflow, trigger: str, enqueue: Enqueue) -> WorkflowRun:
    """Lauf anlegen (queued) und Job einreihen. Wirft Busy bzw. EnqueueFailed (Lauf dann mit Status error)."""
    if await active_run(session, wf.id):
        raise Busy(wf.name)
    run = WorkflowRun(workflow_id=wf.id, trigger=trigger, status="queued")
    session.add(run)
    await session.commit()
    try:
        queued = await enqueue(wf.id, run.id)
    except Exception as exc:  # noqa: BLE001 – Redis-/Verbindungsfehler
        log.warning("Einreihen fehlgeschlagen: %s", exc)
        await _finish(session, run, "error", error=ENQUEUE_FAILED)
        raise EnqueueFailed(ENQUEUE_FAILED) from None
    if not queued:  # Job mit dieser ID steht noch in der Warteschlange
        await _finish(session, run, "error", error="Workflow ist bereits eingereiht.")
        raise Busy(wf.name)
    return run


async def _finish(session: AsyncSession, run: WorkflowRun, status: str, *, summary: str | None = None,
                  error: str | None = None) -> None:
    run.status, run.summary, run.error, run.finished_at = status, summary, error, datetime.now(UTC)
    await session.commit()


async def _since(session: AsyncSession, workflow_id: uuid.UUID, now: datetime) -> datetime:
    """started_at des letzten erfolgreichen Laufs, beim ersten Lauf die letzten 24 h."""
    last = await session.scalar(select(WorkflowRun.started_at).where(
        WorkflowRun.workflow_id == workflow_id, WorkflowRun.status == "ok")
        .order_by(WorkflowRun.started_at.desc()).limit(1))
    return last or now - FIRST_RUN_WINDOW


async def execute_run(session: AsyncSession, run_id: uuid.UUID) -> dict:
    """Führt einen eingereihten Lauf aus (im Worker). Fehler landen im Lauf, nicht als Exception."""
    run = await session.get(WorkflowRun, run_id)
    if run is None:
        return {"status": "gelöscht"}  # Workflow inzwischen entfernt (Läufe per CASCADE)
    if run.status != "queued":
        return {"status": run.status}
    wf = await session.get(Workflow, run.workflow_id)
    now = datetime.now(UTC)
    since = await _since(session, wf.id, now)
    run.status, run.started_at = "running", now
    await session.commit()
    wf_id, wf_name, kind_name = wf.id, wf.name, wf.kind
    try:
        kind = KINDS[kind_name]
        params = kind.params.model_validate(wf.params)
        result = await kind.run(RunContext(session, wf, params, since, now))
    except Exception as exc:
        log.exception("Workflow %s fehlgeschlagen", wf_name)
        await session.rollback()
        await session.refresh(run)
        message = str(exc) or type(exc).__name__
        await _finish(session, run, "error", error=message[:2000])
        return {"status": "error", "error": message}
    ids = []
    for n in result.notifications:
        ids.append(uuid.uuid4())  # vorab, damit der Worker die Zustellung (ADR-0010) einreihen kann
        session.add(Notification(id=ids[-1], title=n.title[:200], body=n.body, level=n.level, workflow_id=wf_id,
                                 approval_id=n.approval_id))
    await _finish(session, run, "ok", summary=result.summary or NO_NEWS)
    return {"status": "ok", "summary": run.summary, "notifications": len(ids),
            "notification_ids": [str(i) for i in ids]}


async def tick(session: AsyncSession, enqueue: Enqueue, now: datetime | None = None) -> int:
    """Scheduler (jede Minute): verwaiste Läufe abschließen, fällige Workflows einreihen. Gibt Anzahl zurück."""
    now = now or datetime.now(UTC)
    await session.execute(update(WorkflowRun).where(
        WorkflowRun.status.in_(ACTIVE), WorkflowRun.started_at <= now - STALE_AFTER).values(
        status="error", finished_at=now, error="Abgebrochen (Worker neu gestartet oder Zeitüberschreitung)."))
    due = []
    for wf in await session.scalars(select(Workflow).where(Workflow.enabled)):
        try:
            if is_due(wf.schedule, wf.last_checked_at, now):
                due.append(wf)
        except (ValueError, KeyError) as exc:
            log.warning("Ungültiger Zeitplan bei %s: %s", wf.name, exc)
        wf.last_checked_at = now
    await session.commit()
    queued = 0
    for wf in due:
        try:
            await start_run(session, wf, "schedule", enqueue)
            queued += 1
        except Busy:
            log.info("Workflow %s läuft noch – Zeitpunkt übersprungen", wf.name)
        except EnqueueFailed:
            pass
    return queued


# --- Suche per Name (Chat) -------------------------------------------------------------------------------------


async def find_workflow(session: AsyncSession, name: str) -> Workflow | str:
    """Workflow per Name (case-insensitive, Teilstring, ähnlich). Sonst deutsche Meldung mit vorhandenen Namen."""
    items = list(await session.scalars(select(Workflow).order_by(Workflow.name)))
    wanted = name.strip().lower()
    for match in (
        [w for w in items if w.name.lower() == wanted],
        [w for w in items if wanted and (wanted in w.name.lower() or w.name.lower() in wanted)],
        [w for w in items if w.name.lower() in difflib.get_close_matches(
            wanted, [x.name.lower() for x in items], n=1, cutoff=0.6)],
    ):
        if len(match) == 1:
            return match[0]
        if len(match) > 1:
            return f"Mehrere Workflows passen zu „{name}“: {', '.join(w.name for w in match)}. Bitte genauer angeben."
    return f"Workflow „{name}“ nicht gefunden. Vorhandene Workflows: {', '.join(w.name for w in items) or 'keine'}."

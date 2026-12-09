"""Workflow-Arten (ADR-0008): feste Python-Funktionen mit validierten Parametern.

Jede Art liefert eine Zusammenfassung für den Lauf und 0..n Benachrichtigungen. Ohne Neuigkeiten: keine
Benachrichtigung, Zusammenfassung „Keine Neuigkeiten“. Texte werden aus Daten formatiert; nur Projektbericht und
Aufgabenerkennung nutzen das Chat-Modell (llm).
"""
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import tools as gateway  # call_tool erst zur Laufzeit (zirkulärer Import über app.tools.automation)
from app.integrations.nextcloud import caldav_client as cal
from app.integrations.nextcloud import get_nextcloud_auth
from app.integrations.nextcloud.caldav_client import CalendarEvent, Task, day_start
from app.models import Conversation, DataSource, Document, Message, Project, ProjectSnapshot, Workflow
from app.services import projects
from app.services.automation import llm
from app.services.projects import git, mirror
from app.tools.nextcloud import fmt_date, fmt_span, fmt_when, is_overdue
from app.tools.projects import _status_text

log = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Berlin")
NO_NEWS = "Keine Neuigkeiten"
MAX_LINES = 30
MAX_CONVERSATION_CHARS = 12_000


# --- Rahmen ----------------------------------------------------------------------------------------------------


@dataclass
class Note:
    title: str
    body: str
    level: str = "info"  # info | warning
    approval_id: uuid.UUID | None = None


@dataclass
class Result:
    summary: str = NO_NEWS
    notifications: list[Note] = field(default_factory=list)


@dataclass
class RunContext:
    session: AsyncSession
    workflow: Workflow
    params: Any
    since: datetime  # UTC: Start des letzten erfolgreichen Laufs bzw. vor 24 h
    now: datetime  # UTC

    @property
    def actor(self) -> str:
        return (gateway.AUTOMATION_ACTOR + self.workflow.name)[:100]


class Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoParams(Params):
    pass


class ProjectParams(Params):
    project_ids: list[uuid.UUID] = Field(default=[], description="Projekte; leer = alle")


class SourceParams(Params):
    source_ids: list[uuid.UUID] = Field(default=[], description="Wissensquellen; leer = alle")


class DependencyParams(ProjectParams):
    only_major: bool = Field(default=False, description="Nur neue Major-Versionen melden")


class ReminderParams(Params):
    include_due_today: bool = Field(default=True, description="Auch heute fällige Aufgaben (nicht nur überfällige)")


@dataclass(frozen=True)
class Kind:
    kind: str
    label: str
    description: str
    default_schedule: str
    params: type[Params]
    run: Callable[[RunContext], Awaitable[Result]]


def _more(lines: list[str], total: int) -> list[str]:
    return lines + ([f"- … und {total - len(lines)} weitere"] if total > len(lines) else [])


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


# --- Kalender und Aufgaben -------------------------------------------------------------------------------------


def _event_line(e: CalendarEvent) -> str:
    return f"- {fmt_span(e.start, e.end)}: **{e.title}**" + (f" ({e.location})" if e.location else "")


def _task_line(t: Task, now: datetime) -> str:
    text = f"- {t.title}"
    if t.due is not None:
        text += f" – fällig {fmt_when(t.due)}"
    return text + (" – **überfällig**" if is_overdue(t, now) else "")


async def _daily_agenda(c: RunContext) -> Result:
    now = c.now.astimezone(TZ)
    today = now.date()
    end = day_start(today + timedelta(days=1))
    auth = await get_nextcloud_auth(c.session)
    events = await cal.get_events(auth, day_start(today), end)
    tasks = await cal.list_tasks(auth, "open", end)  # heute fällig oder überfällig
    if not events and not tasks:
        return Result()
    overdue = sum(1 for t in tasks if is_overdue(t, now))
    body = ["**Termine**", *([_event_line(e) for e in events] or ["- keine"]), "",
            "**Fällige und überfällige Aufgaben**", *([_task_line(t, now) for t in tasks] or ["- keine"])]
    summary = f"{_plural(len(events), 'Termin', 'Termine')}, {_plural(len(tasks), 'Aufgabe', 'Aufgaben')}"
    return Result(summary, [Note(f"Heute: {fmt_date(today)}", "\n".join(body), "warning" if overdue else "info")])


async def _open_tasks_reminder(c: RunContext) -> Result:
    now = c.now.astimezone(TZ)
    auth = await get_nextcloud_auth(c.session)
    tasks = await cal.list_tasks(auth, "open", day_start(now.date() + timedelta(days=1)))
    overdue = [t for t in tasks if is_overdue(t, now)]
    today = [t for t in tasks if not is_overdue(t, now)] if c.params.include_due_today else []
    if not overdue and not today:
        return Result()
    body = []
    if overdue:
        body += ["**Überfällig**", *[_task_line(t, now) for t in overdue]]
    if today:
        body += ([""] if body else []) + ["**Heute fällig**", *[_task_line(t, now) for t in today]]
    summary = f"{len(overdue)} überfällig, {len(today)} heute fällig"
    return Result(summary, [Note("Offene Aufgaben", "\n".join(body), "warning" if overdue else "info")])


# --- Projekte --------------------------------------------------------------------------------------------------


async def _projects(c: RunContext) -> list[Project]:
    q = select(Project).order_by(Project.name)
    if c.params.project_ids:
        q = q.where(Project.id.in_(c.params.project_ids))
    return list(await c.session.scalars(q))


def _repo(p: Project) -> git.Repo | None:
    if p.local_path:
        return git.Repo(path=p.local_path)
    if (mirror.mirror_path(p.id) / "HEAD").is_file():
        return git.Repo(git_dir=str(mirror.mirror_path(p.id)))
    return None


async def _new_commits(p: Project, since: datetime) -> list[str]:
    """Commits aller Branches seit `since` (lokal live, Remote-only aus dem Mirror des letzten Abgleichs)."""
    repo = _repo(p)
    if repo is None:
        return []
    try:
        out = await repo.out(["log", "--branches", f"--since={since.isoformat()}", "-n", "21",
                              f"--format=%h{git.SEP}%an{git.SEP}%s"])
    except (git.GitError, OSError) as exc:
        log.warning("git log für %s fehlgeschlagen: %s", p.name, exc)
        return []
    return [line.split(git.SEP) for line in out.splitlines() if line.count(git.SEP) == 2]


async def _git_watch(c: RunContext) -> Result:
    items = await _projects(c)
    latest = await projects.latest_snapshots(c.session, [p.id for p in items])
    blocks, red, counts = [], False, {"commits": 0, "items": 0, "ci": 0}
    for p in items:
        lines = []
        commits = await _new_commits(p, c.since)
        if commits:
            counts["commits"] += len(commits)
            lines.append(f"Neue Commits: {len(commits) if len(commits) <= 20 else 'über 20'}")
            lines += [f"- `{sha}` {msg} ({author})" for sha, author, msg in commits[:10]]
        s = latest.get(p.id)
        remote = (s.data.get("remote") or {}) if s else {}
        new_items = [i for i in remote.get("items") or [] if datetime.fromisoformat(i["created_at"]) > c.since]
        if new_items:
            counts["items"] += len(new_items)
            lines.append("Neue Issues/Pull Requests:")
            lines += [f"- {'PR' if i['kind'] == 'pr' else 'Issue'} #{i['number']}: {i['title']}" for i in new_items[:10]]
        ci = remote.get("ci") or {}
        if ci.get("state") == "failure" and s.created_at > c.since:
            before = await c.session.scalar(
                select(ProjectSnapshot).where(ProjectSnapshot.project_id == p.id, ProjectSnapshot.created_at <= c.since)
                .order_by(ProjectSnapshot.created_at.desc()).limit(1))
            if before is None or ((before.data.get("remote") or {}).get("ci") or {}).get("state") != "failure":
                red, counts["ci"] = True, counts["ci"] + 1
                lines.append(f"**CI fehlgeschlagen** ({ci.get('ref')})" + (
                    f": {', '.join(ci['details'][:5])}" if ci.get("details") else ""))
        if lines:
            blocks.append(f"### {p.name}\n" + "\n".join(lines))
    if not blocks:
        return Result()
    summary = f"{counts['commits']} Commits, {counts['items']} neue Issues/PRs, {counts['ci']} rote CI"
    return Result(summary, [Note("Neues in den Projekten", "\n\n".join(blocks), "warning" if red else "info")])


async def _outdated_dependencies(c: RunContext) -> Result:
    items = await _projects(c)
    latest = await projects.latest_snapshots(c.session, [p.id for p in items])
    blocks, total, majors = [], 0, 0
    for p in items:
        s = latest.get(p.id)
        outdated = ((s.data.get("dependencies") or {}).get("outdated") or []) if s else []
        if c.params.only_major:
            outdated = [x for x in outdated if x["severity"] == "major"]
        if not outdated:
            continue
        total += len(outdated)
        majors += sum(1 for x in outdated if x["severity"] == "major")
        outdated = sorted(outdated, key=lambda x: ("major", "minor", "patch").index(x["severity"]))
        lines = [f"- **{x['name']}** {x['current']} → {x['latest']} (**Major**)" if x["severity"] == "major"
                 else f"- {x['name']} {x['current']} → {x['latest']} ({x['severity'].capitalize()})"
                 for x in outdated[:MAX_LINES]]
        blocks.append(f"### {p.name}\n" + "\n".join(_more(lines, len(outdated))))
    if not blocks:
        return Result()
    summary = f"{total} veraltete Abhängigkeiten, davon {majors} Major"
    return Result(summary, [Note("Veraltete Abhängigkeiten", "\n\n".join(blocks), "warning" if majors else "info")])


async def _weekly_project_report(c: RunContext) -> Result:
    items = await _projects(c)
    latest = await projects.latest_snapshots(c.session, [p.id for p in items])
    parts = [_status_text(p, latest[p.id]) for p in items if p.id in latest]
    if not parts:
        return Result()
    data = "\n\n".join(parts)
    try:
        body = await llm.project_report(data)
        summary = f"Bericht für {_plural(len(parts), 'Projekt', 'Projekte')}"
    except Exception as exc:  # noqa: BLE001 – Ollama nicht erreichbar: Rohdaten statt Zusammenfassung
        log.warning("Projektbericht ohne LLM: %s", exc)
        body = "_KI-Zusammenfassung nicht verfügbar – hier die Daten:_\n\n" + "\n\n".join(
            "\n".join(f"- {line}" if i else f"### {line.removeprefix('Projekt ')}" for i, line in
                      enumerate(part.splitlines())) for part in parts)
        summary = f"Bericht für {_plural(len(parts), 'Projekt', 'Projekte')} (ohne KI-Zusammenfassung)"
    return Result(summary, [Note("Wöchentlicher Projektbericht", body)])


# --- Dokumente -------------------------------------------------------------------------------------------------


async def _new_documents(c: RunContext) -> Result:
    q = (select(Document, DataSource.name).join(DataSource, Document.source_id == DataSource.id)
         .where(Document.indexed_at > c.since, Document.error.is_(None)).order_by(DataSource.name, Document.path))
    if c.params.source_ids:
        q = q.where(Document.source_id.in_(c.params.source_ids))
    rows = (await c.session.execute(q)).all()
    if not rows:
        return Result()
    lines = [f"- **{d.title}** ({source}: {d.path})" for d, source in rows[:MAX_LINES]]
    n = _plural(len(rows), "neues oder geändertes Dokument", "neue oder geänderte Dokumente")
    return Result(f"{n} indexiert", [Note(f"{n}", "\n".join(_more(lines, len(rows))))])


# --- Aufgaben aus Gesprächen -----------------------------------------------------------------------------------


async def _conversation_text(c: RunContext) -> str:
    rows = (await c.session.execute(
        select(Message, Conversation.title).join(Conversation, Message.conversation_id == Conversation.id)
        .where(Message.created_at > c.since, Message.role.in_(("user", "assistant")))
        .order_by(Message.conversation_id, Message.created_at))).all()
    blocks: dict[uuid.UUID, list[str]] = {}
    for m, title in rows:
        lines = blocks.setdefault(m.conversation_id, [f"## Gespräch „{title}“"])
        lines.append(f"{'Benutzer' if m.role == 'user' else 'Hermann'}: {m.content[:2000]}")
    text = "\n\n".join("\n".join(lines) for lines in blocks.values())
    return text[-MAX_CONVERSATION_CHARS:]  # shortcut: nur die neuesten ~12k Zeichen, reicht für einen Tag Chat


async def _tasks_from_conversations(c: RunContext) -> Result:
    text = await _conversation_text(c)
    if not text:
        return Result()
    suggestions = await llm.extract_tasks(text, c.now.astimezone(TZ).date())  # Fehler → Lauf mit Status error
    notes, created, failed = [], [], []
    for s in suggestions:
        try:
            outcome = await gateway.call_tool(c.session, "create_task", s.model_dump(exclude_none=True, mode="json"),
                                              actor=c.actor, conversation_id=None)
        except ValidationError as exc:
            log.warning("Aufgabenvorschlag verworfen: %s", exc)
            continue
        if outcome.approval is not None:
            notes.append(Note("Aufgabe aus Gespräch – Freigabe nötig", outcome.approval.summary,
                              approval_id=outcome.approval.id))
        elif outcome.result.startswith("Fehler"):
            failed.append(f"- {s.title}: {outcome.result}")
        else:
            created.append(f"- {outcome.result}")
    if created:
        notes.append(Note("Aufgaben aus Gesprächen angelegt", "\n".join(created)))
    if failed:
        notes.append(Note("Aufgaben konnten nicht angelegt werden", "\n".join(failed), "warning"))
    if not suggestions:
        return Result("Keine Aufgaben erkannt")
    summary = (f"{_plural(len(suggestions), 'Aufgabe', 'Aufgaben')} erkannt: {len(created)} angelegt, "
               f"{sum(1 for n in notes if n.approval_id)} zur Freigabe, {len(failed)} fehlgeschlagen")
    return Result(summary, notes)


# --- Katalog ---------------------------------------------------------------------------------------------------


KINDS: dict[str, Kind] = {k.kind: k for k in [
    Kind("daily_agenda", "Tägliche Kalenderübersicht",
         "Termine sowie heute fällige und überfällige Aufgaben aus Nextcloud.", "0 7 * * *", NoParams, _daily_agenda),
    Kind("weekly_project_report", "Wöchentlicher Projektbericht",
         "Bericht je Projekt (Commits, Issues/PRs, CI, Abhängigkeiten) mit KI-Zusammenfassung.", "0 8 * * 1",
         ProjectParams, _weekly_project_report),
    Kind("git_watch", "Git-Überwachung",
         "Meldet neue Commits, fehlgeschlagene CI sowie neue Issues und Pull Requests seit dem letzten Lauf.",
         "0 * * * *", ProjectParams, _git_watch),
    Kind("new_documents", "Neue Dokumente",
         "Meldet Dokumente, die seit dem letzten Lauf neu oder geändert indexiert wurden.", "0 18 * * *",
         SourceParams, _new_documents),
    Kind("outdated_dependencies", "Veraltete Abhängigkeiten",
         "Meldet veraltete Abhängigkeiten der Projekte; neue Major-Versionen werden hervorgehoben.", "0 9 * * 1",
         DependencyParams, _outdated_dependencies),
    Kind("open_tasks_reminder", "Erinnerung an offene Aufgaben",
         "Erinnert an überfällige und heute fällige Aufgaben in Nextcloud.", "0 17 * * *", ReminderParams,
         _open_tasks_reminder),
    Kind("tasks_from_conversations", "Aufgaben aus Gesprächen",
         "Erkennt Aufgaben in den Gesprächen seit dem letzten Lauf und legt sie an (mit Freigabe oder automatisch, "
         "je nach Tool-Berechtigung für create_task).", "0 20 * * *", NoParams, _tasks_from_conversations),
]}

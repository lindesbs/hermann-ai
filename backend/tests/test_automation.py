"""Automatisierung (Phase 6): Zeitplan, Scheduler, Workflow-Arten, Gateway-Berechtigungen, API, Chat-Tools."""
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import worker
from app.integrations.nextcloud import NextcloudAuth, NextcloudError
from app.integrations.nextcloud import caldav_client as cal
from app.integrations.nextcloud.caldav_client import TZ, CalendarEvent, Task
from app.models import (
    Approval,
    AuditLog,
    Conversation,
    DataSource,
    Document,
    Message,
    Notification,
    Project,
    ProjectSnapshot,
    ToolPermission,
    Workflow,
    WorkflowRun,
)
from app.services import automation
from app.services.automation import kinds, llm
from app.services.automation.llm import TaskSuggestion
from app.tools import call_tool
from app.tools import nextcloud as nc_tools
from tests.project_fixtures import commit
from tests.project_fixtures import git as run_git

AUTH = NextcloudAuth("http://nc", "anna", "pw")


@pytest.fixture
def enqueued(monkeypatch) -> list:
    calls = []

    async def enqueue(workflow_id, run_id):
        calls.append((workflow_id, run_id))
        return True

    monkeypatch.setattr(worker, "enqueue_workflow", enqueue)
    return calls


@pytest.fixture
def nextcloud(monkeypatch) -> dict:
    """Nextcloud-Daten statt echter Instanz: data["events"], data["tasks"], data["created"]."""
    data = {"events": [], "tasks": [], "created": [], "error": None}

    async def auth(session, name=None):
        if data["error"]:
            raise NextcloudError(data["error"])
        return AUTH

    async def get_events(auth_, start, end, **kw):
        return data["events"]

    async def list_tasks(auth_, status="open", due_before=None, calendar=None):
        return data["tasks"]

    async def create_task(auth_, title, **kw):
        data["created"].append((title, kw))
        return Task(uid="neu-1", title=title, status="open", calendar="Aufgaben", due=kw.get("due"))

    monkeypatch.setattr(kinds, "get_nextcloud_auth", auth)
    monkeypatch.setattr(nc_tools, "get_nextcloud_auth", auth)
    monkeypatch.setattr(cal, "get_events", get_events)
    monkeypatch.setattr(cal, "list_tasks", list_tasks)
    monkeypatch.setattr(cal, "create_task", create_task)
    return data


async def _workflow(session, kind="daily_agenda", name=None, params=None, **kw) -> Workflow:
    wf = Workflow(kind=kind, name=name or kind, schedule=kw.pop("schedule", "0 7 * * *"), params=params or {}, **kw)
    session.add(wf)
    await session.commit()
    return wf


async def _run(session, wf: Workflow, trigger="manual") -> WorkflowRun:
    """Lauf anlegen und direkt ausführen (wie der Worker-Job)."""
    run = WorkflowRun(workflow_id=wf.id, trigger=trigger, status="queued")
    session.add(run)
    await session.commit()
    await automation.execute_run(session, run.id)
    await session.refresh(run)
    return run


async def _notifications(session) -> list[Notification]:
    return list(await session.scalars(select(Notification).order_by(Notification.created_at)))


# --- Zeitplan --------------------------------------------------------------------------------------------------


def test_validate_schedule():
    assert automation.validate_schedule("  0  7 * * 1-5 ") == "0 7 * * 1-5"
    for bad in ("", "* * *", "61 * * * *", "0 0 * * * *", "jeden Tag", "@daily"):
        with pytest.raises(ValueError, match="Cron-Ausdruck"):
            automation.validate_schedule(bad)


def test_due_calculation_in_berlin_time():
    berlin = lambda *a: datetime(*a, tzinfo=TZ)
    assert automation.is_due("0 7 * * *", berlin(2026, 12, 9, 6, 59), berlin(2026, 12, 9, 7, 0, 30))
    assert not automation.is_due("0 7 * * *", berlin(2026, 12, 9, 7, 0, 30), berlin(2026, 12, 9, 7, 1, 30))
    assert not automation.is_due("0 7 * * *", None, berlin(2026, 12, 9, 7, 0, 30))  # erst initialisieren
    # verpasste Zeitpunkte (Worker aus): genau ein Lauf
    assert automation.is_due("0 7 * * *", berlin(2026, 12, 1, 8, 0), berlin(2026, 12, 9, 12, 0))
    # 07:00 Ortszeit = 06:00 UTC im Winter, 05:00 UTC im Sommer
    assert automation.next_run("0 7 * * *", berlin(2026, 12, 9, 8, 0)) == datetime(2026, 12, 10, 6, 0, tzinfo=UTC)
    assert automation.next_run("0 7 * * *", berlin(2026, 7, 9, 8, 0)) == datetime(2026, 7, 10, 5, 0, tzinfo=UTC)


async def test_tick_enqueues_due_once(session):
    now = datetime.now(UTC)
    due = await _workflow(session, name="fällig", schedule="* * * * *", enabled=True,
                          last_checked_at=now - timedelta(minutes=2))
    await _workflow(session, name="aus", schedule="* * * * *", enabled=False, last_checked_at=now - timedelta(hours=1))
    fresh = await _workflow(session, name="neu", schedule="* * * * *", enabled=True)  # last_checked_at None
    calls = []

    async def enqueue(workflow_id, run_id):
        calls.append(workflow_id)
        return True

    assert await automation.tick(session, enqueue, now) == 1
    assert calls == [due.id]
    run = (await session.scalars(select(WorkflowRun))).one()
    assert (run.workflow_id, run.trigger, run.status) == (due.id, "schedule", "queued")
    await session.refresh(fresh)
    assert fresh.last_checked_at == now
    # nächste Minute: beide fällig, aber „fällig“ läuft noch → nur „neu“
    assert await automation.tick(session, enqueue, now + timedelta(minutes=1)) == 1
    assert calls == [due.id, fresh.id]


async def test_tick_closes_stale_runs(session):
    wf = await _workflow(session)
    session.add(WorkflowRun(workflow_id=wf.id, trigger="schedule", status="running",
                            started_at=datetime.now(UTC) - timedelta(hours=3)))
    await session.commit()

    async def enqueue(*a):
        return True

    await automation.tick(session, enqueue)
    run = (await session.scalars(select(WorkflowRun))).one()
    await session.refresh(run)
    assert run.status == "error" and "Abgebrochen" in run.error


# --- Workflow-Arten --------------------------------------------------------------------------------------------


async def test_daily_agenda(session, nextcloud):
    wf = await _workflow(session)
    run = await _run(session, wf)
    assert (run.status, run.summary) == ("ok", "Keine Neuigkeiten")
    assert await _notifications(session) == []

    today = datetime.now(TZ).date()
    nextcloud["events"] = [CalendarEvent(uid="e1", title="Zahnarzt", start=datetime.combine(
        today, datetime.min.time(), TZ).replace(hour=14), end=datetime.combine(
        today, datetime.min.time(), TZ).replace(hour=15), all_day=False, location="Praxis", calendar="Privat")]
    nextcloud["tasks"] = [Task(uid="t1", title="Steuer", due=today - timedelta(days=2), status="open", calendar="A")]
    run = await _run(session, wf)
    assert run.status == "ok" and run.summary == "1 Termin, 1 Aufgabe"
    [n] = await _notifications(session)
    assert n.title.startswith("Heute:") and n.level == "warning" and n.workflow_id == wf.id
    assert "**Zahnarzt** (Praxis)" in n.body and "Steuer" in n.body and "**überfällig**" in n.body


async def test_daily_agenda_nextcloud_error(session, nextcloud):
    nextcloud["error"] = "Nextcloud ist nicht erreichbar."
    run = await _run(session, await _workflow(session))
    assert run.status == "error" and run.error == "Nextcloud ist nicht erreichbar." and run.finished_at
    assert await _notifications(session) == []


async def test_open_tasks_reminder(session, nextcloud):
    today = datetime.now(TZ).date()
    nextcloud["tasks"] = [Task(uid="t1", title="Heute", due=today, status="open", calendar="A")]
    wf = await _workflow(session, "open_tasks_reminder", params={"include_due_today": False})
    run = await _run(session, wf)
    assert run.summary == "Keine Neuigkeiten" and await _notifications(session) == []
    wf.params = {"include_due_today": True}
    await session.commit()
    run = await _run(session, wf)
    assert run.summary == "0 überfällig, 1 heute fällig"
    [n] = await _notifications(session)
    assert n.level == "info" and "**Heute fällig**" in n.body


async def test_new_documents_since_last_run(session):
    source = DataSource(name="Docs", kind="local", path="/tmp/x")
    other = DataSource(name="Andere", kind="local", path="/tmp/y")
    session.add_all([source, other])
    await session.flush()
    old = datetime.now(UTC) - timedelta(days=3)
    session.add_all([
        Document(source_id=source.id, path="alt.md", title="Alt", size=1, indexed_at=old),
        Document(source_id=other.id, path="neu.md", title="Fremd", size=1, indexed_at=datetime.now(UTC)),
    ])
    await session.commit()
    wf = await _workflow(session, "new_documents", params={"source_ids": [str(source.id)]})
    assert (await _run(session, wf)).summary == "Keine Neuigkeiten"

    session.add(Document(source_id=source.id, path="neu.md", title="Neu", size=1, indexed_at=datetime.now(UTC)))
    await session.commit()
    run = await _run(session, wf)
    assert run.summary == "1 neues oder geändertes Dokument indexiert"
    [n] = await _notifications(session)
    assert "**Neu** (Docs: neu.md)" in n.body and "Fremd" not in n.body


async def _project(session, name="shop", local_path=None, data=None, created_at=None) -> Project:
    p = Project(name=name, local_path=local_path)
    session.add(p)
    await session.flush()
    if data is not None:
        s = ProjectSnapshot(project_id=p.id, data=data, summary="Kurz")
        if created_at:
            s.created_at = created_at
        session.add(s)
    await session.commit()
    return p


DEPS = {"dependencies": {"outdated": [
    {"ecosystem": "pypi", "name": "httpx", "current": "0.27", "latest": "0.28", "severity": "minor"},
    {"ecosystem": "composer", "name": "symfony/console", "current": "6.4", "latest": "7.1", "severity": "major"},
], "checked_at": "2026-12-01T00:00:00+00:00", "error": None}}


async def test_outdated_dependencies(session):
    await _project(session, "ohne", data={"dependencies": {"outdated": [], "checked_at": None}})
    wf = await _workflow(session, "outdated_dependencies", params={"project_ids": [], "only_major": False})
    assert (await _run(session, wf)).summary == "Keine Neuigkeiten"

    await _project(session, "shop", data=DEPS)
    run = await _run(session, wf)
    assert run.summary == "2 veraltete Abhängigkeiten, davon 1 Major"
    [n] = await _notifications(session)
    assert n.level == "warning" and "### shop" in n.body and "ohne" not in n.body
    assert n.body.index("**symfony/console** 6.4 → 7.1 (**Major**)") < n.body.index("httpx 0.27 → 0.28 (Minor)")

    wf.params = {"project_ids": [], "only_major": True}
    await session.commit()
    assert (await _run(session, wf)).summary == "1 veraltete Abhängigkeiten, davon 1 Major"


async def test_git_watch(session, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q", "-b", "main")
    commit(repo, {"a.txt": "1"}, "Alter Commit", date=datetime.now(UTC) - timedelta(days=5))
    since = datetime.now(UTC) - timedelta(hours=1)
    p = await _project(session, "shop", local_path=str(repo), data={
        "remote": {"items": [], "ci": {"state": "success", "ref": "main"}}}, created_at=since - timedelta(hours=2))
    wf = await _workflow(session, "git_watch", params={"project_ids": [str(p.id)]})
    session.add(WorkflowRun(workflow_id=wf.id, trigger="schedule", status="ok", started_at=since))
    await session.commit()
    assert (await _run(session, wf)).summary == "Keine Neuigkeiten"

    commit(repo, {"b.txt": "2"}, "Neues Feature")
    new = datetime.now(UTC).isoformat()
    session.add(ProjectSnapshot(project_id=p.id, summary="x", data={"remote": {
        "items": [{"kind": "pr", "number": 7, "title": "Fix Login", "created_at": new},
                  {"kind": "issue", "number": 3, "title": "Uralt", "created_at": "2020-01-01T00:00:00Z"}],
        "ci": {"state": "failure", "ref": "main", "details": ["test: failure"]}}}))
    await session.commit()
    run = await _run(session, wf)
    assert run.summary == "1 Commits, 1 neue Issues/PRs, 1 rote CI"
    [n] = await _notifications(session)
    assert n.level == "warning" and "Neues Feature" in n.body and "PR #7: Fix Login" in n.body
    assert "Uralt" not in n.body and "Alter Commit" not in n.body and "**CI fehlgeschlagen** (main)" in n.body


async def test_weekly_project_report_llm_and_fallback(session, monkeypatch):
    wf = await _workflow(session, "weekly_project_report", params={"project_ids": []})
    assert (await _run(session, wf)).summary == "Keine Neuigkeiten"
    await _project(session, "shop", data={"git": {"head_commit": None, "commits_30d": 4,
                                                  "last_commit_at": "2026-12-01T00:00:00+00:00"}, **DEPS})
    seen = {}

    async def report(data):
        seen["data"] = data
        return "### shop\n- alles gut"

    monkeypatch.setattr(llm, "project_report", report)
    run = await _run(session, wf)
    assert run.summary == "Bericht für 1 Projekt" and "Commits in 30 Tagen: 4" in seen["data"]
    assert (await _notifications(session))[-1].body == "### shop\n- alles gut"

    async def down(data):
        raise ConnectionError("Ollama aus")

    monkeypatch.setattr(llm, "project_report", down)
    run = await _run(session, wf)
    assert run.status == "ok" and run.summary.endswith("(ohne KI-Zusammenfassung)")
    body = (await _notifications(session))[-1].body
    assert "KI-Zusammenfassung nicht verfügbar" in body and "### shop" in body and "Commits in 30 Tagen: 4" in body


async def _conversation(session, text="Ich muss bis Freitag die Steuererklärung abgeben."):
    conv = Conversation(title="Steuer")
    session.add(conv)
    await session.flush()
    session.add(Message(conversation_id=conv.id, role="user", content=text))
    await session.commit()
    return conv


async def test_tasks_from_conversations_with_approval(session, nextcloud, monkeypatch):
    wf = await _workflow(session, "tasks_from_conversations", name="Aufgaben aus Gesprächen")
    seen = {}

    async def extract(text, today):
        seen["text"] = text
        return [TaskSuggestion(title="Steuererklärung abgeben", due=date(2026, 12, 11))]

    monkeypatch.setattr(llm, "extract_tasks", extract)
    assert (await _run(session, wf)).summary == "Keine Neuigkeiten"  # keine Gespräche → kein LLM-Aufruf
    assert seen == {}

    await _conversation(session)
    run = await _run(session, wf)
    assert run.summary == "1 Aufgabe erkannt: 0 angelegt, 1 zur Freigabe, 0 fehlgeschlagen"
    assert "Benutzer: Ich muss bis Freitag" in seen["text"]
    approval = (await session.scalars(select(Approval))).one()
    assert (approval.tool, approval.status, approval.conversation_id) == ("create_task", "pending", None)
    [n] = await _notifications(session)
    assert n.approval_id == approval.id and "Steuererklärung abgeben" in n.body
    assert nextcloud["created"] == []
    log = (await session.scalars(select(AuditLog))).one()
    assert (log.action, log.actor) == ("approval.request", "automation:Aufgaben aus Gesprächen")


async def test_tasks_from_conversations_auto(auth, session, nextcloud, monkeypatch):
    assert (await auth.put("/tool-permissions/create_task", json={"mode": "auto"})).status_code == 200
    await _conversation(session)
    wf = await _workflow(session, "tasks_from_conversations", name="Aufgaben")

    async def extract(text, today):
        return [TaskSuggestion(title="Steuer", due=date(2026, 12, 11)), TaskSuggestion(title="Müll")]

    monkeypatch.setattr(llm, "extract_tasks", extract)
    run = await _run(session, wf)
    assert run.summary == "2 Aufgaben erkannt: 2 angelegt, 0 zur Freigabe, 0 fehlgeschlagen"
    assert [t for t, _ in nextcloud["created"]] == ["Steuer", "Müll"]
    assert await session.scalar(select(func.count()).select_from(Approval)) == 0
    [n] = await _notifications(session)
    assert n.title == "Aufgaben aus Gesprächen angelegt" and "Steuer" in n.body and n.approval_id is None
    logs = (await session.execute(select(AuditLog.action, AuditLog.actor, AuditLog.status))).all()
    assert {tuple(x) for x in logs} == {("tool.execute", "automation:Aufgaben", "executed")}


async def test_tasks_from_conversations_llm_down(session, nextcloud, monkeypatch):
    await _conversation(session)

    async def down(text, today):
        raise ConnectionError("Verbindung abgelehnt")

    monkeypatch.setattr(llm, "extract_tasks", down)
    run = await _run(session, await _workflow(session, "tasks_from_conversations"))
    assert run.status == "error" and "Verbindung abgelehnt" in run.error


# --- Gateway: auto nur für Workflows ---------------------------------------------------------------------------


async def test_auto_permission_only_for_automation_without_conversation(session, nextcloud):
    args = {"title": "Test"}
    outcome = await call_tool(session, "create_task", args, actor="automation:x", conversation_id=None)
    assert outcome.approval is not None  # Standard: Freigabe

    session.add(ToolPermission(tool="create_task", mode="auto"))
    await session.commit()
    conv = Conversation(title="Chat")
    session.add(conv)
    await session.commit()
    for actor, conv_id in (("test", conv.id), ("test", None), ("automation:x", conv.id)):
        outcome = await call_tool(session, "create_task", args, actor=actor, conversation_id=conv_id)
        assert outcome.approval is not None, (actor, conv_id)
    assert nextcloud["created"] == []

    outcome = await call_tool(session, "create_task", args, actor="automation:x", conversation_id=None)
    assert outcome.approval is None and outcome.result.startswith("Aufgabe angelegt")
    assert len(nextcloud["created"]) == 1


# --- API -------------------------------------------------------------------------------------------------------


async def test_workflow_kinds(auth):
    r = await auth.get("/workflow-kinds")
    assert r.status_code == 200
    kinds_ = {k["kind"]: k for k in r.json()}
    assert set(kinds_) == {"daily_agenda", "weekly_project_report", "git_watch", "new_documents",
                           "outdated_dependencies", "open_tasks_reminder", "tasks_from_conversations"}
    dep = kinds_["outdated_dependencies"]
    assert dep["default_schedule"] == "0 9 * * 1" and dep["label"] == "Veraltete Abhängigkeiten"
    assert set(dep["params_schema"]["properties"]) == {"project_ids", "only_major"}


async def test_workflow_crud_and_validation(auth, session):
    r = await auth.post("/workflows", json={"kind": "outdated_dependencies", "name": " Abhängigkeiten "})
    assert r.status_code == 201, r.text
    wf = r.json()
    assert wf["name"] == "Abhängigkeiten" and wf["schedule"] == "0 9 * * 1" and wf["enabled"] is False
    assert wf["params"] == {"project_ids": [], "only_major": False}
    assert wf["next_run_at"] is None and wf["last_run"] is None

    for body, needle in (
        ({"kind": "gibtsnicht", "name": "x"}, "Unbekannte Workflow-Art"),
        ({"kind": "git_watch", "name": "x", "schedule": "jede Stunde"}, "Cron-Ausdruck"),
        ({"kind": "git_watch", "name": "x", "params": {"project_ids": ["kein-uuid"]}}, "Ungültige Parameter"),
        ({"kind": "git_watch", "name": "x", "params": {"tippfehler": 1}}, "Ungültige Parameter"),
        ({"kind": "git_watch", "name": "   "}, "Name"),
    ):
        r = await auth.post("/workflows", json=body)
        assert r.status_code == 422 and needle in r.json()["detail"], (body, r.text)
    assert (await auth.post("/workflows", json={"kind": "git_watch", "name": "x" * 101})).status_code == 422

    r = await auth.patch(f"/workflows/{wf['id']}", json={"enabled": True, "schedule": "30 6 * * *",
                                                         "params": {"only_major": True}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["enabled"] and out["schedule"] == "30 6 * * *" and out["params"]["only_major"] is True
    nxt = datetime.fromisoformat(out["next_run_at"]).astimezone(TZ)
    assert (nxt.hour, nxt.minute) == (6, 30)
    assert (await auth.patch(f"/workflows/{wf['id']}", json={"schedule": "x"})).status_code == 422
    assert (await auth.patch(f"/workflows/{wf['id']}", json={"params": {"only_major": "vielleicht"}})).status_code == 422

    await auth.post("/workflows", json={"kind": "git_watch", "name": "Aaa"})
    assert [w["name"] for w in (await auth.get("/workflows")).json()] == ["Aaa", "Abhängigkeiten"]
    assert (await auth.get(f"/workflows/{wf['id']}")).json()["enabled"] is True

    session.add(WorkflowRun(workflow_id=uuid.UUID(wf["id"]), trigger="manual", status="ok"))
    await session.commit()
    assert (await auth.delete(f"/workflows/{wf['id']}")).status_code == 204
    assert (await auth.get(f"/workflows/{wf['id']}")).status_code == 404
    assert await session.scalar(select(func.count()).select_from(WorkflowRun)) == 0
    assert (await auth.delete(f"/workflows/{wf['id']}")).status_code == 404


async def test_run_endpoint(auth, session, enqueued, monkeypatch):
    wf = (await auth.post("/workflows", json={"kind": "git_watch", "name": "Git"})).json()
    r = await auth.post(f"/workflows/{wf['id']}/run")
    assert r.status_code == 202, r.text
    run = r.json()
    assert (run["status"], run["trigger"], run["finished_at"]) == ("queued", "manual", None)
    assert enqueued == [(uuid.UUID(wf["id"]), uuid.UUID(run["id"]))]
    assert (await auth.post(f"/workflows/{wf['id']}/run")).status_code == 409
    assert (await auth.get(f"/workflows/{wf['id']}")).json()["last_run"]["id"] == run["id"]

    await automation.execute_run(session, uuid.UUID(run["id"]))  # wie der Worker
    runs = (await auth.get(f"/workflows/{wf['id']}/runs", params={"limit": 5})).json()
    assert [(x["status"], x["summary"]) for x in runs] == [("ok", "Keine Neuigkeiten")]
    assert (await auth.get(f"/workflows/{wf['id']}/runs", params={"limit": 0})).status_code == 422
    assert (await auth.get(f"/workflows/{uuid.uuid4()}/runs")).status_code == 404
    assert (await auth.post(f"/workflows/{uuid.uuid4()}/run")).status_code == 404

    async def down(*a):
        raise OSError("Redis aus")

    monkeypatch.setattr(worker, "enqueue_workflow", down)
    r = await auth.post(f"/workflows/{wf['id']}/run")
    assert r.status_code == 503 and "Redis" in r.json()["detail"]
    latest = (await auth.get(f"/workflows/{wf['id']}/runs")).json()[0]
    assert latest["status"] == "error" and latest["finished_at"]


async def test_notifications_api(auth, session):
    wf = await _workflow(session)
    old = Notification(title="Alt", body="a", level="info", workflow_id=wf.id,
                       created_at=datetime.now(UTC) - timedelta(hours=1))
    new = Notification(title="Neu", body="**b**", level="warning")
    session.add_all([old, new])
    await session.commit()
    assert [n["title"] for n in (await auth.get("/notifications")).json()] == ["Neu", "Alt"]
    assert (await auth.get("/notifications/unread-count")).json() == {"count": 2}

    r = await auth.post(f"/notifications/{old.id}/read")
    assert r.status_code == 200 and r.json()["read_at"] and r.json()["workflow_id"] == str(wf.id)
    assert [n["title"] for n in (await auth.get("/notifications", params={"unread": True})).json()] == ["Neu"]
    assert (await auth.get("/notifications/unread-count")).json() == {"count": 1}
    assert (await auth.post("/notifications/read-all")).json() == {"count": 1}
    assert (await auth.get("/notifications/unread-count")).json() == {"count": 0}

    assert (await auth.delete(f"/notifications/{new.id}")).status_code == 204
    assert (await auth.post(f"/notifications/{new.id}/read")).status_code == 404
    assert (await auth.delete(f"/notifications/{new.id}")).status_code == 404
    assert [n["title"] for n in (await auth.get("/notifications", params={"limit": 1})).json()] == ["Alt"]


async def test_tool_permissions_api(auth, session):
    perms = (await auth.get("/tool-permissions")).json()
    names = [p["tool"] for p in perms]
    assert "create_task" in names and "set_workflow_enabled" in names and "list_tasks" not in names
    assert all(p["mode"] == "approval" and p["description"] for p in perms)

    r = await auth.put("/tool-permissions/create_task", json={"mode": "auto"})
    assert r.status_code == 200 and r.json()["mode"] == "auto"
    assert {p["tool"]: p["mode"] for p in (await auth.get("/tool-permissions")).json()}["create_task"] == "auto"
    assert (await auth.put("/tool-permissions/create_task", json={"mode": "approval"})).json()["mode"] == "approval"
    assert await session.scalar(select(func.count()).select_from(ToolPermission)) == 0

    assert (await auth.put("/tool-permissions/list_tasks", json={"mode": "auto"})).status_code == 404
    assert (await auth.put("/tool-permissions/gibtsnicht", json={"mode": "auto"})).status_code == 404
    assert (await auth.put("/tool-permissions/create_task", json={"mode": "immer"})).status_code == 422


async def test_routes_need_token(client):
    for path in ("/workflows", "/workflow-kinds", "/notifications", "/tool-permissions"):
        assert (await client.get(path)).status_code == 401


# --- Chat-Tools ------------------------------------------------------------------------------------------------


async def test_chat_tools(auth, session, enqueued):
    conv = Conversation(title="Chat")
    session.add(conv)
    await session.commit()
    wf = await _workflow(session, name="Tägliche Kalenderübersicht")

    async def tool(name, args=None):
        return await call_tool(session, name, args or {}, actor="test", conversation_id=conv.id)

    result = (await tool("list_workflows")).result
    assert "Tägliche Kalenderübersicht (Tägliche Kalenderübersicht): inaktiv" in result and "noch nie" in result

    assert "gestartet" in (await tool("run_workflow", {"name": "kalender"})).result
    assert enqueued and enqueued[0][0] == wf.id
    assert "bereits" in (await tool("run_workflow", {"name": "kalender"})).result
    assert "nicht gefunden" in (await tool("run_workflow", {"name": "Wetter"})).result
    assert "letzter Lauf" in (await tool("list_workflows")).result

    outcome = await tool("set_workflow_enabled", {"name": "kalender", "enabled": True})
    assert outcome.approval is not None and outcome.approval.summary == "Workflow „kalender“ aktivieren."
    await session.refresh(wf)
    assert wf.enabled is False
    r = await auth.post(f"/approvals/{outcome.approval.id}/approve")
    assert r.json()["status"] == "executed", r.text
    await session.refresh(wf)
    assert wf.enabled is True and wf.last_checked_at is not None

    assert (await tool("list_notifications")).result == "Keine ungelesenen Benachrichtigungen."
    session.add(Notification(title="Freigabe", body="Aufgabe anlegen", level="info", approval_id=outcome.approval.id))
    await session.commit()
    assert "Freigabe (wartet auf Freigabe):\nAufgabe anlegen" in (await tool("list_notifications")).result


def test_orchestrator_knows_automation_tools():
    from app.agents.orchestrator import AUTOMATION_RULES, agent

    assert "list_workflows" in AUTOMATION_RULES
    names = set(agent._function_toolset.tools)
    assert {"list_workflows", "run_workflow", "set_workflow_enabled", "list_notifications"} <= names

"""Phase 3 gegen die Nextcloud-Testinstanz (docker-compose.yml, Profil test: nextcloud-test).

Nur mit HERMANN_TEST_NC_URL/USER/PASSWORD (z. B. `set -a; . ./.env.nctest; set +a`) und erreichbarer Instanz.
Alle Objekte landen im eigenen Kalender `hermann-test` (VEVENT+VTODO), der am Ende gelöscht wird.
"""
import asyncio
import json
import os
import uuid
from datetime import date, datetime, timedelta

import caldav
import httpx
import pytest
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from sqlalchemy import select
from typer.testing import CliRunner

from app.agents.orchestrator import agent
from app.cli import app as cli
from app.core import crypto
from app.integrations.nextcloud import NextcloudAuth, NextcloudError
from app.integrations.nextcloud import caldav_client as cal
from app.integrations.nextcloud.caldav_client import TZ
from app.models import AuditLog, Connection
from app.tools import call_tool
from tests.test_chat import _tool_returned, parse_sse

URL, USER, PASSWORD = (os.environ.get(f"HERMANN_TEST_NC_{k}") for k in ("URL", "USER", "PASSWORD"))
CAL = "hermann-test"


def _reachable() -> bool:
    if not (URL and USER and PASSWORD):
        return False
    try:
        return httpx.get(f"{URL}/status.php", timeout=3).status_code == 200
    except httpx.HTTPError:
        return False


pytestmark = pytest.mark.skipif(not _reachable(), reason="Nextcloud-Testinstanz (HERMANN_TEST_NC_*) nicht verfügbar")
AUTH = NextcloudAuth(URL or "", USER or "", PASSWORD or "")


def _purge_calendar() -> None:
    """Kalender endgültig löschen (ohne Nextcloud-Papierkorb, sonst ist der Name für 30 Tage belegt)."""
    httpx.delete(AUTH.dav_url(f"calendars/{USER}/{CAL}/"), auth=(USER, PASSWORD),
                 headers={"X-NC-CalDAV-No-Trashbin": "1"}, timeout=10)


@pytest.fixture(scope="module", autouse=True)
def test_calendar():
    principal = caldav.DAVClient(url=AUTH.dav_url(), username=USER, password=PASSWORD).get_principal()
    calendar = next((c for c in principal.get_calendars() if str(c.url).rstrip("/").endswith("/" + CAL)), None)
    if calendar is None:
        _purge_calendar()  # Reste eines abgebrochenen Laufs im Papierkorb
        calendar = principal.make_calendar(name=CAL, cal_id=CAL, supported_calendar_component_set=["VEVENT", "VTODO"])
    yield calendar
    _purge_calendar()  # räumt alle Test-Termine und -Aufgaben mit auf


@pytest.fixture
async def nc(session):
    session.add(Connection(type="nextcloud", name="nc-test", base_url=URL, username=USER,
                           secret_encrypted=crypto.encrypt(PASSWORD)))
    await session.commit()


def title(label: str) -> str:
    return f"hermann-test-{label}-{uuid.uuid4().hex[:6]}"


async def test_event_create_and_read():
    t = title("termin")
    start = datetime(2031, 3, 14, 15, 0)  # naiv = Europe/Berlin
    created = await cal.create_event(AUTH, t, start, start + timedelta(minutes=45), location="Praxis", calendar=CAL)
    assert created.calendar == CAL

    events = await cal.get_events(AUTH, datetime(2031, 3, 14, tzinfo=TZ), datetime(2031, 3, 15, tzinfo=TZ))
    e = next(e for e in events if e.title == t)
    assert e.start == datetime(2031, 3, 14, 15, tzinfo=TZ) and e.end == datetime(2031, 3, 14, 15, 45, tzinfo=TZ)
    assert e.start.utcoffset() == timedelta(hours=1) and not e.all_day and e.location == "Praxis"
    assert e.uid == created.uid
    # außerhalb des Zeitraums nicht enthalten
    later = await cal.get_events(AUTH, datetime(2031, 3, 15, tzinfo=TZ), datetime(2031, 3, 16, tzinfo=TZ))
    assert t not in [x.title for x in later]


async def test_all_day_events():
    one, multi = title("ganztags"), title("urlaub")
    await cal.create_event(AUTH, one, date(2031, 7, 1), date(2031, 7, 1), calendar=CAL)
    await cal.create_event(AUTH, multi, date(2031, 7, 2), date(2031, 7, 4), calendar=CAL)
    events = {e.title: e for e in await cal.get_events(AUTH, datetime(2031, 7, 1, tzinfo=TZ),
                                                        datetime(2031, 7, 5, tzinfo=TZ))}
    assert events[one].all_day and events[one].start == events[one].end == date(2031, 7, 1)
    assert (events[multi].start, events[multi].end) == (date(2031, 7, 2), date(2031, 7, 4))
    # mittlerer Tag eines mehrtägigen Termins wird gefunden, der Folgetag nicht
    mid = await cal.get_events(AUTH, datetime(2031, 7, 3, tzinfo=TZ), datetime(2031, 7, 4, tzinfo=TZ))
    assert multi in [e.title for e in mid] and one not in [e.title for e in mid]
    after = await cal.get_events(AUTH, datetime(2031, 7, 5, tzinfo=TZ), datetime(2031, 7, 6, tzinfo=TZ))
    assert multi not in [e.title for e in after]


async def test_unknown_calendar_and_wrong_password():
    with pytest.raises(NextcloudError, match="Kalender „gibtsnicht“ nicht gefunden"):
        await cal.create_event(AUTH, "x", date(2031, 1, 1), date(2031, 1, 1), calendar="gibtsnicht")
    with pytest.raises(NextcloudError, match="Anmeldung bei Nextcloud fehlgeschlagen"):
        await cal.check(NextcloudAuth(URL, USER, "falsch"))


async def test_tasks_api_create_list_complete(auth, nc, session):
    t = title("aufgabe")
    due = (datetime.now(TZ) + timedelta(days=2)).date()
    r = await auth.post("/tasks", json={"title": t, "due": due.isoformat(), "priority": 1, "calendar": CAL,
                                        "description": "Notiz"})
    assert r.status_code == 201, r.text
    task = r.json()
    assert task["title"] == t and task["due"] == due.isoformat() and task["status"] == "open"
    assert task["priority"] == 1 and task["calendar"] == CAL and task["completed_at"] is None
    assert set(task) == {"uid", "title", "description", "due", "status", "priority", "completed_at", "calendar"}

    assert task["uid"] in [x["uid"] for x in (await auth.get("/tasks")).json()]
    r = await auth.patch(f"/tasks/{task['uid']}", json={"status": "completed", "title": t + "-erledigt"})
    assert r.status_code == 200 and r.json()["status"] == "completed" and r.json()["completed_at"]
    assert r.json()["title"] == t + "-erledigt"
    assert task["uid"] not in [x["uid"] for x in (await auth.get("/tasks")).json()]
    assert task["uid"] in [x["uid"] for x in (await auth.get("/tasks", params={"status": "completed"})).json()]

    r = await auth.patch(f"/tasks/{task['uid']}", json={"status": "open", "due": None})
    assert r.json()["status"] == "open" and r.json()["due"] is None
    assert (await auth.patch("/tasks/gibtsnicht", json={"title": "x"})).status_code == 404

    actions = (await session.scalars(select(AuditLog.action).order_by(AuditLog.created_at))).all()
    assert actions == ["task.create", "task.update", "task.update"]


async def test_overview_tool(nc, session):
    today = datetime.now(TZ).date()
    ev, overdue, later = title("heute"), title("ueberfaellig"), title("naechstewoche")
    await cal.create_event(AUTH, ev, today, today, calendar=CAL)
    await cal.create_task(AUTH, overdue, due=today - timedelta(days=3), calendar=CAL)
    await cal.create_task(AUTH, later, due=today + timedelta(days=10), calendar=CAL)

    day = (await call_tool(session, "get_overview", {"period": "day"}, actor="t", conversation_id=None)).result
    assert ev in day and f"{overdue} | fällig" in day and "ÜBERFÄLLIG" in day and later not in day
    week = (await call_tool(session, "get_overview", {"period": "week", "date": str(today + timedelta(days=5))},
                            actor="t", conversation_id=None)).result
    assert later in week and ev not in week

    listed = (await call_tool(session, "list_tasks", {"due_before": str(today)}, actor="t",
                              conversation_id=None)).result
    assert overdue in listed and later not in listed
    contacts = (await call_tool(session, "search_contacts", {"query": "hermann-test-niemand"}, actor="t",
                                conversation_id=None)).result
    assert contacts == "Keine Kontakte zu „hermann-test-niemand“ gefunden."


async def test_chat_approval_flow_creates_event(auth, nc):
    t = title("Zahnarzt")
    args = {"title": t, "start": "2031-03-21T15:00", "calendar": CAL}

    async def stream(messages, info):
        if not _tool_returned(messages):
            yield {0: DeltaToolCall("create_calendar_event", json.dumps(args), tool_call_id="c1")}
        else:
            yield "Ich habe den Termin zur Freigabe vorgelegt."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Trag Zahnarzt ein"})).text)
    approval = next(d for e, d in events if e == "approval_required")
    assert approval["summary"] == f"Termin „{t}“ am Freitag, 21.03.2031, 15:00–16:00 anlegen im Kalender „{CAL}“."
    window = (datetime(2031, 3, 21, tzinfo=TZ), datetime(2031, 3, 22, tzinfo=TZ))
    assert t not in [e.title for e in await cal.get_events(AUTH, *window)]  # vor der Freigabe nichts angelegt

    r = (await auth.post(f"/approvals/{approval['approval_id']}/approve")).json()
    assert r["status"] == "executed", r
    e = next(e for e in await cal.get_events(AUTH, *window) if e.title == t)
    assert e.start == datetime(2031, 3, 21, 15, tzinfo=TZ) and e.end == datetime(2031, 3, 21, 16, tzinfo=TZ)


async def test_task_approval_flow(auth, nc, session):
    t = title("steuer")
    outcome = await call_tool(session, "create_task", {"title": t, "due": "2031-05-31", "calendar": CAL},
                              actor="test", conversation_id=None)
    assert outcome.approval.summary == f"Aufgabe „{t}“ anlegen (fällig Samstag, 31.05.2031)."
    assert (await auth.post(f"/approvals/{outcome.approval.id}/approve")).json()["status"] == "executed"
    task = next(x for x in await cal.list_tasks(AUTH) if x.title == t)

    outcome = await call_tool(session, "update_task", {"uid": task.uid, "status": "completed"}, actor="test",
                              conversation_id=None)
    assert outcome.approval.summary == f"Aufgabe „{t}“: als erledigt markieren."
    assert (await auth.post(f"/approvals/{outcome.approval.id}/approve")).json()["status"] == "executed"
    assert next(x for x in await cal.list_tasks(AUTH, "all") if x.uid == task.uid).status == "completed"


async def test_cli_connection_test_against_instance():
    runner = CliRunner()
    r = await asyncio.to_thread(runner.invoke, cli, [
        "connection", "add", "nextcloud", "--name", "nc-cli", "--url", URL, "--user", USER, "--password-stdin",
    ], input=PASSWORD + "\n")
    assert r.exit_code == 0 and "Test fehlgeschlagen" not in r.output, r.output
    r = await asyncio.to_thread(runner.invoke, cli, ["connection", "test", "nc-cli"])
    assert r.exit_code == 0 and "funktioniert" in r.output
    assert "Status ok" in (await asyncio.to_thread(runner.invoke, cli, ["connection", "list"])).output

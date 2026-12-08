"""Phase 3 ohne Nextcloud: Verschlüsselung, CLI, Argumentprüfung, fehlende/unerreichbare Verbindung."""
import json
import stat
from datetime import date, datetime, timedelta

import pytest
from caldav.lib.error import AuthorizationError
from pydantic import ValidationError
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from sqlalchemy import select
from typer.testing import CliRunner

from app.agents.orchestrator import agent
from app.cli import app as cli
from app.core import crypto
from app.core.config import settings
from app.integrations.nextcloud import NextcloudError, get_nextcloud_auth, map_error
from app.integrations.nextcloud.caldav_client import TZ
from app.models import AuditLog, Connection
from app.tools import call_tool
from app.tools.nextcloud import CreateEventArgs, GetEventsArgs, OverviewArgs, UpdateTaskArgs, _summarize_event
from tests.test_chat import _tool_returned, parse_sse

UNREACHABLE = "http://127.0.0.1:9"  # Port 9 (discard): Verbindung wird abgelehnt


async def add_connection(session, url: str = UNREACHABLE, password: str = "geheim", name: str = "nc") -> Connection:
    conn = Connection(type="nextcloud", name=name, base_url=url, username="hermann",
                      secret_encrypted=crypto.encrypt(password))
    session.add(conn)
    await session.commit()
    return conn


# --- Verschlüsselung -------------------------------------------------------------------------------------------


def test_crypto_key_file_created_0600(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "neu")
    token = crypto.encrypt("app-passwort")
    assert "app-passwort" not in token
    assert crypto.decrypt(token) == "app-passwort"
    key = tmp_path / "neu" / "secret.key"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    first = key.read_bytes()
    crypto.encrypt("x")
    assert key.read_bytes() == first  # vorhandener Schlüssel wird nie überschrieben

    key.unlink()  # Schlüssel verloren → neuer Schlüssel, alte Secrets nicht mehr lesbar
    with pytest.raises(crypto.InvalidToken):
        crypto.decrypt(token)


# --- Auth/Fehler -----------------------------------------------------------------------------------------------


async def test_get_nextcloud_auth(session):
    with pytest.raises(NextcloudError) as err:
        await get_nextcloud_auth(session)
    assert err.value.status_code == 409 and "Keine Nextcloud-Verbindung" in str(err.value)

    await add_connection(session, "http://a.example", "pw1", name="erste")
    await add_connection(session, "http://b.example", "pw2", name="zweite")
    auth = await get_nextcloud_auth(session)
    assert (auth.base_url, auth.username, auth.password) == ("http://a.example", "hermann", "pw1")
    assert (await get_nextcloud_auth(session, "zweite")).password == "pw2"
    with pytest.raises(NextcloudError):
        await get_nextcloud_auth(session, "gibtsnicht")


def test_map_error_messages():
    assert "Anmeldung bei Nextcloud fehlgeschlagen" in str(map_error(AuthorizationError(status=401)))
    assert "nicht erreichbar" in str(map_error(ConnectionRefusedError()))
    assert map_error(NextcloudError("x", 409)).status_code == 409


# --- CLI -------------------------------------------------------------------------------------------------------


def test_cli_connection_lifecycle():
    runner = CliRunner()
    r = runner.invoke(cli, ["connection", "add", "nextcloud", "--name", "cli-nc", "--url", UNREACHABLE + "/",
                            "--user", "hermann"], input="streng-geheim\n")
    assert r.exit_code == 0, r.output
    assert "streng-geheim" not in r.output  # verdeckte Eingabe, kein Echo
    assert "angelegt" in r.output and "nicht erreichbar" in r.output  # Test beim Anlegen schlägt fehl

    r = runner.invoke(cli, ["connection", "add", "nextcloud", "--name", "cli-nc", "--url", UNREACHABLE,
                            "--user", "x", "--password-stdin"], input="pw\n")
    assert r.exit_code == 1 and "existiert bereits" in r.output

    r = runner.invoke(cli, ["connection", "list"])
    assert f"cli-nc               nextcloud  {UNREACHABLE}  Benutzer hermann  Status error" in r.output
    assert "streng-geheim" not in r.output

    r = runner.invoke(cli, ["connection", "test", "cli-nc"])
    assert r.exit_code == 1 and "nicht erreichbar" in r.output
    assert runner.invoke(cli, ["connection", "test", "gibtsnicht"]).exit_code == 1

    assert runner.invoke(cli, ["connection", "remove", "cli-nc"]).exit_code == 0
    assert "Keine Verbindungen" in runner.invoke(cli, ["connection", "list"]).output
    assert runner.invoke(cli, ["connection", "remove", "cli-nc"]).exit_code == 1


def test_cli_connection_validation():
    runner = CliRunner()
    base = ["connection", "add", "nextcloud", "--name", "v", "--password-stdin"]
    assert runner.invoke(cli, [*base, "--url", "ftp://x", "--user", "u"], input="pw\n").exit_code == 1
    assert runner.invoke(cli, [*base, "--url", "http://x"], input="pw\n").exit_code == 1  # --user fehlt
    assert runner.invoke(cli, [*base, "--url", "http://x", "--user", "u"], input="\n").exit_code == 1  # leer
    assert runner.invoke(cli, ["connection", "add", "dropbox", "--name", "d", "--url", "http://x"]).exit_code != 0


async def test_cli_stores_secret_encrypted(session):
    import asyncio

    r = await asyncio.to_thread(CliRunner().invoke, cli, [
        "connection", "add", "github", "--name", "gh", "--url", UNREACHABLE, "--password-stdin",
    ], input="ghp_token\n")
    assert r.exit_code == 0, r.output
    conn = await session.scalar(select(Connection).where(Connection.name == "gh"))
    assert conn.secret_encrypted != "ghp_token" and crypto.decrypt(conn.secret_encrypted) == "ghp_token"
    assert conn.status == "error"  # GitHub-Test läuft, Host nicht erreichbar
    assert "nicht erreichbar" in r.output and "ghp_token" not in r.output


# --- Argumentprüfung -------------------------------------------------------------------------------------------


def test_create_event_args_normalized():
    a = CreateEventArgs(title="Zahnarzt", start="2026-12-11T14:00")
    assert a.start == datetime(2026, 12, 11, 14, tzinfo=TZ) and a.end == a.start + timedelta(hours=1)
    assert _summarize_event(a) == "Termin „Zahnarzt“ am Freitag, 11.12.2026, 14:00–15:00 anlegen."
    # in der Freigabe gespeicherte Argumente ergeben wieder dasselbe
    assert CreateEventArgs.model_validate(a.model_dump(mode="json")) == a

    b = CreateEventArgs(title="Reise", start="2026-12-11T22:00", duration_minutes=180, location="Bahn")
    assert b.end == datetime(2026, 12, 12, 1, tzinfo=TZ) and b.duration_minutes is None
    assert "bis Samstag, 12.12.2026, 01:00" in _summarize_event(b) and "(Ort: Bahn)" in _summarize_event(b)

    c = CreateEventArgs(title="Urlaub", start="2026-12-21", end="2026-12-23")
    assert (c.start, c.end) == (date(2026, 12, 21), date(2026, 12, 23))
    assert _summarize_event(c).startswith("Ganztägigen Termin „Urlaub“ am Montag, 21.12.2026 bis Mittwoch")
    d = CreateEventArgs(title="Feiertag", start="2026-12-25")
    assert d.end == date(2026, 12, 25) and "(ganztägig)" in _summarize_event(d)
    utc = CreateEventArgs(title="x", start="2026-07-01T10:00:00Z")
    assert utc.start.hour == 12  # Sommerzeit

    for bad in [
        {"start": "2026-12-11T14:00", "end": "2026-12-11T13:00"},
        {"start": "2026-12-11T14:00", "end": "2026-12-11T15:00", "duration_minutes": 30},
        {"start": "2026-12-11", "duration_minutes": 30},
        {"start": "2026-12-11", "end": "2026-12-10"},
        {"start": "2026-12-11T14:00", "end": "2026-12-12"},
        {"start": "morgen"},
    ]:
        with pytest.raises(ValidationError):
            CreateEventArgs(title="x", **bad)
    with pytest.raises(ValidationError):
        CreateEventArgs(title="", start="2026-12-11")


def test_other_args_validation():
    assert GetEventsArgs(start="2026-12-11", end="2026-12-11").end == date(2026, 12, 11)  # ein ganzer Tag
    with pytest.raises(ValidationError):
        GetEventsArgs(start="2026-12-11", end="2026-12-10")
    with pytest.raises(ValidationError):
        GetEventsArgs(start="2026-01-01", end="2028-01-01")
    with pytest.raises(ValidationError):
        UpdateTaskArgs(uid="abc")  # keine Änderung
    with pytest.raises(ValidationError):
        UpdateTaskArgs(uid="abc", priority=10)
    assert OverviewArgs().period == "day"


# --- Fehlende / unerreichbare Verbindung -----------------------------------------------------------------------


async def test_tasks_api_without_connection_409(auth):
    for r in [await auth.get("/tasks"), await auth.post("/tasks", json={"title": "x"}),
              await auth.patch("/tasks/abc", json={"status": "completed"})]:
        assert r.status_code == 409
        assert r.json()["detail"].startswith("Keine Nextcloud-Verbindung konfiguriert")
    assert (await auth.post("/tasks", json={"title": ""})).status_code == 422


async def test_tasks_api_unreachable_502(auth, session):
    await add_connection(session)
    r = await auth.get("/tasks")
    assert r.status_code == 502 and "nicht erreichbar" in r.json()["detail"]


async def test_tool_without_connection_returns_german_error(session):
    outcome = await call_tool(session, "get_overview", {}, actor="test", conversation_id=None)
    assert outcome.result.startswith("Fehler: Keine Nextcloud-Verbindung konfiguriert")
    assert (await session.scalar(select(AuditLog.status))) == "failed"


async def test_update_task_approval_summary_when_unreachable(session):
    await add_connection(session)
    outcome = await call_tool(session, "update_task", {"uid": "abc", "status": "completed"}, actor="test",
                              conversation_id=None)
    assert outcome.approval.summary == "Aufgabe mit UID abc (Titel nicht abrufbar): als erledigt markieren."


async def test_chat_survives_unreachable_nextcloud(auth, session):
    await add_connection(session)
    seen = {}

    async def stream(messages, info):
        if not _tool_returned(messages):
            yield {0: DeltaToolCall("get_overview", json.dumps({"period": "day"}), tool_call_id="c1")}
        else:
            seen["result"] = messages[-1].parts[0].content
            yield "Nextcloud ist gerade nicht erreichbar."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Was steht heute an?"})).text)
    assert events[-1][0] == "done"
    assert "Nextcloud ist nicht erreichbar" in seen["result"]

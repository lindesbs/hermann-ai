"""MCP in beide Richtungen (ADR-0012): Client mit dem Testserver tests/mcp_test_server.py, Hermann als Server."""
import json
import sys
from pathlib import Path

from mcp import Client
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import select

from app.agents.orchestrator import agent
from app.core.config import settings
from app.mcp_server import EXPOSED, server
from app.models import Approval, AuditLog, McpServer
from app.tools import call_tool
from app.tools.mcp import mcp_specs
from tests.test_chat import _tool_returned, parse_sse

TEST_SERVER = str(Path(__file__).with_name("mcp_test_server.py"))


async def _register(auth, name="test", **extra) -> dict:
    body = {"name": name, "transport": "stdio", "command": sys.executable, "args": [TEST_SERVER],
            "env": {"TEST_SECRET": "geheim123"}, **extra}
    r = await auth.post("/mcp-servers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_register_discovers_tools_and_hides_secrets(auth, session):
    data = await _register(auth)
    assert data["status"] == "ok" and data["last_error"] is None
    assert {t["name"] for t in data["tools"]} == {"get_fruit", "write_entry", "slow", "big"}
    assert {t["tool_name"] for t in data["tools"]} >= {"mcp_test_get_fruit", "mcp_test_write_entry"}
    assert data["env_keys"] == ["TEST_SECRET"] and data["has_token"] is False
    listing = (await auth.get("/mcp-servers")).text
    assert "geheim123" not in listing and "geheim123" not in json.dumps(data)
    stored = (await session.scalars(select(McpServer))).one()
    assert "geheim123" not in stored.secret_encrypted

    assert (await auth.post("/mcp-servers", json={"name": "test", "transport": "stdio", "command": "x"})).status_code \
        == 409
    assert (await auth.post("/mcp-servers", json={"name": "Böse_Name", "transport": "stdio", "command": "x"})) \
        .status_code == 422
    assert (await auth.post("/mcp-servers", json={"name": "ohne", "transport": "http"})).status_code == 422


async def test_tools_require_approval_by_default(auth, session):
    await _register(auth)
    outcome = await call_tool(session, "mcp_test_get_fruit", {"person": "Anna"}, actor="test", conversation_id=None)
    assert outcome.approval is not None and "Freigabe" in outcome.result
    assert "MCP-Server „test“" in outcome.approval.summary

    r = (await auth.post(f"/approvals/{outcome.approval.id}/approve")).json()
    assert r["status"] == "executed"
    assert "Anna mag Mangos" in r["result"] and "geheim123" in r["result"]  # env kommt beim Server an
    actions = (await session.scalars(select(AuditLog.action).order_by(AuditLog.created_at))).all()
    assert actions == ["approval.request", "approval.approve", "tool.execute"]


async def test_allowlist_executes_directly_and_audits(auth, session):
    await _register(auth)
    r = await auth.patch("/mcp-servers/test", json={"auto_tools": ["get_fruit"]})
    assert r.status_code == 200 and r.json()["auto_tools"] == ["get_fruit"]
    assert {t["name"]: t["auto"] for t in r.json()["tools"]}["get_fruit"] is True

    outcome = await call_tool(session, "mcp_test_get_fruit", {}, actor="test", conversation_id=None)
    assert outcome.approval is None and "Stefan mag Mangos" in outcome.result
    log = (await session.scalars(select(AuditLog))).one()
    assert (log.action, log.tool, log.status) == ("tool.execute", "mcp_test_get_fruit", "executed")

    # das schreibende Werkzeug bleibt freigabepflichtig
    outcome = await call_tool(session, "mcp_test_write_entry", {"text": "x"}, actor="test", conversation_id=None)
    assert outcome.approval is not None


async def test_timeout_and_output_cap(auth, session, monkeypatch):
    await _register(auth, auto_tools=["slow", "big"])
    monkeypatch.setattr(settings, "mcp_timeout", 2.0)
    outcome = await call_tool(session, "mcp_test_slow", {"seconds": 10}, actor="test", conversation_id=None)
    assert outcome.result.startswith("Fehler: MCP-Server „test“: Zeitüberschreitung nach 2 s")
    log = (await session.scalars(select(AuditLog).where(AuditLog.tool == "mcp_test_slow"))).one()
    assert log.status == "failed"

    monkeypatch.setattr(settings, "mcp_max_output", 1000)
    outcome = await call_tool(session, "mcp_test_big", {}, actor="test", conversation_id=None)
    assert len(outcome.result) < 1100 and "gekürzt, insgesamt 100000 Zeichen" in outcome.result


async def test_broken_server_is_isolated(auth, session):
    await _register(auth)
    r = await auth.post("/mcp-servers", json={"name": "kaputt", "transport": "stdio", "command": "/gibt/es/nicht"})
    assert r.status_code == 201
    assert r.json()["status"] == "error" and "Programm nicht gefunden" in r.json()["last_error"]
    r = await auth.post("/mcp-servers", json={"name": "falsch", "transport": "stdio", "command": "false"})
    assert r.json()["status"] == "error" and r.json()["last_error"].startswith("MCP-Server nicht erreichbar")

    specs = await mcp_specs(session)
    assert specs and all(n.startswith("mcp_test_") for n in specs)

    async def stream(messages, info: AgentInfo):
        names = {t.name for t in info.function_tools}
        assert "mcp_test_get_fruit" in names and not any(n.startswith("mcp_kaputt") for n in names)
        if not _tool_returned(messages):
            yield {0: DeltaToolCall("mcp_test_get_fruit", "{}", tool_call_id="c1")}
        else:
            yield "Zur Freigabe vorgelegt."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Was mag Stefan?"})).text)
    assert events[-1][0] == "done"
    assert next(d for e, d in events if e == "approval_required")["tool"] == "mcp_test_get_fruit"


async def test_deleted_server_approval_fails_cleanly(auth, session):
    await _register(auth)
    outcome = await call_tool(session, "mcp_test_write_entry", {"text": "x"}, actor="test", conversation_id=None)
    assert (await auth.delete("/mcp-servers/test")).status_code == 204
    r = (await auth.post(f"/approvals/{outcome.approval.id}/approve")).json()
    assert r["status"] == "failed" and "gibt es nicht mehr" in r["result"]


# --- Hermann als MCP-Server --------------------------------------------------------------------------------------


async def test_server_lists_only_read_and_approval_tools():
    async with Client(server) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert names == set(EXPOSED)
    assert {"knowledge_search", "get_calendar_events", "list_tasks", "list_projects", "create_note"} <= names
    assert not names & {"memory_save", "memory_update", "run_workflow"}


async def test_server_write_tool_only_creates_approval(session):
    async with Client(server) as client:
        r = await client.call_tool("create_note", {"title": "Von außen", "content": "x"})
        assert not r.is_error and r.content[0].text.startswith("Freigabe erforderlich: ")
        approval = (await session.scalars(select(Approval))).one()
        assert approval.status == "pending" and str(approval.id) in r.content[0].text
        assert not (settings.data_dir / "notes" / "Von-außen.md").exists()

        r = await client.call_tool("get_current_datetime", {})
        assert "Europe/Berlin" in r.content[0].text
        r = await client.call_tool("memory_save", {"category": "fakt", "title": "x", "content": "y"})
        assert r.is_error
    actors = set((await session.scalars(select(AuditLog.actor))).all())
    assert actors == {"mcp:stdio"}


async def test_server_http_requires_token(client):
    r = await client.post("http://test/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401

import json
import os

import pytest
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

from app.agents.orchestrator import agent


def parse_sse(body: str) -> list[tuple[str, dict]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def _tool_returned(messages) -> bool:
    return any(isinstance(p, ToolReturnPart) for m in messages if isinstance(m, ModelRequest) for p in m.parts)


async def echo_stream(messages, info: AgentInfo):
    yield "Hallo, "
    yield "ich bin Hermann."


async def note_stream(messages, info: AgentInfo):
    if not _tool_returned(messages):
        yield {0: DeltaToolCall("create_note", json.dumps({"title": "Test", "content": "Inhalt"}), tool_call_id="c1")}
    else:
        yield "Ich habe die Notiz zur Freigabe vorgelegt."


async def clock_stream(messages, info: AgentInfo):
    if not _tool_returned(messages):
        yield {0: DeltaToolCall("get_current_datetime", "{}", tool_call_id="c1")}
    else:
        yield "Es ist jetzt spät."


async def test_chat_new_conversation(auth):
    with agent.override(model=FunctionModel(stream_function=echo_stream)):
        r = await auth.post("/chat", json={"message": "Hallo Hermann, wer bist du eigentlich? " * 3, "source": "voice"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(r.text)
    assert events[0][0] == "conversation"
    conv = events[0][1]
    assert conv["title"].startswith("Hallo Hermann") and len(conv["title"]) <= 61
    assert "".join(d["text"] for e, d in events if e == "token") == "Hallo, ich bin Hermann."
    assert events[-1][0] == "done"

    detail = (await auth.get(f"/conversations/{conv['id']}")).json()
    assert [(m["role"], m["source"]) for m in detail["messages"]] == [("user", "voice"), ("assistant", None)]
    assert detail["messages"][1]["id"] == events[-1][1]["message_id"]
    assert detail["messages"][1]["content"] == "Hallo, ich bin Hermann."

    # Folgenachricht: Verlauf wird an das Modell übergeben
    seen = {}

    async def history_stream(messages, info):
        seen["n"] = len(messages)
        yield "ok"

    with agent.override(model=FunctionModel(stream_function=history_stream)):
        r = await auth.post("/chat", json={"conversation_id": conv["id"], "message": "Und weiter?", "mode": "fast"})
    assert parse_sse(r.text)[-1][0] == "done"
    assert seen["n"] == 3  # user, assistant, neue user-Nachricht

    listing = (await auth.get("/conversations")).json()
    assert [c["id"] for c in listing] == [conv["id"]]
    assert (await auth.delete(f"/conversations/{conv['id']}")).status_code == 204
    assert (await auth.get(f"/conversations/{conv['id']}")).status_code == 404


async def test_chat_unknown_conversation_404(auth):
    r = await auth.post("/chat", json={"conversation_id": "00000000-0000-0000-0000-000000000000", "message": "x"})
    assert r.status_code == 404


async def test_chat_free_tool_emits_tool_call(auth):
    with agent.override(model=FunctionModel(stream_function=clock_stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Wie spät?"})).text)
    assert ("tool_call", {"name": "get_current_datetime", "args": {}}) in events
    assert events[-1][0] == "done"


async def test_chat_approval_required(auth):
    with agent.override(model=FunctionModel(stream_function=note_stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Notiere: Test"})).text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "conversation" and kinds[-1] == "done"
    assert "tool_call" not in kinds  # schreibende Tools nicht als tool_call
    approval = next(d for e, d in events if e == "approval_required")
    assert approval["tool"] == "create_note"
    assert approval["args"] == {"title": "Test", "content": "Inhalt"}
    assert approval["summary"]

    pending = (await auth.get("/approvals", params={"status": "pending"})).json()
    assert pending[0]["id"] == approval["approval_id"]
    assert pending[0]["conversation_id"] == events[0][1]["id"]

    r = (await auth.post(f"/approvals/{approval['approval_id']}/approve")).json()
    assert r["status"] == "executed"
    msgs = (await auth.get(f"/conversations/{events[0][1]['id']}")).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "tool"]


async def test_chat_model_error_emits_error_event(auth):
    async def broken(messages, info):
        raise RuntimeError("kaputt")
        yield ""  # pragma: no cover

    with agent.override(model=FunctionModel(stream_function=broken)):
        events = parse_sse((await auth.post("/chat", json={"message": "x"})).text)
    assert events[0][0] == "conversation"
    assert events[-1][0] == "error" and "kaputt" in events[-1][1]["detail"]


@pytest.mark.ollama
@pytest.mark.skipif(os.environ.get("HERMANN_TEST_OLLAMA") != "1", reason="HERMANN_TEST_OLLAMA=1 für echten Ollama-Test")
async def test_chat_real_ollama(auth):
    events = parse_sse((await auth.post("/chat", json={"message": "Sag nur: Hallo", "mode": "fast"})).text)
    assert events[-1][0] == "done", events
    assert "".join(d["text"] for e, d in events if e == "token").strip()

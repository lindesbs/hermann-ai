import json
import os

import httpx
import pytest
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import select

from app.agents.orchestrator import agent
from app.integrations import ollama
from app.models import AuditLog, Memory, Message
from app.tools import call_tool
from tests.test_chat import _tool_returned, echo_stream, parse_sse

COFFEE = {"category": "Vorliebe", "title": "Kaffee", "content": "Trinkt Kaffee immer schwarz.", "tags": ["Essen"]}
BREAK = {"category": "Termin/Routine", "title": "Kaffeepause", "content": "Jeden Tag um 15 Uhr Pause."}
CAR = {"category": "Fakt", "title": "Auto", "content": "Fährt einen VW Golf, Baujahr 2019."}


async def _create(auth, data) -> dict:
    r = await auth.post("/memories", json=data)
    assert r.status_code == 201, r.text
    return r.json()


async def test_crud_and_validation(auth, session):
    m = await _create(auth, COFFEE)
    assert m["source"] == "manual" and m["conversation_id"] is None
    assert m["tags"] == ["essen"] and "score" not in m
    assert (await auth.get(f"/memories/{m['id']}")).json() == m

    old = (await session.get(Memory, m["id"])).embedding
    r = await auth.patch(f"/memories/{m['id']}", json={"content": "Trinkt Kaffee mit Hafermilch."})
    assert r.status_code == 200 and r.json()["content"] == "Trinkt Kaffee mit Hafermilch."
    assert r.json()["title"] == "Kaffee" and r.json()["updated_at"] >= m["updated_at"]
    session.expire_all()
    stored = await session.get(Memory, m["id"])
    assert list(stored.embedding) != list(old)  # neu eingebettet
    assert stored.embedding_model

    assert (await auth.post("/memories", json={**COFFEE, "category": "Hobby"})).status_code == 422
    assert (await auth.post("/memories", json={**COFFEE, "title": ""})).status_code == 422
    assert (await auth.patch(f"/memories/{m['id']}", json={"category": "Hobby"})).status_code == 422

    assert (await auth.delete(f"/memories/{m['id']}")).status_code == 204
    missing = f"/memories/{m['id']}"
    assert (await auth.get(missing)).status_code == 404
    assert (await auth.patch(missing, json={"title": "x"})).status_code == 404
    assert (await auth.delete(missing)).status_code == 404
    actions = (await session.scalars(select(AuditLog.action).order_by(AuditLog.created_at))).all()
    assert actions == ["memory.create", "memory.update", "memory.delete"]


async def test_requires_token(client):
    assert (await client.get("/memories")).status_code == 401


async def test_list_filters_and_categories(auth):
    coffee, brk, car = [await _create(auth, d) for d in (COFFEE, BREAK, CAR)]
    assert [m["id"] for m in (await auth.get("/memories")).json()] == [car["id"], brk["id"], coffee["id"]]
    assert [m["id"] for m in (await auth.get("/memories", params={"category": "Fakt"})).json()] == [car["id"]]
    assert [m["id"] for m in (await auth.get("/memories", params={"tag": "essen"})).json()] == [coffee["id"]]

    cats = (await auth.get("/memories/categories")).json()
    assert [c["id"] for c in cats] == ["Person", "Projekt", "Vorliebe", "Fakt", "Entscheidung", "Termin/Routine",
                                       "Sonstiges"]
    assert {c["id"]: c["count"] for c in cats} == {
        "Person": 0, "Projekt": 0, "Vorliebe": 1, "Fakt": 1, "Entscheidung": 0, "Termin/Routine": 1, "Sonstiges": 0,
    }


async def test_export(auth):
    await _create(auth, COFFEE)
    await _create(auth, CAR)
    r = await auth.get("/memories/export", params={"format": "md"})
    assert r.headers["content-type"].startswith("text/markdown")
    assert "attachment" in r.headers["content-disposition"]
    md = r.text
    assert md.index("## Vorliebe") < md.index("### Kaffee (#essen)") < md.index("## Fakt") < md.index("### Auto")
    assert "## Person" not in md

    r = await auth.get("/memories/export", params={"format": "json"})
    data = r.json()
    assert r.headers["content-type"].startswith("application/json")
    assert [d["title"] for d in data] == ["Kaffee", "Auto"] and "embedding" not in data[0]
    assert (await auth.get("/memories/export", params={"format": "pdf"})).status_code == 422


async def test_search_ranking(auth):
    coffee, brk, _ = [await _create(auth, d) for d in (COFFEE, BREAK, CAR)]
    tagged = await _create(auth, {"category": "Sonstiges", "title": "Reise", "content": "Irgendwas.", "tags": ["urlaub"]})

    hits = (await auth.get("/memories", params={"q": "Kaffee"})).json()
    assert [h["id"] for h in hits] == [coffee["id"], brk["id"]]  # Auto taucht nicht auf
    assert 1 >= hits[0]["score"] > hits[1]["score"] > 0

    hits = (await auth.get("/memories", params={"q": "Wie trinke ich meinen Kaffee?"})).json()
    assert [h["id"] for h in hits] == [coffee["id"]]  # nur semantisch, kein wörtlicher Treffer

    hits = (await auth.get("/memories", params={"q": "urlaub"})).json()
    assert [h["id"] for h in hits] == [tagged["id"]] and 0 < hits[0]["score"] < 1  # nur Tag-Treffer

    assert (await auth.get("/memories", params={"q": "Kaffee", "category": "Fakt"})).json() == []
    assert (await auth.get("/memories", params={"q": "100%_"})).json() == []  # LIKE-Platzhalter escaped


async def test_memory_save_duplicate_updates(session):
    first = await call_tool(session, "memory_save", COFFEE, actor="test", conversation_id=None)
    assert first.events[0][1]["action"] == "created"
    dup = {**COFFEE, "content": "Trinkt Kaffee immer schwarz, ohne Zucker.", "tags": ["morgens"]}
    second = await call_tool(session, "memory_save", dup, actor="test", conversation_id=None)
    assert second.events[0][1] == {**first.events[0][1], "action": "updated"}
    other = await call_tool(
        session, "memory_save", {"category": "Vorliebe", "title": "Tee", "content": "Trinkt Tee am liebsten grün."},
        actor="test", conversation_id=None,
    )
    assert other.events[0][1]["action"] == "created"

    memories = (await session.scalars(select(Memory).order_by(Memory.created_at))).all()
    assert len(memories) == 2
    assert memories[0].content == dup["content"] and memories[0].tags == ["essen", "morgens"]
    logs = (await session.scalars(select(AuditLog).where(AuditLog.tool == "memory_save"))).all()
    assert len(logs) == 3 and {log.status for log in logs} == {"executed"}

    search = await call_tool(session, "memory_search", {"query": "Kaffee"}, actor="test", conversation_id=None)
    assert str(memories[0].id) in search.result and "Tee" not in search.result

    upd = await call_tool(
        session, "memory_update", {"id": str(memories[1].id), "content": "Trinkt keinen Tee mehr."},
        actor="test", conversation_id=None,
    )
    assert upd.events == [("memory_saved", {"id": str(memories[1].id), "category": "Vorliebe", "title": "Tee",
                                            "action": "updated"})]
    missing = await call_tool(
        session, "memory_update", {"id": "00000000-0000-0000-0000-000000000000", "title": "x"},
        actor="test", conversation_id=None,
    )
    assert missing.result.startswith("Fehler") and missing.events == []


async def save_stream(messages, info: AgentInfo):
    if not _tool_returned(messages):
        args = {"category": "Vorliebe", "title": "Kaffee", "content": "Trinkt Kaffee immer schwarz."}
        yield {0: DeltaToolCall("memory_save", json.dumps(args), tool_call_id="c1")}
    else:
        yield "Gemerkt."


async def test_chat_memory_save_emits_event(auth, session):
    with agent.override(model=FunctionModel(stream_function=save_stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Merk dir: Kaffee immer schwarz"})).text)
    assert events[-1][0] == "done"
    saved = next(d for e, d in events if e == "memory_saved")
    assert saved["category"] == "Vorliebe" and saved["title"] == "Kaffee" and saved["action"] == "created"

    m = (await auth.get(f"/memories/{saved['id']}")).json()
    assert m["source"] == "conversation" and m["conversation_id"] == events[0][1]["id"]
    user_msg = (await session.scalars(select(Message).where(Message.role == "user"))).one()
    assert (await session.get(Memory, saved["id"])).message_id == user_msg.id


async def test_chat_context_contains_relevant_memories(auth):
    await _create(auth, COFFEE)
    await _create(auth, CAR)
    seen = {}

    async def capture(messages, info: AgentInfo):
        seen["instructions"] = info.instructions
        yield "Schwarz."

    with agent.override(model=FunctionModel(stream_function=capture)):
        events = parse_sse((await auth.post("/chat", json={"message": "Wie trinke ich meinen Kaffee?"})).text)
    assert events[-1][0] == "done"
    assert "Bekannte Informationen über den Benutzer" in seen["instructions"]
    assert "Kaffee – Trinkt Kaffee immer schwarz." in seen["instructions"]
    assert "VW Golf" not in seen["instructions"]
    assert "memory_save" in seen["instructions"] and "Termin/Routine" in seen["instructions"]


async def test_works_without_ollama(auth, monkeypatch):
    async def broken(texts):
        raise httpx.ConnectError("Ollama nicht erreichbar")

    monkeypatch.setattr(ollama, "embed", broken)
    m = await _create(auth, COFFEE)  # Speichern klappt trotzdem (ohne Embedding)
    hits = (await auth.get("/memories", params={"q": "Kaffee"})).json()
    assert [h["id"] for h in hits] == [m["id"]]  # Textsuche als Rückfall

    seen = {}

    async def capture(messages, info: AgentInfo):
        seen["instructions"] = info.instructions
        async for chunk in echo_stream(messages, info):
            yield chunk

    with agent.override(model=FunctionModel(stream_function=capture)):
        events = parse_sse((await auth.post("/chat", json={"message": "Wie trinke ich meinen Kaffee?"})).text)
    assert events[-1][0] == "done"
    assert "Bekannte Informationen" not in seen["instructions"]


@pytest.mark.ollama
@pytest.mark.skipif(os.environ.get("HERMANN_TEST_OLLAMA") != "1", reason="HERMANN_TEST_OLLAMA=1 für echten Ollama-Test")
async def test_real_embeddings_paraphrase(auth):
    ids = {}
    for data in [
        COFFEE, CAR,
        {"category": "Person", "title": "Maria Schulz", "content": "Maria Schulz ist meine Steuerberaterin."},
        {"category": "Termin/Routine", "title": "Teammeeting", "content": "Jeden Montag um 9 Uhr Teammeeting."},
    ]:
        ids[data["title"]] = (await _create(auth, data))["id"]
    for query, expected in [
        ("Wie nehme ich meinen Kaffee?", "Kaffee"),
        ("Wer kümmert sich um meine Steuererklärung?", "Maria Schulz"),
        ("Welches Fahrzeug habe ich?", "Auto"),
    ]:
        hits = (await auth.get("/memories", params={"q": query})).json()
        assert hits and hits[0]["id"] == ids[expected], (query, hits)
    assert (await auth.get("/memories", params={"q": "Was ist die Hauptstadt von Frankreich?"})).json() == []

from sqlalchemy import select

from app.core.config import settings
from app.models import Approval, AuditLog, Conversation, Message
from app.tools import call_tool, note_filename

NOTES = settings.data_dir / "notes"


async def _pending_note(session, title="Einkauf", content="Milch") -> Approval:
    conv = Conversation(title="t")
    session.add(conv)
    await session.commit()
    outcome = await call_tool(
        session, "create_note", {"title": title, "content": content}, actor="test", conversation_id=conv.id
    )
    assert outcome.approval is not None
    assert "Freigabe" in outcome.result
    return outcome.approval


async def test_free_tool_executes_and_audits(session):
    outcome = await call_tool(session, "get_current_datetime", {}, actor="test", conversation_id=None)
    assert "Europe/Berlin" in outcome.result and outcome.approval is None
    log = (await session.scalars(select(AuditLog))).one()
    assert (log.action, log.tool, log.status, log.actor) == ("tool.execute", "get_current_datetime", "executed", "test")


async def test_invalid_args_rejected(session):
    import pydantic
    import pytest

    with pytest.raises(pydantic.ValidationError):
        await call_tool(session, "create_note", {"title": ""}, actor="test", conversation_id=None)


async def test_approval_tool_not_executed_without_approval(session):
    approval = await _pending_note(session, title="Nicht ausführen")
    assert approval.status == "pending"
    assert not (NOTES / "Nicht-ausführen.md").exists()
    assert (await session.scalars(select(AuditLog.action))).all() == ["approval.request"]


async def test_approve_executes_and_audits(auth, session):
    approval = await _pending_note(session, title="Einkauf Montag")
    r = await auth.get("/approvals", params={"status": "pending"})
    assert [a["id"] for a in r.json()] == [str(approval.id)]
    assert r.json()[0]["summary"].startswith("Notiz „Einkauf Montag“")

    r = await auth.post(f"/approvals/{approval.id}/approve")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "executed" and "Einkauf-Montag.md" in body["result"]
    assert (NOTES / "Einkauf-Montag.md").read_text() == "# Einkauf Montag\n\nMilch\n"

    actions = (await session.execute(select(AuditLog.action, AuditLog.actor).order_by(AuditLog.created_at))).all()
    assert [tuple(a) for a in actions] == [
        ("approval.request", "test"), ("approval.approve", "test"), ("tool.execute", "test")
    ]
    tool_msg = (await session.scalars(select(Message).where(Message.role == "tool"))).one()
    assert tool_msg.conversation_id == approval.conversation_id and "Notiz gespeichert" in tool_msg.content

    # zweites Mal → 409
    assert (await auth.post(f"/approvals/{approval.id}/approve")).status_code == 409
    assert (await auth.post(f"/approvals/{approval.id}/reject")).status_code == 409


async def test_reject(auth, session):
    approval = await _pending_note(session, title="Abgelehnt")
    r = await auth.post(f"/approvals/{approval.id}/reject")
    assert r.json() == {"id": str(approval.id), "status": "rejected"}
    assert not (NOTES / "Abgelehnt.md").exists()
    assert (await auth.post(f"/approvals/{approval.id}/approve")).status_code == 409
    assert (await auth.get("/approvals", params={"status": "pending"})).json() == []


async def test_unknown_approval_404(auth):
    assert (await auth.post("/approvals/00000000-0000-0000-0000-000000000000/approve")).status_code == 404


async def test_path_traversal_neutralized(auth, session):
    for evil in ["../../etc/passwd", "/tmp/x", "..", "a/../../b"]:
        name = note_filename(evil)
        assert "/" not in name and not name.startswith(".")
    approval = await _pending_note(session, title="../../ausbruch")
    body = (await auth.post(f"/approvals/{approval.id}/approve")).json()
    assert body["status"] == "executed"
    assert (NOTES / "ausbruch.md").exists()
    assert not (settings.data_dir.parent / "ausbruch.md").exists()

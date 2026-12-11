"""Schreibzugriff auf GitHub/Forgejo (ADR-0011): Tools nur über Freigabe; Integration gegen die Forgejo-Testinstanz."""
import os
import secrets

import httpx
import pytest
from sqlalchemy import select

from app.core import crypto
from app.integrations.forgejo import ForgejoHost
from app.integrations.repohost import Issue, RepoHostError
from app.models import Approval, AuditLog, Connection, Conversation, Project
from app.tools import call_tool
from app.tools import projects as project_tools

URL = os.environ.get("HERMANN_TEST_FJ_URL", "").rstrip("/")
USER = os.environ.get("HERMANN_TEST_FJ_USER", "")
TOKEN = os.environ.get("HERMANN_TEST_FJ_TOKEN", "")
PASSWORD = os.environ.get("HERMANN_TEST_FJ_PASSWORD", "hermann-test-admin")  # nur Testinstanz

fj = pytest.mark.skipif(not (URL and USER and TOKEN), reason="Forgejo-Testinstanz nicht konfiguriert (.env.fjtest)")


class FakeHost:
    def __init__(self):
        self.calls = []

    async def create_issue(self, repo, title, body, labels=None):
        self.calls.append(("issue", repo, title, body, labels))
        return Issue(kind="issue", number=12, title=title, state="open", url=f"https://x/{repo}/issues/12",
                     created_at="2026-12-09T10:00:00Z", updated_at="2026-12-09T10:00:00Z")

    async def comment(self, repo, number, body):
        self.calls.append(("comment", repo, number, body))
        return f"https://x/{repo}/issues/{number}#c1"


@pytest.fixture
def fake_host(monkeypatch):
    host, used = FakeHost(), []

    async def get(session, name):
        used.append(name)
        return host

    monkeypatch.setattr(project_tools, "get_repo_host", get)
    host.used = used
    return host


async def _conv(session) -> Conversation:
    conv = Conversation(title="t")
    session.add_all([conv, Project(name="Hermann", connection="fj", repo="stefan/hermann-ai"),
                     Project(name="Lokal", local_path="/tmp/x")])
    await session.commit()
    return conv


async def test_issue_tool_needs_approval_then_executes(auth, session, fake_host):
    conv = await _conv(session)
    out = await call_tool(session, "create_repo_issue", {"project": "hermann", "title": "Login kaputt",
                                                         "body": "Seit dem Update", "labels": ["bug"]},
                          actor="test", conversation_id=conv.id)
    assert out.approval is not None and "Freigabe" in out.result and fake_host.calls == []
    assert out.approval.summary == ("Issue „Login kaputt“ in stefan/hermann-ai (fj) anlegen – Labels: bug; "
                                    "Text: „Seit dem Update“.")

    r = await auth.post(f"/approvals/{out.approval.id}/approve")
    assert r.status_code == 200 and r.json()["status"] == "executed", r.text
    assert "Issue #12 „Login kaputt“ in stefan/hermann-ai angelegt" in r.json()["result"]
    assert fake_host.calls == [("issue", "stefan/hermann-ai", "Login kaputt", "Seit dem Update", ["bug"])]
    assert fake_host.used == ["fj"]


async def test_comment_tool_with_connection_and_repo(auth, session, fake_host):
    conv = await _conv(session)
    out = await call_tool(session, "comment_repo_issue", {"connection": "gh", "repo": "o/r", "number": 3,
                                                          "body": "Ist behoben."},
                          actor="test", conversation_id=conv.id)
    assert out.approval.summary == "Kommentar zu #3 in o/r (gh) schreiben: „Ist behoben.“."
    r = await auth.post(f"/approvals/{out.approval.id}/reject")
    assert r.json()["status"] == "rejected" and fake_host.calls == []

    out = await call_tool(session, "comment_repo_issue", {"connection": "gh", "repo": "o/r", "number": 3,
                                                          "body": "Ist behoben."},
                          actor="test", conversation_id=conv.id)
    r = await auth.post(f"/approvals/{out.approval.id}/approve")
    assert r.json()["status"] == "executed" and fake_host.calls == [("comment", "o/r", 3, "Ist behoben.")]


async def test_repo_tools_validation_and_unresolvable_project(auth, session, fake_host):
    import pydantic

    conv = await _conv(session)
    with pytest.raises(pydantic.ValidationError):
        await call_tool(session, "create_repo_issue", {"title": "x", "repo": "o/r"}, actor="t", conversation_id=None)
    out = await call_tool(session, "create_repo_issue", {"project": "Lokal", "title": "x"}, actor="test",
                          conversation_id=conv.id)
    assert "kein GitHub-/Forgejo-Repository" in out.approval.summary
    r = await auth.post(f"/approvals/{out.approval.id}/approve")
    assert r.json()["status"] == "failed" and "kein GitHub-/Forgejo-Repository" in r.json()["result"]
    assert fake_host.calls == []


async def test_repo_tools_listed_in_tool_permissions(auth):
    tools = {t["tool"] for t in (await auth.get("/tool-permissions")).json()}
    assert {"create_repo_issue", "comment_repo_issue"} <= tools


# --- Integration Forgejo ---------------------------------------------------------------------------------------


@pytest.fixture
def fj_write_repo():
    """Leeres Repo hermann-test-<zufall> mit Label „bug“; wird danach gelöscht."""
    name = f"hermann-test-{secrets.token_hex(4)}"
    api = httpx.Client(base_url=f"{URL}/api/v1", headers={"Authorization": f"token {TOKEN}"}, timeout=30)
    body = {"name": name, "auto_init": True, "private": True, "default_branch": "main"}
    r = api.post("/user/repos", json=body)
    if r.status_code == 403:  # Token ohne write:user
        r = httpx.post(f"{URL}/api/v1/user/repos", json=body, auth=(USER, PASSWORD), timeout=30)
    assert r.status_code == 201, r.text
    full = f"{USER}/{name}"
    try:
        r = api.post(f"/repos/{full}/labels", json={"name": "bug", "color": "#ff0000"})
        assert r.status_code == 201, r.text
        yield full, api
    finally:
        api.delete(f"/repos/{full}")
        api.close()


@fj
async def test_forgejo_write_through_gateway(auth, session, fj_write_repo):
    full, api = fj_write_repo
    session.add(Connection(type="forgejo", name="fj-w", base_url=URL, username=USER,
                           secret_encrypted=crypto.encrypt(TOKEN)))
    session.add(Project(name="Schreibtest", connection="fj-w", repo=full))
    conv = Conversation(title="t")
    session.add(conv)
    await session.commit()

    out = await call_tool(session, "create_repo_issue", {"project": "Schreibtest", "title": "Von Hermann",
                                                         "body": "Testinhalt", "labels": ["bug"]},
                          actor="test", conversation_id=conv.id)
    assert api.get(f"/repos/{full}/issues", params={"state": "all"}).json() == []  # erst nach Freigabe
    r = await auth.post(f"/approvals/{out.approval.id}/approve")
    assert r.status_code == 200 and r.json()["status"] == "executed", (r.status_code, r.text)
    issues = api.get(f"/repos/{full}/issues", params={"state": "all", "type": "issues"}).json()
    assert [(i["number"], i["title"], i["body"], [lbl["name"] for lbl in i["labels"]]) for i in issues] == [
        (1, "Von Hermann", "Testinhalt", ["bug"])]

    out = await call_tool(session, "comment_repo_issue", {"connection": "fj-w", "repo": full, "number": 1,
                                                          "body": "Erledigt."}, actor="test", conversation_id=conv.id)
    r = await auth.post(f"/approvals/{out.approval.id}/approve")
    assert r.json()["status"] == "executed" and f"{full}/issues/1#issuecomment-" in r.json()["result"]
    assert [c["body"] for c in api.get(f"/repos/{full}/issues/1/comments").json()] == ["Erledigt."]

    host = ForgejoHost("fj-w", URL, TOKEN)
    with pytest.raises(RepoHostError) as exc:
        await host.comment(full, 99, "x")
    assert exc.value.status_code == 404 and "#99" in exc.value.message
    audit = (await session.scalars(select(AuditLog.status).where(AuditLog.action == "tool.execute"))).all()
    assert audit == ["executed", "executed"]
    assert (await session.scalars(select(Approval.status))).all() == ["executed", "executed"]


@pytest.fixture
def fj_read_only_token():
    """Temporäres Token nur mit Leserechten (per Admin-Passwort der Testinstanz), danach gelöscht."""
    name = f"hermann-ro-{secrets.token_hex(4)}"
    r = httpx.post(f"{URL}/api/v1/users/{USER}/tokens", auth=(USER, PASSWORD), timeout=30,
                   json={"name": name, "scopes": ["read:repository", "read:issue", "read:user"]})
    assert r.status_code == 201, r.text
    try:
        yield r.json()["sha1"]
    finally:
        httpx.delete(f"{URL}/api/v1/users/{USER}/tokens/{name}", auth=(USER, PASSWORD), timeout=30)


@fj
async def test_forgejo_read_only_token_reads_but_cannot_write(fj_write_repo, fj_read_only_token):
    full, _ = fj_write_repo
    ro = fj_read_only_token
    host = ForgejoHost("ro", URL, ro)
    assert (await host.get_repo(full)).full_name == full
    assert await host.list_issues(full) == []
    with pytest.raises(RepoHostError) as exc:
        await host.create_issue(full, "Darf nicht", "")
    assert exc.value.status_code == 409 and "Keine Schreibberechtigung" in exc.value.message
    assert "write:issue" in exc.value.message and ro not in str(exc.value)

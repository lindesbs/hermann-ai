"""Integration gegen die Forgejo-Testinstanz (docker-compose.yml, Profil test: forgejo-test) und optional echtes GitHub.

Forgejo: HERMANN_TEST_FJ_URL/_USER/_TOKEN (backend/.env.fjtest). Anlegen des Test-Repos braucht den Scope
write:user; fehlt er dem Token, wird stattdessen das Admin-Passwort der Testinstanz verwendet
(HERMANN_TEST_FJ_PASSWORD, Standard wie in der Compose-Datei dokumentiert).
"""
import asyncio
import base64
import os
import secrets
import stat
import subprocess
import tempfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from app.cli import app as cli
from app.integrations.forgejo import ForgejoHost
from app.integrations.github import GitHubHost
from app.integrations.repohost import RepoHostError, get_repo_host
from app.models import Connection

URL = os.environ.get("HERMANN_TEST_FJ_URL", "").rstrip("/")
USER = os.environ.get("HERMANN_TEST_FJ_USER", "")
TOKEN = os.environ.get("HERMANN_TEST_FJ_TOKEN", "")
PASSWORD = os.environ.get("HERMANN_TEST_FJ_PASSWORD", "hermann-test-admin")  # nur Testinstanz

fj = pytest.mark.skipif(not (URL and USER and TOKEN), reason="Forgejo-Testinstanz nicht konfiguriert (.env.fjtest)")


@pytest.fixture(scope="module")
def fj_repo():
    """Repo hermann-test-<zufall> mit Issue, PR (Branch), Release und Commit-Status; wird danach gelöscht."""
    name = f"hermann-test-{secrets.token_hex(4)}"
    api = httpx.Client(base_url=f"{URL}/api/v1", headers={"Authorization": f"token {TOKEN}"}, timeout=30)
    body = {"name": name, "auto_init": True, "private": True, "default_branch": "main"}
    r = api.post("/user/repos", json=body)
    if r.status_code == 403:  # Token ohne write:user
        r = httpx.post(f"{URL}/api/v1/user/repos", json=body, auth=(USER, PASSWORD), timeout=30)
    assert r.status_code == 201, r.text
    full = f"{USER}/{name}"
    try:
        def ok(resp):
            assert resp.status_code in (200, 201), resp.text
            return resp.json()

        ok(api.post(f"/repos/{full}/issues", json={"title": "Fehler im Login", "body": "Test"}))
        ok(api.post(f"/repos/{full}/contents/feature.txt", json={
            "content": base64.b64encode(b"neu\n").decode(), "message": "Feature", "new_branch": "feature/x"}))
        ok(api.post(f"/repos/{full}/pulls", json={"title": "WIP: Neues Feature", "head": "feature/x", "base": "main"}))
        ok(api.post(f"/repos/{full}/releases", json={"tag_name": "v1.0", "name": "Erste", "target_commitish": "main"}))
        sha = ok(api.get(f"/repos/{full}/branches/main"))["commit"]["id"]
        ok(api.post(f"/repos/{full}/statuses/{sha}", json={"state": "success", "context": "tests"}))
        ok(api.post(f"/repos/{full}/statuses/{sha}", json={"state": "failure", "context": "lint"}))
        sha = ok(api.get(f"/repos/{full}/branches/feature%2Fx"))["commit"]["id"]
        ok(api.post(f"/repos/{full}/statuses/{sha}", json={"state": "pending", "context": "build"}))
        yield full
    finally:
        api.delete(f"/repos/{full}")
        api.close()


@fj
async def test_forgejo_host_against_instance(fj_repo):
    host = ForgejoHost("fj", URL, TOKEN)
    assert await host.check() == USER

    repos = await host.list_repos()
    assert fj_repo in [r.full_name for r in repos]
    info = await host.get_repo(fj_repo)
    assert info.default_branch == "main" and info.private and info.clone_url.endswith(f"{fj_repo}.git")

    items = await host.list_issues(fj_repo)
    assert {(i.kind, i.title, i.draft) for i in items} == {("issue", "Fehler im Login", False),
                                                          ("pr", "WIP: Neues Feature", True)}
    assert await host.list_issues(fj_repo, state="closed") == []

    rel = await host.latest_release(fj_repo)
    assert rel.tag == "v1.0" and rel.name == "Erste" and rel.published_at is not None

    ci = await host.ci_status(fj_repo, "main")
    assert ci.state == "failure" and sorted(ci.details) == ["lint: failure", "tests: success"]
    ci = await host.ci_status(fj_repo, "feature/x")  # Branch mit "/"
    assert ci.state == "pending" and ci.details == ["build: pending"]
    assert (await host.ci_status(fj_repo, "v1.0")).state == "failure"  # Tag auf main
    assert (await host.ci_status(fj_repo, "gibt-es-nicht")).state == "none"

    with pytest.raises(RepoHostError) as exc:
        await host.get_repo(f"{USER}/gibt-es-nicht")
    assert exc.value.status_code == 404


@fj
async def test_forgejo_bad_token_and_unreachable():
    with pytest.raises(RepoHostError) as exc:
        await ForgejoHost("fj", URL, "falsch-123").check()
    assert "Zugang abgelehnt" in exc.value.message and "falsch-123" not in str(exc.value)
    with pytest.raises(RepoHostError) as exc:
        await ForgejoHost("fj", "http://127.0.0.1:9", TOKEN).check()
    assert exc.value.status_code == 502 and "nicht erreichbar" in exc.value.message


def git_ls_remote(url: str, user: str, token: str) -> subprocess.CompletedProcess:
    """Wie Worker A klonen soll: Zugangsdaten per GIT_ASKPASS aus der Umgebung, nie in der URL."""
    with tempfile.TemporaryDirectory() as tmp:
        askpass = Path(tmp) / "askpass.sh"
        askpass.write_text('#!/bin/sh\ncase "$1" in Username*) echo "$HERMANN_GIT_USER";; '
                           '*) echo "$HERMANN_GIT_TOKEN";; esac\n')
        askpass.chmod(stat.S_IRWXU)
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "GIT_ASKPASS": str(askpass), "GIT_TERMINAL_PROMPT": "0",
               "GIT_CONFIG_NOSYSTEM": "1", "HERMANN_GIT_USER": user, "HERMANN_GIT_TOKEN": token}
        return subprocess.run(["git", "-c", "credential.helper=", "ls-remote", url], check=False, env=env,
                              capture_output=True, text=True, timeout=60)


@fj
async def test_forgejo_clone_auth_with_git(fj_repo, session):
    from app.core import crypto

    session.add(Connection(type="forgejo", name="fj-git", base_url=URL, secret_encrypted=crypto.encrypt(TOKEN)))
    await session.commit()
    host = await get_repo_host(session, "fj-git")
    await host.check()  # ermittelt den Benutzernamen, falls nicht gespeichert
    info = await host.get_repo(fj_repo)
    assert "@" not in info.clone_url
    r = await asyncio.to_thread(git_ls_remote, info.clone_url, *host.clone_auth())
    assert r.returncode == 0, r.stderr
    assert "refs/heads/main" in r.stdout and "refs/heads/feature/x" in r.stdout and "refs/tags/v1.0" in r.stdout
    r = await asyncio.to_thread(git_ls_remote, info.clone_url, host.clone_auth()[0], "falsch")
    assert r.returncode != 0


@fj
async def test_cli_forgejo_connection_lifecycle(session):
    runner = CliRunner()
    r = await asyncio.to_thread(runner.invoke, cli, [
        "connection", "add", "forgejo", "--name", "fj-cli", "--url", URL + "/", "--password-stdin"],
        input=TOKEN + "\n")
    assert r.exit_code == 0 and "angelegt" in r.output and "Achtung" not in r.output, r.output
    conn = await session.scalar(select(Connection).where(Connection.name == "fj-cli"))
    assert conn.status == "ok" and conn.username == USER and conn.base_url == URL and conn.last_check_at
    r = await asyncio.to_thread(runner.invoke, cli, ["connection", "test", "fj-cli"])
    assert r.exit_code == 0 and "funktioniert" in r.output, r.output
    out = (await asyncio.to_thread(runner.invoke, cli, ["connection", "list"])).output
    assert "fj-cli" in out and "Status ok" in out and TOKEN not in out

    r = await asyncio.to_thread(runner.invoke, cli, [
        "connection", "add", "forgejo", "--name", "fj-bad", "--url", URL, "--password-stdin"], input="falsch\n")
    assert r.exit_code == 0 and "Zugang abgelehnt" in r.output
    r = await asyncio.to_thread(runner.invoke, cli, ["connection", "test", "fj-bad"])
    assert r.exit_code == 1 and "Zugang abgelehnt – Token prüfen" in r.output

    for name in ("fj-cli", "fj-bad"):
        assert (await asyncio.to_thread(runner.invoke, cli, ["connection", "remove", name])).exit_code == 0
    assert "Keine Verbindungen" in (await asyncio.to_thread(runner.invoke, cli, ["connection", "list"])).output


def test_cli_github_url_default_and_required():
    runner = CliRunner()
    r = runner.invoke(cli, ["connection", "add", "forgejo", "--name", "x", "--password-stdin"], input="t\n")
    assert r.exit_code == 1 and "--url ist erforderlich" in r.output


async def test_cli_github_default_url(session, monkeypatch):
    async def check(self):
        return "octocat"

    monkeypatch.setattr(GitHubHost, "check", check)
    r = await asyncio.to_thread(CliRunner().invoke, cli, [
        "connection", "add", "github", "--name", "gh-cli", "--password-stdin"], input="ghp_x\n")
    assert r.exit_code == 0, r.output
    conn = await session.scalar(select(Connection).where(Connection.name == "gh-cli"))
    assert conn.base_url == "https://github.com" and conn.status == "ok" and conn.username == "octocat"


# --- optional: echtes GitHub (nur lesend) ----------------------------------------------------------------------

GH_TOKEN = os.environ.get("HERMANN_TEST_GH_TOKEN", "")


@pytest.mark.skipif(not GH_TOKEN, reason="HERMANN_TEST_GH_TOKEN nicht gesetzt")
async def test_github_real_readonly():
    host = GitHubHost("gh", "https://github.com", GH_TOKEN)
    assert await host.check()
    await host.list_repos()
    repo = await host.get_repo("python/cpython")
    assert repo.default_branch == "main" and not repo.private
    assert host.rate_remaining is not None

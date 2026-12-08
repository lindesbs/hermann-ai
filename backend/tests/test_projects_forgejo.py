"""Integration: Projekt mit Remote-Repo auf der Forgejo-Testinstanz → Abgleich → Mirror, Issues/PRs im Snapshot.

Braucht HERMANN_TEST_FJ_URL/_USER/_TOKEN (backend/.env.fjtest) und Forgejo-Implementierung (Worker B).
"""
import base64
import json
import os
import secrets
import uuid

import httpx
import pytest

from app.core import crypto
from app.core.config import settings
from app.models import Connection, Project, ProjectSnapshot
from app.services.projects import deps, mirror
from app.services.projects.sync import sync_project
from tests.project_fixtures import COMPOSER_JSON, COMPOSER_LOCK, registry_transport

URL = os.environ.get("HERMANN_TEST_FJ_URL", "").rstrip("/")
USER = os.environ.get("HERMANN_TEST_FJ_USER", "")
TOKEN = os.environ.get("HERMANN_TEST_FJ_TOKEN", "")
PASSWORD = os.environ.get("HERMANN_TEST_FJ_PASSWORD", "hermann-test-admin")  # nur Testinstanz

pytestmark = pytest.mark.skipif(not (URL and USER and TOKEN), reason="Forgejo-Testinstanz nicht konfiguriert")


@pytest.fixture
def fj_repo():
    """Privates Repo hermann-test-<zufall> mit composer-Dateien, Issue und PR; wird danach gelöscht."""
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

        files = [{"operation": "create", "path": p, "content": base64.b64encode(c.encode()).decode()}
                 for p, c in (("composer.json", COMPOSER_JSON), ("composer.lock", COMPOSER_LOCK))]
        ok(api.post(f"/repos/{full}/contents", json={"files": files, "message": "Composer", "branch": "main"}))
        ok(api.post(f"/repos/{full}/issues", json={"title": "Fehler im Login"}))
        ok(api.post(f"/repos/{full}/contents/feature.txt", json={
            "content": base64.b64encode(b"neu\n").decode(), "message": "Feature", "new_branch": "feature/x"}))
        ok(api.post(f"/repos/{full}/pulls", json={"title": "Neues Feature", "head": "feature/x", "base": "main"}))
        yield full
    finally:
        api.delete(f"/repos/{full}")
        api.close()


async def test_sync_forgejo_remote_only(session, fj_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(deps, "http_client", lambda: httpx.AsyncClient(transport=registry_transport([])))
    session.add(Connection(type="forgejo", name="fjtest", base_url=URL, username=USER,
                           secret_encrypted=crypto.encrypt(TOKEN)))
    project = Project(name="fj-projekt", connection="fjtest", repo=fj_repo)
    session.add(project)
    await session.commit()

    result = await sync_project(session, project.id)
    assert result["status"] == "idle", result
    snap = await session.get(ProjectSnapshot, uuid.UUID(result["snapshot_id"]))
    data = snap.data
    remote = data["remote"]
    assert (remote["open_issues"], remote["open_prs"]) == (1, 1)
    assert {i["title"] for i in remote["items"]} == {"Fehler im Login", "Neues Feature"}
    assert data["git"]["source"] == "mirror" and data["git"]["head_commit"]["message"] == "Composer"
    assert {b["name"] for b in data["git"]["branches"]} == {"main", "feature/x"}
    assert data["stack"]["composer"]["name"] == "acme/shop"
    assert {d["name"] for d in data["dependencies"]["outdated"]} >= {"symfony/framework-bundle"}

    path = mirror.mirror_path(project.id)
    assert (path / "HEAD").is_file() and path.parent == tmp_path / "repos"
    config = (path / "config").read_text()
    assert TOKEN not in config and f"{USER}@" not in config
    assert TOKEN not in json.dumps(data) and TOKEN not in (project.sync_error or "")

    # zweiter Lauf aktualisiert den vorhandenen Mirror
    assert (await sync_project(session, project.id))["status"] == "idle"

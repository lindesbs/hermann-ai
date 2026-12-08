"""Coding-Assistent (Phase 5): Git-Analyse, Mirror, Analyzer, Abhängigkeiten, Snapshot, API, Tools, Worker."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import func, select

from app import worker
from app.agents.orchestrator import agent
from app.core.config import settings
from app.integrations import repohost
from app.integrations.repohost import RepoHostError
from app.models import Connection, DataSource, DependencyCache, Project, ProjectSnapshot
from app.services.projects import analyzers, deps, git, mirror
from app.services.projects.snapshot import stale_info, summarize
from app.services.projects.sync import ProjectBusy, _lock_key, sync_project
from tests.project_fixtures import (
    FakeHost,
    commit,
    host_factory,
    issue,
    make_repo,
    registry_transport,
    tree_state,
)
from tests.project_fixtures import git as run
from tests.test_chat import parse_sse
from tests.test_knowledge import _tool_returns


@pytest.fixture
def data_dir(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    monkeypatch.setattr(settings, "data_dir", path)
    return path


@pytest.fixture
def registry(monkeypatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr(deps, "http_client", lambda: httpx.AsyncClient(transport=registry_transport(calls)))
    return calls


@pytest.fixture
def host(monkeypatch) -> FakeHost:
    fake = FakeHost()
    monkeypatch.setattr(repohost, "get_repo_host", host_factory(fake))
    return fake


@pytest.fixture
def enqueued(monkeypatch) -> list:
    calls = []

    async def sync(project_id):
        calls.append(("sync", project_id))

    async def index(source_id, full=False):
        calls.append(("index", source_id))

    monkeypatch.setattr(worker, "enqueue_sync", sync)
    monkeypatch.setattr(worker, "enqueue_index", index)
    return calls


async def _connection(session, name="fj", type_="forgejo") -> Connection:
    conn = Connection(type=type_, name=name, base_url="http://fj", username="anna", secret_encrypted="GEHEIM-xyz",
                      status="ok")
    session.add(conn)
    await session.commit()
    return conn


# --- Git-Analyse -----------------------------------------------------------------------------------------------


async def test_git_analysis(tmp_path):
    path = make_repo(tmp_path)
    repo = git.Repo(path=str(path))
    assert await git.is_work_tree(str(path)) and not await git.is_work_tree(str(tmp_path))
    assert await git.detect_default_branch(repo) == "main"
    data = await git.analyze(repo, "main")
    assert data["source"] == "local" and data["head_branch"] == "main"
    assert data["head_commit"]["message"] == "Fix auf main" and data["head_commit"]["author"] == "Test"
    branches = {b["name"]: b for b in data["branches"]}
    assert set(branches) == {"main", "feature"}
    assert (branches["feature"]["ahead"], branches["feature"]["behind"]) == (2, 1)
    assert (branches["main"]["ahead"], branches["main"]["behind"]) == (0, 0)
    assert data["commits_30d"] == 4  # über alle Branches, Start-Commit ist älter
    assert datetime.fromisoformat(data["last_commit_at"]) > datetime.now(UTC) - timedelta(days=3)
    assert data["uncommitted"] == {"modified": 1, "untracked": 1, "files": ["a.txt", "neu.txt"]}


async def test_git_analysis_file_cap_and_empty_repo(tmp_path, monkeypatch):
    path = make_repo(tmp_path)
    for i in range(5):
        (path / f"x{i}.txt").write_text("x")
    monkeypatch.setattr(git, "MAX_FILES", 3)
    data = await git.analyze(git.Repo(path=str(path)), "main")
    assert data["uncommitted"]["untracked"] == 6 and len(data["uncommitted"]["files"]) == 3

    empty = tmp_path / "leer"
    empty.mkdir()
    run(empty, "init", "-q", "-b", "main")
    data = await git.analyze(git.Repo(path=str(empty)), None)
    assert data["head_commit"] is None and data["commits_30d"] == 0 and data["branches"] == []


async def test_analysis_is_read_only(tmp_path, data_dir, host, registry, session, monkeypatch):
    path = make_repo(tmp_path)
    (path / "a.txt").write_text("noch mal anders\n")  # Index-Stat veraltet → status würde ohne Schutz den Index neu schreiben
    before = tree_state(path / ".git")
    repo = git.Repo(path=str(path))
    await git.analyze(repo, "main")
    await analyzers.analyze_stack(repo)
    project = Project(name="ro", local_path=str(path))
    session.add(project)
    await session.commit()
    await sync_project(session, project.id)
    assert tree_state(path / ".git") == before


async def test_git_env_has_no_inherited_git_vars(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/nirgendwo")
    env = git.git_env()
    assert "GIT_DIR" not in env and env["GIT_OPTIONAL_LOCKS"] == "0" and env["GIT_TERMINAL_PROMPT"] == "0"


async def test_git_timeout(tmp_path):
    path = make_repo(tmp_path)
    with pytest.raises(git.GitError):
        await git.run_git(["log"], cwd=str(path), timeout=0.000001)


# --- Mirror ----------------------------------------------------------------------------------------------------


def _bare(tmp_path: Path) -> Path:
    src = make_repo(tmp_path, dirty=False)
    bare = tmp_path / "remote.git"
    run(tmp_path, "clone", "-q", "--bare", str(src), str(bare))
    return bare


async def test_mirror_clone_update_and_remove(tmp_path, data_dir):
    bare = _bare(tmp_path)
    pid = uuid.uuid4()
    path = await mirror.update_mirror(pid, f"file://{bare}", ("anna", "geheimes-token-123"))
    assert path == data_dir / "repos" / f"{pid}.git" and (path / "HEAD").is_file()
    config = (path / "config").read_text()
    assert "geheimes-token-123" not in config and "anna@" not in config
    askpass = mirror.askpass_script()
    assert "geheimes-token-123" not in askpass.read_text() and askpass.stat().st_mode & 0o777 == 0o700

    repo = git.Repo(git_dir=str(path))
    data = await git.analyze(repo, "main")
    assert data["source"] == "mirror" and data["uncommitted"] is None
    assert {b["name"] for b in data["branches"]} == {"main", "feature"}
    assert "composer.json" in await repo.list_files()
    assert "acme/shop" in await repo.read("composer.json")

    # Update holt neue Commits
    work = tmp_path / "work"
    run(tmp_path, "clone", "-q", str(bare), str(work))
    commit(work, {"b.txt": "neu"}, "Remote-Commit")
    run(work, "push", "-q", "origin", "main")
    await mirror.update_mirror(pid, f"file://{bare}", None)
    assert (await git.analyze(repo, "main"))["head_commit"]["message"] == "Remote-Commit"

    assert mirror.remove_mirror(pid) and not path.exists()
    assert not mirror.remove_mirror(pid)


async def test_mirror_rejects_credentials_in_url_and_redacts(tmp_path, data_dir):
    with pytest.raises(git.GitError):
        await mirror.update_mirror(uuid.uuid4(), "https://anna:pw@example.org/x.git", None)
    with pytest.raises(git.GitError) as exc:
        await mirror.update_mirror(uuid.uuid4(), f"file://{tmp_path}/fehlt-geheimes-token-123.git",
                                   ("anna", "geheimes-token-123"))
    assert "geheimes-token-123" not in str(exc.value)


async def test_remove_mirror_stays_inside_repos_dir(tmp_path, data_dir):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    (data_dir / "repos").mkdir()
    pid = uuid.uuid4()
    (data_dir / "repos" / f"{pid}.git").symlink_to(outside)
    mirror.remove_mirror(pid)
    assert (outside / "keep.txt").exists()


# --- Analyzer --------------------------------------------------------------------------------------------------


async def test_stack_analyzers(tmp_path):
    stack = await analyzers.analyze_stack(git.Repo(path=str(make_repo(tmp_path))))
    assert stack["languages"] == ["php", "python"]
    c = stack["composer"]
    assert c["name"] == "acme/shop" and c["php"] == "^8.2"
    assert set(c["require"]) == {"symfony/framework-bundle", "contao/core-bundle", "acme/fresh"}  # ohne php/ext-*
    assert c["require_dev"] == {"phpunit/phpunit": "^10.5"}
    assert c["locked"]["symfony/framework-bundle"] == "v7.1.3"
    sf = stack["symfony"]
    assert sf["version"] == "v7.1.3"
    assert sf["bundles"] == ["FrameworkBundle", "ContaoCoreBundle", "AcmeShopBundle"]
    ct = stack["contao"]
    assert ct["version"] == "5.3.10"
    tables = {t["table"]: t for t in ct["dca_tables"]}
    assert tables["tl_product"]["fields"] == 3 and tables["tl_product"]["file"] == "contao/dca/tl_product.php"
    assert tables["tl_news"]["fields"] == 2
    py = stack["pyproject"]
    assert py["name"] == "acme-tool" and py["path"] == "tools/pyproject.toml"
    assert py["dependencies"][0] == "httpx>=0.27" and py["dev_dependencies"] == ["pytest>=8"]
    assert py["locked"] == {"httpx": "0.27.2", "pytest": "8.3.0"}


async def test_stack_mirror_reads_via_git(tmp_path, data_dir):
    path = await mirror.update_mirror(uuid.uuid4(), f"file://{_bare(tmp_path)}", None)
    stack = await analyzers.analyze_stack(git.Repo(git_dir=str(path)))
    assert stack["composer"]["name"] == "acme/shop" and len(stack["contao"]["dca_tables"]) == 2


def test_dca_and_requirement_parsing():
    assert analyzers.dca_table("<?php $GLOBALS['TL_DCA']['tl_x']['config'] = [];", "tl_x.php")["fields"] == 0
    assert analyzers.parse_requirement("Pydantic_Core[email]==2.0 ; python_version<'3.13'") == (
        "pydantic-core", "==2.0")
    assert analyzers.parse_requirement("# Kommentar") is None


async def test_poetry_pyproject(tmp_path):
    repo = tmp_path / "p"
    repo.mkdir()
    run(repo, "init", "-q", "-b", "main")
    commit(repo, {"pyproject.toml": '[tool.poetry]\nname = "alt"\n[tool.poetry.dependencies]\npython = "^3.11"\n'
                  'requests = "^2.31"\n[tool.poetry.group.dev.dependencies]\npytest = "7.4.0"\n',
                  "poetry.lock": '[[package]]\nname = "requests"\nversion = "2.31.0"\n'}, "init")
    py = (await analyzers.analyze_stack(git.Repo(path=str(repo))))["pyproject"]
    assert py["name"] == "alt" and py["lock_file"] == "poetry.lock" and py["locked"] == {"requests": "2.31.0"}
    assert deps.direct_dependencies({"pyproject": py}) == [("pypi", "requests", "2.31.0"), ("pypi", "pytest", "7.4.0")]


async def test_broken_manifest_is_reported(tmp_path):
    repo = tmp_path / "b"
    repo.mkdir()
    run(repo, "init", "-q", "-b", "main")
    commit(repo, {"composer.json": "{kaputt", "pyproject.toml": "[project\n"}, "init")
    stack = await analyzers.analyze_stack(git.Repo(path=str(repo)))
    assert stack["composer"] is None and stack["pyproject"] is None and len(stack["errors"]) == 2


# --- Abhängigkeiten --------------------------------------------------------------------------------------------


def test_severity_and_stable_versions():
    assert deps.severity("1.2.3", "2.0.0") == "major"
    assert deps.severity("v7.1.3", "v7.2.1") == "minor"
    assert deps.severity("5.3.10", "5.3.12") == "patch"
    assert deps.severity("2.0.0", "2.0.0") is None
    assert deps.severity("2.1.0", "2.0.0") is None
    assert deps.severity("dev-main", "2.0.0") is None
    assert deps.newest_stable(["v8.0.0-RC1", "v7.2.1", "dev-main", "7.10.0", "1.0.0b1"]) == "7.10.0"


async def test_check_outdated_with_cache(tmp_path, session, registry):
    stack = await analyzers.analyze_stack(git.Repo(path=str(make_repo(tmp_path))))
    result = await deps.check_outdated(session, stack)
    outdated = {d["name"]: d for d in result["outdated"]}
    assert outdated["symfony/framework-bundle"] == {"ecosystem": "composer", "name": "symfony/framework-bundle",
                                                   "current": "v7.1.3", "latest": "v7.2.1", "severity": "minor"}
    assert outdated["contao/core-bundle"]["severity"] == "patch"
    assert outdated["phpunit/phpunit"]["severity"] == "major"
    assert outdated["httpx"]["latest"] == "0.28.1"  # 1.0.0b1 und gelöschtes (yanked) 0.29.0 zählen nicht
    assert outdated["pytest"]["severity"] == "major"
    assert "acme/fresh" not in outdated and "pydantic-core" not in outdated and "symfony/yaml" not in outdated
    assert [d["severity"] for d in result["outdated"]] == sorted(
        (d["severity"] for d in result["outdated"]), key=["major", "minor", "patch"].index)
    assert result["error"] is None  # 404 (unbekanntes Paket) ist kein Fehler
    first = len(registry)
    assert first == 7  # uncached/noversion ohne Version → nicht geprüft

    await deps.check_outdated(session, stack)
    assert len(registry) == first  # 24-h-Cache
    await session.execute(DependencyCache.__table__.update().values(fetched_at=datetime.now(UTC) - timedelta(hours=25)))
    await session.commit()
    await deps.check_outdated(session, stack)
    assert len(registry) == 2 * first
    assert await deps.check_outdated(session, {"languages": []}) is None


async def test_check_outdated_registry_down(tmp_path, session, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(deps, "http_client", lambda: httpx.AsyncClient(transport=registry_transport(calls, down=True)))
    stack = await analyzers.analyze_stack(git.Repo(path=str(make_repo(tmp_path))))
    result = await deps.check_outdated(session, stack)
    assert result["outdated"] == [] and result["error"].startswith("7 Pakete nicht abrufbar")
    assert await session.scalar(select(func.count()).select_from(DependencyCache)) == 0  # Fehler nicht cachen


# --- Snapshot / Zusammenfassung / Stale -------------------------------------------------------------------------


def test_stale_and_summary():
    now = datetime(2026, 12, 8, tzinfo=UTC)
    assert stale_info((now - timedelta(days=31)).isoformat(), now) == (True, 31)
    assert stale_info((now - timedelta(days=29)).isoformat(), now) == (False, 29)
    assert stale_info(None, now) == (False, None)
    data = {
        "git": {"head_branch": "main", "head_commit": {"message": "Fix"}, "commits_30d": 1,
                "uncommitted": {"modified": 2, "untracked": 0, "files": []}, "branches": [{}, {}]},
        "remote": {"open_issues": 1, "open_prs": 2, "ci": {"state": "failure"}, "latest_release": {"tag": "v1"}},
        "dependencies": {"outdated": [{"severity": "major"}, {"severity": "patch"}]},
        "stale": True, "stale_days": 40,
    }
    text = summarize(data)
    assert text.startswith("Letzter Commit vor 40 Tagen auf main („Fix“); 1 Commit in 30 Tagen")
    for part in ("nicht committet: 2 geändert, 0 neu", "2 Branches", "1 offenes Issue, 2 offene PRs",
                 "CI fehlgeschlagen", "letztes Release v1", "2 veraltete Abhängigkeiten (1 Major)",
                 "lange nicht verändert"):
        assert part in text
    assert summarize({"git": None}) == "Git-Analyse nicht verfügbar."


async def test_sync_local_project(tmp_path, session, data_dir, registry):
    path = make_repo(tmp_path, old=True)
    project = Project(name="shop", local_path=str(path))
    session.add(project)
    await session.commit()
    result = await sync_project(session, project.id)
    assert result["status"] == "idle" and result["errors"] == []
    await session.refresh(project)
    assert project.default_branch == "main" and project.last_synced_at and project.sync_error is None
    snap = await session.get(ProjectSnapshot, uuid.UUID(result["snapshot_id"]))
    d = snap.data
    assert set(d) == {"git", "remote", "stack", "dependencies", "stale", "stale_days"}
    assert d["remote"] is None and d["stale"] is True and d["stale_days"] == 60
    assert "locked" not in d["stack"]["composer"] and "locked" not in d["stack"]["pyproject"]
    assert len(d["dependencies"]["outdated"]) == 5
    assert "lange nicht verändert" in snap.summary
    assert not (data_dir / "repos").exists()  # lokale Projekte bekommen keinen Mirror


async def test_sync_remote_only_with_mirror(tmp_path, session, data_dir, registry, host):
    host.clone_url = f"file://{_bare(tmp_path)}"
    await _connection(session)
    project = Project(name="shop", connection="fj", repo="acme/shop")
    session.add(project)
    await session.commit()
    result = await sync_project(session, project.id)
    assert result["status"] == "idle", result
    snap = await session.get(ProjectSnapshot, uuid.UUID(result["snapshot_id"]))
    r = snap.data["remote"]
    assert (r["open_issues"], r["open_prs"]) == (2, 1)
    assert r["ci"] == {"state": "failure", "ref": "main", "details": ["tests: failure"]}
    assert r["latest_release"]["tag"] == "v1.2" and r["items"][1]["draft"] is True
    assert snap.data["git"]["source"] == "mirror" and snap.data["stack"]["composer"]["name"] == "acme/shop"
    assert (mirror.mirror_path(project.id) / "HEAD").is_file()
    assert "geheimes-token-123" not in json.dumps(snap.data)


async def test_sync_partial_failures(tmp_path, session, data_dir, monkeypatch, host):
    monkeypatch.setattr(deps, "http_client", lambda: httpx.AsyncClient(transport=registry_transport([], down=True)))
    host.ci_fail = RepoHostError("CI nicht erreichbar", 502)
    await _connection(session)
    path = make_repo(tmp_path)
    project = Project(name="shop", local_path=str(path), connection="fj", repo="acme/shop")
    session.add(project)
    await session.commit()
    result = await sync_project(session, project.id)
    assert result["status"] == "error"
    await session.refresh(project)
    assert "Remote: CI nicht erreichbar" in project.sync_error and "Abhängigkeiten: 7 Pakete" in project.sync_error
    snap = await session.get(ProjectSnapshot, uuid.UUID(result["snapshot_id"]))
    assert snap.data["git"]["commits_30d"] == 4 and snap.data["remote"]["open_issues"] == 2
    assert snap.data["remote"]["ci"] is None and "error" not in snap.data["remote"]

    # Remote ganz weg + lokales Repo gelöscht: trotzdem Snapshot
    host.fail = RepoHostError("Forgejo nicht erreichbar", 502)
    import shutil
    shutil.rmtree(path)
    result = await sync_project(session, project.id)
    await session.refresh(project)
    assert result["status"] == "error" and "Lokales Repository nicht lesbar" in project.sync_error
    snap = await session.get(ProjectSnapshot, uuid.UUID(result["snapshot_id"]))
    assert snap.data["git"] is None and snap.data["remote"] is None and snap.summary.startswith("Git-Analyse")


async def test_sync_rate_limited_and_missing_connection(tmp_path, session, data_dir, registry, host):
    host.fail = RepoHostError("GitHub-API-Rate-Limit fast erschöpft", 429)
    await _connection(session)
    project = Project(name="shop", local_path=str(make_repo(tmp_path)), connection="fj", repo="acme/shop")
    other = Project(name="weg", local_path=str(project.local_path), connection="nix", repo="a/b")
    session.add_all([project, other])
    await session.commit()
    assert (await sync_project(session, project.id))["status"] == "rate_limited"
    result = await sync_project(session, other.id)
    await session.refresh(other)
    assert result["status"] == "error" and "Verbindung: Verbindung „nix“ nicht gefunden" in other.sync_error


async def test_sync_lock_and_unknown_project(tmp_path, session, data_dir):
    project = Project(name="shop", local_path=str(make_repo(tmp_path)))
    session.add(project)
    await session.commit()
    async with session.bind.connect() as conn:
        from sqlalchemy import text
        await conn.scalar(text("SELECT pg_advisory_lock(:k)"), {"k": _lock_key(project.id)})
        with pytest.raises(ProjectBusy):
            await sync_project(session, project.id)
        await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _lock_key(project.id)})
        await conn.commit()
    with pytest.raises(LookupError):
        await sync_project(session, uuid.uuid4())


async def test_sync_unexpected_error_sets_status(tmp_path, session, data_dir, monkeypatch):
    async def boom(*a, **kw):
        raise RuntimeError("Bumm")

    monkeypatch.setattr(analyzers, "analyze_stack", boom)
    project = Project(name="shop", local_path=str(make_repo(tmp_path)))
    session.add(project)
    await session.commit()
    with pytest.raises(RuntimeError):
        await sync_project(session, project.id)
    await session.refresh(project)
    assert project.sync_status == "error" and "Bumm" in project.sync_error


# --- Worker ----------------------------------------------------------------------------------------------------


async def test_worker_jobs(tmp_path, session, data_dir, registry):
    project = Project(name="shop", local_path=str(make_repo(tmp_path)))
    session.add(project)
    await session.commit()
    assert (await worker.sync_project({}, str(project.id)))["status"] == "idle"
    assert await worker.sync_project({}, str(uuid.uuid4())) == {"status": "gelöscht"}

    class Redis:
        def __init__(self):
            self.jobs = []

        async def enqueue_job(self, name, *args, _job_id=None):
            self.jobs.append((name, args, _job_id))

    redis = Redis()
    assert await worker.sync_all_projects({"redis": redis}) == {"queued": 1}
    assert redis.jobs == [("sync_project", (str(project.id),), f"sync_project:{project.id}")]
    await session.refresh(project)
    assert project.sync_status == "queued"
    assert worker.sync_project in worker.WorkerSettings.functions
    assert worker.WorkerSettings.cron_jobs[0].coroutine is worker.sync_all_projects


async def test_worker_busy_retries(tmp_path, session, monkeypatch):
    async def busy(session, project_id):
        raise ProjectBusy("x")

    monkeypatch.setattr("app.services.projects.sync.sync_project", busy)
    from arq import Retry
    with pytest.raises(Retry):
        await worker.sync_project({}, str(uuid.uuid4()))


# --- API -------------------------------------------------------------------------------------------------------


async def test_connections_endpoints(auth, session, host):
    await _connection(session)
    await _connection(session, "nc", "nextcloud")
    r = await auth.get("/connections")
    assert r.status_code == 200
    assert [c["name"] for c in r.json()] == ["fj", "nc"]
    assert set(r.json()[0]) == {"name", "type", "base_url", "status", "last_check_at"}
    assert "GEHEIM" not in r.text and "anna" not in r.text
    r = await auth.get("/connections/fj/repos")
    assert r.status_code == 200 and [x["full_name"] for x in r.json()] == ["acme/shop", "acme/blog"]
    assert (await auth.get("/connections/nc/repos")).status_code == 422
    assert (await auth.get("/connections/nix/repos")).status_code == 404
    host.fail = None

    async def down(session, name):
        raise RepoHostError("Forgejo nicht erreichbar", 502)

    import app.api.routes.projects as routes
    routes.repohost.get_repo_host, orig = down, routes.repohost.get_repo_host
    try:
        r = await auth.get("/connections/fj/repos")
    finally:
        routes.repohost.get_repo_host = orig
    assert r.status_code == 502 and r.json()["detail"] == "Forgejo nicht erreichbar"


async def test_projects_crud_and_validation(auth, session, tmp_path, enqueued, data_dir):
    path = make_repo(tmp_path)
    await _connection(session)
    await _connection(session, "nc", "nextcloud")
    (tmp_path / "plain").mkdir()
    for body, status in [
        ({"name": "x"}, 422),  # weder lokal noch remote
        ({"name": "x", "local_path": "relativ"}, 422),
        ({"name": "x", "local_path": str(tmp_path / "fehlt")}, 422),
        ({"name": "x", "local_path": str(tmp_path / "plain")}, 422),
        ({"name": "x", "connection": "fj"}, 422),
        ({"name": "x", "connection": "fj", "repo": "kein-slash"}, 422),
        ({"name": "x", "connection": "nix", "repo": "a/b"}, 422),
        ({"name": "x", "connection": "nc", "repo": "a/b"}, 422),
        ({"name": "", "local_path": str(path)}, 422),
    ]:
        r = await auth.post("/projects", json=body)
        assert r.status_code == status, (body, r.text)
    assert enqueued == []

    r = await auth.post("/projects", json={"name": "shop", "local_path": str(path) + "/", "description": "Shop",
                                           "connection": "fj", "repo": "acme/shop"})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["local_path"] == str(path) and p["sync_status"] == "queued" and p["status"] is None
    assert p["summary"] is None and p["knowledge_source_id"]
    source = await session.get(DataSource, uuid.UUID(p["knowledge_source_id"]))
    assert source.name == "shop" and source.path == str(path) and "docs/**" in source.include
    assert ("sync", uuid.UUID(p["id"])) in enqueued and ("index", source.id) in enqueued
    assert (await auth.post("/projects", json={"name": "shop", "local_path": str(path)})).status_code == 409

    # ohne Doku-Index, Remote-only
    r = await auth.post("/projects", json={"name": "blog", "connection": "fj", "repo": "acme/blog",
                                           "index_docs": False})
    assert r.status_code == 201 and r.json()["knowledge_source_id"] is None
    blog = r.json()["id"]

    r = await auth.get("/projects")
    assert [x["name"] for x in r.json()] == ["blog", "shop"]
    assert "status" not in r.json()[0]
    assert (await auth.get(f"/projects/{p['id']}/status")).status_code == 404
    assert (await auth.get(f"/projects/{p['id']}/status")).json()["detail"] == "Noch nicht analysiert"
    assert (await auth.get(f"/projects/{uuid.uuid4()}")).status_code == 404

    # PATCH
    enqueued.clear()
    r = await auth.patch(f"/projects/{p['id']}", json={"name": "Shop2", "description": None})
    assert r.status_code == 200 and r.json()["name"] == "Shop2" and r.json()["description"] is None
    await session.refresh(source)
    assert source.name == "Shop2" and enqueued == []  # Ort unverändert → kein Abgleich
    assert (await auth.patch(f"/projects/{p['id']}", json={"name": "blog"})).status_code == 409
    assert (await auth.patch(f"/projects/{p['id']}", json={"local_path": "relativ"})).status_code == 422
    assert (await auth.patch(f"/projects/{blog}", json={"connection": None, "repo": None})).status_code == 422
    r = await auth.patch(f"/projects/{p['id']}", json={"connection": None, "repo": None})
    assert r.status_code == 200 and r.json()["connection"] is None and enqueued == [("sync", uuid.UUID(p["id"]))]

    # DELETE: Snapshots, Mirror, Wissensquelle weg; lokale Dateien bleiben
    session.add(ProjectSnapshot(project_id=uuid.UUID(p["id"]), data={}, summary="x"))
    await session.commit()
    mirror_dir = mirror.mirror_path(uuid.UUID(blog))
    mirror_dir.mkdir(parents=True)
    assert (await auth.delete(f"/projects/{p['id']}")).status_code == 204
    assert (await auth.delete(f"/projects/{blog}")).status_code == 204
    assert not mirror_dir.exists() and (path / ".git").is_dir() and (path / "a.txt").exists()
    assert await session.scalar(select(func.count()).select_from(ProjectSnapshot)) == 0
    assert await session.get(DataSource, source.id, populate_existing=True) is None
    assert (await auth.delete(f"/projects/{p['id']}")).status_code == 404


async def test_existing_source_name_is_not_reused(auth, session, tmp_path, enqueued):
    session.add(DataSource(name="shop", kind="local", path=str(tmp_path)))
    await session.commit()
    r = await auth.post("/projects", json={"name": "shop", "local_path": str(make_repo(tmp_path))})
    assert r.status_code == 201 and r.json()["knowledge_source_id"] is None


async def test_project_status_snapshots_issues_sync(auth, session, tmp_path, data_dir, registry, host, enqueued):
    await _connection(session)
    r = await auth.post("/projects", json={"name": "shop", "local_path": str(make_repo(tmp_path)),
                                           "connection": "fj", "repo": "acme/shop", "index_docs": False})
    pid = r.json()["id"]
    await sync_project(session, uuid.UUID(pid))
    host.issues = [issue(1)]
    await sync_project(session, uuid.UUID(pid))

    r = await auth.get("/projects")
    item = r.json()[0]
    assert item["open_issues"] == 1 and item["open_prs"] == 0 and item["uncommitted_count"] == 2
    assert item["outdated_count"] == 5 and item["stale"] is False and item["summary"] and item["last_commit_at"]
    r = await auth.get(f"/projects/{pid}")
    assert r.json()["status"]["data"]["git"]["head_branch"] == "main"
    r = await auth.get(f"/projects/{pid}/status")
    assert set(r.json()) == {"created_at", "summary", "data"}
    snaps = (await auth.get(f"/projects/{pid}/snapshots")).json()
    assert len(snaps) == 2 and [s["open_issues"] for s in snaps] == [1, 2]  # neueste zuerst
    assert set(snaps[0]) == {"id", "created_at", "summary", "commits_30d", "open_issues", "open_prs",
                             "outdated_count", "uncommitted_count"}
    assert len((await auth.get(f"/projects/{pid}/snapshots?limit=1")).json()) == 1
    host.issues = [issue(1), issue(2, "pr")]
    await sync_project(session, uuid.UUID(pid))
    assert [i["number"] for i in (await auth.get(f"/projects/{pid}/issues")).json()] == [1, 2]
    assert [i["number"] for i in (await auth.get(f"/projects/{pid}/issues?kind=pr")).json()] == [2]
    assert (await auth.get(f"/projects/{pid}/issues?state=closed")).json() == []

    enqueued.clear()
    r = await auth.post(f"/projects/{pid}/sync")
    assert r.status_code == 202 and r.json() == {"status": "queued"} and enqueued == [("sync", uuid.UUID(pid))]


async def test_sync_enqueue_failure(auth, session, tmp_path, monkeypatch):
    async def down(project_id):
        raise OSError("Redis weg")

    monkeypatch.setattr(worker, "enqueue_sync", down)
    r = await auth.post("/projects", json={"name": "shop", "local_path": str(make_repo(tmp_path)),
                                           "index_docs": False})
    assert r.status_code == 201
    p = (await auth.get(f"/projects/{r.json()['id']}")).json()
    assert p["sync_status"] == "error" and "Redis" in p["sync_error"]
    assert (await auth.post(f"/projects/{p['id']}/sync")).status_code == 503


async def test_projects_require_token(client):
    for url in ("/projects", "/connections"):
        assert (await client.get(url)).status_code == 401


# --- Tools im Chat ---------------------------------------------------------------------------------------------


async def test_chat_project_tools(auth, session, tmp_path, data_dir, registry, host):
    await _connection(session)
    shop = Project(name="hermann-shop", local_path=str(make_repo(tmp_path)), connection="fj", repo="acme/shop")
    old_dir = tmp_path / "alt"
    old_dir.mkdir()
    old = Project(name="altprojekt", local_path=str(make_repo(old_dir, old=True, dirty=False)))
    new = Project(name="neu", local_path=shop.local_path)
    session.add_all([shop, old, new])
    await session.commit()
    await sync_project(session, shop.id)
    await sync_project(session, old.id)
    calls = [
        ("list_projects", {}),
        ("get_project_status", {"project": "Shop"}),  # Teilname, andere Schreibweise
        ("get_open_items", {"project": "hermann-shop"}),
        ("get_outdated_dependencies", {}),
        ("find_stale_projects", {"days": 30}),
        ("get_project_history", {"project": "hermann-shop", "days": 30}),
        ("get_project_status", {"project": "gibtsnicht"}),
        ("get_project_status", {"project": "neu"}),
    ]
    seen = {}

    async def stream(messages, info: AgentInfo):
        returns = _tool_returns(messages)
        seen["instructions"] = info.instructions
        if len(returns) < len(calls):
            name, args = calls[len(returns)]
            yield {0: DeltaToolCall(name, json.dumps(args), tool_call_id=f"c{len(returns)}")}
        else:
            seen["returns"] = returns
            yield "Zusammenfassung."

    with agent.override(model=FunctionModel(stream_function=stream)):
        events = parse_sse((await auth.post("/chat", json={"message": "Wie steht hermann-shop?"})).text)
    assert events[-1][0] == "done"
    lst, status, items, outdated, stale, history, unknown, fresh = seen["returns"]
    assert "hermann-shop (lokal, fj:acme/shop)" in lst and "neu" in lst and "noch nicht analysiert" in lst
    assert "Projekt hermann-shop" in status and "feature +2/-1" in status and "CI (main): failure" in status
    assert "Symfony v7.1.3" in status and "tl_product (3 Felder)" in status and "Major 2" in status
    assert "Issue #1: Aufgabe 1 [bug]" in items and "PR #2: Neue Kasse (Entwurf)" in items
    assert "Nicht committete Änderungen: 1 geändert, 1 neu" in items
    assert "symfony/framework-bundle (composer): v7.1.3 → v7.2.1 (minor)" in outdated
    assert "altprojekt: keine Abhängigkeiten" not in outdated and "neu: noch nicht analysiert" in outdated
    assert "- altprojekt: letzter Commit" in stale and "Aktiv: hermann-shop" in stale and "Ohne Daten: neu" in stale
    assert "Verlauf hermann-shop (1 Snapshots" in history and "Issues 2, PRs 1" in history
    assert "gibtsnicht" in unknown and "hermann-shop" in unknown
    assert "noch nicht analysiert" in fresh
    for tool in ("get_project_status", "get_outdated_dependencies", "knowledge_search", "source=<Projektname>"):
        assert tool in seen["instructions"]


async def test_chat_project_tools_empty(auth):
    seen = {}

    async def stream(messages, info: AgentInfo):
        if not (returns := _tool_returns(messages)):
            yield {0: DeltaToolCall("list_projects", "{}", tool_call_id="c1")}
        else:
            seen["returns"] = returns
            yield "Keine."

    with agent.override(model=FunctionModel(stream_function=stream)):
        await auth.post("/chat", json={"message": "Welche Projekte?"})
    assert seen["returns"] == ["Es sind noch keine Projekte registriert."]

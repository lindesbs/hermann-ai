"""Abgleich eines Projekts (ADR-0007, Vertrag „Hintergrund“).

Reihenfolge: Mirror (nur Remote-only) → Git-Analyse → Remote (Issues/PRs/Release/CI) → Stack → Abhängigkeiten →
Snapshot. Teilfehler landen in `sync_error`, der Snapshot wird mit den übrigen Teilen trotzdem gespeichert.
Je Projekt höchstens ein Lauf (Postgres-Advisory-Lock, gilt auch zwischen mehreren Workern).
"""
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations import repohost
from app.integrations.repohost import RepoHost, RepoHostError
from app.models import Project, ProjectSnapshot
from app.services.projects import analyzers, deps, git, mirror
from app.services.projects.snapshot import stale_info, summarize

log = logging.getLogger(__name__)

LOCK_NAMESPACE = 0x5052  # unterscheidet die Lock-Schlüssel von denen der Wissensquellen
ISSUE_LIMIT = 100


class ProjectBusy(Exception):
    """Für dieses Projekt läuft bereits ein Abgleich."""


class RateLimited(Exception):
    pass


def _lock_key(project_id: uuid.UUID) -> int:
    return int.from_bytes(project_id.bytes[:8], "big", signed=True) ^ LOCK_NAMESPACE


def _is_rate_limit(exc: RepoHostError) -> bool:
    return exc.status_code == 429 or "rate" in exc.message.lower()


async def sync_project(session: AsyncSession, project_id: uuid.UUID) -> dict:
    """Projekt abgleichen. Wirft ProjectBusy (Lauf aktiv) bzw. LookupError (Projekt unbekannt)."""
    async with session.bind.connect() as lock_conn:  # eigene Verbindung: Session-Lock überdauert Commits
        if not await lock_conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _lock_key(project_id)}):
            raise ProjectBusy(str(project_id))
        try:
            return await _sync_locked(session, project_id)
        finally:
            await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _lock_key(project_id)})
            await lock_conn.commit()


async def _remote(host: RepoHost, project: Project) -> dict:
    """`remote`-Teil. Issues/PRs sind Pflicht (Fehler → Exception), Release und CI optional."""
    items = await host.list_issues(project.repo, "open", ISSUE_LIMIT)
    remote = {
        "open_issues": sum(1 for i in items if i.kind == "issue"),
        "open_prs": sum(1 for i in items if i.kind == "pr"),
        "latest_release": None, "ci": None,
        "items": [i.model_dump(mode="json") for i in items],
    }
    try:
        if release := await host.latest_release(project.repo):
            remote["latest_release"] = {"tag": release.tag, "published_at": release.published_at.isoformat()
                                        if release.published_at else None, "url": release.url}
        ref = project.default_branch or (await host.get_repo(project.repo)).default_branch
        ci = await host.ci_status(project.repo, ref)
        remote["ci"] = {"state": ci.state, "ref": ci.ref, "details": ci.details}
    except RepoHostError as exc:
        if _is_rate_limit(exc):
            raise
        remote["error"] = exc.message
    return remote


async def _sync_locked(session: AsyncSession, project_id: uuid.UUID) -> dict:
    project = await session.get(Project, project_id, populate_existing=True)
    if project is None:
        raise LookupError(str(project_id))
    project.sync_status, project.sync_error = "syncing", None
    await session.commit()
    try:
        return await _run(session, project)
    except Exception as exc:
        log.exception("Abgleich von %s fehlgeschlagen", project.name)
        await session.rollback()
        project.sync_status, project.sync_error = "error", f"Abgleich fehlgeschlagen: {exc}"[:1000]
        await session.commit()
        raise


async def _run(session: AsyncSession, project: Project) -> dict:
    errors: list[str] = []
    rate_limited = False
    data: dict = {"git": None, "remote": None, "stack": None, "dependencies": None, "stale": False,
                  "stale_days": None}

    host: RepoHost | None = None
    if project.connection and project.repo:
        try:
            host = await repohost.get_repo_host(session, project.connection)
        except RepoHostError as exc:
            errors.append(f"Verbindung: {exc.message}")

    repo: git.Repo | None = None
    if project.local_path:
        if await git.is_work_tree(project.local_path):
            repo = git.Repo(path=project.local_path)
        else:
            errors.append(f"Lokales Repository nicht lesbar: {project.local_path}")
    elif host:
        try:
            info = await host.get_repo(project.repo)
            project.default_branch = project.default_branch or info.default_branch
            repo = git.Repo(git_dir=str(await mirror.update_mirror(project.id, info.clone_url, host.clone_auth())))
        except (RepoHostError, git.GitError, OSError) as exc:
            if isinstance(exc, RepoHostError) and _is_rate_limit(exc):
                rate_limited = True
            errors.append(f"Mirror: {getattr(exc, 'message', exc)}")
            if (mirror.mirror_path(project.id) / "HEAD").is_file():  # alter Stand ist besser als keiner
                repo = git.Repo(git_dir=str(mirror.mirror_path(project.id)))

    if repo:
        try:
            project.default_branch = project.default_branch or await git.detect_default_branch(repo)
            data["git"] = await git.analyze(repo, project.default_branch)
        except (git.GitError, OSError, ValueError) as exc:
            errors.append(f"Git: {exc}")

    if host and not rate_limited:
        try:
            data["remote"] = await _remote(host, project)
            if data["remote"].get("error"):
                errors.append(f"Remote: {data['remote'].pop('error')}")
        except RepoHostError as exc:
            rate_limited = _is_rate_limit(exc)
            errors.append(f"Remote: {exc.message}")

    if repo:
        try:
            data["stack"] = await analyzers.analyze_stack(repo)
            for err in data["stack"].get("errors") or []:
                errors.append(f"Analyse: {err}")
            data["dependencies"] = await deps.check_outdated(session, data["stack"])
            if data["dependencies"] and data["dependencies"]["error"]:
                errors.append(f"Abhängigkeiten: {data['dependencies']['error']}")
        except (git.GitError, OSError) as exc:
            errors.append(f"Analyse: {exc}")
        for part in ("composer", "pyproject"):  # Lock-Versionen nur für den Abgleich, nicht im Snapshot
            if data["stack"] and data["stack"].get(part):
                data["stack"][part].pop("locked", None)

    data["stale"], data["stale_days"] = stale_info((data["git"] or {}).get("last_commit_at"))
    snapshot = ProjectSnapshot(project_id=project.id, data=data, summary=summarize(data))
    session.add(snapshot)
    project.sync_status = "rate_limited" if rate_limited else "error" if errors else "idle"
    project.sync_error = "; ".join(errors)[:2000] or None
    project.last_synced_at = datetime.now(UTC)
    await session.commit()
    return {"status": project.sync_status, "errors": errors, "snapshot_id": str(snapshot.id)}

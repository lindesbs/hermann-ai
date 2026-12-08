"""Projekte und Repo-Verbindungen (Phase 5). Vertrag: docs/development/phase5-contract.md."""
import logging
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import worker
from app.api.deps import SessionDep
from app.api.routes.knowledge import _enqueue as enqueue_source  # gleiche Fehlerbehandlung wie /sources
from app.integrations import repohost
from app.integrations.repohost import RepoHostError, RepoInfo
from app.models import Connection, DataSource, Project, ProjectSnapshot
from app.services import projects
from app.services.projects import mirror

log = logging.getLogger(__name__)
router = APIRouter()

ENQUEUE_FAILED = "Abgleich konnte nicht eingereiht werden (Redis bzw. Worker nicht erreichbar)."
NOT_ANALYZED = "Noch nicht analysiert"


# --- Verbindungen ----------------------------------------------------------------------------------------------


class ConnectionOut(BaseModel):
    name: str
    type: str
    base_url: str
    status: str
    last_check_at: datetime | None


@router.get("/connections", response_model=list[ConnectionOut])
async def list_connections(session: SessionDep):
    return (await session.scalars(select(Connection).order_by(Connection.name))).all()


@router.get("/connections/{name}/repos", response_model=list[RepoInfo])
async def list_connection_repos(name: str, session: SessionDep):
    conn = await session.scalar(select(Connection).where(Connection.name == name))
    if conn is None:
        raise HTTPException(404, f"Verbindung „{name}“ nicht gefunden")
    if conn.type not in projects.REPO_TYPES:
        raise HTTPException(422, f"Verbindung „{name}“ ist keine GitHub- oder Forgejo-Verbindung.")
    try:
        host = await repohost.get_repo_host(session, name)
        return await host.list_repos()
    except RepoHostError as exc:
        raise HTTPException(exc.status_code, exc.message) from None


# --- Projekte --------------------------------------------------------------------------------------------------


class ProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    local_path: str | None
    connection: str | None
    repo: str | None
    default_branch: str | None
    knowledge_source_id: uuid.UUID | None
    sync_status: str
    sync_error: str | None
    last_synced_at: datetime | None
    created_at: datetime
    summary: str | None = None
    last_commit_at: datetime | None = None
    open_issues: int | None = None
    open_prs: int | None = None
    uncommitted_count: int | None = None
    outdated_count: int | None = None
    stale: bool | None = None


class StatusOut(BaseModel):
    created_at: datetime
    summary: str
    data: dict[str, Any]


class ProjectDetail(ProjectOut):
    status: StatusOut | None = None


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    local_path: str | None = Field(default=None, max_length=1000)
    connection: str | None = Field(default=None, max_length=100)
    repo: str | None = Field(default=None, max_length=200)
    index_docs: bool = True


class ProjectPatch(BaseModel):
    """Felder weglassen = unverändert; local_path/connection/repo/description = null entfernt den Wert."""
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    local_path: str | None = Field(default=None, max_length=1000)
    connection: str | None = Field(default=None, max_length=100)
    repo: str | None = Field(default=None, max_length=200)


class SnapshotOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    summary: str
    commits_30d: int | None
    open_issues: int | None
    open_prs: int | None
    outdated_count: int | None
    uncommitted_count: int | None


def _out(project: Project, snapshot: ProjectSnapshot | None, detail: bool = False) -> ProjectOut:
    cls = ProjectDetail if detail else ProjectOut
    out = cls.model_validate(project, from_attributes=True)
    if snapshot is not None:
        figures = projects.key_figures(snapshot.data)
        out.summary = snapshot.summary
        for key in ("last_commit_at", "open_issues", "open_prs", "uncommitted_count", "outdated_count", "stale"):
            value = figures[key]
            setattr(out, key, datetime.fromisoformat(value) if key == "last_commit_at" and value else value)
        if detail:
            out.status = _status(snapshot)
    return out


def _status(snapshot: ProjectSnapshot) -> StatusOut:
    return StatusOut(created_at=snapshot.created_at, summary=snapshot.summary, data=snapshot.data)


async def _get(session, project_id: uuid.UUID) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "Projekt nicht gefunden")
    return project


async def _latest(session, project: Project) -> ProjectSnapshot | None:
    return (await projects.latest_snapshots(session, [project.id])).get(project.id)


async def _enqueue(session, project: Project) -> bool:
    """Status queued + Job einreihen; ohne Redis: status error mit Meldung."""
    project.sync_status, project.sync_error = "queued", None
    await session.commit()
    try:
        await worker.enqueue_sync(project.id)
        return True
    except Exception as exc:  # noqa: BLE001 – Redis-/Verbindungsfehler
        log.warning("Einreihen fehlgeschlagen: %s", exc)
        project.sync_status, project.sync_error = "error", ENQUEUE_FAILED
        await session.commit()
        return False


async def _check_name(session, name: str, current: Project | None = None) -> None:
    if (current is None or name != current.name) and await session.scalar(select(Project).where(Project.name == name)):
        raise HTTPException(409, f"Ein Projekt mit dem Namen „{name}“ existiert bereits.")


async def _validated_location(session, local_path: str | None, connection: str | None, repo: str | None) -> str | None:
    try:
        await projects.validate_remote(session, connection, repo)
        if not local_path and not connection:
            raise ValueError("Bitte ein lokales Repository (local_path) oder ein Remote-Repo (connection + repo) "
                             "angeben.")
        path = await projects.validate_local_path(local_path) if local_path else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return path


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(session: SessionDep):
    items = list(await session.scalars(select(Project).order_by(Project.name)))
    latest = await projects.latest_snapshots(session)
    return [_out(p, latest.get(p.id)) for p in items]


@router.post("/projects", response_model=ProjectDetail, status_code=201)
async def create_project(body: ProjectCreate, session: SessionDep):
    name = body.name.strip()
    connection, repo = body.connection or None, (body.repo or "").strip() or None
    path = await _validated_location(session, body.local_path, connection, repo)
    await _check_name(session, name)
    project = Project(name=name, description=body.description, local_path=path, connection=connection, repo=repo)
    session.add(project)
    await session.flush()
    source = await projects.register_docs(session, project) if body.index_docs else None
    try:
        await session.flush()
    except IntegrityError:
        raise HTTPException(409, f"Ein Projekt mit dem Namen „{name}“ existiert bereits.") from None
    await session.refresh(project, ["created_at"])
    if source is not None:
        await enqueue_source(session, source)
    await _enqueue(session, project)
    return _out(project, None, detail=True)


@router.get("/projects/{project_id}", response_model=ProjectDetail)
async def get_project(project_id: uuid.UUID, session: SessionDep):
    project = await _get(session, project_id)
    return _out(project, await _latest(session, project), detail=True)


@router.patch("/projects/{project_id}", response_model=ProjectDetail)
async def patch_project(project_id: uuid.UUID, body: ProjectPatch, session: SessionDep):
    project = await _get(session, project_id)
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields:
        if fields["name"] is None:
            raise HTTPException(422, "Der Name darf nicht leer sein.")
        fields["name"] = fields["name"].strip()
        await _check_name(session, fields["name"], project)
    for key in ("local_path", "connection", "repo"):
        if key in fields:
            fields[key] = (fields[key] or "").strip() or None
    location = {k: fields.get(k, getattr(project, k)) for k in ("local_path", "connection", "repo")}
    location_changed = any(location[k] != getattr(project, k) for k in location)
    if location_changed:
        location["local_path"] = await _validated_location(session, **location)
        fields["local_path"] = location["local_path"]
    source = await session.get(DataSource, project.knowledge_source_id) if project.knowledge_source_id else None
    old_path = project.local_path
    for key, value in fields.items():
        setattr(project, key, value)
    if location_changed:
        project.default_branch = None  # wird beim nächsten Abgleich neu ermittelt
    reindex = False
    if source is not None:
        if "name" in fields and source.name != project.name and not await session.scalar(
                select(DataSource).where(DataSource.name == project.name)):
            source.name = project.name
        if project.local_path != old_path:
            if project.local_path is None:
                await session.delete(source)
                project.knowledge_source_id = None
            else:
                source.path, reindex = project.local_path, True
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(409, "Ein Projekt mit diesem Namen existiert bereits.") from None
    if location_changed:
        mirror.remove_mirror(project.id)  # gehört zum alten Remote bzw. wird mit lokalem Repo nicht gebraucht
    if reindex:
        await enqueue_source(session, source)
    if location_changed:
        await _enqueue(session, project)
    return _out(project, await _latest(session, project), detail=True)


@router.delete("/projects/{project_id}", status_code=204)
async def delete_project(project_id: uuid.UUID, session: SessionDep):
    project = await _get(session, project_id)
    if project.knowledge_source_id and (source := await session.get(DataSource, project.knowledge_source_id)):
        await session.delete(source)  # nur der Index, nie Dateien
    await session.delete(project)  # Snapshots per CASCADE
    await session.commit()
    mirror.remove_mirror(project_id)
    return Response(status_code=204)


@router.get("/projects/{project_id}/status", response_model=StatusOut)
async def get_status(project_id: uuid.UUID, session: SessionDep):
    snapshot = await _latest(session, await _get(session, project_id))
    if snapshot is None:
        raise HTTPException(404, NOT_ANALYZED)
    return _status(snapshot)


@router.get("/projects/{project_id}/snapshots", response_model=list[SnapshotOut])
async def list_snapshots(project_id: uuid.UUID, session: SessionDep, limit: int = Query(default=30, ge=1, le=500)):
    await _get(session, project_id)
    rows = await session.scalars(select(ProjectSnapshot).where(ProjectSnapshot.project_id == project_id)
                                 .order_by(ProjectSnapshot.created_at.desc()).limit(limit))
    out = []
    for s in rows:
        f = projects.key_figures(s.data)
        out.append(SnapshotOut(id=s.id, created_at=s.created_at, summary=s.summary, **{
            k: f[k] for k in ("commits_30d", "open_issues", "open_prs", "outdated_count", "uncommitted_count")}))
    return out


@router.get("/projects/{project_id}/issues")
async def list_issues(project_id: uuid.UUID, session: SessionDep,
                      state: Literal["open", "closed", "all"] = "open", kind: Literal["issue", "pr"] | None = None):
    snapshot = await _latest(session, await _get(session, project_id))
    items = ((snapshot.data.get("remote") or {}).get("items") or []) if snapshot else []
    return [i for i in items if (state == "all" or i.get("state") == state) and (kind is None or i["kind"] == kind)]


@router.post("/projects/{project_id}/sync", status_code=202)
async def sync_project(project_id: uuid.UUID, session: SessionDep):
    if not await _enqueue(session, await _get(session, project_id)):
        raise HTTPException(503, ENQUEUE_FAILED)
    return {"status": "queued"}

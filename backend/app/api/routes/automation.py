"""Automatisierung (Phase 6): Workflows, Läufe, Benachrichtigungen, Tool-Berechtigungen.

Vertrag: docs/development/phase6-contract.md.
"""
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, func, select, update

from app import worker
from app.api.deps import SessionDep
from app.models import Notification, ToolPermission, Workflow, WorkflowRun
from app.services import automation
from app.services.automation import KINDS
from app.tools import TOOLS

router = APIRouter()


class WorkflowKindOut(BaseModel):
    kind: str
    label: str
    description: str
    default_schedule: str
    params_schema: dict[str, Any]


class WorkflowRunOut(BaseModel):
    id: uuid.UUID
    workflow_id: uuid.UUID
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    summary: str | None
    error: str | None


class WorkflowOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    enabled: bool
    schedule: str
    params: dict[str, Any]
    next_run_at: datetime | None
    last_run: WorkflowRunOut | None
    created_at: datetime


class WorkflowCreate(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=100)
    schedule: str | None = Field(default=None, max_length=100)
    params: dict[str, Any] | None = None
    enabled: bool = False


class WorkflowPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    schedule: str | None = Field(default=None, max_length=100)
    params: dict[str, Any] | None = None
    enabled: bool | None = None


class NotificationOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    title: str
    body: str
    level: str
    workflow_id: uuid.UUID | None
    approval_id: uuid.UUID | None
    read_at: datetime | None
    delivery_error: str | None = None  # ADR-0010


class ToolPermissionOut(BaseModel):
    tool: str
    description: str
    mode: Literal["approval", "auto"]


class ToolPermissionIn(BaseModel):
    mode: Literal["approval", "auto"]


# --- Hilfsfunktionen -------------------------------------------------------------------------------------------


def _out(wf: Workflow, last: WorkflowRun | None) -> WorkflowOut:
    return WorkflowOut(
        id=wf.id, kind=wf.kind, name=wf.name, enabled=wf.enabled, schedule=wf.schedule, params=wf.params,
        next_run_at=automation.next_run_at(wf), created_at=wf.created_at,
        last_run=WorkflowRunOut.model_validate(last, from_attributes=True) if last else None,
    )


async def _detail(session, wf: Workflow) -> WorkflowOut:
    return _out(wf, (await automation.last_runs(session, [wf.id])).get(wf.id))


async def _get(session, workflow_id: uuid.UUID) -> Workflow:
    wf = await session.get(Workflow, workflow_id)
    if wf is None:
        raise HTTPException(404, "Workflow nicht gefunden")
    return wf


def _schedule(expr: str) -> str:
    try:
        return automation.validate_schedule(expr)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


def _params(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        return KINDS[kind].params.model_validate(params).model_dump(mode="json")
    except ValidationError as exc:
        errors = "; ".join(f"{'.'.join(str(x) for x in e['loc']) or 'params'}: {e['msg']}" for e in exc.errors())
        raise HTTPException(422, f"Ungültige Parameter: {errors}") from None


def _name(name: str) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(422, "Der Name darf nicht leer sein.")
    return name


# --- Workflows -------------------------------------------------------------------------------------------------


@router.get("/workflow-kinds", response_model=list[WorkflowKindOut])
async def list_kinds():
    return [WorkflowKindOut(kind=k.kind, label=k.label, description=k.description,
                            default_schedule=k.default_schedule, params_schema=k.params.model_json_schema())
            for k in KINDS.values()]


@router.get("/workflows", response_model=list[WorkflowOut])
async def list_workflows(session: SessionDep):
    items = list(await session.scalars(select(Workflow).order_by(Workflow.name, Workflow.created_at)))
    runs = await automation.last_runs(session, [w.id for w in items])
    return [_out(w, runs.get(w.id)) for w in items]


@router.post("/workflows", response_model=WorkflowOut, status_code=201)
async def create_workflow(body: WorkflowCreate, session: SessionDep):
    kind = KINDS.get(body.kind)
    if kind is None:
        raise HTTPException(422, f"Unbekannte Workflow-Art „{body.kind}“. Möglich: {', '.join(KINDS)}.")
    wf = Workflow(
        kind=body.kind, name=_name(body.name), enabled=body.enabled,
        schedule=_schedule(body.schedule or kind.default_schedule), params=_params(body.kind, body.params or {}),
        last_checked_at=datetime.now(UTC),
    )
    session.add(wf)
    await session.commit()
    await session.refresh(wf, ["created_at"])
    return _out(wf, None)


@router.get("/workflows/{workflow_id}", response_model=WorkflowOut)
async def get_workflow(workflow_id: uuid.UUID, session: SessionDep):
    return await _detail(session, await _get(session, workflow_id))


@router.patch("/workflows/{workflow_id}", response_model=WorkflowOut)
async def patch_workflow(workflow_id: uuid.UUID, body: WorkflowPatch, session: SessionDep):
    wf = await _get(session, workflow_id)
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields:
        wf.name = _name(fields["name"] or "")
    if "schedule" in fields:
        wf.schedule = _schedule(fields["schedule"] or "")
    if "params" in fields:
        wf.params = _params(wf.kind, fields["params"] or {})
    if fields.get("enabled") is not None:
        if fields["enabled"] and not wf.enabled:
            wf.last_checked_at = datetime.now(UTC)  # verpasste Zeitpunkte nicht nachholen
        wf.enabled = fields["enabled"]
    await session.commit()
    return await _detail(session, wf)


@router.delete("/workflows/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: uuid.UUID, session: SessionDep):
    await session.delete(await _get(session, workflow_id))  # Läufe per CASCADE
    await session.commit()
    return Response(status_code=204)


@router.post("/workflows/{workflow_id}/run", response_model=WorkflowRunOut, status_code=202)
async def run_workflow(workflow_id: uuid.UUID, session: SessionDep):
    wf = await _get(session, workflow_id)
    try:
        return await automation.start_run(session, wf, "manual", worker.enqueue_workflow)
    except automation.Busy:
        raise HTTPException(409, "Der Workflow ist bereits eingereiht oder läuft gerade.") from None
    except automation.EnqueueFailed as exc:
        raise HTTPException(503, str(exc)) from None


@router.get("/workflows/{workflow_id}/runs", response_model=list[WorkflowRunOut])
async def list_runs(workflow_id: uuid.UUID, session: SessionDep, limit: int = Query(default=20, ge=1, le=200)):
    await _get(session, workflow_id)
    return list(await session.scalars(select(WorkflowRun).where(WorkflowRun.workflow_id == workflow_id)
                                      .order_by(WorkflowRun.started_at.desc()).limit(limit)))


# --- Benachrichtigungen ----------------------------------------------------------------------------------------


@router.get("/notifications", response_model=list[NotificationOut])
async def list_notifications(session: SessionDep, unread: bool = False, limit: int = Query(default=50, ge=1, le=500)):
    q = select(Notification).order_by(Notification.created_at.desc()).limit(limit)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    return list(await session.scalars(q))


@router.get("/notifications/unread-count")
async def unread_count(session: SessionDep) -> dict[str, int]:
    count = await session.scalar(select(func.count()).select_from(Notification).where(Notification.read_at.is_(None)))
    return {"count": count}


@router.post("/notifications/read-all")
async def read_all(session: SessionDep) -> dict[str, int]:
    result = await session.execute(update(Notification).where(Notification.read_at.is_(None))
                                   .values(read_at=datetime.now(UTC)))
    await session.commit()
    return {"count": result.rowcount}


async def _notification(session, notification_id: uuid.UUID) -> Notification:
    n = await session.get(Notification, notification_id)
    if n is None:
        raise HTTPException(404, "Benachrichtigung nicht gefunden")
    return n


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
async def read_notification(notification_id: uuid.UUID, session: SessionDep):
    n = await _notification(session, notification_id)
    n.read_at = n.read_at or datetime.now(UTC)
    await session.commit()
    return n


@router.delete("/notifications/{notification_id}", status_code=204)
async def delete_notification(notification_id: uuid.UUID, session: SessionDep):
    await session.delete(await _notification(session, notification_id))
    await session.commit()
    return Response(status_code=204)


# --- Tool-Berechtigungen ---------------------------------------------------------------------------------------


@router.get("/tool-permissions", response_model=list[ToolPermissionOut])
async def list_permissions(session: SessionDep):
    modes = {p.tool: p.mode for p in await session.scalars(select(ToolPermission))}
    return [ToolPermissionOut(tool=t.name, description=t.description, mode=modes.get(t.name, "approval"))
            for t in sorted(TOOLS.values(), key=lambda t: t.name) if t.requires_approval]


@router.put("/tool-permissions/{tool}", response_model=ToolPermissionOut)
async def set_permission(tool: str, body: ToolPermissionIn, session: SessionDep):
    spec = TOOLS.get(tool)
    if spec is None or not spec.requires_approval:
        raise HTTPException(404, f"Kein freigabepflichtiges Tool „{tool}“")
    await session.execute(delete(ToolPermission).where(ToolPermission.tool == tool))
    if body.mode == "auto":  # Standard „approval“ wird nicht gespeichert
        session.add(ToolPermission(tool=tool, mode="auto"))
    await session.commit()
    return ToolPermissionOut(tool=tool, description=spec.description, mode=body.mode)

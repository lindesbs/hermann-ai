"""Aufgaben (Nextcloud VTODO). Direkt vom Benutzer ausgelöst → keine Freigabe, aber Audit.
NextcloudError wird in main.py auf {"detail": …} mit passendem Status (409 ohne Verbindung) abgebildet."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.api.deps import ActorDep, SessionDep
from app.integrations.nextcloud import caldav_client as cal
from app.integrations.nextcloud import get_nextcloud_auth
from app.integrations.nextcloud.caldav_client import DateOrDateTime, Task
from app.models import AuditLog

router = APIRouter()


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due: DateOrDateTime | None = None
    description: str | None = Field(default=None, max_length=5000)
    priority: int | None = Field(default=None, ge=0, le=9)
    calendar: str | None = Field(default=None, max_length=200)  # Aufgabenliste; leer = erste


class TaskPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due: DateOrDateTime | None = None  # null = Fälligkeit entfernen
    description: str | None = Field(default=None, max_length=5000)
    status: Literal["open", "completed"] | None = None
    priority: int | None = Field(default=None, ge=0, le=9)


def _audit(session, who: str, action: str, task: Task, args: dict) -> None:
    session.add(AuditLog(actor=who, action=action, args={"uid": task.uid, **args}, status="executed",
                         result=task.title))


@router.get("/tasks", response_model=list[Task])
async def list_tasks(session: SessionDep, status: Literal["open", "completed", "all"] = "open"):
    return await cal.list_tasks(await get_nextcloud_auth(session), status)


@router.post("/tasks", status_code=201, response_model=Task)
async def create_task(body: TaskCreate, who: ActorDep, session: SessionDep):
    task = await cal.create_task(await get_nextcloud_auth(session), **body.model_dump())
    _audit(session, who, "task.create", task, body.model_dump(mode="json"))
    await session.commit()
    return task


@router.patch("/tasks/{uid}", response_model=Task)
async def patch_task(uid: str, body: TaskPatch, who: ActorDep, session: SessionDep):
    changes = body.model_dump(exclude_unset=True)
    task = await cal.update_task(await get_nextcloud_auth(session), uid, changes)
    _audit(session, who, "task.update", task, body.model_dump(mode="json", exclude_unset=True))
    await session.commit()
    return task

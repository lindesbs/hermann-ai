import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.api.deps import ActorDep, SessionDep
from app.models import AuditLog, Memory
from app.services import memory as memory_service
from app.services.memory import Category

router = APIRouter()

class MemoryOut(BaseModel):
    id: uuid.UUID
    category: str
    title: str
    content: str
    tags: list[str]
    source: str
    conversation_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class MemoryHit(MemoryOut):
    score: float  # 0–1, nur bei Suche (q)


class MemoryCreate(BaseModel):
    category: Category
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    tags: list[str] = Field(default=[], max_length=20)


class MemoryPatch(BaseModel):
    category: Category | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=20)


class CategoryCount(BaseModel):
    id: str
    count: int


def _out(memory: Memory) -> MemoryOut:
    return MemoryOut.model_validate(memory, from_attributes=True)


async def _get(session, memory_id: uuid.UUID) -> Memory:
    memory = await session.get(Memory, memory_id)
    if memory is None:
        raise HTTPException(404, "Memory nicht gefunden")
    return memory


def _audit(session, who: str, action: str, memory: Memory) -> None:
    session.add(AuditLog(actor=who, action=action, args={"id": str(memory.id), "title": memory.title}, status="executed"))


# Feste Pfade vor /memories/{memory_id}, sonst würden sie als ID interpretiert.
@router.get("/memories", response_model=list[MemoryHit] | list[MemoryOut])
async def list_memories(session: SessionDep, category: Category | None = None, tag: str | None = None,
                        q: str | None = None):
    if q and q.strip():
        hits = await memory_service.search(session, q.strip(), category=category, tag=tag)
        return [MemoryHit(**_out(m).model_dump(), score=s) for m, s in hits]
    return [_out(m) for m in await memory_service.list_memories(session, category=category, tag=tag)]


@router.get("/memories/categories", response_model=list[CategoryCount])
async def categories(session: SessionDep):
    return await memory_service.category_counts(session)


@router.get("/memories/export")
async def export(session: SessionDep, format: Literal["md", "json"] = "md"):
    memories = await memory_service.list_memories(session)
    memories.sort(key=lambda m: m.created_at)
    if format == "json":
        body, media = memory_service.export_json(memories), "application/json"
    else:
        body, media = memory_service.export_markdown(memories), "text/markdown; charset=utf-8"
    headers = {"Content-Disposition": f'attachment; filename="hermann-memories.{format}"'}
    return Response(body, media_type=media, headers=headers)


@router.get("/memories/{memory_id}", response_model=MemoryOut)
async def get_memory(memory_id: uuid.UUID, session: SessionDep):
    return _out(await _get(session, memory_id))


@router.post("/memories", status_code=201, response_model=MemoryOut)
async def create_memory(body: MemoryCreate, who: ActorDep, session: SessionDep):
    memory, _ = await memory_service.create(session, **body.model_dump(), source="manual")
    _audit(session, who, "memory.create", memory)
    await session.commit()
    return _out(memory)


@router.patch("/memories/{memory_id}", response_model=MemoryOut)
async def patch_memory(memory_id: uuid.UUID, body: MemoryPatch, who: ActorDep, session: SessionDep):
    memory = await _get(session, memory_id)
    await memory_service.update(session, memory, **body.model_dump(exclude_unset=True, exclude_none=True))
    _audit(session, who, "memory.update", memory)
    await session.commit()
    return _out(memory)


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: uuid.UUID, who: ActorDep, session: SessionDep):
    memory = await _get(session, memory_id)
    _audit(session, who, "memory.delete", memory)
    await session.delete(memory)
    await session.commit()
    return Response(status_code=204)

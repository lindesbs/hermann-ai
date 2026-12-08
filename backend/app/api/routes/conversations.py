import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import SessionDep
from app.models import Conversation

router = APIRouter()


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    source: str | None
    created_at: datetime
    sources: list[dict[str, Any]] = []  # Fundstellen (Phase 4), siehe SSE-Event sources


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(session: SessionDep):
    return (await session.scalars(select(Conversation).order_by(Conversation.updated_at.desc()))).all()


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: uuid.UUID, session: SessionDep):
    conv = await session.get(Conversation, conversation_id, options=[selectinload(Conversation.messages)])
    if conv is None:
        raise HTTPException(404, "Gespräch nicht gefunden")
    return conv


@router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: uuid.UUID, session: SessionDep):
    conv = await session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(404, "Gespräch nicht gefunden")
    await session.delete(conv)
    await session.commit()
    return Response(status_code=204)

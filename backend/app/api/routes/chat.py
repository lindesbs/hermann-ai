import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.orchestrator import ChatDeps, stream_reply, to_history
from app.api.deps import ActorDep, SessionDep
from app.core.db import SessionLocal
from app.models import Conversation, Message

router = APIRouter()


class ChatRequest(BaseModel):
    conversation_id: uuid.UUID | None = None
    message: str = Field(min_length=1, max_length=50_000)
    mode: Literal["think", "fast"] = "think"
    source: Literal["text", "voice"] = "text"


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def make_title(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else text[:60].rstrip() + "…"


@router.post("/chat")
async def chat(req: ChatRequest, who: ActorDep, session: SessionDep):
    if req.conversation_id:
        conv = await session.get(Conversation, req.conversation_id)
        if conv is None:
            raise HTTPException(404, "Gespräch nicht gefunden")
        rows = await session.scalars(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
        history = to_history(list(rows))
    else:
        conv = Conversation(title=make_title(req.message))
        session.add(conv)
        history = []
    user_msg = Message(conversation=conv, role="user", content=req.message, source=req.source)
    session.add(user_msg)
    conv.updated_at = datetime.now(UTC)
    await session.commit()
    conv_id, title, msg_id = conv.id, conv.title, user_msg.id

    async def events() -> AsyncIterator[str]:
        yield sse("conversation", {"id": str(conv_id), "title": title})
        # Eigene Session: die Request-Session ist beim Streamen ggf. schon geschlossen.
        async with SessionLocal() as stream_session:
            deps = ChatDeps(session=stream_session, conversation_id=conv_id, actor=who, message_id=msg_id)
            text = []
            try:
                async for event, data in stream_reply(deps, req.message, history, req.mode):
                    if event == "token":
                        text.append(data["text"])
                    yield sse(event, data)
                answer = Message(conversation_id=conv_id, role="assistant", content="".join(text), source=None,
                                 meta={"sources": deps.sources} if deps.sources else None)
                stream_session.add(answer)
                (await stream_session.get(Conversation, conv_id)).updated_at = datetime.now(UTC)
                await stream_session.commit()
                yield sse("done", {"message_id": str(answer.id)})
            except Exception as exc:  # noqa: BLE001 – Fehler als SSE-Event melden, Stream endet
                await stream_session.rollback()
                yield sse("error", {"detail": f"Fehler bei der Antwort: {exc}"})

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )

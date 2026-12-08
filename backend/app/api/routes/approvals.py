import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ActorDep, SessionDep
from app.models import Approval, AuditLog, Conversation, Message
from app.tools import execute_approval

router = APIRouter()

Status = Literal["pending", "approved", "rejected", "executed", "failed"]


class ApprovalOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID | None
    tool: str
    args: dict[str, Any]
    summary: str
    status: str
    created_at: datetime


class DecisionOut(BaseModel):
    id: uuid.UUID
    status: str
    result: str | None = None


@router.get("/approvals", response_model=list[ApprovalOut])
async def list_approvals(session: SessionDep, status: Status | None = None):
    query = select(Approval).order_by(Approval.created_at.desc())
    if status:
        query = query.where(Approval.status == status)
    return (await session.scalars(query)).all()


async def _pending(session: AsyncSession, approval_id: uuid.UUID) -> Approval:
    # FOR UPDATE: zwei gleichzeitige Freigaben dürfen das Tool nicht doppelt ausführen
    approval = await session.scalar(select(Approval).where(Approval.id == approval_id).with_for_update())
    if approval is None:
        raise HTTPException(404, "Freigabe nicht gefunden")
    if approval.status != "pending":
        raise HTTPException(409, f"Freigabe ist nicht mehr offen (Status: {approval.status})")
    return approval


@router.post("/approvals/{approval_id}/approve", response_model=DecisionOut)
async def approve(approval_id: uuid.UUID, who: ActorDep, session: SessionDep):
    approval = await _pending(session, approval_id)
    await execute_approval(session, approval, who)
    if approval.conversation_id:
        session.add(Message(
            conversation_id=approval.conversation_id, role="tool", source=None,
            content=f"{approval.summary} → {approval.result}",
        ))
        conv = await session.get(Conversation, approval.conversation_id)
        conv.updated_at = datetime.now(UTC)
    await session.commit()
    return DecisionOut(id=approval.id, status=approval.status, result=approval.result)


@router.post("/approvals/{approval_id}/reject", response_model=DecisionOut, response_model_exclude_none=True)
async def reject(approval_id: uuid.UUID, who: ActorDep, session: SessionDep):
    approval = await _pending(session, approval_id)
    approval.status = "rejected"
    approval.decided_at = datetime.now(UTC)
    session.add(AuditLog(
        actor=who, action="approval.reject", tool=approval.tool, args=approval.args,
        status="rejected", conversation_id=approval.conversation_id,
    ))
    await session.commit()
    return DecisionOut(id=approval.id, status=approval.status)

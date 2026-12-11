"""Gemeinsame API-Abhängigkeiten. require_token wird in main.py auf alle geschützten Router angewendet."""
import hashlib
import hmac
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.models import ApiToken

_bearer = HTTPBearer(auto_error=False)
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def require_token(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: SessionDep,
) -> None:
    """Prüft das Bearer-Token (ADR-0001). Setzt request.state.token_name für das Audit-Log."""
    unauthorized = HTTPException(401, "Ungültiges oder fehlendes Token", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    name = await check_token(session, credentials.credentials)
    if name is None:
        raise unauthorized
    request.state.token_name = name


async def check_token(session: AsyncSession, plain: str) -> str | None:
    """Name des gültigen, nicht widerrufenen Tokens oder None; vermerkt last_used_at (auch für /mcp)."""
    token_hash = hash_token(plain)
    token = await session.scalar(
        select(ApiToken).where(ApiToken.token_hash == token_hash, ApiToken.revoked_at.is_(None))
    )
    if token is None or not hmac.compare_digest(token.token_hash, token_hash):
        return None
    token.last_used_at = datetime.now(UTC)
    await session.commit()
    return token.name


def actor(request: Request) -> str:
    """Name des verwendeten Tokens für Audit-Einträge."""
    return getattr(request.state, "token_name", "system")


ActorDep = Annotated[str, Depends(actor)]

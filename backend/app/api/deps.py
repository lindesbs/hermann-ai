"""Gemeinsame API-Abhängigkeiten. require_token wird in main.py auf alle geschützten Router angewendet."""
from fastapi import HTTPException


async def require_token() -> None:
    # TODO Phase 1 (backend-core): Bearer-Token gegen ApiToken.token_hash prüfen (ADR-0001).
    raise HTTPException(status_code=501, detail="Token-Prüfung noch nicht implementiert")

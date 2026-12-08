"""Lokale Verwaltung: `hermann token create|list|revoke` (ADR-0001). Schreibt direkt in die DB."""
import asyncio
import secrets
import uuid
from datetime import UTC, datetime

import typer
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import hash_token
from app.core.config import settings
from app.models import ApiToken

app = typer.Typer(help="Hermann – lokale Verwaltung", no_args_is_help=True)
token_app = typer.Typer(help="API-Tokens verwalten", no_args_is_help=True)
app.add_typer(token_app, name="token")


async def _with_session(fn):
    # Eigene Engine ohne Pool: jeder CLI-Aufruf hat seine eigene Event-Loop.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            return await fn(session)
    finally:
        await engine.dispose()


def _run(fn):
    return asyncio.run(_with_session(fn))


@token_app.command("create")
def create(name: str) -> None:
    """Neues Token anlegen. Der Klartext wird nur EINMAL angezeigt."""
    plain = secrets.token_urlsafe(32)

    async def go(session: AsyncSession) -> bool:
        if await session.scalar(select(ApiToken).where(ApiToken.name == name)):
            return False
        session.add(ApiToken(name=name, token_hash=hash_token(plain)))
        await session.commit()
        return True

    if not _run(go):
        typer.echo(f"Ein Token mit dem Namen „{name}“ existiert bereits.", err=True)
        raise typer.Exit(1)
    typer.echo(f"Token „{name}“ angelegt. Bitte jetzt sicher notieren – es wird nicht erneut angezeigt:\n")
    typer.echo(plain)


@token_app.command("list")
def list_tokens() -> None:
    """Alle Tokens anzeigen (ohne Klartext)."""

    async def go(session: AsyncSession):
        return (await session.scalars(select(ApiToken).order_by(ApiToken.created_at))).all()

    tokens = _run(go)
    if not tokens:
        typer.echo("Keine Tokens vorhanden.")
    for t in tokens:
        fmt = lambda d: d.strftime("%Y-%m-%d %H:%M") if d else "-"
        state = f"widerrufen {fmt(t.revoked_at)}" if t.revoked_at else "aktiv"
        typer.echo(f"{t.id}  {t.name:<20} erstellt {fmt(t.created_at)}  zuletzt {fmt(t.last_used_at)}  {state}")


@token_app.command("revoke")
def revoke(id_or_name: str) -> None:
    """Token per ID oder Name widerrufen."""
    try:
        cond = or_(ApiToken.id == uuid.UUID(id_or_name), ApiToken.name == id_or_name)
    except ValueError:
        cond = ApiToken.name == id_or_name

    async def go(session: AsyncSession) -> str | None:
        token = await session.scalar(select(ApiToken).where(cond))
        if token is None:
            return None
        if token.revoked_at is None:
            token.revoked_at = datetime.now(UTC)
            await session.commit()
        return token.name

    name = _run(go)
    if name is None:
        typer.echo(f"Kein Token „{id_or_name}“ gefunden.", err=True)
        raise typer.Exit(1)
    typer.echo(f"Token „{name}“ widerrufen.")


if __name__ == "__main__":
    app()

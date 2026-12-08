"""Lokale Verwaltung: `hermann token …` (ADR-0001), `hermann connection …` (ADR-0005). Schreibt direkt in die DB."""
import asyncio
import secrets
import sys
import uuid
from datetime import UTC, datetime
from enum import StrEnum

import typer
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import hash_token
from app.core import crypto
from app.core.config import settings
from app.models import ApiToken, Connection

app = typer.Typer(help="Hermann – lokale Verwaltung", no_args_is_help=True)
token_app = typer.Typer(help="API-Tokens verwalten", no_args_is_help=True)
app.add_typer(token_app, name="token")
connection_app = typer.Typer(help="Zugänge zu externen Diensten verwalten", no_args_is_help=True)
app.add_typer(connection_app, name="connection")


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


# --- Verbindungen (ADR-0005) -----------------------------------------------------------------------------------


class ConnectionType(StrEnum):
    nextcloud = "nextcloud"
    github = "github"
    forgejo = "forgejo"


async def _check(conn: Connection) -> str | None:
    """Prüft die Verbindung; None = ok, sonst Fehlermeldung. Setzt status/last_check_at."""
    from app.integrations.nextcloud import NextcloudAuth, NextcloudError, caldav_client

    error = None
    if conn.type != "nextcloud":
        error = f"Test für Typ „{conn.type}“ ist noch nicht implementiert."
    else:
        auth = NextcloudAuth(conn.base_url, conn.username or "", crypto.decrypt(conn.secret_encrypted))
        try:
            await caldav_client.check(auth)
        except NextcloudError as exc:
            error = str(exc)
    if conn.type == "nextcloud":
        conn.status, conn.last_check_at = ("error" if error else "ok"), datetime.now(UTC)
    return error


@connection_app.command("add")
def connection_add(
    type: ConnectionType,
    name: str = typer.Option(..., help="Eindeutiger Name, z. B. „nextcloud“"),
    url: str = typer.Option(..., help="Basis-URL, z. B. https://cloud.example.org"),
    user: str = typer.Option(None, help="Benutzername (Nextcloud)"),
    password_stdin: bool = typer.Option(False, "--password-stdin", help="Passwort/Token von stdin lesen"),
) -> None:
    """Zugang anlegen. Das Passwort (Nextcloud: App-Passwort) wird verdeckt abgefragt, nie als Argument."""
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        typer.echo("Die URL muss mit http:// oder https:// beginnen.", err=True)
        raise typer.Exit(1)
    if type == ConnectionType.nextcloud and not user:
        typer.echo("Für Nextcloud ist --user erforderlich.", err=True)
        raise typer.Exit(1)
    label = "App-Passwort" if type == ConnectionType.nextcloud else "Token"
    secret = sys.stdin.readline().strip() if password_stdin else typer.prompt(label, hide_input=True)
    if not secret:
        typer.echo(f"{label} darf nicht leer sein.", err=True)
        raise typer.Exit(1)

    async def go(session: AsyncSession) -> str | None:
        if await session.scalar(select(Connection).where(Connection.name == name)):
            return "exists"
        conn = Connection(type=type.value, name=name, base_url=url, username=user,
                          secret_encrypted=crypto.encrypt(secret))
        session.add(conn)
        error = await _check(conn)
        await session.commit()
        return error

    error = _run(go)
    if error == "exists":
        typer.echo(f"Eine Verbindung mit dem Namen „{name}“ existiert bereits.", err=True)
        raise typer.Exit(1)
    typer.echo(f"Verbindung „{name}“ angelegt.")
    if error:
        typer.echo(f"Achtung, Test fehlgeschlagen: {error}", err=True)


@connection_app.command("list")
def connection_list() -> None:
    """Alle Verbindungen anzeigen (ohne Secrets)."""

    async def go(session: AsyncSession):
        return (await session.scalars(select(Connection).order_by(Connection.created_at))).all()

    conns = _run(go)
    if not conns:
        typer.echo("Keine Verbindungen vorhanden.")
    for c in conns:
        checked = c.last_check_at.strftime("%Y-%m-%d %H:%M") if c.last_check_at else "-"
        typer.echo(f"{c.name:<20} {c.type:<10} {c.base_url}  Benutzer {c.username or '-'}  "
                   f"Status {c.status} (geprüft {checked})")


@connection_app.command("test")
def connection_test(name: str) -> None:
    """Verbindung prüfen (Nextcloud: Anmeldung und Kalenderzugriff)."""

    async def go(session: AsyncSession) -> tuple[bool, str | None]:
        conn = await session.scalar(select(Connection).where(Connection.name == name))
        if conn is None:
            return False, None
        try:
            error = await _check(conn)
        except crypto.InvalidToken:
            error = "Secret kann nicht entschlüsselt werden (Schlüsseldatei geändert?) – Verbindung neu anlegen."
        await session.commit()
        return True, error

    found, error = _run(go)
    if not found:
        typer.echo(f"Keine Verbindung „{name}“ gefunden.", err=True)
        raise typer.Exit(1)
    if error:
        typer.echo(f"Fehler: {error}", err=True)
        raise typer.Exit(1)
    typer.echo(f"Verbindung „{name}“ funktioniert.")


@connection_app.command("remove")
def connection_remove(name: str) -> None:
    """Verbindung löschen."""

    async def go(session: AsyncSession) -> bool:
        conn = await session.scalar(select(Connection).where(Connection.name == name))
        if conn is None:
            return False
        await session.delete(conn)
        await session.commit()
        return True

    if not _run(go):
        typer.echo(f"Keine Verbindung „{name}“ gefunden.", err=True)
        raise typer.Exit(1)
    typer.echo(f"Verbindung „{name}“ gelöscht.")


if __name__ == "__main__":
    app()

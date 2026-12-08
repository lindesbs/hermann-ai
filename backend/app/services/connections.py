"""Verbindungen prüfen – gemeinsam für CLI und API (ADR-0005)."""
from datetime import UTC, datetime

from app.core import crypto
from app.models import Connection


async def check(conn: Connection) -> str | None:
    """Prüft die Verbindung; None = ok, sonst deutsche Fehlermeldung. Setzt status/last_check_at."""
    from app.integrations.nextcloud import NextcloudAuth, NextcloudError, caldav_client
    from app.integrations.repohost import RepoHostError, host_from_connection

    error = None
    try:
        if conn.type == "nextcloud":
            auth = NextcloudAuth(conn.base_url, conn.username or "", crypto.decrypt(conn.secret_encrypted))
            await caldav_client.check(auth)
        else:  # github | forgejo
            login = await host_from_connection(conn).check()
            conn.username = conn.username or login  # Forgejo: Benutzername für git clone
    except NextcloudError as exc:
        error = str(exc)
    except RepoHostError as exc:
        error = exc.message
    except crypto.InvalidToken:
        error = "Secret kann nicht entschlüsselt werden (Schlüsseldatei geändert?) – Secret neu eingeben."
    conn.status, conn.last_check_at = ("error" if error else "ok"), datetime.now(UTC)
    return error

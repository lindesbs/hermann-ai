"""Nextcloud-Adapter (CalDAV, CardDAV, WebDAV). Zugangsdaten kommen aus der Connection-Tabelle (ADR-0005)."""
from dataclasses import dataclass

import httpx
from caldav.lib import error as dav_error
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.models import Connection


@dataclass(frozen=True)
class NextcloudAuth:
    base_url: str  # z. B. "http://127.0.0.1:8081" (ohne /remote.php/...)
    username: str
    password: str  # App-Passwort

    def dav_url(self, path: str = "") -> str:
        """URL unterhalb von /remote.php/dav/, z. B. dav_url("calendars/admin/")."""
        return f"{self.base_url.rstrip('/')}/remote.php/dav/{path.lstrip('/')}"


class NextcloudError(Exception):
    """Fehler mit deutscher, für den Benutzer lesbarer Meldung. status_code für die API."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


NO_CONNECTION = (
    "Keine Nextcloud-Verbindung konfiguriert. Bitte lokal mit "
    "„hermann connection add nextcloud --name … --url … --user …“ einrichten."
)


def map_error(exc: Exception, auth: NextcloudAuth | None = None) -> NextcloudError:
    """Übersetzt Fehler aus caldav/httpx/niquests in eine NextcloudError mit lesbarer Meldung."""
    if isinstance(exc, NextcloudError):
        return exc
    where = f" ({auth.base_url})" if auth else ""
    status = getattr(exc, "status", None)
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
    if status == 401 or (isinstance(exc, dav_error.AuthorizationError) and status is None):
        return NextcloudError(
            f"Anmeldung bei Nextcloud fehlgeschlagen{where}. Bitte App-Passwort prüfen "
            "(„hermann connection test …“)."
        )
    if status == 403:
        return NextcloudError("Nextcloud hat den Zugriff verweigert (fehlende Berechtigung).")
    if status == 404 or isinstance(exc, dav_error.NotFoundError):
        return NextcloudError("Der Eintrag wurde in Nextcloud nicht gefunden.", 404)
    if isinstance(exc, (OSError, httpx.TransportError)):  # Verbindungsfehler, Timeout (niquests/requests: OSError)
        return NextcloudError(f"Nextcloud ist nicht erreichbar{where}. Bitte später erneut versuchen.")
    return NextcloudError(f"Fehler bei der Kommunikation mit Nextcloud: {exc}")


async def get_nextcloud_auth(session: AsyncSession, name: str | None = None) -> NextcloudAuth:
    """Zugang aus der Connection-Tabelle (erste Nextcloud-Verbindung, wenn kein Name). Wirft NextcloudError (409)."""
    query = select(Connection).where(Connection.type == "nextcloud")
    query = query.where(Connection.name == name) if name else query.order_by(Connection.created_at).limit(1)
    conn = await session.scalar(query)
    if conn is None:
        raise NextcloudError(NO_CONNECTION if not name else f"Nextcloud-Verbindung „{name}“ nicht gefunden.", 409)
    try:
        password = crypto.decrypt(conn.secret_encrypted)
    except crypto.InvalidToken:
        raise NextcloudError(
            "Die Nextcloud-Zugangsdaten können nicht entschlüsselt werden (Schlüsseldatei geändert?). "
            "Bitte die Verbindung neu anlegen.", 409,
        ) from None
    return NextcloudAuth(conn.base_url, conn.username or "", password)

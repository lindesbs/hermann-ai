"""Verbindungen prüfen – gemeinsam für CLI und API (ADR-0005)."""
from datetime import UTC, datetime, timedelta

import httpx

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


# ---- Nextcloud Login Flow v2: Anmeldung im Browser statt App-Passwort abtippen ----
# shortcut: Abläufe liegen im Speicher des API-Prozesses – reicht für einen uvicorn-Prozess; bei mehreren Prozessen nach Redis
_flows: dict[str, dict] = {}  # Poll-Token → {"endpoint", "expires", "username"?, "secret"?}
FLOW_TTL = timedelta(minutes=20)  # so lange gilt ein Login-Flow bei Nextcloud


class LoginFlowError(Exception):
    pass


def _client() -> httpx.AsyncClient:
    # Der User-Agent erscheint in Nextcloud als Name des App-Passworts
    return httpx.AsyncClient(timeout=15, headers={"User-Agent": "Hermann"})


async def start_login_flow(base_url: str) -> tuple[str, str]:
    """Startet den Flow → (Login-URL für den Browser, Poll-Token)."""
    now = datetime.now(UTC)
    for t in [t for t, f in _flows.items() if f["expires"] < now]:
        del _flows[t]
    try:
        async with _client() as c:
            r = await c.post(f"{base_url}/index.php/login/v2")
        r.raise_for_status()
        data = r.json()
        token, endpoint, login = data["poll"]["token"], data["poll"]["endpoint"], data["login"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise LoginFlowError(f"Nextcloud unter {base_url} bietet keine Browser-Anmeldung an ({exc}).") from exc
    _flows[token] = {"endpoint": endpoint, "expires": now + FLOW_TTL}
    return login, token


async def poll_login_flow(token: str) -> str | None:
    """None = Anmeldung im Browser noch nicht abgeschlossen, sonst der Benutzername."""
    flow = _flows.get(token)
    if flow is None or flow["expires"] < datetime.now(UTC):
        raise LoginFlowError("Die Browser-Anmeldung ist abgelaufen – bitte neu starten.")
    if "secret" not in flow:
        try:
            async with _client() as c:
                r = await c.post(flow["endpoint"], data={"token": token})
            if r.status_code == 404:
                return None
            r.raise_for_status()
            data = r.json()
            flow["username"], flow["secret"] = data["loginName"], data["appPassword"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise LoginFlowError(f"Abfrage bei Nextcloud fehlgeschlagen ({exc}).") from exc
    return flow["username"]


def take_login(token: str) -> tuple[str, str]:
    """Abgeschlossenen Flow einlösen → (Benutzername, App-Passwort); danach ist er verbraucht."""
    flow = _flows.get(token)
    if flow is None or "secret" not in flow:
        raise LoginFlowError("Die Browser-Anmeldung ist nicht abgeschlossen oder abgelaufen.")
    del _flows[token]
    return flow["username"], flow["secret"]

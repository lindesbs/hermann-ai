"""Gemeinsame HTTP-Basis für GitHub und Forgejo: Fehlerabbildung, Paginierung (Link-Header), ETag-Cache,
Rate-Limit. Das Token steht nur im Authorization-Header, nie in Meldungen, Logs oder URLs."""
import hashlib
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from app.integrations.repohost import CIStatus, Release, RepoHostError

log = logging.getLogger(__name__)

USER_AGENT = "hermann-ai"
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
ETAG_CACHE_SIZE = 256
_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


@dataclass
class _HostState:
    """Pro Host+Token geteilt (überlebt neue Host-Objekte je Sync): ETag-Cache und letztes Rate-Limit."""
    etags: OrderedDict[str, tuple[str, Any, str | None]] = field(default_factory=OrderedDict)
    rate_remaining: int | None = None
    rate_reset: datetime | None = None


_STATES: dict[str, _HostState] = {}


def _state_for(api_url: str, token: str) -> _HostState:
    key = hashlib.sha256(f"{api_url}\0{token}".encode()).hexdigest()
    return _STATES.setdefault(key, _HostState())


def next_link(header: str | None) -> str | None:
    m = _LINK_NEXT_RE.search(header or "")
    return m.group(1) if m else None


def aggregate(entries: list[tuple[str, str]], ref: str) -> CIStatus:
    """entries: (Name, success|failure|pending) → Gesamtstatus; keine Einträge → „none“."""
    if not entries:
        return CIStatus(state="none", ref=ref)
    states = {s for _, s in entries}
    state = "failure" if "failure" in states else "pending" if "pending" in states else "success"
    return CIStatus(state=state, ref=ref, details=[f"{n}: {s}" for n, s in entries])


class HttpRepoHost:
    """Basis für GitHubHost/ForgejoHost. Unterklassen setzen label, api_url und ggf. min_rate_remaining."""

    label = "Repo-Host"
    min_rate_remaining: int | None = None  # GitHub: 50 (ADR-0007)

    def __init__(self, name: str, base_url: str, token: str, username: str | None = None, *,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.username = username
        self._token = token
        self._transport = transport
        self._state = _state_for(self.api_url, token)

    def __repr__(self) -> str:  # ohne Token
        return f"<{type(self).__name__} {self.name} {self.api_url}>"

    @property
    def api_url(self) -> str:
        raise NotImplementedError

    @property
    def rate_remaining(self) -> int | None:
        """Restkontingent laut letzter Antwort (None = unbekannt bzw. Host ohne Rate-Limit-Header)."""
        return self._state.rate_remaining

    @property
    def rate_reset(self) -> datetime | None:
        return self._state.rate_reset

    def _headers(self) -> dict[str, str]:
        return {"User-Agent": USER_AGENT, "Accept": "application/json"}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.api_url + "/", headers=self._headers(), timeout=TIMEOUT,
                                 transport=self._transport, follow_redirects=False)

    @staticmethod
    def _repo_path(full_name: str) -> str:
        if not _REPO_RE.match(full_name or ""):
            raise RepoHostError(f"Ungültiger Repository-Name „{full_name}“ (erwartet „besitzer/name“).", 404)
        return "repos/" + quote(full_name, safe="/")

    def _rate_error(self) -> RepoHostError:
        reset = self._state.rate_reset
        when = f" (wieder verfügbar ab {reset.astimezone().strftime('%H:%M')} Uhr)" if reset else ""
        return RepoHostError(f"{self.label}-Rate-Limit erreicht{when}, Restkontingent "
                             f"{self._state.rate_remaining}. Bitte später erneut versuchen.", 503)

    def _check_rate(self) -> None:
        s = self._state
        if self.min_rate_remaining is None or s.rate_remaining is None or s.rate_remaining >= self.min_rate_remaining:
            return
        if s.rate_reset and datetime.now(UTC) >= s.rate_reset:
            s.rate_remaining = None  # Fenster abgelaufen
            return
        raise self._rate_error()

    def _update_rate(self, resp: httpx.Response) -> None:
        remaining, reset = resp.headers.get("x-ratelimit-remaining"), resp.headers.get("x-ratelimit-reset")
        if remaining and remaining.isdigit():
            self._state.rate_remaining = int(remaining)
        if reset and reset.isdigit():
            self._state.rate_reset = datetime.fromtimestamp(int(reset), UTC)

    async def _get(self, client: httpx.AsyncClient, url: str, params: dict | None = None, *,
                   repo: str | None = None, allow: tuple[int, ...] = ()) -> tuple[Any, str | None]:
        """GET mit ETag-Cache. Liefert (JSON, next-URL); Status in allow → (None, None)."""
        self._check_rate()
        req = client.build_request("GET", url, params=params)
        key = str(req.url)
        if cached := self._state.etags.get(key):
            req.headers["If-None-Match"] = cached[0]
        try:
            resp = await client.send(req)
        except httpx.TimeoutException:
            raise RepoHostError(f"{self.label} antwortet nicht ({self.base_url}, Zeitüberschreitung).") from None
        except httpx.TransportError:
            raise RepoHostError(f"{self.label} ist nicht erreichbar ({self.base_url}).") from None
        self._update_rate(resp)
        status = resp.status_code
        if status == 304 and cached:
            self._state.etags.move_to_end(key)
            return cached[1], cached[2]
        if status in allow:
            return None, None
        if status in (403, 429) and (resp.headers.get("x-ratelimit-remaining") == "0"
                                     or "retry-after" in resp.headers):
            raise self._rate_error()
        if status in (401, 403):
            raise RepoHostError(f"{self.label} ({self.name}): Zugang abgelehnt – Token prüfen.")
        if status == 404:
            what = f"Repository „{repo}“" if repo else "Ressource"
            raise RepoHostError(f"{self.label} ({self.name}): {what} nicht gefunden oder kein Zugriff.", 404)
        if status >= 300:
            log.warning("%s %s: HTTP %s für %s", self.label, self.name, status, req.url.path)
            raise RepoHostError(f"{self.label} ({self.name}) meldet Fehler {status}.")
        try:
            data = resp.json()
        except ValueError:
            raise RepoHostError(f"{self.label} ({self.name}) liefert keine gültige Antwort.") from None
        link = next_link(resp.headers.get("link"))
        if etag := resp.headers.get("etag"):
            self._state.etags[key] = (etag, data, link)
            self._state.etags.move_to_end(key)
            while len(self._state.etags) > ETAG_CACHE_SIZE:
                self._state.etags.popitem(last=False)
        return data, link

    async def _get_one(self, url: str, params: dict | None = None, **kw) -> Any:
        async with self._client() as client:
            return (await self._get(client, url, params, **kw))[0]

    async def _paginate(self, client: httpx.AsyncClient, url: str, params: dict | None = None,
                        limit: int | None = None, **kw) -> list:
        items: list = []
        next_url: str | None = url
        while next_url and (limit is None or len(items) < limit):
            data, link = await self._get(client, next_url, params, **kw)
            items.extend(data or [])
            params = None  # die next-URL enthält bereits alle Parameter
            # Token nur an den eigenen API-Host schicken
            next_url = link if link and link.startswith(self.api_url + "/") else None
        return items[:limit] if limit is not None else items

    async def latest_release(self, full_name: str) -> Release | None:
        """Neuestes veröffentlichtes Release (ohne Entwürfe/Vorabversionen); keins → None."""
        data = await self._get_one(f"{self._repo_path(full_name)}/releases/latest", repo=full_name, allow=(404,))
        if not data:
            return None
        return Release(tag=data["tag_name"], name=data.get("name") or None, published_at=data.get("published_at"),
                       url=data["html_url"], prerelease=bool(data.get("prerelease")))

    def _ref_path(self, ref: str) -> str:
        return quote(ref, safe="/")

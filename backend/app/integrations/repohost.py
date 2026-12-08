"""Gemeinsames Interface für GitHub und Forgejo (Phase 5, Vertrag: docs/development/phase5-contract.md).

Nur lesend. Implementierungen: app.integrations.github.GitHubHost, app.integrations.forgejo.ForgejoHost.
"""
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel


class RepoHostError(Exception):
    """Fehler mit deutscher, anzeigbarer Meldung. status_code für die API (404, 409, 502, 503)."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class RepoInfo(BaseModel):
    full_name: str  # "owner/repo"
    description: str | None = None
    default_branch: str
    private: bool
    archived: bool = False
    html_url: str
    clone_url: str  # HTTPS
    updated_at: datetime | None = None
    pushed_at: datetime | None = None
    open_issues_count: int | None = None  # wie vom Host geliefert (GitHub zählt PRs mit)


class Issue(BaseModel):
    """Issue oder Pull Request."""
    kind: Literal["issue", "pr"]
    number: int
    title: str
    state: Literal["open", "closed"]
    author: str | None = None
    labels: list[str] = []
    url: str
    created_at: datetime
    updated_at: datetime
    draft: bool = False  # nur PR


class Release(BaseModel):
    tag: str
    name: str | None = None
    published_at: datetime | None = None
    url: str
    prerelease: bool = False


class CIStatus(BaseModel):
    state: Literal["success", "failure", "pending", "none"]
    ref: str
    details: list[str] = []  # z. B. "tests: failure"


class RepoHost(Protocol):
    name: str  # Connection-Name

    async def check(self) -> str: ...  # Login prüfen, liefert Benutzername; RepoHostError bei Fehler
    async def list_repos(self) -> list[RepoInfo]: ...  # alle für das Token sichtbaren Repos
    async def get_repo(self, full_name: str) -> RepoInfo: ...
    async def list_issues(self, full_name: str, state: Literal["open", "closed", "all"] = "open",
                          limit: int = 100) -> list[Issue]: ...  # Issues UND PRs, nach updated_at absteigend
    async def latest_release(self, full_name: str) -> Release | None: ...
    async def ci_status(self, full_name: str, ref: str) -> CIStatus: ...
    def clone_auth(self) -> tuple[str, str]: ...  # (benutzer, token) für git clone --mirror über HTTPS


async def get_repo_host(session, name: str) -> RepoHost:  # noqa: ANN001
    """Connection (type github|forgejo) laden, entschlüsseln, passende Implementierung liefern.
    Fehlt sie → RepoHostError(…, 409). Implementiert von Worker B."""
    raise NotImplementedError

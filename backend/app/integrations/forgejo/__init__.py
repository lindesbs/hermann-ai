"""Forgejo/Gitea (API /api/v1) – lesend (ADR-0007), Schreiben nur Issues/Kommentare (ADR-0011). Mehrere Instanzen = mehrere Connections."""
from typing import Any, Literal
from urllib.parse import quote

from app.integrations.github.base import HttpRepoHost, aggregate
from app.integrations.repohost import CIStatus, Issue, RepoHostError, RepoInfo

PAGE = 50  # Forgejo-Standardmaximum je Seite


def _repo(d: dict[str, Any]) -> RepoInfo:
    return RepoInfo(full_name=d["full_name"], description=d.get("description") or None,
                    default_branch=d.get("default_branch") or "main", private=d["private"],
                    archived=d.get("archived", False), html_url=d["html_url"], clone_url=d["clone_url"],
                    updated_at=d.get("updated_at"), pushed_at=d.get("pushed_at"),
                    open_issues_count=d.get("open_issues_count"))


def _issue(d: dict[str, Any]) -> Issue:
    pr = d.get("pull_request")
    return Issue(kind="pr" if pr else "issue", number=d["number"], title=d["title"], state=d["state"],
                 author=(d.get("user") or {}).get("login"), labels=[lbl["name"] for lbl in d.get("labels") or []],
                 url=d["html_url"], created_at=d["created_at"], updated_at=d["updated_at"],
                 draft=bool(pr and pr.get("draft")))


_STATUS_MAP = {"success": "success", "warning": "success", "pending": "pending", "failure": "failure",
               "error": "failure"}


class ForgejoHost(HttpRepoHost):
    """base_url: Instanz-URL, z. B. „https://codeberg.org“."""

    label = "Forgejo"
    write_scope = "Scope „write:issue“"

    @property
    def api_url(self) -> str:
        return self.base_url + "/api/v1"

    def _headers(self) -> dict[str, str]:
        return {**super()._headers(), "Authorization": f"token {self._token}"}

    async def check(self) -> str:
        login = (await self._get_one("user"))["login"]
        self.username = self.username or login
        return login

    async def list_repos(self) -> list[RepoInfo]:
        async with self._client() as c:
            return [_repo(d) for d in await self._paginate(c, "user/repos", {"limit": PAGE})]

    async def get_repo(self, full_name: str) -> RepoInfo:
        return _repo(await self._get_one(self._repo_path(full_name), repo=full_name))

    async def list_issues(self, full_name: str, state: Literal["open", "closed", "all"] = "open",
                          limit: int = 100) -> list[Issue]:
        # Die API sortiert nach Erstellung; nach updated_at sortieren wir selbst (innerhalb des Limits).
        params = {"state": state, "limit": min(limit, PAGE)}
        async with self._client() as c:
            items = await self._paginate(c, f"{self._repo_path(full_name)}/issues", params, limit, repo=full_name)
        return sorted((_issue(d) for d in items), key=lambda i: i.updated_at, reverse=True)

    async def ci_status(self, full_name: str, ref: str) -> CIStatus:
        data = await self._get_one(f"{self._repo_path(full_name)}/commits/{self._ref_path(ref)}/status",
                                   repo=full_name)
        entries = [(s.get("context") or "status", _STATUS_MAP.get(s.get("status"), "pending"))
                   for s in data.get("statuses") or []]
        return aggregate(entries, ref)

    def _issue(self, d: dict[str, Any]) -> Issue:
        return _issue(d)

    async def _label_payload(self, full_name: str, labels: list[str]) -> list:
        """Forgejo erwartet Label-IDs statt Namen."""
        # shortcut: nur Repo-Labels, keine Organisations-Labels; bei Bedarf /orgs/{org}/labels ergänzen
        async with self._client() as c:
            existing = await self._paginate(c, f"{self._repo_path(full_name)}/labels", {"limit": PAGE},
                                            repo=full_name)
        ids = {lbl["name"].lower(): lbl["id"] for lbl in existing}
        if missing := [x for x in labels if x.lower() not in ids]:
            raise RepoHostError(f"Forgejo ({self.name}): Label(s) {', '.join(f'„{x}“' for x in missing)} gibt es "
                                f"in „{full_name}“ nicht. Vorhanden: {', '.join(lbl['name'] for lbl in existing) or 'keine'}.",
                                409)
        return [ids[x.lower()] for x in labels]

    def _ref_path(self, ref: str) -> str:
        return quote(ref, safe="")  # Forgejo-Router: "/" im Branchnamen nur kodiert als %2F

    def clone_auth(self) -> tuple[str, str]:
        return self.username or "x-access-token", self._token

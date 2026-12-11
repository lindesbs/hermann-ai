"""GitHub (github.com und Enterprise), REST-API 2022-11-28 (ADR-0007); Schreiben nur Issues/Kommentare (ADR-0011)."""
from typing import Any, Literal
from urllib.parse import urlsplit

from app.integrations.github.base import HttpRepoHost, aggregate
from app.integrations.repohost import CIStatus, Issue, RepoInfo

PUBLIC_API = "https://api.github.com"


def _repo(d: dict[str, Any]) -> RepoInfo:
    return RepoInfo(full_name=d["full_name"], description=d.get("description"), default_branch=d["default_branch"],
                    private=d["private"], archived=d.get("archived", False), html_url=d["html_url"],
                    clone_url=d["clone_url"], updated_at=d.get("updated_at"), pushed_at=d.get("pushed_at"),
                    open_issues_count=d.get("open_issues_count"))


def _issue(d: dict[str, Any], drafts: dict[int, bool]) -> Issue:
    is_pr = "pull_request" in d
    return Issue(kind="pr" if is_pr else "issue", number=d["number"], title=d["title"], state=d["state"],
                 author=(d.get("user") or {}).get("login"), labels=[lbl["name"] for lbl in d.get("labels") or []],
                 url=d["html_url"], created_at=d["created_at"], updated_at=d["updated_at"],
                 draft=is_pr and drafts.get(d["number"], False))


_CHECK_OK = {"success", "neutral", "skipped"}
_STATUS_MAP = {"success": "success", "pending": "pending", "failure": "failure", "error": "failure"}


class GitHubHost(HttpRepoHost):
    """base_url: „https://github.com“ (oder api.github.com) bzw. Enterprise-URL (API unter <url>/api/v3)."""

    label = "GitHub"
    min_rate_remaining = 50
    write_scope = "Fine-grained-Token: „Issues: Read and write“, klassisches Token: Scope „repo“"

    @property
    def api_url(self) -> str:
        if urlsplit(self.base_url).hostname in ("github.com", "www.github.com", "api.github.com"):
            return PUBLIC_API
        return self.base_url if self.base_url.endswith("/api/v3") else self.base_url + "/api/v3"

    def _headers(self) -> dict[str, str]:
        return {**super()._headers(), "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                "Authorization": f"Bearer {self._token}"}

    async def check(self) -> str:
        return (await self._get_one("user"))["login"]

    async def list_repos(self) -> list[RepoInfo]:
        async with self._client() as c:
            return [_repo(d) for d in await self._paginate(c, "user/repos", {"per_page": 100, "sort": "updated"})]

    async def get_repo(self, full_name: str) -> RepoInfo:
        return _repo(await self._get_one(self._repo_path(full_name), repo=full_name))

    async def list_issues(self, full_name: str, state: Literal["open", "closed", "all"] = "open",
                          limit: int = 100) -> list[Issue]:
        path = self._repo_path(full_name)
        params = {"state": state, "sort": "updated", "direction": "desc", "per_page": min(limit, 100)}
        async with self._client() as c:
            items = await self._paginate(c, f"{path}/issues", params, limit, repo=full_name)
            drafts: dict[int, bool] = {}
            if any("pull_request" in d for d in items):  # draft steht nur in der Pulls-Liste
                pulls = await self._paginate(c, f"{path}/pulls", params, limit, repo=full_name)
                drafts = {p["number"]: bool(p.get("draft")) for p in pulls}
        return [_issue(d, drafts) for d in items]

    async def ci_status(self, full_name: str, ref: str) -> CIStatus:
        """Combined Status (klassische Statuses) + Check-Runs (Actions & Co.)."""
        path = f"{self._repo_path(full_name)}/commits/{self._ref_path(ref)}"
        async with self._client() as c:
            combined, _ = await self._get(c, f"{path}/status", repo=full_name)
            # 403: Fine-grained-Token ohne „Checks“-Leserecht → nur Statuses auswerten
            checks, _ = await self._get(c, f"{path}/check-runs", {"per_page": 100}, repo=full_name, allow=(403,))
        entries = [(s["context"], _STATUS_MAP.get(s["state"], "pending")) for s in combined.get("statuses") or []]
        for run in (checks or {}).get("check_runs") or []:
            if run.get("status") != "completed":
                state = "pending"
            else:
                state = "success" if run.get("conclusion") in _CHECK_OK else "failure"
            entries.append((run["name"], state))
        return aggregate(entries, ref)

    def _issue(self, d: dict[str, Any]) -> Issue:
        return _issue(d, {})

    def clone_auth(self) -> tuple[str, str]:
        return "x-access-token", self._token

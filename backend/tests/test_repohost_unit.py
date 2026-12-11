"""RepoHost-Implementierungen mit httpx.MockTransport (Antworten in der Form echter GitHub-/Forgejo-Antworten)."""
import json
import time

import httpx
import pytest

from app.core import crypto
from app.integrations.forgejo import ForgejoHost
from app.integrations.github import GitHubHost
from app.integrations.github import base as host_base
from app.integrations.repohost import RepoHostError, get_repo_host
from app.models import Connection

TOKEN = "ghp_SECRET0123456789abcdef"
API = "https://api.github.com"


@pytest.fixture(autouse=True)
def _fresh_state():
    host_base._STATES.clear()  # ETag-Cache/Rate-Limit nicht zwischen Tests teilen


def gh_repo(name="stefan/hermann", **kw) -> dict:
    return {"id": 1, "full_name": name, "name": name.split("/")[1], "description": "Assistent",
            "default_branch": "main", "private": True, "archived": False,
            "html_url": f"https://github.com/{name}", "clone_url": f"https://github.com/{name}.git",
            "updated_at": "2026-12-01T10:00:00Z", "pushed_at": "2026-12-01T09:00:00Z", "open_issues_count": 3,
            "owner": {"login": name.split("/")[0]}, **kw}


def gh_issue(number, *, pr=False, **kw) -> dict:
    d = {"number": number, "title": f"Titel {number}", "state": "open", "user": {"login": "stefan"},
         "labels": [{"id": 1, "name": "bug", "color": "f00"}], "html_url": f"https://github.com/o/r/issues/{number}",
         "created_at": "2026-11-01T10:00:00Z", "updated_at": f"2026-12-0{9 - number}T10:00:00Z",
         "comments": 0, **kw}
    if pr:
        d["pull_request"] = {"url": f"{API}/repos/o/r/pulls/{number}", "merged_at": None}
    return d


def headers(remaining=4999, **extra) -> dict:
    return {"x-ratelimit-limit": "5000", "x-ratelimit-remaining": str(remaining),
            "x-ratelimit-reset": str(int(time.time()) + 3600), **extra}


class Recorder:
    """MockTransport-Handler: Routen nach Pfad, merkt sich alle Anfragen."""

    def __init__(self, routes):
        self.routes, self.requests = routes, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.routes(request)


def gh(routes) -> tuple[GitHubHost, Recorder]:
    rec = Recorder(routes)
    return GitHubHost("gh", "https://github.com", TOKEN, transport=httpx.MockTransport(rec)), rec


# --- GitHub ----------------------------------------------------------------------------------------------------


async def test_github_headers_and_check():
    host, rec = gh(lambda r: httpx.Response(200, json={"login": "stefan"}, headers=headers()))
    assert await host.check() == "stefan"
    req = rec.requests[0]
    assert str(req.url) == f"{API}/user"
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert req.headers["accept"] == "application/vnd.github+json"
    assert req.headers["x-github-api-version"] == "2022-11-28"
    assert req.headers["user-agent"] == "hermann-ai"
    assert host.rate_remaining == 4999 and host.rate_reset is not None
    assert TOKEN not in repr(host)


def test_github_enterprise_api_url():
    assert GitHubHost("e", "https://ghe.example.org/", "t").api_url == "https://ghe.example.org/api/v3"
    assert GitHubHost("e", "https://ghe.example.org/api/v3", "t").api_url == "https://ghe.example.org/api/v3"
    assert GitHubHost("p", "https://api.github.com", "t").api_url == API


async def test_github_list_repos_paginates_via_link_header():
    def routes(r):
        if r.url.params.get("page") == "2":
            return httpx.Response(200, json=[gh_repo("o/zwei", archived=True)], headers=headers())
        assert r.url.params["per_page"] == "100"
        link = f'<{API}/user/repos?per_page=100&sort=updated&page=2>; rel="next", <{API}/user/repos?page=2>; rel="last"'
        return httpx.Response(200, json=[gh_repo("o/eins")], headers=headers(link=link))

    host, rec = gh(routes)
    repos = await host.list_repos()
    assert [r.full_name for r in repos] == ["o/eins", "o/zwei"] and repos[1].archived
    assert repos[0].private and repos[0].clone_url == "https://github.com/o/eins.git"
    assert len(rec.requests) == 2


async def test_github_pagination_never_follows_foreign_host():
    link = '<https://evil.example/user/repos?page=2>; rel="next"'
    host, rec = gh(lambda r: httpx.Response(200, json=[gh_repo()], headers=headers(link=link)))
    assert len(await host.list_repos()) == 1 and len(rec.requests) == 1


async def test_github_issues_and_prs_split_with_draft():
    def routes(r):
        if r.url.path.endswith("/issues"):
            assert r.url.params["sort"] == "updated" and r.url.params["direction"] == "desc"
            return httpx.Response(200, headers=headers(), json=[
                gh_issue(1), gh_issue(2, pr=True), gh_issue(3, pr=True), gh_issue(4)])
        if r.url.path.endswith("/pulls"):
            return httpx.Response(200, headers=headers(), json=[
                {"number": 2, "draft": True, "state": "open"}, {"number": 3, "draft": False, "state": "open"}])
        raise AssertionError(r.url)

    host, _ = gh(routes)
    items = await host.list_issues("o/r")
    assert [(i.number, i.kind, i.draft) for i in items] == [
        (1, "issue", False), (2, "pr", True), (3, "pr", False), (4, "issue", False)]
    assert items[0].labels == ["bug"] and items[0].author == "stefan"


async def test_github_issues_without_prs_skip_pulls_request_and_respect_limit():
    def routes(r):
        assert r.url.path.endswith("/issues"), "Pulls nur abfragen, wenn PRs vorkommen"
        link = f'<{API}/repos/o/r/issues?page=2>; rel="next"'
        return httpx.Response(200, json=[gh_issue(1), gh_issue(2)], headers=headers(link=link))

    host, rec = gh(routes)
    items = await host.list_issues("o/r", state="all", limit=2)
    assert len(items) == 2 and len(rec.requests) == 1
    assert rec.requests[0].url.params["state"] == "all" and rec.requests[0].url.params["per_page"] == "2"


def ci_routes(statuses, check_runs, checks_status=200):
    def routes(r):
        if r.url.path.endswith("/status"):
            state = "pending" if not statuses else "success"
            return httpx.Response(200, headers=headers(), json={
                "state": state, "sha": "abc", "total_count": len(statuses), "statuses": statuses})
        if r.url.path.endswith("/check-runs"):
            if checks_status != 200:
                return httpx.Response(checks_status, headers=headers(), json={"message": "Resource not accessible"})
            return httpx.Response(200, headers=headers(), json={"total_count": len(check_runs),
                                                                "check_runs": check_runs})
        raise AssertionError(r.url)
    return routes


@pytest.mark.parametrize(("statuses", "runs", "expected"), [
    ([], [], "none"),
    ([{"context": "ci/jenkins", "state": "success"}], [], "success"),
    ([{"context": "ci/jenkins", "state": "success"}], [{"name": "tests", "status": "completed",
                                                         "conclusion": "failure"}], "failure"),
    ([], [{"name": "lint", "status": "completed", "conclusion": "skipped"},
          {"name": "tests", "status": "in_progress", "conclusion": None}], "pending"),
    ([{"context": "deploy", "state": "error"}], [{"name": "t", "status": "completed", "conclusion": "success"}],
     "failure"),
    ([], [{"name": "tests", "status": "completed", "conclusion": "success"},
          {"name": "docs", "status": "completed", "conclusion": "neutral"}], "success"),
])
async def test_github_ci_aggregation(statuses, runs, expected):
    host, _ = gh(ci_routes(statuses, runs))
    ci = await host.ci_status("o/r", "main")
    assert ci.state == expected and ci.ref == "main"
    assert len(ci.details) == len(statuses) + len(runs)


async def test_github_ci_ignores_missing_checks_permission_and_quotes_ref():
    host, rec = gh(ci_routes([{"context": "ci", "state": "failure"}], [], checks_status=403))
    ci = await host.ci_status("o/r", "feature/x y")
    assert ci.state == "failure" and ci.details == ["ci: failure"]
    assert rec.requests[0].url.raw_path.startswith(b"/repos/o/r/commits/feature/x%20y/status")


async def test_github_latest_release_and_none():
    rel = {"tag_name": "v1.2", "name": "", "published_at": "2026-11-30T12:00:00Z", "prerelease": False,
           "html_url": "https://github.com/o/r/releases/tag/v1.2"}
    host, _ = gh(lambda r: httpx.Response(200, json=rel, headers=headers()))
    r = await host.latest_release("o/r")
    assert r.tag == "v1.2" and r.name is None and r.published_at.year == 2026
    host, _ = gh(lambda r: httpx.Response(404, json={"message": "Not Found"}, headers=headers()))
    assert await host.latest_release("o/r") is None


async def test_github_etag_304_reuses_cached_body():
    def routes(r):
        if r.headers.get("if-none-match") == '"abc"':
            return httpx.Response(304, headers=headers(remaining=4998))
        return httpx.Response(200, json=gh_repo(), headers=headers(etag='"abc"'))

    host, rec = gh(routes)
    first = await host.get_repo("stefan/hermann")
    # neues Host-Objekt (wie bei jedem Sync) teilt den Cache
    host2 = GitHubHost("gh", "https://github.com", TOKEN, transport=httpx.MockTransport(rec))
    second = await host2.get_repo("stefan/hermann")
    assert first == second and len(rec.requests) == 2
    assert "if-none-match" not in rec.requests[0].headers and rec.requests[1].headers["if-none-match"] == '"abc"'
    # anderes Token → eigener Cache
    host3 = GitHubHost("gh", "https://github.com", "anderes", transport=httpx.MockTransport(rec))
    await host3.get_repo("stefan/hermann")
    assert "if-none-match" not in rec.requests[2].headers


async def test_github_rate_limit_low_remaining_blocks_next_request():
    host, rec = gh(lambda r: httpx.Response(200, json=gh_repo(), headers=headers(remaining=49)))
    await host.get_repo("o/r")  # Antwort kommt noch an, Restkontingent wird gemerkt
    assert host.rate_remaining == 49
    with pytest.raises(RepoHostError) as exc:
        await host.get_repo("o/r")
    assert exc.value.status_code == 503 and "GitHub-Rate-Limit erreicht" in exc.value.message
    assert len(rec.requests) == 1  # gar nicht erst angefragt


async def test_github_rate_limit_exhausted_403_and_reset_passed():
    host, _ = gh(lambda r: httpx.Response(403, json={"message": "API rate limit exceeded"},
                                          headers=headers(remaining=0)))
    with pytest.raises(RepoHostError) as exc:
        await host.check()
    assert exc.value.status_code == 503
    # Fenster abgelaufen → wieder erlaubt
    host._state.rate_reset = host_base.datetime.now(host_base.UTC).replace(year=2020)
    host._transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"login": "x"}, headers=headers()))
    assert await host.check() == "x"


@pytest.mark.parametrize(("status", "code", "text"), [
    (401, 502, "Zugang abgelehnt – Token prüfen"),
    (403, 502, "Zugang abgelehnt – Token prüfen"),
    (404, 404, "Repository „o/r“ nicht gefunden"),
    (500, 502, "meldet Fehler 500"),
])
async def test_github_error_mapping(status, code, text):
    host, _ = gh(lambda r: httpx.Response(status, json={"message": f"Bad credentials {TOKEN}"}, headers=headers()))
    with pytest.raises(RepoHostError) as exc:
        await host.get_repo("o/r")
    assert exc.value.status_code == code and text in exc.value.message
    assert TOKEN not in str(exc.value) and TOKEN not in repr(exc.value)


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("timeout")])
async def test_unreachable_and_timeout_502(error):
    def routes(r):
        raise error

    host, _ = gh(routes)
    with pytest.raises(RepoHostError) as exc:
        await host.list_repos()
    assert exc.value.status_code == 502 and "GitHub" in exc.value.message and TOKEN not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


async def test_invalid_repo_name_rejected_without_request():
    host, rec = gh(lambda r: httpx.Response(200, json={}))
    with pytest.raises(RepoHostError) as exc:
        await host.get_repo("../../user")
    assert exc.value.status_code == 404 and not rec.requests


def test_clone_auth():
    assert GitHubHost("gh", "https://github.com", TOKEN).clone_auth() == ("x-access-token", TOKEN)
    assert ForgejoHost("fj", "https://codeberg.org", "t", "stefan").clone_auth() == ("stefan", "t")


# --- Forgejo ---------------------------------------------------------------------------------------------------

FJ = "https://git.example.org"


def fj_issue(number, updated, pr=None) -> dict:
    return {"number": number, "title": f"T{number}", "state": "open", "user": {"login": "stefan"}, "labels": [],
            "html_url": f"{FJ}/o/r/issues/{number}", "created_at": "2026-11-01T10:00:00Z", "updated_at": updated,
            "pull_request": pr}


async def test_forgejo_paths_auth_pagination_and_sorting():
    def routes(r):
        assert r.headers["authorization"] == "token fjtok" and r.headers["user-agent"] == "hermann-ai"
        if r.url.path == "/api/v1/user":
            return httpx.Response(200, json={"login": "stefan"})
        if r.url.path == "/api/v1/repos/o/r/issues":
            if r.url.params.get("page") == "2":
                return httpx.Response(200, json=[fj_issue(1, "2026-12-05T00:00:00Z")])
            assert r.url.params["state"] == "open" and r.url.params["limit"] == "50"
            return httpx.Response(200, headers={"link": f'<{FJ}/api/v1/repos/o/r/issues?state=open&page=2>; rel="next"'},
                                  json=[fj_issue(3, "2026-12-01T00:00:00Z",
                                                 {"merged": False, "draft": True, "html_url": "x"}),
                                        fj_issue(2, "2026-12-03T00:00:00Z")])
        raise AssertionError(r.url)

    host = ForgejoHost("fj", FJ + "/", "fjtok", transport=httpx.MockTransport(routes))
    assert host.api_url == FJ + "/api/v1" and host.rate_remaining is None
    assert await host.check() == "stefan" and host.clone_auth() == ("stefan", "fjtok")
    items = await host.list_issues("o/r")
    assert [(i.number, i.kind, i.draft) for i in items] == [(1, "issue", False), (2, "issue", False), (3, "pr", True)]


@pytest.mark.parametrize(("statuses", "expected"), [
    (None, "none"),
    ([{"context": "ci/woodpecker", "status": "success"}, {"context": "lint", "status": "warning"}], "success"),
    ([{"context": "build", "status": "pending"}, {"context": "lint", "status": "success"}], "pending"),
    ([{"context": "build", "status": "error"}, {"context": "lint", "status": "pending"}], "failure"),
])
async def test_forgejo_ci_status(statuses, expected):
    body = {"state": "" if not statuses else "x", "sha": "", "total_count": len(statuses or []), "statuses": statuses}
    host = ForgejoHost("fj", FJ, "t", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    ci = await host.ci_status("o/r", "main")
    assert ci.state == expected


async def test_forgejo_repo_and_unauthorized():
    repo = {"full_name": "o/r", "description": "", "default_branch": "main", "private": False, "archived": False,
            "html_url": f"{FJ}/o/r", "clone_url": f"{FJ}/o/r.git", "updated_at": "2026-12-01T00:00:00Z",
            "open_issues_count": 2}
    host = ForgejoHost("fj", FJ, "t", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=repo)))
    info = await host.get_repo("o/r")
    assert info.description is None and info.pushed_at is None and info.open_issues_count == 2
    host = ForgejoHost("fj", FJ, "geheim123", transport=httpx.MockTransport(
        lambda r: httpx.Response(401, json={"message": "token is required"})))
    with pytest.raises(RepoHostError) as exc:
        await host.list_repos()
    assert exc.value.message == "Forgejo (fj): Zugang abgelehnt – Token prüfen." and "geheim123" not in str(exc.value)


# --- get_repo_host ---------------------------------------------------------------------------------------------


async def test_get_repo_host(session):
    session.add_all([
        Connection(type="github", name="gh", base_url="https://github.com", secret_encrypted=crypto.encrypt(TOKEN)),
        Connection(type="forgejo", name="fj", base_url=FJ, username="stefan", secret_encrypted=crypto.encrypt("t")),
        Connection(type="nextcloud", name="nc", base_url="http://nc", username="u",
                   secret_encrypted=crypto.encrypt("p")),
        Connection(type="forgejo", name="kaputt", base_url=FJ, secret_encrypted="kein-fernet-token"),
    ])
    await session.commit()
    gh_host = await get_repo_host(session, "gh")
    assert isinstance(gh_host, GitHubHost) and gh_host.name == "gh" and gh_host.clone_auth()[1] == TOKEN
    fj_host = await get_repo_host(session, "fj")
    assert isinstance(fj_host, ForgejoHost) and fj_host.clone_auth() == ("stefan", "t")
    for name, text in [("fehlt", "nicht gefunden"), ("nc", "vom Typ „nextcloud“"), ("kaputt", "entschlüsselt")]:
        with pytest.raises(RepoHostError) as exc:
            await get_repo_host(session, name)
        assert exc.value.status_code == 409 and text in exc.value.message


# --- Schreiben (ADR-0011) --------------------------------------------------------------------------------------


async def test_github_create_issue_and_comment():
    def routes(r):
        assert r.method == "POST" and r.headers["authorization"] == f"Bearer {TOKEN}"
        body = json.loads(r.content)
        if r.url.path == "/repos/o/r/issues":
            assert body == {"title": "Neu", "body": "Text", "labels": ["bug"]}
            return httpx.Response(201, json=gh_issue(7, title="Neu"), headers=headers())
        if r.url.path == "/repos/o/r/issues/7/comments":
            assert body == {"body": "Danke"}
            return httpx.Response(201, json={"id": 1, "html_url": "https://github.com/o/r/issues/7#issuecomment-1"})
        raise AssertionError(r.url)

    host, rec = gh(routes)
    issue = await host.create_issue("o/r", "Neu", "Text", ["bug"])
    assert (issue.number, issue.title, issue.kind) == (7, "Neu", "issue")
    assert await host.comment("o/r", 7, "Danke") == "https://github.com/o/r/issues/7#issuecomment-1"
    assert "if-none-match" not in rec.requests[0].headers


@pytest.mark.parametrize(("status", "code", "text"), [
    (403, 409, "Keine Schreibberechtigung für „o/r“"),
    (404, 404, "Issue/PR #3 in „o/r“ nicht gefunden"),
    (410, 409, "Issues sind in „o/r“ deaktiviert"),
    (401, 502, "Zugang abgelehnt"),
])
async def test_github_write_errors(status, code, text):
    host, _ = gh(lambda r: httpx.Response(status, json={"message": f"x {TOKEN}"}, headers=headers()))
    with pytest.raises(RepoHostError) as exc:
        await host.comment("o/r", 3, "Hallo")
    assert exc.value.status_code == code and text in exc.value.message and TOKEN not in str(exc.value)
    if status == 403:
        assert "Issues: Read and write" in exc.value.message


async def test_write_rate_limit_403_is_rate_error():
    host, _ = gh(lambda r: httpx.Response(403, json={}, headers=headers(remaining=0)))
    with pytest.raises(RepoHostError) as exc:
        await host.create_issue("o/r", "T", "")
    assert exc.value.status_code == 503


async def test_forgejo_create_issue_maps_label_names_to_ids():
    labels = [{"id": 4, "name": "Bug"}, {"id": 9, "name": "feature"}]

    def routes(r):
        assert r.headers["authorization"] == "token t"
        if r.method == "GET" and r.url.path == "/api/v1/repos/o/r/labels":
            return httpx.Response(200, json=labels)
        if r.method == "POST" and r.url.path == "/api/v1/repos/o/r/issues":
            assert json.loads(r.content) == {"title": "Neu", "body": "", "labels": [4, 9]}
            return httpx.Response(201, json=fj_issue(5, "2026-12-09T00:00:00Z"))
        if r.method == "POST" and r.url.path == "/api/v1/repos/o/r/issues/5/comments":
            return httpx.Response(201, json={"id": 2, "html_url": f"{FJ}/o/r/issues/5#issuecomment-2"})
        raise AssertionError(r.url)

    host = ForgejoHost("fj", FJ, "t", transport=httpx.MockTransport(routes))
    issue = await host.create_issue("o/r", "Neu", "", ["bug", "Feature"])
    assert issue.number == 5 and issue.kind == "issue"
    assert await host.comment("o/r", 5, "ok") == f"{FJ}/o/r/issues/5#issuecomment-2"
    with pytest.raises(RepoHostError) as exc:
        await host.create_issue("o/r", "Neu", "", ["fehlt"])
    assert exc.value.status_code == 409 and "„fehlt“" in exc.value.message and "Bug, feature" in exc.value.message


async def test_forgejo_write_without_scope():
    host = ForgejoHost("fj", FJ, "geheim123", transport=httpx.MockTransport(lambda r: httpx.Response(
        403, json={"message": "token does not have at least one of required scope(s): [write:issue]"})))
    with pytest.raises(RepoHostError) as exc:
        await host.create_issue("o/r", "T", "x")
    assert exc.value.status_code == 409 and "write:issue" in exc.value.message and "geheim123" not in str(exc.value)

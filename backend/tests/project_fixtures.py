"""Hilfen für Projekt-Tests: temporäre Git-Repos, Stack-Dateien, Fake-RepoHost, Mock-Packagist/PyPI."""
import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from app.integrations.repohost import CIStatus, Issue, Release, RepoHostError, RepoInfo


def git(cwd: Path, *args: str, date: datetime | None = None) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.org",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.org"}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date.isoformat()
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def commit(repo: Path, files: dict[str, str], message: str, date: datetime | None = None) -> None:
    for rel, content in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(content)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, date=date)


COMPOSER_JSON = json.dumps({
    "name": "acme/shop",
    "require": {"php": "^8.2", "ext-json": "*", "symfony/framework-bundle": "7.1.*", "contao/core-bundle": "5.3.*",
                "acme/fresh": "^2.0"},
    "require-dev": {"phpunit/phpunit": "^10.5"},
})
COMPOSER_LOCK = json.dumps({
    "packages": [{"name": "symfony/framework-bundle", "version": "v7.1.3"},
                 {"name": "contao/core-bundle", "version": "5.3.10"},
                 {"name": "acme/fresh", "version": "2.0.0"},
                 {"name": "symfony/yaml", "version": "v7.1.0"}],  # transitiv → nicht geprüft
    "packages-dev": [{"name": "phpunit/phpunit", "version": "10.5.0"}],
})
BUNDLES = """<?php
return [
    Symfony\\Bundle\\FrameworkBundle\\FrameworkBundle::class => ['all' => true],
    Contao\\CoreBundle\\ContaoCoreBundle::class => ['all' => true],
    Acme\\ShopBundle\\AcmeShopBundle::class => ['dev' => true],
];
"""
DCA_NESTED = """<?php
// Felder mit Klammern in Strings: 'fake' => [ soll nicht zählen
$GLOBALS['TL_DCA']['tl_product'] = [
    'config' => ['dataContainer' => 'Table', 'sql' => ['keys' => ['id' => 'primary']]],
    'fields' => [
        'id' => ['sql' => "int(10) unsigned NOT NULL auto_increment"],
        'title' => ['label' => ['Titel ]', 'x'], 'eval' => ['mandatory' => true]],
        /* 'commented' => [], */
        'price' => array('sql' => "decimal(10,2) NOT NULL default '0.00'"),
    ],
];
"""
DCA_GLOBALS = """<?php
$GLOBALS['TL_DCA']['tl_news']['fields']['teaser_image'] = ['inputType' => 'fileTree'];
$GLOBALS['TL_DCA']['tl_news']['fields']['subtitle2'] = ['inputType' => 'text'];
"""
PYPROJECT = """[project]
name = "acme-tool"
requires-python = ">=3.12"
dependencies = ["httpx>=0.27", "Pydantic_Core==2.0.0", "uncached ; python_version < '3.13'", "noversion"]

[dependency-groups]
dev = ["pytest>=8"]
"""
UV_LOCK = """version = 1
[[package]]
name = "httpx"
version = "0.27.2"
[[package]]
name = "pytest"
version = "8.3.0"
"""


def stack_files() -> dict[str, str]:
    return {
        "composer.json": COMPOSER_JSON, "composer.lock": COMPOSER_LOCK, "config/bundles.php": BUNDLES,
        "config/services.yaml": "services:\n  _defaults:\n    autowire: true\n",
        "config/packages/framework.yaml": "framework: ~\n", "contao/dca/tl_product.php": DCA_NESTED,
        "src/Resources/contao/dca/tl_news.php": DCA_GLOBALS, "tools/pyproject.toml": PYPROJECT,
        "tools/uv.lock": UV_LOCK, "README.md": "# Shop\n\nDoku.\n", "docs/adr/0001.md": "# ADR 1\n",
    }


def make_repo(root: Path, *, old: bool = False, dirty: bool = True) -> Path:
    """main mit 3 Commits, Branch feature (+2/-1 gegenüber main), optional geändert + unversioniert."""
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    now = datetime.now(UTC)
    base = now - timedelta(days=60 if old else 2)
    commit(repo, stack_files(), "Start", date=base - timedelta(days=40))
    commit(repo, {"a.txt": "1\n"}, "Erster Schritt", date=base - timedelta(days=1))
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, {"f1.txt": "x\n"}, "Feature 1", date=base - timedelta(hours=12))
    commit(repo, {"f2.txt": "y\n"}, "Feature 2", date=base - timedelta(hours=11))
    git(repo, "checkout", "-q", "main")
    commit(repo, {"a.txt": "2\n"}, "Fix auf main", date=base)
    if dirty:
        (repo / "a.txt").write_text("dirty\n")
        (repo / "neu.txt").write_text("neu\n")
    return repo


def tree_state(git_dir: Path) -> dict[str, tuple[int, int, str]]:
    """Alle Dateien unter .git mit Größe, mtime_ns und Hash (für den Nur-lesen-Nachweis)."""
    state = {}
    for p in sorted(git_dir.rglob("*")):
        if p.is_file():
            st = p.stat()
            state[str(p.relative_to(git_dir))] = (st.st_size, st.st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
    return state


# --- Fake RepoHost ---------------------------------------------------------------------------------------------

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def issue(n: int, kind: str = "issue", title: str | None = None, **kw) -> Issue:
    return Issue(kind=kind, number=n, title=title or f"Aufgabe {n}", state="open", author="anna",
                 url=f"http://fj/acme/shop/{n}", created_at=T0, updated_at=T0, **kw)


class FakeHost:
    def __init__(self, name: str = "fj", clone_url: str = "http://fj/acme/shop.git", issues=None, fail=None,
                 ci_fail=None):
        self.name = name
        self.clone_url = clone_url
        self.issues = issues if issues is not None else [
            issue(1, labels=["bug"]), issue(2, "pr", "Neue Kasse", draft=True), issue(3)]
        self.fail = fail
        self.ci_fail = ci_fail

    def _info(self, full_name: str) -> RepoInfo:
        return RepoInfo(full_name=full_name, default_branch="main", private=True, html_url="http://fj/" + full_name,
                        clone_url=self.clone_url)

    async def check(self) -> str:
        return "anna"

    async def list_repos(self) -> list[RepoInfo]:
        return [self._info("acme/shop"), self._info("acme/blog")]

    async def get_repo(self, full_name: str) -> RepoInfo:
        if self.fail:
            raise self.fail
        return self._info(full_name)

    async def list_issues(self, full_name, state="open", limit=100):
        if self.fail:
            raise self.fail
        return self.issues

    async def latest_release(self, full_name):
        return Release(tag="v1.2", published_at=T0, url="http://fj/r/v1.2")

    async def ci_status(self, full_name, ref):
        if self.ci_fail:
            raise self.ci_fail
        return CIStatus(state="failure", ref=ref, details=["tests: failure"])

    def clone_auth(self) -> tuple[str, str]:
        return ("anna", "geheimes-token-123")


def host_factory(host: FakeHost):
    async def get_repo_host(session, name):
        if name != host.name:
            raise RepoHostError(f"Verbindung „{name}“ nicht gefunden.", 409)
        return host
    return get_repo_host


# --- Packagist/PyPI --------------------------------------------------------------------------------------------

REGISTRY = {
    "https://repo.packagist.org/p2/symfony/framework-bundle.json": {"packages": {"symfony/framework-bundle": [
        {"version": "v8.0.0-RC1"}, {"version": "v7.2.1"}, {"version": "v7.1.3"}, {"version": "dev-main"}]}},
    "https://repo.packagist.org/p2/contao/core-bundle.json": {"packages": {"contao/core-bundle": [
        {"version": "5.3.12"}, {"version": "5.3.10"}]}},
    "https://repo.packagist.org/p2/acme/fresh.json": {"packages": {"acme/fresh": [{"version": "2.0.0"}]}},
    "https://repo.packagist.org/p2/phpunit/phpunit.json": {"packages": {"phpunit/phpunit": [
        {"version": "11.0.0"}, {"version": "10.5.0"}]}},
    "https://pypi.org/pypi/httpx/json": {"info": {"version": "0.28.1"}, "releases": {
        "0.27.2": [{}], "0.28.1": [{"yanked": False}], "1.0.0b1": [{}], "0.29.0": [{"yanked": True}]}},
    "https://pypi.org/pypi/pydantic-core/json": {"info": {"version": "2.0.0"}, "releases": {"2.0.0": []}},
    "https://pypi.org/pypi/pytest/json": {"info": {"version": "9.0.0"}, "releases": {"8.3.0": [], "9.0.0": []}},
}


def registry_transport(calls: list[str], down: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if down:
            raise httpx.ConnectError("offline", request=request)
        if url in REGISTRY:
            return httpx.Response(200, json=REGISTRY[url])
        return httpx.Response(404, json={})
    return httpx.MockTransport(handler)

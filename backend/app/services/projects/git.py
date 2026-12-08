"""Git-Analyse, ausschließlich lesend (ADR-0007).

- Aufruf über `asyncio.create_subprocess_exec` mit fester Argumentliste, nie über eine Shell, mit Timeout.
- `GIT_OPTIONAL_LOCKS=0`: `git status` schreibt den Index nicht zurück; `core.fsmonitor=false`, damit eine
  Repo-Konfiguration keine Programme starten kann. Kein fetch/checkout/gc.
- Arbeitsverzeichnis (`local`) oder Bare-Mirror (`mirror`, nur Refs/Objekte, keine uncommitted Changes).
"""
import asyncio
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

TIMEOUT = 30
MAX_BRANCHES = 50
MAX_FILES = 50  # Dateiliste der uncommitted Changes
MAX_READ = 2_000_000  # Bytes je gelesener Datei
SEP = "\x1f"

BASE_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_TERMINAL_PROMPT": "0",
    "LC_ALL": "C",
}
SAFE_CONFIG = ["-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "credential.helper="]


class GitError(Exception):
    """Git-Aufruf fehlgeschlagen (deutsche Meldung)."""


def git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(BASE_ENV)
    env.update(extra or {})
    return env


async def run_git(args: list[str], *, cwd: str | None = None, git_dir: str | None = None, timeout: float = TIMEOUT,
                  env: dict[str, str] | None = None, check: bool = True) -> tuple[int, str]:
    """`git …` ausführen; liefert (returncode, stdout). Bei check=True GitError mit stderr (gekürzt)."""
    cmd = ["git", *SAFE_CONFIG]
    if git_dir:
        cmd.append(f"--git-dir={git_dir}")
    proc = await asyncio.create_subprocess_exec(
        *cmd, *args, cwd=cwd, env=git_env(env), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise GitError(f"Git-Aufruf dauerte zu lange (> {int(timeout)} s): git {args[0]}") from None
    if check and proc.returncode != 0:
        msg = err.decode(errors="replace").strip().splitlines()
        raise GitError(f"git {args[0]} fehlgeschlagen: {msg[-1] if msg else proc.returncode}"[:500])
    return proc.returncode, out.decode(errors="replace")


async def is_work_tree(path: str) -> bool:
    try:
        code, out = await run_git(["rev-parse", "--is-inside-work-tree"], cwd=path, check=False)
    except (OSError, GitError):
        return False
    return code == 0 and out.strip() == "true"


@dataclass
class Repo:
    """Ort eines Repos: Arbeitsverzeichnis (path) oder Bare-Mirror (git_dir)."""
    path: str | None = None
    git_dir: str | None = None

    @property
    def source(self) -> str:
        return "mirror" if self.git_dir else "local"

    async def git(self, args: list[str], check: bool = True) -> tuple[int, str]:
        return await run_git(args, cwd=self.path, git_dir=self.git_dir, check=check)

    async def out(self, args: list[str]) -> str:
        return (await self.git(args))[1]

    # --- Dateizugriff für die Analyzer (Arbeitsverzeichnis bzw. HEAD des Mirrors) ---

    async def list_files(self) -> list[str]:
        if self.git_dir:
            code, out = await self.git(["ls-tree", "-r", "-z", "--name-only", "HEAD"], check=False)
        else:
            code, out = await self.git(["ls-files", "-z"], check=False)
        return [f for f in out.split("\0") if f] if code == 0 else []

    async def read(self, rel: str) -> str | None:
        """Dateiinhalt als Text oder None (fehlt/zu groß). Lokal: nur innerhalb des Repos (keine Symlinks hinaus)."""
        if self.git_dir:
            code, out = await self.git(["show", f"HEAD:{rel}"], check=False)
            return out if code == 0 and len(out) <= MAX_READ else None
        base = Path(self.path).resolve()
        target = (base / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file() or target.stat().st_size > MAX_READ:
            return None
        return target.read_text(encoding="utf-8", errors="replace")


async def _ref_exists(repo: Repo, ref: str) -> bool:
    code, _ = await repo.git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], check=False)
    return code == 0


async def detect_default_branch(repo: Repo) -> str | None:
    """Mirror: HEAD; lokal: origin/HEAD, sonst main/master, sonst aktueller Branch."""
    if not repo.git_dir:
        code, out = await repo.git(["symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"], check=False)
        if code == 0 and out.strip().startswith("origin/"):
            name = out.strip().removeprefix("origin/")
            if await _ref_exists(repo, f"refs/heads/{name}"):
                return name
        for name in ("main", "master"):
            if await _ref_exists(repo, f"refs/heads/{name}"):
                return name
    code, out = await repo.git(["symbolic-ref", "--short", "-q", "HEAD"], check=False)
    return out.strip() or None if code == 0 else None


def _iso(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    return datetime.fromisoformat(value).astimezone(UTC).isoformat()


async def analyze(repo: Repo, default_branch: str | None) -> dict:
    """`git`-Teil des Snapshots (Schema siehe Vertrag)."""
    code, out = await repo.git(["symbolic-ref", "--short", "-q", "HEAD"], check=False)
    head_branch = out.strip() or None if code == 0 else None
    head_commit = None
    code, out = await repo.git(["log", "-1", f"--format=%H{SEP}%s{SEP}%an{SEP}%cI", "HEAD"], check=False)
    if code == 0 and out.strip():
        sha, message, author, date = out.rstrip("\n").split(SEP)
        head_commit = {"sha": sha, "message": message, "author": author, "date": _iso(date)}

    branches = []
    out = await repo.out(["for-each-ref", "--sort=-committerdate", f"--count={MAX_BRANCHES}",
                          f"--format=%(refname:short){SEP}%(committerdate:iso-strict)", "refs/heads"])
    has_default = bool(default_branch) and await _ref_exists(repo, f"refs/heads/{default_branch}")
    for line in out.splitlines():
        name, date = line.split(SEP)
        ahead = behind = 0
        if has_default and name != default_branch:
            counts = await repo.out(["rev-list", "--left-right", "--count",
                                     f"refs/heads/{default_branch}...refs/heads/{name}"])
            behind, ahead = (int(x) for x in counts.split())
        branches.append({"name": name, "last_commit_date": _iso(date), "ahead": ahead, "behind": behind})

    commits_30d = 0
    last_commit_at = None
    if branches:
        commits_30d = int((await repo.out(["rev-list", "--count", "--since=30.days.ago", "--branches"])).strip() or 0)
        last_commit_at = _iso(await repo.out(["log", "-1", "--branches", "--format=%cI"]))

    uncommitted = None
    if not repo.git_dir:
        out = await repo.out(["status", "--porcelain=v1", "-z", "--untracked-files=normal"])
        modified = untracked = 0
        files: list[str] = []
        entries = iter(out.split("\0"))
        for entry in entries:
            if not entry:
                continue
            code_, path = entry[:2], entry[3:]
            if code_[0] in "RC":  # Umbenennung: nächster Eintrag ist der alte Pfad
                next(entries, None)
            if code_ == "??":
                untracked += 1
            else:
                modified += 1
            if len(files) < MAX_FILES:
                files.append(path)
        uncommitted = {"modified": modified, "untracked": untracked, "files": files}

    return {
        "source": repo.source, "head_branch": head_branch, "head_commit": head_commit, "branches": branches,
        "commits_30d": commits_30d, "last_commit_at": last_commit_at, "uncommitted": uncommitted,
    }


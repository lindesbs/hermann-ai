"""Snapshot-Auswertung: „lange nicht verändert“ und deutsche Kurzfassung."""
from datetime import UTC, datetime

STALE_DAYS = 30  # ADR-0007: Standard 30 Tage ohne Commit

CI_LABEL = {"success": "erfolgreich", "failure": "fehlgeschlagen", "pending": "läuft"}


def stale_info(last_commit_at: str | None, now: datetime | None = None, days: int = STALE_DAYS) -> tuple[bool, int | None]:
    """(stale, Tage seit dem letzten Commit). Ohne Commit: (False, None)."""
    if not last_commit_at:
        return False, None
    age = ((now or datetime.now(UTC)) - datetime.fromisoformat(last_commit_at)).days
    return age >= days, max(age, 0)


def _ago(days: int) -> str:
    return "heute" if days == 0 else "gestern" if days == 1 else f"vor {days} Tagen"


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def summarize(data: dict) -> str:
    """Kurztext für Liste und Chat, z. B. „Letzter Commit vor 3 Tagen auf main („Fix“); 12 Commits in 30 Tagen; …“."""
    parts = []
    git = data.get("git")
    if git:
        head = git.get("head_commit")
        if data.get("stale_days") is not None and head:
            branch = f" auf {git['head_branch']}" if git.get("head_branch") else ""
            parts.append(f"Letzter Commit {_ago(data['stale_days'])}{branch} („{head['message'][:80]}“)")
        elif not head:
            parts.append("Noch keine Commits")
        parts.append(_n(git.get("commits_30d") or 0, "Commit", "Commits") + " in 30 Tagen")
        if (u := git.get("uncommitted")) and (u["modified"] or u["untracked"]):
            parts.append(f"nicht committet: {u['modified']} geändert, {u['untracked']} neu")
        if len(git.get("branches") or []) > 1:
            parts.append(_n(len(git["branches"]), "Branch", "Branches"))
    else:
        parts.append("Git-Analyse nicht verfügbar")
    if remote := data.get("remote"):
        parts.append(f"{_n(remote.get('open_issues') or 0, 'offenes Issue', 'offene Issues')}, "
                     f"{_n(remote.get('open_prs') or 0, 'offener PR', 'offene PRs')}")
        if (ci := remote.get("ci")) and ci.get("state") in CI_LABEL:
            parts.append(f"CI {CI_LABEL[ci['state']]}")
        if release := remote.get("latest_release"):
            parts.append(f"letztes Release {release['tag']}")
    deps = data.get("dependencies")
    if deps and deps.get("outdated") is not None:
        outdated = deps["outdated"]
        if outdated:
            major = sum(1 for d in outdated if d["severity"] == "major")
            parts.append(_n(len(outdated), "veraltete Abhängigkeit", "veraltete Abhängigkeiten")
                         + (f" ({major} Major)" if major else ""))
        else:
            parts.append("Abhängigkeiten aktuell")
    if data.get("stale"):
        parts.append("lange nicht verändert")
    return "; ".join(parts) + "."

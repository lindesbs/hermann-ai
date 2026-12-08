"""Mirror für Remote-only-Projekte: `<data_dir>/repos/<project-id>.git` (ADR-0007).

Anmeldung per GIT_ASKPASS: ein festes Skript ohne Geheimnisse liest Benutzer/Token aus Umgebungsvariablen, die
nur dem jeweiligen git-Prozess übergeben werden. Das Token steht so weder in der Remote-URL noch in der
Repo-Konfiguration, in der Prozessliste (argv) oder in Logs; `credential.helper=` verhindert, dass ein globaler
Credential-Store es speichert.
"""
import shutil
import uuid
from pathlib import Path

from app.core.config import settings
from app.services.projects.git import GitError, run_git

CLONE_TIMEOUT = 900
ASKPASS = """#!/bin/sh
case "$1" in
  Username*|username*) printf '%s\\n' "$HERMANN_GIT_USER" ;;
  *) printf '%s\\n' "$HERMANN_GIT_TOKEN" ;;
esac
"""


def repos_dir() -> Path:
    return (settings.data_dir / "repos").resolve()


def mirror_path(project_id: uuid.UUID) -> Path:
    return repos_dir() / f"{project_id}.git"


def askpass_script() -> Path:
    path = settings.data_dir / "git-askpass.sh"
    if not path.exists() or path.read_text() != ASKPASS:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ASKPASS)
    path.chmod(0o700)
    return path


def _auth_env(auth: tuple[str, str] | None) -> dict[str, str]:
    if not auth:
        return {}
    user, token = auth
    return {"GIT_ASKPASS": str(askpass_script()), "HERMANN_GIT_USER": user or "git", "HERMANN_GIT_TOKEN": token}


def _redact(exc: GitError, auth: tuple[str, str] | None) -> GitError:
    msg = str(exc)
    if auth and auth[1]:
        msg = msg.replace(auth[1], "***")
    return GitError(msg)


async def update_mirror(project_id: uuid.UUID, clone_url: str, auth: tuple[str, str] | None) -> Path:
    """Mirror anlegen (`clone --mirror`) bzw. aktualisieren (`remote update --prune`). Liefert den Pfad."""
    if "@" in clone_url.split("://", 1)[-1].split("/", 1)[0]:
        raise GitError("Clone-URL mit Zugangsdaten wird nicht verwendet.")
    path = mirror_path(project_id)
    env = _auth_env(auth)
    try:
        if (path / "HEAD").is_file():
            await run_git(["remote", "set-url", "origin", clone_url], git_dir=str(path))
            await run_git(["remote", "update", "--prune"], git_dir=str(path), env=env, timeout=CLONE_TIMEOUT)
        else:
            remove_mirror(project_id)  # Reste eines abgebrochenen Clones
            path.parent.mkdir(parents=True, exist_ok=True)
            await run_git(["clone", "--mirror", "--quiet", clone_url, str(path)], env=env, timeout=CLONE_TIMEOUT)
    except GitError as exc:
        raise _redact(exc, auth) from None
    return path


def remove_mirror(project_id: uuid.UUID) -> bool:
    """Mirror löschen – nur, wenn der Pfad wirklich in `<data_dir>/repos/` liegt (kein Symlink hinaus)."""
    path = mirror_path(project_id)
    if path.is_symlink() or not path.exists():
        if path.is_symlink():
            path.unlink()
        return False
    if path.resolve().parent != repos_dir() or path.resolve().name != f"{project_id}.git":
        raise ValueError("Mirror-Pfad liegt außerhalb des Hermann-Datenverzeichnisses")
    shutil.rmtree(path)
    return True

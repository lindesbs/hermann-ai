"""Projekte (Phase 5, ADR-0007): Prüfung, Lookup, Wissensquelle, Kennzahlen aus Snapshots.

Module: git (lesende Analyse), mirror (Remote-only), analyzers (Stack), deps (veraltete Abhängigkeiten),
snapshot (Kurzfassung, stale), sync (Ablauf eines Abgleichs). Vertrag: docs/development/phase5-contract.md.
"""
import difflib
import re
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Connection, DataSource, Project, ProjectSnapshot
from app.services.projects.git import is_work_tree

REPO_TYPES = ("github", "forgejo")
REPO_NAME = re.compile(r"^[\w.-]+/[\w.-]+$")
# Wissensquelle eines Projekts: Doku, READMEs, Markdown und ADR-Ordner (Glob auf Pfad oder Dateiname)
DOC_INCLUDE = ["docs/**", "doc/**", "README*", "*.md", "adr/**", "*/adr/**", "*/decisions/**"]


async def validate_local_path(path: str) -> str:
    """Normalisierter absoluter Pfad eines Git-Arbeitsverzeichnisses oder ValueError."""
    p = Path(path)
    if not p.is_absolute():
        raise ValueError("Der Pfad muss absolut sein.")
    if not p.is_dir():
        raise ValueError(f"Verzeichnis nicht gefunden: {path}")
    if not await is_work_tree(str(p)):
        raise ValueError(f"Kein Git-Repository: {path}")
    return str(p.resolve())


async def validate_remote(session: AsyncSession, connection: str | None, repo: str | None) -> None:
    if not connection and not repo:
        return
    if not connection or not repo:
        raise ValueError("Für ein Remote-Repo sind Verbindung (connection) und Repo (owner/name) nötig.")
    if not REPO_NAME.match(repo):
        raise ValueError("Repo muss die Form „owner/name“ haben.")
    conn = await session.scalar(select(Connection).where(Connection.name == connection))
    if conn is None:
        raise ValueError(f"Verbindung „{connection}“ nicht gefunden.")
    if conn.type not in REPO_TYPES:
        raise ValueError(f"Verbindung „{connection}“ ist keine GitHub- oder Forgejo-Verbindung.")


async def register_docs(session: AsyncSession, project: Project) -> DataSource | None:
    """Wissensquelle „<Projektname>“ für die Doku des lokalen Repos anlegen. Gibt es den Namen schon, keine."""
    if not project.local_path or await session.scalar(select(DataSource).where(DataSource.name == project.name)):
        return None
    source = DataSource(name=project.name, kind="local", path=project.local_path, include=list(DOC_INCLUDE))
    session.add(source)
    await session.flush()
    project.knowledge_source_id = source.id
    return source


async def latest_snapshots(session: AsyncSession, project_ids: list[uuid.UUID] | None = None
                           ) -> dict[uuid.UUID, ProjectSnapshot]:
    q = (select(ProjectSnapshot).ext(distinct_on(ProjectSnapshot.project_id))
         .order_by(ProjectSnapshot.project_id, ProjectSnapshot.created_at.desc()))
    if project_ids is not None:
        q = q.where(ProjectSnapshot.project_id.in_(project_ids))
    return {s.project_id: s for s in await session.scalars(q)}


def key_figures(data: dict | None) -> dict:
    """Kennzahlen eines Snapshots für Listen (fehlende Teile → None)."""
    data = data or {}
    git, remote, deps = data.get("git") or {}, data.get("remote") or {}, data.get("dependencies") or {}
    uncommitted = git.get("uncommitted")
    return {
        "last_commit_at": git.get("last_commit_at"),
        "commits_30d": git.get("commits_30d"),
        "open_issues": remote.get("open_issues"),
        "open_prs": remote.get("open_prs"),
        "uncommitted_count": uncommitted["modified"] + uncommitted["untracked"] if uncommitted else None,
        "outdated_count": len(deps["outdated"]) if deps.get("outdated") is not None else None,
        "stale": data.get("stale") if data else None,
    }


async def find_project(session: AsyncSession, name: str) -> Project | str:
    """Projekt per Name (case-insensitive, Teilstring, ähnlich). Sonst deutsche Meldung mit vorhandenen Namen."""
    projects = list(await session.scalars(select(Project).order_by(Project.name)))
    wanted = name.strip().lower()
    for match in (
        [p for p in projects if p.name.lower() == wanted],
        [p for p in projects if wanted and (wanted in p.name.lower() or p.name.lower() in wanted)],
        [p for p in projects if p.name.lower() in difflib.get_close_matches(
            wanted, [x.name.lower() for x in projects], n=1, cutoff=0.6)],
    ):
        if len(match) == 1:
            return match[0]
        if len(match) > 1:
            return f"Mehrere Projekte passen zu „{name}“: {', '.join(p.name for p in match)}. Bitte genauer angeben."
    names = ", ".join(p.name for p in projects)
    return f"Projekt „{name}“ nicht gefunden. Vorhandene Projekte: {names or 'keine'}."


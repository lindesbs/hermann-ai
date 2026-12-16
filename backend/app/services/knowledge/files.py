"""Dateizugriff auf Quellen (nur lesend): lokales Verzeichnis oder Nextcloud-WebDAV-Ordner.

Pfade von Dokumenten sind immer relativ zur Quelle und mit „/“ getrennt. Jeder Lesezugriff prüft, dass der
aufgelöste Pfad innerhalb der Quelle liegt (Symlinks, die hinausführen, werden abgelehnt).
"""
import asyncio
import fnmatch
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.nextcloud import NextcloudError, get_nextcloud_auth, map_error, webdav
from app.models import DataSource
from app.services.knowledge.parsers import supported

MAX_FILE_SIZE = 50_000_000
EXCLUDED_DIRS = {".git", "node_modules", "vendor", ".venv", "__pycache__"}


class SourceError(Exception):
    """Quelle nicht lesbar (deutsche Meldung)."""


@dataclass(frozen=True)
class SourceFile:
    path: str  # relativ, mit „/“
    size: int
    mtime: datetime | None


def wanted(rel: str, size: int | None, include: list[str], exclude: list[str]) -> bool:
    """Standard-Ausschlüsse + Glob-Filter (auf relativen Pfad oder Dateinamen)."""
    parts = rel.split("/")
    if any(p.startswith(".") or p in EXCLUDED_DIRS for p in parts):
        return False
    if size is not None and size > MAX_FILE_SIZE:
        return False
    if not supported(rel):
        return False
    name = parts[-1]
    # „**/“ soll auch Dateien direkt im Wurzelordner treffen (fnmatch verlangt sonst ein „/“)
    match = lambda patterns: any(
        fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(name, p) or (p.startswith("**/") and fnmatch.fnmatch(rel, p[3:]))
        for p in patterns
    )
    if exclude and match(exclude):
        return False
    return not include or match(include)


def safe_local_path(root: str, rel: str) -> Path:
    """Absoluter Pfad einer Datei der Quelle; ValueError, wenn er (auch über Symlinks) aus der Quelle führt."""
    base = Path(root).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or target == base:
        raise ValueError("Pfad liegt außerhalb der Quelle")
    return target


def webdav_path(source: DataSource, rel: str) -> str:
    root = webdav.normalize_path(source.path)
    target = webdav.normalize_path(f"{root}/{rel}")
    if not target.startswith(root.rstrip("/") + "/"):
        raise ValueError("Pfad liegt außerhalb der Quelle")
    return target


def _list_local(source: DataSource) -> list[SourceFile]:
    root = Path(source.path)
    if not root.is_dir() or not os.access(root, os.R_OK | os.X_OK):
        raise SourceError(f"Verzeichnis nicht lesbar: {source.path}")
    base = root.resolve()
    files = []
    for dirpath, dirnames, filenames in os.walk(base):  # followlinks=False: verlinkte Ordner nicht betreten
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in EXCLUDED_DIRS]
        for name in filenames:
            full = Path(dirpath, name)
            rel = full.relative_to(base).as_posix()
            try:
                if not safe_local_path(str(base), rel).is_file():
                    continue
                st = full.stat()
            except (ValueError, OSError):
                continue  # Symlink nach außen, kaputter Link, keine Rechte
            if wanted(rel, st.st_size, source.include, source.exclude):
                files.append(SourceFile(rel, st.st_size, datetime.fromtimestamp(st.st_mtime, UTC)))
    return files


async def _list_webdav(session: AsyncSession, source: DataSource) -> list[SourceFile]:
    auth = await get_nextcloud_auth(session, source.connection)
    root = webdav.normalize_path(source.path)
    files, todo = [], [root]
    try:
        while todo:
            for e in await webdav.list_dir(auth, todo.pop()):
                rel = e.path[len(root):].lstrip("/") if root != "/" else e.path.lstrip("/")
                if e.is_dir:
                    if not any(p.startswith(".") or p in EXCLUDED_DIRS for p in rel.split("/")):
                        todo.append(e.path)
                elif wanted(rel, e.size, source.include, source.exclude):
                    files.append(SourceFile(rel, e.size or 0, e.modified))
    except Exception as exc:
        raise map_error(exc, auth) from exc
    return files


async def list_files(session: AsyncSession, source: DataSource) -> list[SourceFile]:
    try:
        if source.kind == "local":
            return await asyncio.to_thread(_list_local, source)
        return await _list_webdav(session, source)
    except NextcloudError as exc:
        raise SourceError(str(exc)) from exc


async def read_file(session: AsyncSession, source: DataSource, rel: str) -> bytes:
    if source.kind == "local":
        path = safe_local_path(source.path, rel)
        if path.stat().st_size > MAX_FILE_SIZE:
            raise ValueError("Datei zu groß")
        return await asyncio.to_thread(path.read_bytes)
    auth = await get_nextcloud_auth(session, source.connection)
    try:
        return await webdav.download(auth, webdav_path(source, rel), MAX_FILE_SIZE)
    except ValueError:
        raise
    except Exception as exc:
        raise map_error(exc, auth) from exc

"""Veraltete Abhängigkeiten ohne Code-Ausführung (ADR-0007): direkte Abhängigkeiten gegen Packagist bzw. PyPI.

- Installierte Version aus dem Lockfile (composer.lock, uv.lock, poetry.lock); ohne Lockfile die Version aus der
  Angabe `==x`, `>=x`, `~=x` (sonst übersprungen).
- Nur stabile Versionen (keine dev/alpha/beta/RC); Schweregrad nach der ersten abweichenden Stelle
  (major.minor.patch).
- Neueste Version je Paket 24 h in der Tabelle `dependency_cache` (gilt für alle Projekte, auch „nicht gefunden“).
"""
import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DependencyCache
from app.services.projects.analyzers import parse_requirement

log = logging.getLogger(__name__)

CACHE_TTL = timedelta(hours=24)
MAX_PACKAGES = 300
CONCURRENCY = 8
PACKAGIST = "https://repo.packagist.org/p2/{name}.json"
PYPI = "https://pypi.org/pypi/{name}/json"
STABLE = re.compile(r"^v?(\d+(?:\.\d+)*)(?:[.-]?(?:post|p|pl)\d*)?$", re.IGNORECASE)


def parse_stable(version: str) -> tuple[int, ...] | None:
    """`"v1.2.3"` → (1, 2, 3); Vorabversionen, dev-Branches → None."""
    m = STABLE.match(version.strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else None


def severity(current: str, latest: str) -> str | None:
    """major|minor|patch, wenn latest neuer ist als current; sonst None."""
    cur, new = parse_stable(current), parse_stable(latest)
    if cur is None or new is None:
        return None
    width = max(len(cur), len(new), 3)
    cur, new = cur + (0,) * (width - len(cur)), new + (0,) * (width - len(new))
    if new <= cur:
        return None
    first = next(i for i, (a, b) in enumerate(zip(cur, new, strict=True)) if a != b)
    return ("major", "minor")[first] if first < 2 else "patch"


def newest_stable(versions: list[str]) -> str | None:
    stable = [(parsed, v) for v in versions if (parsed := parse_stable(v)) is not None]
    return max(stable)[1] if stable else None


def http_client() -> httpx.AsyncClient:
    """Eigene Funktion, damit Tests einen MockTransport einsetzen können."""
    return httpx.AsyncClient(timeout=15, headers={"User-Agent": "Hermann (lokaler Assistent)"},
                             follow_redirects=True)


async def _fetch_latest(client: httpx.AsyncClient, ecosystem: str, name: str) -> str | None:
    """Neueste stabile Version; None, wenn das Paket nicht existiert. Netzwerkfehler → Exception."""
    url = (PACKAGIST if ecosystem == "composer" else PYPI).format(name=name)
    r = await client.get(url)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    data = r.json()
    if ecosystem == "composer":
        return newest_stable([p.get("version", "") for p in (data.get("packages") or {}).get(name, [])])
    releases = [v for v, files in (data.get("releases") or {}).items()
                if not files or not all(f.get("yanked") for f in files)]
    return newest_stable(releases) or (data.get("info") or {}).get("version")


async def latest_versions(session: AsyncSession, packages: list[tuple[str, str]]) -> tuple[dict, list[str]]:
    """{(ecosystem, name): latest|None} aus Cache bzw. API; dazu Fehlermeldungen einzelner Pakete."""
    now = datetime.now(UTC)
    result: dict[tuple[str, str], str | None] = {}
    if not packages:
        return result, []
    cached = await session.scalars(select(DependencyCache).where(
        DependencyCache.fetched_at > now - CACHE_TTL,
        DependencyCache.name.in_([n for _, n in packages]),
    ))
    for row in cached:
        result[(row.ecosystem, row.name)] = row.latest
    missing = [p for p in dict.fromkeys(packages) if p not in result]
    errors: list[str] = []
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(client, key):
        async with sem:
            try:
                return key, await _fetch_latest(client, *key), None
            except (httpx.HTTPError, ValueError) as exc:
                return key, None, f"{key[1]}: {type(exc).__name__}"

    if missing:
        async with http_client() as client:
            fetched = await asyncio.gather(*(one(client, k) for k in missing))
        for key, latest, error in fetched:
            if error:
                errors.append(error)
                continue
            result[key] = latest
            stmt = insert(DependencyCache).values(ecosystem=key[0], name=key[1], latest=latest, fetched_at=now)
            await session.execute(stmt.on_conflict_do_update(
                index_elements=["ecosystem", "name"], set_={"latest": latest, "fetched_at": now}))
        await session.commit()
    return result, errors


def _current_from_spec(spec: str) -> str | None:
    m = re.match(r"^\s*(==|>=|~=|===)\s*([\w.]+)", spec)
    return m.group(2) if m else None


def direct_dependencies(stack: dict) -> list[tuple[str, str, str]]:
    """[(ecosystem, name, current)] der direkten Abhängigkeiten mit bekannter Version."""
    deps: list[tuple[str, str, str]] = []
    if composer := stack.get("composer"):
        locked = composer.get("locked") or {}
        for name in {**composer.get("require", {}), **composer.get("require_dev", {})}:
            if "/" in name and name in locked:
                deps.append(("composer", name.lower(), locked[name]))
    if pyproject := stack.get("pyproject"):
        locked = pyproject.get("locked") or {}
        for req in pyproject.get("dependencies", []) + pyproject.get("dev_dependencies", []):
            if not (parsed := parse_requirement(req)):
                continue
            name, spec = parsed
            current = locked.get(name) or _current_from_spec(spec)
            if current:
                deps.append(("pypi", name, current))
    return list(dict.fromkeys(deps))[:MAX_PACKAGES]


async def check_outdated(session: AsyncSession, stack: dict) -> dict | None:
    """`dependencies`-Teil des Snapshots; None ohne composer.json/pyproject.toml."""
    if not stack.get("composer") and not stack.get("pyproject"):
        return None
    deps = direct_dependencies(stack)
    latest, errors = await latest_versions(session, [(eco, name) for eco, name, _ in deps])
    outdated = []
    for eco, name, current in deps:
        new = latest.get((eco, name))
        if new and (sev := severity(current, new)):
            outdated.append({"ecosystem": eco, "name": name, "current": current, "latest": new, "severity": sev})
    order = {"major": 0, "minor": 1, "patch": 2}
    outdated.sort(key=lambda d: (order[d["severity"]], d["ecosystem"], d["name"]))
    error = None
    if errors:
        error = f"{len(errors)} Pakete nicht abrufbar: " + ", ".join(errors[:5]) + ("…" if len(errors) > 5 else "")
    return {"outdated": outdated, "checked_at": datetime.now(UTC).isoformat(), "error": error}

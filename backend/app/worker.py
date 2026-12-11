"""arq-Worker (ADR-0003): `uv run hermann-worker` bzw. `uv run arq app.worker.WorkerSettings`.

Job index_source(source_id, full=False). Gleiche Job-ID je Quelle → höchstens ein Job in der Warteschlange;
läuft gerade ein Lauf (z. B. per CLI), wird der Job verschoben (Retry).
Job sync_project(project_id) (Phase 5) analog mit Job-ID je Projekt; Cron sync_all_projects alle 6 h.
Phase 6 (ADR-0008): Cron workflow_tick jede Minute reiht fällige Workflows ein; Job run_workflow(workflow_id, run_id)
mit Job-ID je Workflow (kein doppelter Lauf). Danach Job deliver_notifications(ids): E-Mail/Nextcloud (ADR-0010).
"""
import logging
import uuid
from typing import ClassVar

from arq import Retry, create_pool, cron, run_worker
from arq.connections import RedisSettings
from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.models import Project
from app.services import automation, notification_channels
from app.services.knowledge.indexer import SourceBusy
from app.services.knowledge.indexer import index_source as run_index
from app.services.projects import sync as project_sync

log = logging.getLogger(__name__)


def redis_settings(**overrides) -> RedisSettings:
    rs = RedisSettings.from_dsn(settings.redis_url)
    for key, value in overrides.items():
        setattr(rs, key, value)
    return rs


async def enqueue_index(source_id: uuid.UUID, full: bool = False) -> None:
    """Indexierung einreihen. Wirft bei nicht erreichbarem Redis (OSError/RedisError)."""
    pool = await create_pool(redis_settings(conn_retries=0, conn_timeout=2))
    try:
        await pool.enqueue_job("index_source", str(source_id), full, _job_id=f"index_source:{source_id}")
    finally:
        await pool.aclose()


async def index_source(ctx: dict, source_id: str, full: bool = False) -> dict:
    async with SessionLocal() as session:
        try:
            stats = await run_index(session, uuid.UUID(source_id), full)
        except SourceBusy:
            raise Retry(defer=15) from None
        except LookupError:
            return {"status": "gelöscht"}  # Quelle wurde inzwischen entfernt
    return stats.__dict__


def _sync_job_id(project_id) -> str:
    return f"sync_project:{project_id}"


async def enqueue_sync(project_id: uuid.UUID) -> None:
    """Projekt-Abgleich einreihen. Wirft bei nicht erreichbarem Redis (OSError/RedisError)."""
    pool = await create_pool(redis_settings(conn_retries=0, conn_timeout=2))
    try:
        await pool.enqueue_job("sync_project", str(project_id), _job_id=_sync_job_id(project_id))
    finally:
        await pool.aclose()


async def sync_project(ctx: dict, project_id: str) -> dict:
    async with SessionLocal() as session:
        try:
            return await project_sync.sync_project(session, uuid.UUID(project_id))
        except project_sync.ProjectBusy:
            raise Retry(defer=15) from None
        except LookupError:
            return {"status": "gelöscht"}


async def sync_all_projects(ctx: dict) -> dict:
    """Cron: alle Projekte einreihen (Job-ID je Projekt → keine Doppelläufe)."""
    async with SessionLocal() as session:
        projects = list(await session.scalars(select(Project)))
        for p in projects:
            p.sync_status = "queued"
        await session.commit()
    for p in projects:
        await ctx["redis"].enqueue_job("sync_project", str(p.id), _job_id=_sync_job_id(p.id))
    return {"queued": len(projects)}


def _workflow_job_id(workflow_id) -> str:
    return f"run_workflow:{workflow_id}"


async def enqueue_workflow(workflow_id: uuid.UUID, run_id: uuid.UUID) -> bool:
    """Workflow-Lauf einreihen; False, wenn der Job schon existiert. Wirft bei nicht erreichbarem Redis."""
    pool = await create_pool(redis_settings(conn_retries=0, conn_timeout=2))
    try:
        job = await pool.enqueue_job("run_workflow", str(workflow_id), str(run_id),
                                     _job_id=_workflow_job_id(workflow_id))
        return job is not None
    finally:
        await pool.aclose()


async def run_workflow(ctx: dict, workflow_id: str, run_id: str) -> dict:
    async with SessionLocal() as session:
        result = await automation.execute_run(session, uuid.UUID(run_id))
    if result.get("notification_ids"):  # Zustellung per E-Mail/Nextcloud als eigener Job (ADR-0010)
        try:
            await ctx["redis"].enqueue_job("deliver_notifications", result["notification_ids"])
        except Exception:
            log.exception("Zustellung konnte nicht eingereiht werden")
    return result


async def deliver_notifications(ctx: dict, notification_ids: list[str]) -> dict:
    async with SessionLocal() as session:
        return await notification_channels.deliver(session, [uuid.UUID(i) for i in notification_ids])


async def workflow_tick(ctx: dict) -> dict:
    """Cron jede Minute: fällige Workflows einreihen."""
    async def enqueue(workflow_id: uuid.UUID, run_id: uuid.UUID) -> bool:
        job = await ctx["redis"].enqueue_job("run_workflow", str(workflow_id), str(run_id),
                                             _job_id=_workflow_job_id(workflow_id))
        return job is not None

    async with SessionLocal() as session:
        return {"queued": await automation.tick(session, enqueue)}


class WorkerSettings:
    functions: ClassVar = [index_source, sync_project, run_workflow, deliver_notifications]
    cron_jobs: ClassVar = [
        cron(sync_all_projects, hour={0, 6, 12, 18}, minute=0, run_at_startup=False),
        cron(workflow_tick, second=0, run_at_startup=False),  # jede Minute
    ]
    redis_settings = redis_settings()
    keep_result = 0  # sonst blockiert die feste Job-ID ein erneutes Einreihen bis zum Ablauf des Ergebnisses
    max_tries = 20
    job_timeout = 6 * 3600


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_worker(WorkerSettings)

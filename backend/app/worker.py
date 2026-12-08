"""arq-Worker (ADR-0003): `uv run hermann-worker` bzw. `uv run arq app.worker.WorkerSettings`.

Job index_source(source_id, full=False). Gleiche Job-ID je Quelle → höchstens ein Job in der Warteschlange;
läuft gerade ein Lauf (z. B. per CLI), wird der Job verschoben (Retry).
"""
import logging
import uuid
from typing import ClassVar

from arq import Retry, create_pool, run_worker
from arq.connections import RedisSettings

from app.core.config import settings
from app.core.db import SessionLocal
from app.services.knowledge.indexer import SourceBusy
from app.services.knowledge.indexer import index_source as run_index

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


class WorkerSettings:
    functions: ClassVar = [index_source]
    redis_settings = redis_settings()
    keep_result = 0  # sonst blockiert die feste Job-ID ein erneutes Einreihen bis zum Ablauf des Ergebnisses
    max_tries = 20
    job_timeout = 6 * 3600


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_worker(WorkerSettings)

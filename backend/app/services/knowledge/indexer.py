"""Indexierung einer Quelle (ADR-0006): Änderungserkennung, Parsen, Chunking, Embeddings.

- Unverändert = gleiche mtime + Größe; sonst SHA-256 vergleichen; nur geänderte Dateien neu parsen.
- Gelöschte bzw. nicht mehr passende Dateien werden aus dem Index entfernt (nie aus der Quelle).
- Je Quelle höchstens ein Lauf (Postgres-Advisory-Lock, gilt auch zwischen Worker und CLI).
- Fehlen Embeddings (Ollama war weg, Modell gewechselt), werden sie beim nächsten Lauf nachgeholt.
  Ohne Embedding sind Chunks per Volltext auffindbar.
- Commit nach jedem Dokument: Fortschritt ist sichtbar, ein Abbruch verliert nur das aktuelle Dokument.
"""
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.integrations import ollama
from app.models import DataSource, Document, DocumentChunk
from app.services.knowledge import files
from app.services.knowledge.parsers import ParseError, chunk, content_type, parse

log = logging.getLogger(__name__)

EMBED_BATCH = 16
MAX_ERROR = 500


class SourceBusy(Exception):
    """Für diese Quelle läuft bereits eine Indexierung."""


@dataclass
class IndexStats:
    files: int = 0
    indexed: int = 0
    unchanged: int = 0
    removed: int = 0
    errors: int = 0
    embedded: int = 0


def embedding_text(title: str, heading: str | None, body: str) -> str:
    return "\n".join(p for p in (title, heading, "", body) if p is not None)


async def _embed_chunks(chunks: list[DocumentChunk]) -> int:
    """Setzt Embeddings in Batches. Bei Ollama-Fehler bleiben sie leer (Volltext funktioniert weiter)."""
    done = 0
    for i in range(0, len(chunks), EMBED_BATCH):
        batch = chunks[i:i + EMBED_BATCH]
        try:
            vectors = await ollama.embed([embedding_text(c.title, c.heading, c.text) for c in batch])
        except Exception as exc:  # noqa: BLE001
            log.warning("Embeddings fehlgeschlagen, Chunks nur per Volltext auffindbar: %s", exc)
            return done
        for c, v in zip(batch, vectors, strict=True):
            c.embedding, c.embedding_model = v, settings.embedding_model
        done += len(batch)
    return done


def _lock_key(source_id: uuid.UUID) -> int:
    return int.from_bytes(source_id.bytes[:8], "big", signed=True)


async def _index_file(session: AsyncSession, source: DataSource, f: files.SourceFile, doc: Document | None,
                      full: bool, stats: IndexStats) -> None:
    if doc and not full and doc.size == f.size and doc.mtime == f.mtime:
        stats.unchanged += 1
        return
    try:
        data = await files.read_file(session, source, f.path)
    except Exception as exc:  # noqa: BLE001 – Datei verschwunden, keine Rechte, Netzwerk
        data, read_error = None, f"Datei nicht lesbar: {exc}"
    else:
        read_error = None
    sha = hashlib.sha256(data).hexdigest() if data is not None else None
    if doc and not full and sha and doc.sha256 == sha and doc.error is None:
        doc.size, doc.mtime = f.size, f.mtime  # nur Zeitstempel geändert
        stats.unchanged += 1
        return
    if doc is None:
        doc = Document(source_id=source.id, path=f.path, title=f.path.rsplit("/", 1)[-1])
        session.add(doc)
    doc.size, doc.mtime, doc.sha256, doc.content_type = f.size, f.mtime, sha, content_type(f.path)
    doc.indexed_at, doc.error, doc.chunk_count = datetime.now(UTC), read_error, 0
    await session.flush()
    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    if read_error:
        stats.errors += 1
        return
    try:
        parsed = parse(f.path, data)
        pieces = chunk(parsed.blocks)
    except ParseError as exc:
        doc.error = str(exc)[:MAX_ERROR]
        stats.errors += 1
        return
    except Exception as exc:
        log.exception("Parser-Fehler bei %s", f.path)
        doc.error = f"Datei nicht lesbar: {exc}"[:MAX_ERROR]
        stats.errors += 1
        return
    doc.title = (parsed.title or f.path.rsplit("/", 1)[-1])[:300]
    if not pieces:
        doc.error = "Kein Text gefunden"
        stats.errors += 1
        return
    chunks = [
        DocumentChunk(document_id=doc.id, ord=i, title=doc.title, heading=(c.heading or None) and c.heading[:1000],
                      page=c.page, text=c.text)
        for i, c in enumerate(pieces)
    ]
    stats.embedded += await _embed_chunks(chunks)
    session.add_all(chunks)
    doc.chunk_count = len(chunks)
    stats.indexed += 1


async def _embed_missing(session: AsyncSession, source: DataSource, stats: IndexStats) -> None:
    rows = list(await session.scalars(
        select(DocumentChunk).join(Document).where(
            Document.source_id == source.id,
            or_(DocumentChunk.embedding.is_(None), DocumentChunk.embedding_model != settings.embedding_model),
        ).order_by(DocumentChunk.document_id, DocumentChunk.ord)
    ))
    for i in range(0, len(rows), 256):
        n = await _embed_chunks(rows[i:i + 256])
        stats.embedded += n
        await session.commit()
        if n < len(rows[i:i + 256]):
            return  # Ollama weg – nächster Lauf


async def index_source(session: AsyncSession, source_id: uuid.UUID, full: bool = False) -> IndexStats:
    """Indexiert eine Quelle. Wirft SourceBusy, wenn bereits ein Lauf aktiv ist; LookupError, wenn unbekannt."""
    async with session.bind.connect() as lock_conn:  # eigene Verbindung: Session-Lock überdauert Commits
        if not await lock_conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": _lock_key(source_id)}):
            raise SourceBusy(str(source_id))
        try:
            return await _index_locked(session, source_id, full)
        finally:
            await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _lock_key(source_id)})
            await lock_conn.commit()


async def _index_locked(session: AsyncSession, source_id: uuid.UUID, full: bool) -> IndexStats:
    source = await session.get(DataSource, source_id)
    if source is None:
        raise LookupError(f"Quelle {source_id} nicht gefunden")
    stats = IndexStats()
    if not source.enabled:
        source.status = "idle"
        await session.commit()
        return stats
    source.status, source.last_error = "indexing", None
    await session.commit()
    try:
        listing = await files.list_files(session, source)
    except files.SourceError as exc:
        source.status, source.last_error = "error", str(exc)[:MAX_ERROR]
        await session.commit()
        return stats  # Index bleibt erhalten, wenn die Quelle nur vorübergehend fehlt
    stats.files = len(listing)
    docs = {d.path: d for d in await session.scalars(select(Document).where(Document.source_id == source.id))}
    try:
        for f in listing:
            await _index_file(session, source, f, docs.pop(f.path, None), full, stats)
            await session.commit()
        for doc in docs.values():  # gelöscht oder nicht mehr erfasst
            await session.delete(doc)
            stats.removed += 1
        await session.commit()
        await _embed_missing(session, source, stats)
    except Exception as exc:
        await session.rollback()
        source = await session.get(DataSource, source_id)
        if source is not None:
            source.status, source.last_error = "error", f"Indexierung abgebrochen: {exc}"[:MAX_ERROR]
            await session.commit()
        raise
    source.status, source.last_indexed_at = "idle", datetime.now(UTC)
    await session.commit()
    log.info("Quelle %s indexiert: %s", source.name, stats)
    return stats

"""Wissensindex (Phase 4, ADR-0006): Quellen prüfen, hybride Suche (pgvector + Volltext, RRF).

Parameter kalibriert mit qwen3-embedding:0.6b, siehe docs/development/knowledge.md.
"""
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations import ollama
from app.integrations.nextcloud import webdav
from app.models import Connection, DataSource, Document, DocumentChunk

log = logging.getLogger(__name__)

RRF_K = 60
CANDIDATES = 50  # je Verfahren
VECTOR_THRESHOLD = 0.45  # Kosinus Anfrage↔Chunk; Eval: passende Fragen bester Treffer ≥ 0,58, fremde ≤ 0,38
PER_DOCUMENT = 2  # höchstens so viele Chunks je Dokument, sonst verdrängt ein Dokument alle anderen
SNIPPET_CHARS = 300


def validate_source(kind: str, path: str) -> str:
    """Normalisierter Pfad oder ValueError mit deutscher Meldung. Connection prüft check_connection()."""
    if kind == "local":
        p = Path(path)
        if not p.is_absolute():
            raise ValueError("Der Pfad muss absolut sein.")
        if not p.is_dir():
            raise ValueError(f"Verzeichnis nicht gefunden: {path}")
        if not os.access(p, os.R_OK | os.X_OK):
            raise ValueError(f"Verzeichnis nicht lesbar: {path}")
        return str(p.resolve())
    return webdav.normalize_path(path)


async def check_connection(session: AsyncSession, name: str | None) -> None:
    if not name:
        raise ValueError("Für WebDAV-Quellen ist eine Verbindung (connection) erforderlich.")
    if not await session.scalar(select(Connection).where(Connection.name == name, Connection.type == "nextcloud")):
        raise ValueError(f"Nextcloud-Verbindung „{name}“ nicht gefunden.")


async def source_counts(session: AsyncSession) -> dict[uuid.UUID, tuple[int, int, int]]:
    """{source_id: (document_count, chunk_count, error_count)}"""
    rows = await session.execute(
        select(Document.source_id, func.count(), func.coalesce(func.sum(Document.chunk_count), 0),
               func.count(Document.error)).group_by(Document.source_id)
    )
    return {sid: (int(d), int(c), int(e)) for sid, d, c, e in rows}


@dataclass
class Hit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID
    source_name: str
    path: str
    title: str
    heading: str | None
    page: int | None
    snippet: str
    text: str
    score: float


# OR-Verknüpfung aller Suchbegriffe (plainto_tsquery verknüpft mit UND – für Fragen zu streng).
# Als Funktionsaufruf (nicht `…::tsquery`), damit der Ausdruck auch im FROM stehen darf; 'simple' lässt
# die bereits gestemmten Lexeme unverändert.
TSQUERY = "to_tsquery('simple', replace(plainto_tsquery('german', :q)::text, ' & ', ' | '))"


def _filters(source_ids: list[uuid.UUID] | None) -> str:
    return "s.enabled" + (" AND s.id = ANY(:sources)" if source_ids else "")


async def _fulltext_ranks(session: AsyncSession, query: str, source_ids) -> list[uuid.UUID]:
    rows = await session.execute(text(f"""
        SELECT c.id FROM document_chunks c JOIN documents d ON d.id = c.document_id
        JOIN data_sources s ON s.id = d.source_id, {TSQUERY} AS q
        WHERE c.tsv @@ q AND {_filters(source_ids)}
        ORDER BY ts_rank_cd(c.tsv, q, 1) DESC LIMIT :n
    """), {"q": query, "sources": source_ids, "n": CANDIDATES})
    return [r[0] for r in rows]


async def _vector_ranks(session: AsyncSession, query: str, source_ids) -> list[uuid.UUID]:
    try:
        vector = await ollama.embed_query(query, ollama.DOCUMENT_QUERY_INSTRUCTION)
    except Exception as exc:  # noqa: BLE001 – ohne Ollama bleibt die Volltextsuche
        log.warning("Embedding der Suchanfrage fehlgeschlagen, nur Volltextsuche: %s", exc)
        return []
    # HNSW liefert sonst höchstens ef_search (40) Kandidaten vor den Filtern; iterativ weitersuchen, Reihenfolge exakt
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {CANDIDATES * 2}"))
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    distance = DocumentChunk.embedding.cosine_distance(vector)
    q = (select(DocumentChunk.id).join(Document).join(DataSource)
         .where(DataSource.enabled, DocumentChunk.embedding.is_not(None), distance <= 1 - VECTOR_THRESHOLD)
         .order_by(distance).limit(CANDIDATES))
    if source_ids:
        q = q.where(DataSource.id.in_(source_ids))
    return list(await session.scalars(q))


async def search(
    session: AsyncSession, query: str, *, source_ids: list[uuid.UUID] | None = None, limit: int = 10,
) -> list[Hit]:
    """Hybride Suche. score = RRF-Summe / bestmögliche RRF-Summe (Platz 1 in beiden Listen = 1.0)."""
    query = query.strip()
    if not query:
        return []
    scores: dict[uuid.UUID, float] = {}
    for ranks in (await _vector_ranks(session, query, source_ids), await _fulltext_ranks(session, query, source_ids)):
        for rank, chunk_id in enumerate(ranks, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_K + rank)
    ranked = sorted(scores, key=scores.__getitem__, reverse=True)
    if not ranked:
        return []
    doc_of = dict((await session.execute(
        select(DocumentChunk.id, DocumentChunk.document_id).where(DocumentChunk.id.in_(ranked))
    )).all())
    best, per_doc = [], {}
    for chunk_id in ranked:
        doc = doc_of.get(chunk_id)
        if per_doc.get(doc, 0) < PER_DOCUMENT:
            per_doc[doc] = per_doc.get(doc, 0) + 1
            best.append(chunk_id)
            if len(best) == limit:
                break
    rows = await session.execute(text(f"""
        SELECT c.id, d.id, s.id, s.name, d.path, d.title, c.heading, c.page, c.text,
               ts_headline('german', c.text, {TSQUERY},
                           'StartSel="", StopSel="", MaxWords=45, MinWords=20, MaxFragments=1')
        FROM document_chunks c JOIN documents d ON d.id = c.document_id JOIN data_sources s ON s.id = d.source_id
        WHERE c.id = ANY(:ids)
    """), {"q": query, "ids": best})
    by_id = {r[0]: r for r in rows}
    top = 2 / (RRF_K + 1)
    hits = []
    for chunk_id in best:
        if (r := by_id.get(chunk_id)) is None:
            continue
        snippet = " ".join(r[9].split())
        hits.append(Hit(
            chunk_id=r[0], document_id=r[1], source_id=r[2], source_name=r[3], path=r[4], title=r[5],
            heading=r[6], page=r[7], text=r[8],
            snippet=snippet if len(snippet) <= SNIPPET_CHARS else snippet[:SNIPPET_CHARS].rstrip() + "…",
            score=round(min(1.0, scores[chunk_id] / top), 3),
        ))
    return hits

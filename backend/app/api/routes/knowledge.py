"""Wissensindex (Phase 4): Quellen, Dokumente, Suche. Vertrag: docs/development/phase4-contract.md."""
import logging
import uuid
from datetime import datetime
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app import worker
from app.api.deps import SessionDep
from app.models import DataSource, Document
from app.services import knowledge
from app.services.knowledge import files

log = logging.getLogger(__name__)
router = APIRouter()

Glob = Field(default=[], max_length=50)
# Originaldateien dürfen im API-Origin keine Skripte ausführen (HTML/XML: CSP sandbox – nicht für PDF, das
# blockiert den Browser-PDF-Viewer) und nicht umgedeutet werden (nosniff).
SCRIPTABLE = ("text/html", "application/xml")
ENQUEUE_FAILED = "Indexierung konnte nicht eingereiht werden (Redis bzw. Worker nicht erreichbar)."


class SourceOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    path: str
    connection: str | None
    include: list[str]
    exclude: list[str]
    enabled: bool
    status: str
    last_indexed_at: datetime | None
    last_error: str | None
    created_at: datetime
    document_count: int = 0
    chunk_count: int = 0
    error_count: int = 0


class SourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["local", "webdav"]
    path: str = Field(min_length=1, max_length=1000)
    connection: str | None = Field(default=None, max_length=100)
    include: list[str] = Glob
    exclude: list[str] = Glob


class SourcePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    include: list[str] | None = Field(default=None, max_length=50)
    exclude: list[str] | None = Field(default=None, max_length=50)
    enabled: bool | None = None


class DocumentOut(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    path: str
    title: str
    content_type: str | None
    size: int
    mtime: datetime | None
    chunk_count: int
    error: str | None
    indexed_at: datetime | None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    source_ids: list[uuid.UUID] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class SearchHit(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_id: uuid.UUID
    source_name: str
    path: str
    title: str
    heading: str | None
    page: int | None
    snippet: str
    score: float


def _out(source: DataSource, counts: tuple[int, int, int] = (0, 0, 0)) -> SourceOut:
    out = SourceOut.model_validate(source, from_attributes=True)
    out.document_count, out.chunk_count, out.error_count = counts
    return out


async def _get(session, source_id: uuid.UUID) -> DataSource:
    source = await session.get(DataSource, source_id)
    if source is None:
        raise HTTPException(404, "Quelle nicht gefunden")
    return source


def _clean(globs: list[str]) -> list[str]:
    return list(dict.fromkeys(g.strip() for g in globs if g.strip()))


async def _enqueue(session, source: DataSource, full: bool = False) -> bool:
    """Status queued + Job einreihen; ohne Redis: status error mit Meldung."""
    source.status, source.last_error = "queued", None
    await session.commit()
    try:
        await worker.enqueue_index(source.id, full)
        return True
    except Exception as exc:  # noqa: BLE001 – Redis-/Verbindungsfehler
        log.warning("Einreihen fehlgeschlagen: %s", exc)
        source.status, source.last_error = "error", ENQUEUE_FAILED
        await session.commit()
        return False


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(session: SessionDep):
    counts = await knowledge.source_counts(session)
    sources = await session.scalars(select(DataSource).order_by(DataSource.created_at))
    return [_out(s, counts.get(s.id, (0, 0, 0))) for s in sources]


@router.post("/sources", response_model=SourceOut, status_code=201)
async def create_source(body: SourceCreate, session: SessionDep):
    try:
        path = knowledge.validate_source(body.kind, body.path)
        if body.kind == "webdav":
            await knowledge.check_connection(session, body.connection)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if await session.scalar(select(DataSource).where(DataSource.name == body.name.strip())):
        raise HTTPException(409, f"Eine Quelle mit dem Namen „{body.name.strip()}“ existiert bereits.")
    source = DataSource(
        name=body.name.strip(), kind=body.kind, path=path,
        connection=body.connection if body.kind == "webdav" else None,
        include=_clean(body.include), exclude=_clean(body.exclude),
    )
    session.add(source)
    await session.flush()
    await session.refresh(source, ["created_at"])
    await _enqueue(session, source)
    return _out(source)


@router.get("/sources/{source_id}", response_model=SourceOut)
async def get_source(source_id: uuid.UUID, session: SessionDep):
    source = await _get(session, source_id)
    return _out(source, (await knowledge.source_counts(session)).get(source.id, (0, 0, 0)))


@router.patch("/sources/{source_id}", response_model=SourceOut)
async def patch_source(source_id: uuid.UUID, body: SourcePatch, session: SessionDep):
    source = await _get(session, source_id)
    fields = body.model_dump(exclude_unset=True, exclude_none=True)
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        if fields["name"] != source.name and await session.scalar(
            select(DataSource).where(DataSource.name == fields["name"])
        ):
            raise HTTPException(409, f"Eine Quelle mit dem Namen „{fields['name']}“ existiert bereits.")
    for key in ("include", "exclude"):
        if key in fields:
            fields[key] = _clean(fields[key])
    filters_changed = any(k in fields and fields[k] != getattr(source, k) for k in ("include", "exclude"))
    enabled_now = fields.get("enabled") is True and not source.enabled
    for key, value in fields.items():
        setattr(source, key, value)
    try:
        await session.commit()
    except IntegrityError:
        raise HTTPException(409, "Eine Quelle mit diesem Namen existiert bereits.") from None
    if source.enabled and (filters_changed or enabled_now):  # geänderte Filter wirken erst nach neuem Lauf
        await _enqueue(session, source)
    return _out(source, (await knowledge.source_counts(session)).get(source.id, (0, 0, 0)))


@router.delete("/sources/{source_id}", status_code=204)
async def delete_source(source_id: uuid.UUID, session: SessionDep):
    await session.delete(await _get(session, source_id))  # Dokumente/Chunks per CASCADE; Dateien bleiben
    await session.commit()
    return Response(status_code=204)


@router.post("/sources/{source_id}/reindex", status_code=202)
async def reindex_source(source_id: uuid.UUID, session: SessionDep, full: bool = False):
    source = await _get(session, source_id)
    if not source.enabled:
        raise HTTPException(409, "Die Quelle ist deaktiviert.")
    if not await _enqueue(session, source, full):
        raise HTTPException(503, ENQUEUE_FAILED)
    return {"status": "queued"}


@router.get("/sources/{source_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    source_id: uuid.UUID, session: SessionDep, q: str | None = Query(default=None, max_length=200),
    errors: bool = False,
):
    await _get(session, source_id)
    query = select(Document).where(Document.source_id == source_id)
    if q and q.strip():
        pattern = "%" + q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        query = query.where(or_(Document.path.ilike(pattern), Document.title.ilike(pattern)))
    if errors:
        query = query.where(Document.error.is_not(None))
    return (await session.scalars(query.order_by(Document.path))).all()


@router.post("/knowledge/search", response_model=list[SearchHit])
async def search(body: SearchRequest, session: SessionDep):
    return await knowledge.search(session, body.query, source_ids=body.source_ids, limit=body.limit)


async def _document(session, document_id: uuid.UUID) -> Document:
    doc = await session.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Dokument nicht gefunden")
    return doc


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(document_id: uuid.UUID, session: SessionDep):
    return await _document(session, document_id)


@router.get("/documents/{document_id}/file")
async def get_document_file(document_id: uuid.UUID, session: SessionDep):
    doc = await _document(session, document_id)
    source = await session.get(DataSource, doc.source_id)
    name = doc.path.rsplit("/", 1)[-1]
    media_type = doc.content_type or "application/octet-stream"
    headers = {"X-Content-Type-Options": "nosniff"}
    if media_type in SCRIPTABLE:
        headers["Content-Security-Policy"] = "sandbox"
    if media_type.startswith("text/"):
        media_type += "; charset=utf-8"
    if source.kind == "local":
        try:
            path = files.safe_local_path(source.path, doc.path)
        except ValueError:
            raise HTTPException(403, "Zugriff verweigert: Pfad liegt außerhalb der Quelle.") from None
        if not path.is_file():
            raise HTTPException(404, "Datei nicht mehr vorhanden")
        return FileResponse(path, media_type=media_type, filename=name, content_disposition_type="inline",
                            headers=headers)
    try:
        data = await files.read_file(session, source, doc.path)  # NextcloudError → Exception-Handler
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from None
    return Response(data, media_type=media_type,
                    headers={"Content-Disposition": f"inline; filename*=utf-8''{quote(name)}", **headers})

"""Langzeitgedächtnis (Phase 1b): Anlegen, Ändern, semantische Suche, Kontext, Export.

Schwellen kalibriert mit qwen3-embedding:0.6b, siehe docs/development/memory.md.
Commit macht immer der Aufrufer (Route bzw. Tool Gateway).
"""
import json
import logging
import uuid
from typing import Literal, get_args

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.integrations import ollama
from app.models import Memory

log = logging.getLogger(__name__)

Category = Literal["Person", "Projekt", "Vorliebe", "Fakt", "Entscheidung", "Termin/Routine", "Sonstiges"]
CATEGORIES: tuple[str, ...] = get_args(Category)  # Reihenfolge = Anzeige (ADR-0004)

DUPLICATE_THRESHOLD = 0.82  # Dokument↔Dokument: ab hier „dasselbe Memory“ → aktualisieren statt neu anlegen
CONTEXT_THRESHOLD = 0.40  # Anfrage↔Memory: ab hier in den Chat-Kontext
SEARCH_THRESHOLD = 0.33  # Anfrage↔Memory: ab hier Treffer in GET /memories?q= und memory_search
TEXT_BONUS = 0.3  # Zuschlag auf den Score, wenn der Suchtext wörtlich vorkommt
CONTEXT_LIMIT = 5


def embedding_text(category: str, title: str, content: str) -> str:
    return f"{category}: {title}\n{content}"


async def _embed(memory: Memory) -> None:
    """Setzt das Embedding; bei Ollama-Fehler bleibt es leer (Memory ist dann nur per Textsuche auffindbar)."""
    try:
        [memory.embedding] = await ollama.embed([embedding_text(memory.category, memory.title, memory.content)])
        memory.embedding_model = settings.embedding_model
    except Exception as exc:  # noqa: BLE001 – Speichern darf nicht am Embedding scheitern
        log.warning("Embedding für Memory fehlgeschlagen: %s", exc)
        memory.embedding, memory.embedding_model = None, None


def _similarity(vector: list[float]):
    return 1 - Memory.embedding.cosine_distance(vector)


async def create(
    session: AsyncSession, *, category: str, title: str, content: str, tags: list[str] | None = None,
    source: str = "manual", conversation_id: uuid.UUID | None = None, message_id: uuid.UUID | None = None,
    dedupe: bool = False,
) -> tuple[Memory, Literal["created", "updated"]]:
    """Legt ein Memory an. Mit dedupe=True wird ein sehr ähnliches vorhandenes Memory aktualisiert."""
    memory = Memory(
        category=category, title=title, content=content, tags=_clean_tags(tags), source=source,
        conversation_id=conversation_id, message_id=message_id,
    )
    await _embed(memory)
    if dedupe and memory.embedding is not None:
        sim = _similarity(memory.embedding)
        row = (await session.execute(
            select(Memory, sim).where(Memory.embedding.is_not(None))
            .order_by(Memory.embedding.cosine_distance(memory.embedding)).limit(1)
        )).first()
        if row and row[1] >= DUPLICATE_THRESHOLD:
            existing: Memory = row[0]
            existing.category, existing.title, existing.content = category, title, content
            existing.tags = _clean_tags([*existing.tags, *memory.tags])
            existing.embedding, existing.embedding_model = memory.embedding, memory.embedding_model
            if conversation_id:  # Herkunft = Gespräch, aus dem der aktuelle Inhalt stammt
                existing.source, existing.conversation_id, existing.message_id = source, conversation_id, message_id
            await _flush(session, existing)
            return existing, "updated"
    session.add(memory)
    await _flush(session, memory)
    return memory, "created"


async def _flush(session: AsyncSession, memory: Memory) -> None:
    await session.flush()
    await session.refresh(memory, ["created_at", "updated_at"])  # Server-Defaults nachladen (async: kein Lazy-Load)


async def update(session: AsyncSession, memory: Memory, **fields) -> Memory:
    """Teil-Update (category, title, content, tags). Re-Embedding, wenn sich der eingebettete Text ändert."""
    if "tags" in fields:
        fields["tags"] = _clean_tags(fields["tags"])
    old_text = embedding_text(memory.category, memory.title, memory.content)
    for key, value in fields.items():
        setattr(memory, key, value)
    if embedding_text(memory.category, memory.title, memory.content) != old_text or memory.embedding is None:
        await _embed(memory)
    await _flush(session, memory)
    return memory


def _clean_tags(tags: list[str] | None) -> list[str]:
    return list(dict.fromkeys(t.strip().lower() for t in tags or [] if t.strip()))


def _filtered(query, category: str | None, tag: str | None):
    if category:
        query = query.where(Memory.category == category)
    if tag:
        query = query.where(Memory.tags.contains([tag.strip().lower()]))
    return query


async def list_memories(session: AsyncSession, *, category: str | None = None, tag: str | None = None) -> list[Memory]:
    return list(await session.scalars(_filtered(select(Memory), category, tag).order_by(Memory.created_at.desc())))


async def search(
    session: AsyncSession, query: str, *, category: str | None = None, tag: str | None = None, limit: int = 50,
) -> list[tuple[Memory, float]]:
    """Semantisch + Textsuche. score = min(1, Cosinus-Ähnlichkeit + TEXT_BONUS bei wörtlichem Treffer)."""
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    text_hit = or_(
        Memory.title.ilike(pattern), Memory.content.ilike(pattern),
        func.array_to_string(Memory.tags, " ").ilike(pattern),
    )
    try:
        sim = func.coalesce(_similarity(await ollama.embed_query(query)), 0.0)
    except Exception as exc:  # noqa: BLE001 – ohne Ollama bleibt die Textsuche
        log.warning("Embedding der Suchanfrage fehlgeschlagen, nur Textsuche: %s", exc)
        sim = literal(0.0)
    score = func.least(1.0, func.greatest(sim, 0.0) + case((text_hit, TEXT_BONUS), else_=0.0))
    rows = await session.execute(
        _filtered(select(Memory, score.label("score")), category, tag)
        .where(or_(sim >= SEARCH_THRESHOLD, text_hit)).order_by(score.desc()).limit(limit)
    )
    return [(m, round(float(s), 3)) for m, s in rows]


async def relevant(session: AsyncSession, text: str, limit: int = CONTEXT_LIMIT) -> list[Memory]:
    """Die zur Nachricht passendsten Memories für den Chat-Kontext. Bei Ollama-Fehler: leere Liste."""
    try:
        vector = await ollama.embed_query(text)
    except Exception as exc:  # noqa: BLE001 – Chat muss ohne Memories weiterlaufen
        log.warning("Embedding der Nachricht fehlgeschlagen, Chat ohne Memories: %s", exc)
        return []
    distance = Memory.embedding.cosine_distance(vector)
    return list(await session.scalars(
        select(Memory).where(distance <= 1 - CONTEXT_THRESHOLD).order_by(distance).limit(limit)
    ))


async def category_counts(session: AsyncSession) -> list[dict]:
    counts = dict((await session.execute(select(Memory.category, func.count()).group_by(Memory.category))).all())
    return [{"id": c, "count": counts.get(c, 0)} for c in CATEGORIES]


def as_dict(memory: Memory) -> dict:
    return {
        "id": str(memory.id), "category": memory.category, "title": memory.title, "content": memory.content,
        "tags": memory.tags, "source": memory.source,
        "conversation_id": str(memory.conversation_id) if memory.conversation_id else None,
        "created_at": memory.created_at.isoformat(), "updated_at": memory.updated_at.isoformat(),
    }


def export_json(memories: list[Memory]) -> str:
    return json.dumps([as_dict(m) for m in memories], ensure_ascii=False, indent=2)


def export_markdown(memories: list[Memory]) -> str:
    lines = ["# Hermann – Gedächtnis", ""]
    for category in CATEGORIES:
        items = [m for m in memories if m.category == category]
        if not items:
            continue
        lines += [f"## {category}", ""]
        for m in items:
            tags = f" ({', '.join('#' + t for t in m.tags)})" if m.tags else ""
            lines += [f"### {m.title}{tags}", "", m.content, ""]
    return "\n".join(lines)

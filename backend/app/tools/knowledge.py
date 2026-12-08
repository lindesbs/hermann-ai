"""Tool knowledge_search (Phase 4): lesend, ohne Freigabe. Meldet die Fundstellen als SSE-Event `sources`."""
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.models import DataSource
from app.services import knowledge
from app.tools import ToolContext, ToolSpec

RESULTS = 6
TEXT_CHARS = 1500


class KnowledgeSearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="Suchanfrage, am besten mit den wichtigsten Begriffen")
    source: str | None = Field(default=None, max_length=100, description="Optional: Name einer Quelle zum Eingrenzen")


def _label(hit: knowledge.Hit) -> str:
    label = hit.title + (f" – {hit.heading}" if hit.heading else "")
    return label + (f" (S. {hit.page})" if hit.page else "")


async def _knowledge_search(args: KnowledgeSearchArgs, ctx: ToolContext) -> str:
    source_ids = None
    if args.source:
        source = await ctx.session.scalar(
            select(DataSource).where(func.lower(DataSource.name) == args.source.strip().lower())
        )
        if source is None:
            names = ", ".join(await ctx.session.scalars(select(DataSource.name).order_by(DataSource.name)))
            return f"Quelle „{args.source}“ nicht gefunden. Vorhandene Quellen: {names or 'keine'}."
        source_ids = [source.id]
    hits = await knowledge.search(ctx.session, args.query, source_ids=source_ids, limit=RESULTS)
    if not hits:
        return ("Keine passenden Dokumente gefunden. Sage dem Benutzer, dass die Wissensbasis dazu nichts enthält, "
                "und erfinde keine Antwort.")
    items, lines = [], []
    for hit in hits:
        n = len(ctx.sources) + len(items) + 1  # fortlaufend über alle Suchen einer Antwort
        items.append({
            "n": n, "document_id": str(hit.document_id), "title": hit.title, "path": hit.path,
            "heading": hit.heading, "page": hit.page, "source_name": hit.source_name,
        })
        body = " ".join(hit.text.split())
        lines.append(f"[{n}] {_label(hit)}: {body[:TEXT_CHARS]}{'…' if len(body) > TEXT_CHARS else ''}")
    ctx.sources.extend(items)
    ctx.events.append(("sources", {"items": items}))
    return "\n\n".join(lines)


TOOLS = [
    ToolSpec(
        name="knowledge_search",
        description=(
            "Durchsucht die Wissensbasis des Benutzers (seine indexierten Dokumente: PDFs, Office-Dateien, Notizen, "
            "Markdown, Quelltexte). Liefert nummerierte Fundstellen [n] zum Zitieren."
        ),
        args_model=KnowledgeSearchArgs,
        execute=_knowledge_search,
    ),
]

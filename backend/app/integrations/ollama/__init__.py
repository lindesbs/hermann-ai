"""Ollama-Embeddings (qwen3-embedding, ADR-0002) über `/api/embed`.

qwen3-embedding ist asymmetrisch trainiert: Suchanfragen bekommen eine Instruktion vorangestellt,
gespeicherte Dokumente (Memories) werden ohne Präfix eingebettet.
"""
import httpx

from app.core.config import settings

QUERY_INSTRUCTION = "Instruct: Given a question or statement, retrieve relevant personal memories\nQuery: "
DOCUMENT_QUERY_INSTRUCTION = (  # Wissensindex (Phase 4), siehe docs/development/knowledge.md
    "Instruct: Given a question, retrieve passages from the user's documents that answer it\nQuery: "
)
TIMEOUT = httpx.Timeout(60.0, connect=5.0)


async def embed(texts: list[str]) -> list[list[float]]:
    """Dokumente einbetten (Batch). Wirft httpx.HTTPError bei Verbindungs-/HTTP-Fehlern."""
    if not texts:
        return []
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            f"{settings.ollama_url}/api/embed", json={"model": settings.embedding_model, "input": texts,
                  # Ollama-Standard wären 32k Kontext ≈ 4,6 GB VRAM; Chunks/Memories sind < 1k Tokens.
                  "options": {"num_ctx": 2048}}
        )
        r.raise_for_status()
        vectors = r.json()["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError(f"Ollama lieferte {len(vectors)} statt {len(texts)} Embeddings")
    return vectors


async def embed_query(text: str, instruction: str = QUERY_INSTRUCTION) -> list[float]:
    """Suchanfrage einbetten (mit Instruktion)."""
    return (await embed([instruction + text]))[0]

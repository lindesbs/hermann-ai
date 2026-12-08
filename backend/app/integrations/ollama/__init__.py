"""Ollama-Embeddings (qwen3-embedding, ADR-0002) über `/api/embed`.

qwen3-embedding ist asymmetrisch trainiert: Suchanfragen bekommen eine Instruktion vorangestellt,
gespeicherte Dokumente (Memories) werden ohne Präfix eingebettet.
"""
import httpx

from app.core.config import settings

QUERY_INSTRUCTION = "Instruct: Given a question or statement, retrieve relevant personal memories\nQuery: "
TIMEOUT = httpx.Timeout(60.0, connect=5.0)


async def embed(texts: list[str]) -> list[list[float]]:
    """Dokumente einbetten (Batch). Wirft httpx.HTTPError bei Verbindungs-/HTTP-Fehlern."""
    if not texts:
        return []
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post(
            f"{settings.ollama_url}/api/embed", json={"model": settings.embedding_model, "input": texts}
        )
        r.raise_for_status()
        vectors = r.json()["embeddings"]
    if len(vectors) != len(texts):
        raise ValueError(f"Ollama lieferte {len(vectors)} statt {len(texts)} Embeddings")
    return vectors


async def embed_query(text: str) -> list[float]:
    """Suchanfrage einbetten (mit Instruktion)."""
    return (await embed([QUERY_INSTRUCTION + text]))[0]

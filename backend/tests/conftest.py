import os
import secrets
import tempfile

# Vor dem Import der App setzen: Tests laufen gegen hermann_test und ein temporäres Datenverzeichnis.
os.environ["HERMANN_DATABASE_URL"] = os.environ.get(
    "HERMANN_TEST_DATABASE_URL", "postgresql+asyncpg://hermann:hermann@127.0.0.1:5432/hermann_test"
)
os.environ["HERMANN_DATA_DIR"] = tempfile.mkdtemp(prefix="hermann-test-")

import hashlib
import math
import re

import httpx
import pytest
from sqlalchemy import text

from app.api.deps import hash_token
from app.core.db import Base, SessionLocal, engine
from app.integrations import ollama
from app.main import app
from app.models import ApiToken


@pytest.fixture(scope="session", autouse=True)
async def _schema():
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _clean():
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))


@pytest.fixture
async def session():
    async with SessionLocal() as s:
        yield s


@pytest.fixture
async def token() -> str:
    plain = secrets.token_urlsafe(32)
    async with SessionLocal() as s:
        s.add(ApiToken(name="test", token_hash=hash_token(plain)))
        await s.commit()
    return plain


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1") as c:
        yield c


@pytest.fixture
async def auth(client, token):
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def fake_vector(text_: str) -> list[float]:
    """Deterministisches Bag-of-Words-Embedding (Wortanfänge, 5 Zeichen ≈ Stamm) statt Ollama."""
    text_ = re.sub(r"^Instruct: .*?\nQuery: ", "", text_, flags=re.DOTALL)
    vec = [0.0] * 1024
    for word in re.findall(r"\w+", text_.lower()):
        vec[int(hashlib.md5(word[:5].encode()).hexdigest(), 16) % 1024] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec] if any(vec) else [1.0] + [0.0] * 1023


@pytest.fixture(autouse=True)
def _fake_embeddings(request, monkeypatch):
    """Alle Tests ohne Ollama-Embeddings, außer @pytest.mark.ollama."""
    if request.node.get_closest_marker("ollama"):
        return

    async def embed(texts: list[str]) -> list[list[float]]:
        return [fake_vector(t) for t in texts]

    monkeypatch.setattr(ollama, "embed", embed)

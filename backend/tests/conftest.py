import os
import secrets
import tempfile

# Vor dem Import der App setzen: Tests laufen gegen hermann_test und ein temporäres Datenverzeichnis.
os.environ["HERMANN_DATABASE_URL"] = os.environ.get(
    "HERMANN_TEST_DATABASE_URL", "postgresql+asyncpg://hermann:hermann@127.0.0.1:5432/hermann_test"
)
os.environ["HERMANN_DATA_DIR"] = tempfile.mkdtemp(prefix="hermann-test-")

import httpx
import pytest
from sqlalchemy import text

from app.api.deps import hash_token
from app.core.db import Base, SessionLocal, engine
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

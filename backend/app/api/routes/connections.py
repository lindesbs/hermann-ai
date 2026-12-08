"""Verbindungen zu externen Diensten verwalten. Vertrag: docs/development/connections-contract.md."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import SessionDep
from app.core import crypto
from app.models import Connection, DataSource, Project
from app.services import connections

router = APIRouter()


class ConnectionOut(BaseModel):
    name: str
    type: str
    base_url: str
    username: str | None
    status: str
    last_check_at: datetime | None


class ConnectionChecked(ConnectionOut):
    check_error: str | None = None


def _url(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip().rstrip("/")
    if not v.startswith(("http://", "https://")):
        raise ValueError("Die URL muss mit http:// oder https:// beginnen.")
    return v


class ConnectionCreate(BaseModel):
    type: Literal["nextcloud", "github", "forgejo"]
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    base_url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=200)
    secret: str = Field(min_length=1)

    _check_url = field_validator("base_url")(_url)


class ConnectionUpdate(BaseModel):
    base_url: str | None = Field(None, max_length=500)
    username: str | None = Field(None, max_length=200)
    secret: str | None = Field(None, min_length=1)

    _check_url = field_validator("base_url")(_url)


async def _get(session, name: str) -> Connection:
    conn = await session.scalar(select(Connection).where(Connection.name == name))
    if conn is None:
        raise HTTPException(404, f"Verbindung „{name}“ nicht gefunden")
    return conn


async def _checked(session, conn: Connection) -> ConnectionChecked:
    error = await connections.check(conn)
    await session.commit()
    return ConnectionChecked(**ConnectionOut.model_validate(conn, from_attributes=True).model_dump(),
                             check_error=error)


@router.get("/connections", response_model=list[ConnectionOut])
async def list_connections(session: SessionDep):
    return (await session.scalars(select(Connection).order_by(Connection.name))).all()


@router.post("/connections", response_model=ConnectionChecked, status_code=201)
async def create_connection(body: ConnectionCreate, session: SessionDep):
    url = body.base_url or ("https://github.com" if body.type == "github" else None)
    if url is None:
        raise HTTPException(422, "Die URL ist erforderlich.")
    if body.type == "nextcloud" and not (body.username or "").strip():
        raise HTTPException(422, "Für Nextcloud ist der Benutzername erforderlich.")
    if await session.scalar(select(Connection).where(Connection.name == body.name)):
        raise HTTPException(409, f"Eine Verbindung mit dem Namen „{body.name}“ existiert bereits.")
    conn = Connection(type=body.type, name=body.name, base_url=url, username=(body.username or "").strip() or None,
                      secret_encrypted=crypto.encrypt(body.secret.strip()))
    session.add(conn)
    return await _checked(session, conn)


@router.patch("/connections/{name}", response_model=ConnectionChecked)
async def update_connection(name: str, body: ConnectionUpdate, session: SessionDep):
    conn = await _get(session, name)
    fields = body.model_fields_set
    if "base_url" in fields and body.base_url:
        conn.base_url = body.base_url
    if "username" in fields:
        conn.username = (body.username or "").strip() or None
        if conn.type == "nextcloud" and not conn.username:
            raise HTTPException(422, "Für Nextcloud ist der Benutzername erforderlich.")
    if body.secret:
        conn.secret_encrypted = crypto.encrypt(body.secret.strip())
    return await _checked(session, conn)


@router.post("/connections/{name}/test", response_model=ConnectionChecked)
async def test_connection(name: str, session: SessionDep):
    return await _checked(session, await _get(session, name))


@router.delete("/connections/{name}", status_code=204)
async def delete_connection(name: str, session: SessionDep):
    conn = await _get(session, name)
    users = [*(await session.scalars(select(Project.name).where(Project.connection == name))),
             *(await session.scalars(select(DataSource.name).where(DataSource.connection == name)))]
    if users:
        raise HTTPException(409, f"Verbindung „{name}“ wird noch benutzt von: {', '.join(users)}.")
    await session.delete(conn)
    await session.commit()
    return Response(status_code=204)

"""Externe MCP-Server verwalten (ADR-0012). env-Werte und Token werden verschlüsselt und nie zurückgegeben."""
import json
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from app.api.deps import SessionDep
from app.core import crypto
from app.models import McpServer
from app.services import mcp_client
from app.tools.mcp import tool_name

router = APIRouter()


class McpToolOut(BaseModel):
    name: str  # Name beim MCP-Server
    tool_name: str  # Name im Gateway: mcp_<server>_<tool>
    description: str
    auto: bool  # ohne Freigabe


class McpServerOut(BaseModel):
    name: str
    transport: str
    command: str | None
    args: list[str]
    url: str | None
    env_keys: list[str]  # nur die Namen, nie die Werte
    has_token: bool
    enabled: bool
    auto_tools: list[str]
    tools: list[McpToolOut]
    tool_count: int
    status: str
    last_error: str | None
    last_check_at: datetime | None


def _url(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not v.startswith(("http://", "https://")):
        raise ValueError("Die URL muss mit http:// oder https:// beginnen.")
    return v


class McpServerCreate(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,29}$",
                      description="Kleinbuchstaben, Ziffern, Bindestrich; Teil der Werkzeugnamen mcp_<name>_<tool>")
    transport: Literal["stdio", "http"]
    command: str | None = Field(None, max_length=500)
    args: list[str] = Field(default=[], max_length=50)
    env: dict[str, str] = Field(default={}, max_length=50)
    url: str | None = Field(None, max_length=500)
    token: str | None = None
    enabled: bool = True
    auto_tools: list[str] = Field(default=[], max_length=200)

    _check_url = field_validator("url")(_url)


class McpServerUpdate(BaseModel):
    command: str | None = Field(None, max_length=500)
    args: list[str] | None = Field(None, max_length=50)
    env: dict[str, str] | None = Field(None, max_length=50)  # ersetzt alle Variablen
    url: str | None = Field(None, max_length=500)
    token: str | None = None  # "" entfernt das Token
    enabled: bool | None = None
    auto_tools: list[str] | None = Field(None, max_length=200)

    _check_url = field_validator("url")(_url)


def _secrets(srv: McpServer) -> dict[str, Any]:
    try:
        return mcp_client.secrets(srv)
    except crypto.InvalidToken:
        return {}


def _set_secrets(srv: McpServer, sec: dict[str, Any]) -> None:
    sec = {k: v for k, v in sec.items() if v}
    srv.secret_encrypted = crypto.encrypt(json.dumps(sec)) if sec else None


def _out(srv: McpServer) -> McpServerOut:
    sec = _secrets(srv)
    tools = [McpToolOut(name=t["name"], tool_name=tool_name(srv.name, t["name"]), description=t["description"],
                        auto=t["name"] in srv.auto_tools) for t in srv.tools]
    return McpServerOut(
        name=srv.name, transport=srv.transport, command=srv.command, args=srv.args, url=srv.url,
        env_keys=sorted(sec.get("env", {})), has_token=bool(sec.get("token")), enabled=srv.enabled,
        auto_tools=srv.auto_tools, tools=tools, tool_count=len(tools), status=srv.status,
        last_error=srv.last_error, last_check_at=srv.last_check_at,
    )


def _validate(srv: McpServer) -> None:
    if srv.transport == "stdio" and not (srv.command or "").strip():
        raise HTTPException(422, "Für stdio ist ein Befehl erforderlich.")
    if srv.transport == "http" and not srv.url:
        raise HTTPException(422, "Für HTTP ist die URL erforderlich.")


async def _get(session, name: str) -> McpServer:
    srv = await session.scalar(select(McpServer).where(McpServer.name == name))
    if srv is None:
        raise HTTPException(404, f"MCP-Server „{name}“ nicht gefunden")
    return srv


async def _checked(session, srv: McpServer) -> McpServerOut:
    if srv.enabled:
        await mcp_client.discover(srv)
    await session.commit()
    return _out(srv)


@router.get("/mcp-servers", response_model=list[McpServerOut])
async def list_servers(session: SessionDep):
    return [_out(s) for s in await session.scalars(select(McpServer).order_by(McpServer.name))]


@router.post("/mcp-servers", response_model=McpServerOut, status_code=201)
async def create_server(body: McpServerCreate, session: SessionDep):
    if await session.scalar(select(McpServer).where(McpServer.name == body.name)):
        raise HTTPException(409, f"Ein MCP-Server mit dem Namen „{body.name}“ existiert bereits.")
    srv = McpServer(name=body.name, transport=body.transport, enabled=body.enabled, auto_tools=body.auto_tools,
                    command=((body.command or "").strip() or None) if body.transport == "stdio" else None,
                    args=body.args if body.transport == "stdio" else [],
                    url=body.url if body.transport == "http" else None, tools=[])
    _validate(srv)
    _set_secrets(srv, {"env": body.env, "token": (body.token or "").strip()})
    session.add(srv)
    return await _checked(session, srv)


@router.patch("/mcp-servers/{name}", response_model=McpServerOut)
async def update_server(name: str, body: McpServerUpdate, session: SessionDep):
    srv = await _get(session, name)
    fields = body.model_fields_set
    if "command" in fields:
        srv.command = (body.command or "").strip() or None
    if body.args is not None:
        srv.args = body.args
    if "url" in fields:
        srv.url = body.url
    if body.enabled is not None:
        srv.enabled = body.enabled
    if body.auto_tools is not None:
        srv.auto_tools = body.auto_tools
    _validate(srv)
    if body.env is not None or body.token is not None:
        sec = _secrets(srv)
        if body.env is not None:
            sec["env"] = body.env
        if body.token is not None:
            sec["token"] = body.token.strip()
        _set_secrets(srv, sec)
    if fields - {"auto_tools"}:  # nur Freischaltungen geändert: keine neue Verbindung nötig
        return await _checked(session, srv)
    await session.commit()
    return _out(srv)


@router.post("/mcp-servers/{name}/test", response_model=McpServerOut)
async def test_server(name: str, session: SessionDep):
    srv = await _get(session, name)
    await mcp_client.discover(srv)
    await session.commit()
    return _out(srv)


@router.delete("/mcp-servers/{name}", status_code=204)
async def delete_server(name: str, session: SessionDep):
    await session.delete(await _get(session, name))
    await session.commit()
    return Response(status_code=204)

"""Werkzeuge externer MCP-Server als Gateway-Tools mcp_<server>_<tool> (ADR-0012).

Die Liste stammt aus der letzten erfolgreichen Prüfung (McpServer.tools); im Chat nur Server mit Status ok.
Standard: Freigabe nötig; ohne Freigabe nur, was der Benutzer pro Server freigeschaltet hat (auto_tools).
"""
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import McpServer
from app.services import mcp_client
from app.tools import ToolContext, ToolSpec

PREFIX = "mcp_"


class McpArgs(BaseModel):
    """Argumente gehen unverändert an den MCP-Server, der sie gegen sein Schema prüft."""

    model_config = ConfigDict(extra="allow")


def tool_name(server: str, tool: str) -> str:
    # OpenAI-/Ollama-Funktionsnamen: [A-Za-z0-9_-], höchstens 64 Zeichen
    return (PREFIX + server + "_" + re.sub(r"[^A-Za-z0-9_-]", "_", tool))[:64]


def _schema(raw: Any) -> dict[str, Any]:
    schema = dict(raw) if isinstance(raw, dict) else {}
    schema.setdefault("type", "object")
    schema.setdefault("properties", {})
    return schema


def _spec(server: str, tool: dict[str, Any], requires_approval: bool) -> ToolSpec:
    original = tool["name"]

    async def execute(args: McpArgs, ctx: ToolContext) -> str:
        srv = await ctx.session.scalar(select(McpServer).where(McpServer.name == server))
        if srv is None or not srv.enabled:
            raise ValueError(f"MCP-Server „{server}“ ist nicht (mehr) aktiv.")
        return await mcp_client.call(srv, original, args.model_dump(mode="json"))

    def summarize(args: McpArgs) -> str:
        shown = json.dumps(args.model_dump(mode="json"), ensure_ascii=False)
        return f"MCP-Server „{server}“: Werkzeug „{original}“ ausführen mit {shown[:500]}"

    return ToolSpec(
        name=tool_name(server, original),
        description=f"[MCP-Server {server}] {tool.get('description') or original}"[:1000],
        args_model=McpArgs,
        execute=execute,
        requires_approval=requires_approval,
        summarize=summarize,
        json_schema=_schema(tool.get("input_schema")),
    )


async def mcp_specs(session: AsyncSession, *, only_ok: bool = True) -> dict[str, ToolSpec]:
    """Gateway-Tools aller aktiven MCP-Server; only_ok=False auch für Server mit Fehlerstatus (Freigaben)."""
    specs: dict[str, ToolSpec] = {}
    for srv in await session.scalars(select(McpServer).where(McpServer.enabled).order_by(McpServer.name)):
        if only_ok and srv.status != "ok":
            continue  # kaputter Server: Werkzeuge weglassen, der Chat läuft weiter
        for tool in srv.tools:
            spec = _spec(srv.name, tool, requires_approval=tool["name"] not in srv.auto_tools)
            specs[spec.name] = spec
    return specs

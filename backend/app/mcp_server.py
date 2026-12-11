"""Hermann als MCP-Server (ADR-0012): stdio (`hermann-mcp`) und Streamable HTTP unter /mcp (API-Token).

Angeboten werden nur lesende Tools und die freigabepflichtigen Tools. Alles läuft über call_tool (Gateway, Audit);
freigabepflichtige Tools erzeugen nur eine Freigabe („Freigabe erforderlich: <id>“), ausgeführt wird erst nach
Bestätigung in Hermann. Nicht angeboten: schreibende Tools ohne Freigabe (memory_save, run_workflow …) und
MCP-Werkzeuge anderer Server.
"""
from typing import Any

import anyio
import mcp_types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import ValidationError
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from app.api.deps import check_token
from app.core.db import SessionLocal
from app.tools import TOOLS, call_tool

READ_TOOLS = [
    "get_current_datetime", "memory_search", "knowledge_search", "get_calendar_events", "get_overview",
    "list_tasks", "search_contacts", "list_projects", "get_project_status", "get_open_items",
    "get_outdated_dependencies", "find_stale_projects", "get_project_history", "list_workflows",
    "list_notifications",
]
APPROVAL_TOOLS = sorted(t.name for t in TOOLS.values() if t.requires_approval)
EXPOSED = [*READ_TOOLS, *APPROVAL_TOOLS]


def _text(text: str, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(text=text)], is_error=error)


async def _list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
    tools = []
    for name in EXPOSED:
        spec = TOOLS[name]
        note = " Erfordert Freigabe in Hermann; liefert nur die Freigabe-ID." if spec.requires_approval else ""
        tools.append(types.Tool(name=name, description=spec.description + note,
                                input_schema=spec.args_model.model_json_schema()))
    return types.ListToolsResult(tools=tools)


def _actor(ctx: Any) -> str:
    request = getattr(ctx, "request", None)
    name = getattr(getattr(request, "state", None), "token_name", None) if request is not None else None
    return f"mcp:{name or 'stdio'}"


async def _call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
    if params.name not in EXPOSED:
        return _text(f"Unbekanntes oder nicht freigegebenes Werkzeug: {params.name}", error=True)
    async with SessionLocal() as session:
        try:
            # conversation_id=None und Actor „mcp:…“: nie automatische Ausführung (nur „automation:…“ darf das)
            outcome = await call_tool(session, params.name, params.arguments or {}, actor=_actor(ctx),
                                      conversation_id=None)
        except ValidationError as exc:
            return _text(f"Ungültige Argumente: {exc}", error=True)
    if outcome.approval is not None:
        return _text(f"Freigabe erforderlich: {outcome.approval.id} – {outcome.approval.summary} "
                     "(bitte in Hermann unter Freigaben bestätigen)")
    return _text(outcome.result, error=outcome.result.startswith("Fehler:"))


server = Server("hermann", instructions="Hermann – persönlicher, lokaler KI-Assistent (Dokumente, Kalender, "
                "Aufgaben, Projekte).", on_list_tools=_list_tools, on_call_tool=_call_tool)
session_manager = StreamableHTTPSessionManager(app=server, stateless=True, json_response=True)


async def http_app(scope: Scope, receive: Receive, send: Send) -> None:
    """ASGI-App für /mcp: Bearer-API-Token prüfen (wie /api/v1), dann an den Streamable-HTTP-Manager."""
    if scope["type"] != "http":
        return
    auth = dict(scope["headers"]).get(b"authorization", b"").decode()
    name = None
    if auth.lower().startswith("bearer "):
        async with SessionLocal() as session:
            name = await check_token(session, auth[7:].strip())
    if name is None:
        response = JSONResponse({"detail": "Ungültiges oder fehlendes Token"}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"})
        await response(scope, receive, send)
        return
    scope.setdefault("state", {})["token_name"] = name
    await session_manager.handle_request(scope, receive, send)


async def _stdio() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    """Einstieg `hermann-mcp` (stdio) – z. B. für Claude Desktop."""
    anyio.run(_stdio)

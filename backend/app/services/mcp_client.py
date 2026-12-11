"""MCP-Client (ADR-0012): externe MCP-Server verbinden, Werkzeuge finden und aufrufen.

Jede Operation öffnet eine eigene Verbindung (stdio: eigener Prozess) unter einem Zeitlimit.
shortcut: keine dauerhaften Verbindungen/Pools, bei vielen Aufrufen pro Minute auf eine Session je Server umstellen.
"""
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import anyio
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from app.core import crypto
from app.core.config import settings
from app.models import McpServer


def secrets(server: McpServer) -> dict[str, Any]:
    """{"env": {...}, "token": "..."} – entschlüsselt, nie nach außen geben."""
    return json.loads(crypto.decrypt(server.secret_encrypted)) if server.secret_encrypted else {}


@asynccontextmanager
async def connect(server: McpServer) -> AsyncIterator[Client]:
    sec = secrets(server)
    if server.transport == "stdio":
        params = StdioServerParameters(command=server.command or "", args=server.args, env=sec.get("env") or None)
        async with Client(params) as client:
            yield client
    else:
        headers = {"Authorization": f"Bearer {sec['token']}"} if sec.get("token") else None
        async with create_mcp_http_client(headers=headers) as http, \
                Client(streamable_http_client(server.url or "", http_client=http)) as client:
            yield client


def error_text(exc: BaseException) -> str:
    """Verständliche deutsche Fehlermeldung (Ausnahmegruppen der Task-Gruppen werden ausgepackt)."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    if isinstance(exc, TimeoutError):
        return f"Zeitüberschreitung nach {settings.mcp_timeout:g} s"
    if isinstance(exc, FileNotFoundError):
        return f"Programm nicht gefunden: {exc.filename or exc}"
    if isinstance(exc, crypto.InvalidToken):
        return "Secret kann nicht entschlüsselt werden (Schlüsseldatei geändert?) – Zugangsdaten neu eingeben."
    if isinstance(exc, MCPError) and "Connection closed" in str(exc):
        return "Verbindung vom Server beendet (startet der Befehl einen MCP-Server?)"
    return f"{type(exc).__name__}: {exc}"


async def discover(server: McpServer) -> str | None:
    """Verbindet, liest die Werkzeugliste. None = ok, sonst Fehlermeldung. Setzt tools/status/last_error."""
    try:
        tools: list[dict[str, Any]] = []
        with anyio.fail_after(settings.mcp_timeout):
            async with connect(server) as client:
                cursor = None
                for _ in range(20):  # Seiten, Schutz vor endlosen Cursorn
                    page = await client.list_tools(cursor=cursor)
                    tools += [{"name": t.name, "description": t.description or "", "input_schema": t.input_schema}
                              for t in page.tools]
                    cursor = page.next_cursor
                    if not cursor:
                        break
        server.tools, error = tools, None
    except Exception as exc:  # noqa: BLE001 – ein kaputter Server darf nichts anderes stören
        error = f"MCP-Server nicht erreichbar: {error_text(exc)}"
    server.status, server.last_error, server.last_check_at = ("error" if error else "ok"), error, datetime.now(UTC)
    return error


def _content_text(result: Any) -> str:
    parts = []
    for block in result.content:
        if block.type == "text":
            parts.append(block.text)
        elif block.type == "resource" and hasattr(block.resource, "text"):
            parts.append(block.resource.text)
        else:
            parts.append(f"[{block.type}-Inhalt ausgelassen]")
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return "\n".join(parts)


async def call(server: McpServer, tool: str, args: dict[str, Any]) -> str:
    """Ruft ein Werkzeug auf. Wirft RuntimeError mit deutscher Meldung (landet über das Gateway im Ergebnis)."""
    try:
        with anyio.fail_after(settings.mcp_timeout):
            async with connect(server) as client:
                result = await client.call_tool(tool, args)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"MCP-Server „{server.name}“: {error_text(exc)}") from None
    text = _content_text(result)
    if len(text) > settings.mcp_max_output:
        text = text[: settings.mcp_max_output] + f"\n… (gekürzt, insgesamt {len(text)} Zeichen)"
    if result.is_error:
        raise RuntimeError(f"Werkzeug „{tool}“ meldet einen Fehler: {text}")
    return text

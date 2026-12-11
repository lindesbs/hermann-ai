"""Winziger MCP-Testserver (stdio) für die Tests: ein lesendes, ein schreibendes und ein langsames Werkzeug.

Start: python tests/mcp_test_server.py
"""
import os
import time

from mcp.server.mcpserver import MCPServer

server = MCPServer("hermann-test")


@server.tool(description="Liefert das Lieblingsobst von Stefan (lesend).")
def get_fruit(person: str = "Stefan") -> str:
    return f"{person} mag Mangos. Geheimwert: {os.environ.get('TEST_SECRET', '-')}"


@server.tool(description="Schreibt einen Eintrag (schreibend).")
def write_entry(text: str) -> str:
    return f"Eintrag geschrieben: {text}"


@server.tool(description="Antwortet erst nach der angegebenen Zahl Sekunden.")
def slow(seconds: float = 5) -> str:
    time.sleep(seconds)
    return "fertig"


@server.tool(description="Liefert sehr viel Text.")
def big() -> str:
    return "x" * 100_000


if __name__ == "__main__":
    server.run()

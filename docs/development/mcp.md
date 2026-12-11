# MCP (Model Context Protocol)

Entscheidung: [ADR-0012](../decisions/0012-mcp.md). Code: `app/services/mcp_client.py` (Verbindung, Discovery,
Aufruf), `app/tools/mcp.py` (Gateway-Tools `mcp_<server>_<werkzeug>`), `app/api/routes/mcp_servers.py`,
`app/mcp_server.py` (Hermann als Server). Tests: `tests/test_mcp.py` mit dem Testserver `tests/mcp_test_server.py`.

## Externe MCP-Server nutzen (Hermann als Client)

Einstellungen → **MCP-Server** → „+ MCP-Server hinzufügen“, oder per API:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/mcp-servers -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"name": "fetch", "transport": "stdio", "command": "uvx", "args": ["mcp-server-fetch"]}'
# HTTP: {"name": "wiki", "transport": "http", "url": "https://wiki.example.org/mcp", "token": "…"}
```

| Route | Zweck |
|---|---|
| `GET /mcp-servers` | Liste mit Status, Werkzeugen, `tool_count`, `last_error` (ohne Geheimnisse: nur `env_keys`, `has_token`) |
| `POST /mcp-servers` | anlegen und sofort prüfen (Werkzeuge abfragen); 409 bei doppeltem Namen |
| `PATCH /mcp-servers/{name}` | ändern; `env` ersetzt alle Variablen, `token: ""` entfernt das Token, `auto_tools` = Freischaltliste |
| `POST /mcp-servers/{name}/test` | verbinden und Werkzeugliste neu abfragen |
| `DELETE /mcp-servers/{name}` | entfernen |

- Name: Kleinbuchstaben, Ziffern, Bindestrich (max. 30). Werkzeuge heißen `mcp_<name>_<werkzeug>`.
- Jeder Aufruf braucht eine Freigabe, außer das Werkzeug ist in der Liste angehakt („ohne Freigabe“). Nur rein
  lesende Werkzeuge freischalten.
- Status `error` (Server nicht erreichbar, Programm fehlt, …) → seine Werkzeuge fehlen im Chat, der Rest läuft.
- Nach Änderungen am externen Server „Prüfen“ klicken, damit die Werkzeugliste aktualisiert wird.
- `HERMANN_MCP_TIMEOUT` (Sekunden, Standard 30) und `HERMANN_MCP_MAX_OUTPUT` (Zeichen, Standard 20000).
- stdio-Server bekommen nur die Standard-Umgebung (PATH, HOME …) plus die eingetragenen Variablen, nicht Hermanns
  eigene Umgebung.

## Hermann in anderen Clients nutzen (Hermann als Server)

Angeboten: lesende Tools (`knowledge_search`, `memory_search`, `get_calendar_events`, `get_overview`,
`list_tasks`, `search_contacts`, `list_projects`, `get_project_status`, `get_open_items`, …) und die
freigabepflichtigen Tools (`create_task`, `create_note`, `create_calendar_event`, `create_repo_issue`, …). Letztere
führen **nichts aus**, sondern antworten „Freigabe erforderlich: <id> …“ – bestätigt wird in Hermann unter Freigaben.

**stdio** (Client startet Hermann selbst; braucht Zugriff auf Postgres/Ollama wie das Backend):

```json
{
  "mcpServers": {
    "hermann": {
      "command": "uv",
      "args": ["--directory", "/pfad/zu/hermann-ai/backend", "run", "hermann-mcp"]
    }
  }
}
```

Claude Desktop: diesen Block in `claude_desktop_config.json` eintragen (Linux `~/.config/Claude/`, macOS
`~/Library/Application Support/Claude/`), Claude Desktop neu starten.

**Streamable HTTP** unter `http://127.0.0.1:8000/mcp/` (Container: `http://127.0.0.1:8080/mcp/`) mit einem
API-Token (`hermann token create claude`):

```bash
claude mcp add --transport http hermann http://127.0.0.1:8000/mcp/ --header "Authorization: Bearer $TOKEN"
```

Clients ohne HTTP-Unterstützung (ältere Claude-Desktop-Versionen) über eine Brücke, z. B.
`npx mcp-remote http://127.0.0.1:8000/mcp/ --header "Authorization: Bearer ${TOKEN}"`.

Im Audit-Log erscheinen Aufrufe mit Actor `mcp:<token-name>` (HTTP) bzw. `mcp:stdio`.

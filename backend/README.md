# Hermann – Backend

FastAPI + PostgreSQL/pgvector + Pydantic AI (gemma4 über Ollama). API-Vertrag: `docs/development/api-contract.md`.

## Einrichtung

```bash
cd backend
uv sync                                                    # Python 3.12, Abhängigkeiten
podman compose -f ../docker-compose.yml --profile dev up -d postgres-dev redis-dev  # Postgres + Redis (Ollama läuft nativ)
uv run alembic upgrade head                                # Tabellen anlegen
uv run hermann token create mein-pc                        # Token wird nur EINMAL angezeigt
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Konfiguration über Umgebungsvariablen mit Präfix `HERMANN_` oder `backend/.env`
(siehe `app/core/config.py`), z. B. `HERMANN_DATABASE_URL`, `HERMANN_OLLAMA_URL`, `HERMANN_DATA_DIR`.

Test-Aufruf:
```bash
curl -N -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  http://127.0.0.1:8000/api/v1/chat -d '{"message": "Wie spät ist es?", "mode": "fast"}'
```

## Tokens (nur lokal, ADR-0001)

```bash
uv run hermann token create <name>
uv run hermann token list
uv run hermann token revoke <id-oder-name>
```

## Tool Gateway

`app/tools/` registriert alle Tools (Name, Beschreibung, Pydantic-Argumentmodell, `requires_approval`).
Freie Tools (`get_current_datetime`) laufen sofort; schreibende (`create_note`) erzeugen nur eine Freigabe und werden
erst über `POST /api/v1/approvals/{id}/approve` ausgeführt. Jede Ausführung/Entscheidung steht in `audit_log`.
Notizen landen in `$HERMANN_DATA_DIR/notes/` (Standard `~/.local/share/hermann/notes/`).

## Thinking

`mode: "think"` → `reasoning_effort="medium"`, `mode: "fast"` → `reasoning_effort="none"` an Ollamas
`/v1/chat/completions`; Ollama schaltet damit das Thinking von gemma4 an/aus.

## Tests

```bash
uv run pytest -q                              # braucht Postgres-DB hermann_test (Tabellen legt der Test an)
HERMANN_TEST_OLLAMA=1 uv run pytest -m ollama  # zusätzlich gegen echtes gemma4
uv run ruff check .
```

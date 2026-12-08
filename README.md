# Hermann – persönlicher KI-Assistent

Hermann ist ein lokal betriebener, modularer KI-Assistent: Chat und Sprache, Langzeitgedächtnis,
Nextcloud (Kalender, Aufgaben, Kontakte, Dateien), Wissenssuche in eigenen Dokumenten und
Analyse von Softwareprojekten (Git, GitHub, Forgejo). Alle Modelle laufen lokal über Ollama;
schreibende Aktionen brauchen eine ausdrückliche Freigabe und landen im Audit-Log.

- Konzept: [`idea.md`](idea.md) · Arbeitsplan und Stand: [`ARBEITSPLAN.md`](ARBEITSPLAN.md)
- Architekturentscheidungen: [`docs/decisions/`](docs/decisions/) · Entwicklerdoku: [`docs/development/`](docs/development/)

## Funktionen

| Bereich | Stand |
|---|---|
| Chat (Streaming, Modi „think“/„fast“), Freigaben, Audit-Log | fertig |
| Sprache: Whisper (STT), Piper (TTS), Push-to-Talk | fertig |
| Gedächtnis: Erinnerungen nach Kategorien, automatisch aus Gesprächen | fertig |
| Nextcloud: Termine, Aufgaben, Kontakte, Dateien (CalDAV/CardDAV/WebDAV) | fertig |
| Wissen: Ordner indexieren (PDF, DOCX, ODT, XLSX, Markdown, Text), Antworten mit Quellen | fertig |
| Projekte: Git-Analyse, Issues/PRs/CI (GitHub, Forgejo), Stack, veraltete Abhängigkeiten | fertig |
| Automatisierung (wiederkehrende Abläufe, Benachrichtigungen) | geplant |
| Betrieb in Docker/Podman | geplant |

## Technik

- **Backend:** Python 3.12, FastAPI, Pydantic AI, SQLAlchemy/Alembic, PostgreSQL + pgvector, Redis + arq
- **Frontend:** Vue 3, TypeScript, Vite
- **Modelle (Ollama):** `gemma4:e4b` (Chat), `qwen3-embedding:0.6b` (Embeddings); faster-whisper `large-v3-turbo`, Piper `de_DE-thorsten-medium`
- **Zugriff:** nur `127.0.0.1`, Bearer-Token (nur per CLI erzeugbar); Zugangsdaten externer Dienste verschlüsselt

## Schnellstart

Voraussetzungen: Ollama, Podman oder Docker, [uv](https://docs.astral.sh/uv/), pnpm, NVIDIA-GPU (empfohlen, für Whisper/LLM).

```bash
ollama pull gemma4:e4b && ollama pull qwen3-embedding:0.6b
podman compose -f infrastructure/compose.yaml up -d      # PostgreSQL + Redis

cd backend
uv sync
uv run alembic upgrade head
uv run hermann token create mein-pc                       # Token wird nur einmal angezeigt
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000  # Terminal 1
uv run hermann-worker                                     # Terminal 2 (Indexierung, Projekt-Sync)

cd ../frontend
pnpm install && pnpm dev                                  # Terminal 3 → http://127.0.0.1:5173
```

Externe Dienste verbinden (Secret wird interaktiv abgefragt):

```bash
uv run hermann connection add nextcloud --name nextcloud --url https://cloud.example.org --user ich
uv run hermann connection add github --name github        # Fine-grained Token, nur lesend
uv run hermann connection add forgejo --name codeberg --url https://codeberg.org
uv run hermann connection test nextcloud
```

## Tests

```bash
cd backend && uv run pytest -q && uv run ruff check .
cd frontend && pnpm test && pnpm build
```

Integrationstests gegen lokale Testinstanzen von Nextcloud und Forgejo:
`infrastructure/compose.nextcloud-test.yaml`, `infrastructure/compose.forgejo-test.yaml`
(Details in `docs/development/nextcloud.md` und `docs/development/repohosts.md`).

## Lizenz

[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).

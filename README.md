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
| Spracheingabe mit Parakeet (schnell auf CPU) und Nachbearbeitung per LLM (Bereinigt/Roh/Stichpunkte/E-Mail) | fertig |
| Gedächtnis: Erinnerungen nach Kategorien, automatisch aus Gesprächen | fertig |
| Nextcloud: Termine, Aufgaben, Kontakte, Dateien (CalDAV/CardDAV/WebDAV) | fertig |
| Wissen: Ordner indexieren (PDF, DOCX, ODT, XLSX, Markdown, Text), Antworten mit Quellen | fertig |
| Projekte: Git-Analyse, Issues/PRs/CI (GitHub, Forgejo), Stack, veraltete Abhängigkeiten | fertig |
| GitHub/Forgejo: Issues anlegen und kommentieren (nur nach Freigabe) | fertig |
| Automatisierung: Workflows mit Zeitplan, Benachrichtigungen, automatische Aktionen nur nach Freigabe | fertig |
| Benachrichtigungen zusätzlich per E-Mail (SMTP) oder Nextcloud (Talk/Benachrichtigung) | fertig |
| Betrieb in Docker/Podman (Images auf GHCR), Sprachdienst optional auf dem Host (GPU) | fertig |
| Verbindungen (Nextcloud, GitHub, Forgejo) in der Weboberfläche verwalten | fertig |
| MCP: externe MCP-Server als Werkzeuge (mit Freigabe), Hermann selbst als MCP-Server (`hermann-mcp`, `/mcp`) | fertig |

## Technik

- **Backend:** Python 3.12, FastAPI, Pydantic AI, SQLAlchemy/Alembic, PostgreSQL + pgvector, Redis + arq
- **Frontend:** Vue 3, TypeScript, Vite
- **Modelle (Ollama):** `gemma4:e4b` (Chat), `qwen3-embedding:0.6b` (Embeddings); Parakeet TDT 0.6B v3 (STT, onnx-asr; alternativ faster-whisper `large-v3-turbo`), Piper `de_DE-thorsten-medium`
- **Zugriff:** nur `127.0.0.1`, Bearer-Token (nur per CLI erzeugbar); Zugangsdaten externer Dienste verschlüsselt

## Betrieb mit Docker/Podman

Images: `ghcr.io/lindesbs/hermann-backend`, `ghcr.io/lindesbs/hermann-frontend` (Tag `latest` = main; Alpha, noch keine Versionen).
Ollama läuft als Container mit GPU (CDI `nvidia.com/gpu=all`; bei Docker vorher `sudo nvidia-ctk cdi generate`).
Spracherkennung läuft im Container auf der CPU – mit Parakeet schnell genug (ADR-0013). Der Sprachdienst
`hermann-speech` auf dem Host ist nur noch für Whisper mit GPU nötig:

```bash
cd backend && uv sync
HERMANN_SPEECH_HOST=172.17.0.1 HERMANN_SPEECH_TOKEN=<geheim> uv run hermann-speech   # Docker-Brücke, Port 8001
```

In `.env` dann `HERMANN_SPEECH_URL=http://host.docker.internal:8001` und dasselbe `HERMANN_SPEECH_TOKEN` setzen.
systemd-User-Unit und Podman-Hinweise: `docs/development/speech.md` (ADR-0009).

```bash
cp .env.example .env            # Passwort, Port, Dateiordner anpassen
docker compose up -d            # oder: podman compose up -d
docker compose exec ollama ollama pull gemma4:e4b            # einmalig, entfällt mit HERMANN_OLLAMA_MODELS
docker compose exec ollama ollama pull qwen3-embedding:0.6b
docker compose exec backend hermann token create mein-pc
```

Es gibt nur eine Compose-Datei (`docker-compose.yml`); ohne `--profile` startet sie nur den Betrieb.
Von außen ist nichts erreichbar: einziger Port ist die Weboberfläche auf `127.0.0.1`, PostgreSQL und Redis
hängen nur im internen Netz `intern` (kein Port, kein Internetzugang), Ollama hat ebenfalls keinen Port
(Internet nur zum Laden der Modelle). Ein Ollama auf dem Host (für `./dev.sh`) sollte nur lokal lauschen:
`OLLAMA_HOST=127.0.0.1:11434` in der systemd-Unit (`sudo systemctl edit ollama`). Beide gleichzeitig teilen sich den Grafikspeicher.

Danach http://127.0.0.1:8080 öffnen, Token eingeben, unter **Einstellungen → Verbindungen** Nextcloud,
GitHub oder Forgejo einrichten. Lokale Projekte/Dokumente aus `HERMANN_FILES_DIR` erscheinen im Container
unter `/dateien` (schreibgeschützt). Wichtig fürs Backup: Volume `hermann-data` (enthält `secret.key`) und `pgdata`.

## Entwicklung


Voraussetzungen: Ollama, Podman oder Docker, [uv](https://docs.astral.sh/uv/), pnpm, NVIDIA-GPU (empfohlen, für Whisper/LLM).

Einmalig: `ollama pull gemma4:e4b && ollama pull qwen3-embedding:0.6b`. Danach startet **ein Aufruf** alles
(PostgreSQL + Redis, Migrationen, Backend mit Auto-Reload, Worker, Frontend; Ctrl+C beendet alles außer den Containern):

```bash
./dev.sh                                                  # → http://127.0.0.1:5173
cd backend && uv run hermann token create mein-pc         # einmalig, Token im Browser eingeben
```

Einzeln von Hand:

```bash
podman compose --profile dev up -d postgres-dev redis-dev  # PostgreSQL + Redis (nur 127.0.0.1)

cd backend
uv sync
uv run alembic upgrade head
uv run hermann token create mein-pc                       # Token wird nur einmal angezeigt
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000  # Terminal 1
uv run hermann-worker                                     # Terminal 2 (Indexierung, Projekt-Sync)

cd ../frontend
pnpm install && pnpm dev                                  # Terminal 3 → http://127.0.0.1:5173
```

Externe Dienste verbinden – in der Weboberfläche (Einstellungen) oder per CLI (Secret wird interaktiv abgefragt):

```bash
uv run hermann connection add nextcloud --name nextcloud --url https://cloud.example.org --user ich
uv run hermann connection add github --name github        # Fine-grained Token, nur lesend
uv run hermann connection add forgejo --name codeberg --url https://codeberg.org
uv run hermann connection test nextcloud
```

## Tests

GitHub Actions (`.github/workflows/ci.yml`): bei jedem Push und Pull Request Lint und Tests für Backend und
Frontend; nach Merge auf `main` und bei Tags `v*` werden die Images gebaut und nach GHCR gepusht.


```bash
cd backend && uv run pytest -q && uv run ruff check .
cd frontend && pnpm test && pnpm build
```

Integrationstests gegen lokale Testinstanzen von Nextcloud und Forgejo:
`podman compose --profile test up -d nextcloud-test forgejo-test`
(Details in `docs/development/nextcloud.md` und `docs/development/repohosts.md`).

## Lizenz

[GNU Affero General Public License v3.0](LICENSE) (`AGPL-3.0-only`).

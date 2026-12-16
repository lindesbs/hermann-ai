# Hermann – Arbeitsplan

Grundlage: `idea.md` (Lasten-/Pflichtenheft v1.0, 08.12.2026)

---

## 1. Analyse der idea.md

### Stärken
- Klare Zielsetzung (4 Kernbereiche), Abnahmekriterien H-001…H-010 sind messbar.
- Sinnvolle Schichtung: UI → API → Orchestrator → Tool Gateway → Adapter.
- Datenschutz-Leitlinie (lokal, Ollama, externe KI standardmäßig aus) ist konsequent.
- Nextcloud bleibt führendes System, Originaldateien bleiben unangetastet.

### Lücken und Widersprüche
| # | Befund | Konsequenz für den Plan |
|---|---|---|
| 1 | **Freigabe/Audit (H-010) erst in Phase 6**, aber Phase 3 schreibt bereits Termine/Aufgaben. | Tool Gateway mit Berechtigungsprüfung, Approval und AuditLog in Phase 1 bauen. |
| 2 | **Authentifizierung offen.** | Entschieden: Zugriffstoken, nur lokal per CLI erzeugbar (siehe 1a). |
| 3 | **Betriebsmodell offen.** | Entschieden: lokal auf dem eigenen PC (siehe 1a). |
| 4 | **Modellwahl** (Chat, Tool-Calling, Embedding, STT, TTS) entscheidet über Machbarkeit; 16 GB VRAM werden von LLM + Whisper + Embedding geteilt. | Phase 0: Modell-Evaluation mit deutschen Prompts, Tool-Calls, Symfony-Code. |
| 5 | **Embedding-Dimension** wird in pgvector-Spalte festgeschrieben. | Embedding-Modell vor Phase 4 festlegen; Modellname je Chunk speichern (Re-Index möglich). |
| 6 | Datenmodell: `Embedding` als eigene Entität neben `DocumentChunk`; `Agent`/`Tool` als DB-Entitäten. | Vektor direkt an `DocumentChunk`. Agenten/Tools im Code registrieren, nur Konfiguration/Aktivierung in DB. |
| 7 | 6 Berechtigungsstufen sind für den Start überdimensioniert. | Start: `read` / `write_with_approval` / `auto` pro Tool; Stufenmodell bei Bedarf ausbauen. |
| 8 | Backup/Wiederherstellung offen. | DB-Dump + Config-Backup in Phase 1 (Compose), Restore-Test als Qualitätskriterium. |
| 9 | „arq oder Celery“, „LangGraph optional“. | arq (leichtgewichtig, async, Redis). LangGraph erst, wenn Pydantic AI nicht reicht. |
| 10 | MCP-Server, Issues/PRs, OCS API: ohne konkrete Abnahmekriterien. | MCP, OCS API → „später“. Issues/PRs über GitHub/Forgejo → Phase 5 (siehe 1a). |

### 1a. Getroffene Entscheidungen (08.12.2026)
| Thema | Entscheidung | Folge |
|---|---|---|
| Betriebsmodell | Nur lokaler Betrieb auf dem eigenen PC (GPU vorhanden). Netzwerkserver später, da dort keine GPU. | Alle Dienste binden an `127.0.0.1`. Browser-Mikrofon funktioniert auf `localhost` ohne HTTPS. Lokale Dateien direkt (read-only) zugreifbar. |
| Authentifizierung | Kein Login, sondern Zugriffstoken. Tokens werden ausschließlich lokal über die CLI erzeugt. | Keine User-Tabelle, kein Login-Formular, **kein API-Endpunkt zum Erzeugen von Tokens**. Jeder API-Aufruf braucht `Authorization: Bearer <token>`. Zusätzlich `localhost`-Bindung. Freigaben/Audit bleiben (schützen vor Fehlaktionen des Modells). |
| Externe Repositories | GitHub und (mehrere) Forgejo-Instanzen werden angebunden. | Neue Adapter `integrations/github/`, `integrations/forgejo/` in Phase 5; Zugänge siehe 1b. |
| Memory | Es gibt ein Langzeitgedächtnis, das der Benutzer strukturiert und kategorisiert einsehen kann. | Neue Phase 1b. |

### 1b. Zugänge zu externen Diensten
Alle Zugänge werden – wie die API-Tokens – nur lokal per CLI verwaltet, nie über die API oder das Frontend.

| Dienst | Instanzen | Zugangsdaten | Rechte (Start) | Genutzte Schnittstelle |
|---|---|---|---|---|
| Nextcloud | 1 | URL, Benutzer, **App-Passwort** (nicht Hauptpasswort) | Kalender/Aufgaben lesen+schreiben, Kontakte/Dateien lesen | CalDAV, CardDAV, WebDAV |
| GitHub | 1 (github.com, optional Enterprise-URL) | **Fine-grained Personal Access Token** | Lesen: Contents, Metadata, Issues, Pull Requests | REST API v3 (ggf. GraphQL) |
| Forgejo | mehrere (je eigene URL) | **Access Token** pro Instanz | Lesen: `read:repository`, `read:issue`, `read:user` | REST API `/api/v1` (Gitea-kompatibel) |

- Tabelle `Connection`: `id`, `type` (nextcloud/github/forgejo), `name`, `base_url`, `username`, `secret_encrypted`, `created_at`, `last_check_at`, `status`.
- Secrets verschlüsselt in der DB; Schlüssel liegt lokal in einer Datei außerhalb des Repos (Rechte `0600`), nicht in der DB.
- CLI: `hermann connection add nextcloud|github|forgejo --name … --url …` (Secret wird interaktiv abgefragt, nicht als Argument → landet nicht in der Shell-History), `list`, `test <name>`, `remove <name>`.
- Schreibrechte (Issues kommentieren, Issues anlegen) erst später und nur mit Freigabe.

### Risiken
- **Tool-Calling-Qualität lokaler Modelle** (Deutsch + Tools) – größtes fachliches Risiko → Phase 0.
- **VRAM-Konkurrenz** zwischen Chat-LLM, Whisper und Embeddings → Messungen in Phase 0/2.
- **CalDAV/CardDAV-Eigenheiten** (Recurrence, Zeitzonen, VTODO-Felder) → Tests gegen echte Nextcloud-Instanz.
- **Office-/PDF-Extraktion** (Scans, Tabellen) → Parser-Auswahl mit Beispieldokumenten.

---

## 2. Phasenplan

Reihenfolge gemäß idea.md, ergänzt um Phase 0 und vorgezogene Sicherheitsbausteine.
Jede Phase endet mit einem lauffähigen Stand und den zugeordneten Abnahmekriterien.

### Phase 0 – Klärung & Modell-Evaluation (ca. 1 Woche)
- [x] Kandidaten getestet: 6 Chatmodelle, 4 Embedding-Modelle, 4 Whisper-Größen, 3 Piper-Stimmen (`eval/`).
- [x] Eval-Skripte: `eval/llm_eval.py` (10 Tool-Fälle, 6 Text/Code), `eval/embedding_eval.py`, `eval/speech_eval.py`.
- [x] ADRs 0001–0005 in `docs/decisions/` (Betrieb/Token, Modelle, arq, Memory-Kategorien, Zugänge).
- [x] Modellwahl (ADR-0002) und Memory-Kategorien (ADR-0004) bestätigt.
- [ ] Optional: Whisper mit echten Mikrofonaufnahmen prüfen (`eval/audio/`).

Ergebnis-Kurzfassung (Details ADR-0002): Chat `gemma4:e4b` mit Thinking (10/10 Tools, ~2 s, 5 GB), große Jobs `qwen3.8:27b`, Embeddings `qwen3-embedding:0.6b` (1024 Dim.), STT `large-v3-turbo`, TTS Piper `thorsten-medium`. **Folge: Backend auf Python 3.12/3.13**, da faster-whisper Python 3.14 noch nicht unterstützt.

**Ergebnis:** Festgelegte Modelle und dokumentierte Grundsatzentscheidungen.

### Phase 1 – Technisches Fundament (ca. 2–3 Wochen)
- [x] Repo-Struktur nach idea.md §6 (`backend/`, `frontend/`, `infrastructure/`, `docs/`).
- [x] Backend: FastAPI, Pydantic Settings (`core/config.py`), (Logging-Konfiguration offen), `pyproject.toml`, pytest.
- [x] PostgreSQL + pgvector, SQLAlchemy + Alembic; Tabellen: Conversation, Message, AuditLog, Approval.
- [x] Orchestrator mit Pydantic AI über Ollamas OpenAI-Endpunkt (`app/agents/orchestrator.py`; eigener Ollama-Adapter nicht nötig). Modus think/fast über `reasoning_effort`.
- [x] **Tool Gateway**: Tool-Registry, serverseitige Parametervalidierung, Berechtigung pro Tool, Approval-Flow, Audit-Log.
- [x] API: `POST /chat` (SSE-Streaming), `GET /conversations`, `GET /conversations/{id}`.
- [x] Token-Zugriff:
  - Tabelle `ApiToken`: `id`, `name`, `token_hash` (SHA-256, Klartext wird nie gespeichert), `created_at`, `last_used_at`, `revoked_at`.
  - CLI (`hermann token create <name>` / `list` / `revoke <id>`), schreibt direkt in die DB; Klartext-Token wird nur einmal ausgegeben.
  - FastAPI-Dependency prüft Bearer-Token auf allen Routen (außer `/health`); Vergleich in konstanter Zeit; ungültig → 401.
  - Audit-Log vermerkt das verwendete Token.
  - Frontend: Token einmalig eingeben, im Browser speichern; bei 401 erneut abfragen. SSE mit `fetch`-Streaming statt `EventSource` (damit der Header mitgeht).
  - Test: Zugriff ohne/mit widerrufenem Token wird abgelehnt.
- [x] Frontend: Vue 3 + TS, Chat-View mit Streaming, Gesprächsliste, Freigabe-Dialog.
- [x] `infrastructure/compose.yaml`: postgres (pgvector) + redis, Ports nur auf `127.0.0.1`; `infrastructure/backup.sh` (pg_dump + Schlüsseldatei). Abweichung: Ollama und Backend laufen nativ (direkter GPU-Zugriff, kein GPU-Passthrough nötig).
- [ ] CI: Lint, Tests (lokal grün: `uv run pytest`, `ruff`, `pnpm build/test`; CI-Pipeline fehlt noch).

**Abnahme:** H-001, H-010 (technisch erzwungene Freigabe an einem Dummy-Schreib-Tool).

### Phase 1b – Memory (ca. 2 Wochen)
Langzeitgedächtnis: Hermann merkt sich Fakten, Vorlieben und Entscheidungen – der Benutzer sieht und pflegt alles.

- [x] Tabelle `Memory`: `id`, `category`, `title`, `content`, `tags`, `source` (Gesprächs-/Nachrichten-ID oder „manuell“), `created_at`, `updated_at`, `embedding`.
- [x] Feste Startkategorien (erweiterbar): Person, Projekt, Vorliebe, Fakt, Entscheidung, Termin/Routine, Sonstiges.
- [x] Tools für den Orchestrator: `memory_save`, `memory_update`, `memory_search`. Speichern geschieht automatisch, jeder Eintrag landet im Audit-Log.
- [x] Kontext: relevante Memories (semantische Suche) werden bei jeder Anfrage in den Prompt geladen.
- [x] API: `GET /memories` (Filter Kategorie, Tag, Suchtext), `POST`, `PATCH`, `DELETE /memories/{id}`, `GET /memories/categories`.
- [x] Frontend „Gedächtnis“: Ansicht gruppiert nach Kategorien, Filter und Suche, Detailansicht mit Quelle (Link ins Gespräch), Bearbeiten, Löschen, manuell anlegen.
- [x] Im Chat sichtbar machen, wenn Hermann etwas gespeichert hat („Gemerkt: …“).
- [x] Export als Markdown/JSON (Backup, Lesbarkeit).

**Abnahme (neu, technisch erfüllt; Browser-Test durch Benutzer offen):** H-011 – Memories werden nach Kategorien geordnet angezeigt, sind bearbeit- und löschbar, und Hermann nutzt sie erkennbar in Antworten.

### Phase 2 – Kommunikation und Sprache (ca. 2 Wochen)
- [x] `speech/`-Modul mit Adapter-Interface (STT, TTS).
- [x] faster-whisper (STT), Piper (TTS) als Implementierungen.
- [x] API: `POST /speech/transcribe`, `POST /speech/synthesize`.
- [x] Frontend: Mikrofon (Push-to-Talk zuerst), Anzeige erkannter Text, Umschalten Sprache/Tastatur, Abbruch der Wiedergabe.
- [x] Gemeinsamer Dialogkern: Sprache landet als normale Nachricht im selben Chat-Endpunkt.
- [x] VRAM-/Latenztest im Zusammenspiel mit dem Chatmodell (STT warm 0,2 s, TTS 0,1 s; `docs/development/speech.md`).
- [ ] Test im Browser mit echtem Mikrofon (manuell durch Benutzer).

**Abnahme:** H-002, H-003.

### Phase 3 – Nextcloud-Anbindung (ca. 3 Wochen)
- [x] `Connection`-Tabelle, Verschlüsselung und CLI `hermann connection …` (siehe 1b) – wird von Phase 5 wiederverwendet.
- [x] `integrations/nextcloud/`: CalDAV (Kalender + VTODO), CardDAV, WebDAV; Zugang über `Connection`.
- [x] Personal Agent mit Tools: Termine lesen/anlegen, Aufgaben lesen/anlegen/ändern, Kontakte lesen.
- [x] Schreibende Tools laufen über Approval.
- [x] API: `GET/POST /tasks`; Tages-/Wochenübersicht als Agent-Funktion.
- [x] Integrationstests gegen Nextcloud-Testinstanz (Container).

**Abnahme:** H-004, H-005, H-006 – technisch erfüllt gegen Testinstanz; Test mit echter Nextcloud durch Benutzer offen. Offen: Frontend-Ansicht Aufgaben/Übersicht, wiederkehrende Termine testen, Kontaktsuche cachen.

### Phase 4 – Wissensassistent (ca. 3–4 Wochen)
- [x] DataSource-Registrierung (lokales Verzeichnis read-only, WebDAV-Ordner); API `GET/POST /sources`.
- [x] Änderungserkennung (Pfad + mtime + Hash).
- [x] Parser: PDF, Markdown, Text, Office (Bibliothek in Phase 0/4 anhand Beispieldokumenten wählen).
- [x] Chunking, Embeddings, Speicherung in `DocumentChunk` (mit Vektor + Modellname).
- [x] Hybride Suche (pgvector + Postgres-Volltext); API `POST /knowledge/search`.
- [x] Knowledge Agent: Antworten mit Quellen/Fundstellen; Frontend zeigt Quellen klickbar.
- [x] Indexierung als Hintergrundjob (arq).

**Abnahme:** H-007 – technisch erfüllt (Eval hit@3 9/10, siehe docs/development/knowledge.md); Browser-Test durch Benutzer offen. Offen: OCR für Scans.

### Phase 5 – Coding Assistant (ca. 3–4 Wochen)
- [x] Project-Registrierung; API `GET /projects`, `GET /projects/{id}/status`. Ein Projekt verweist auf ein lokales Repo und/oder ein Remote-Repo (`Connection` + `owner/repo`).
- [x] Git-Analyse (Branches, Commits, uncommitted Changes, letzte Aktivität) – ausschließlich lesend.
- [x] Gemeinsames Interface `RepoHost` (Repos auflisten, Issues, Pull Requests, Releases, CI-Status) mit zwei Implementierungen:
  - `integrations/github/` – GitHub REST API.
  - `integrations/forgejo/` – Forgejo REST API, mehrere Instanzen.
- [x] Remote-Repos ohne lokale Kopie: Analyse über API bzw. `git clone --mirror` in einen Hermann-Cache (read-only).
- [x] Rate-Limits beachten (GitHub), Ergebnisse cachen; Abgleich als Hintergrundjob.
- [x] Offene Issues/PRs fließen in Projektstatus und „Welche Aufgaben sind noch offen?“ ein.
- [x] Analyzer: `composer.json/lock`, `pyproject.toml`; Symfony (Bundles, Services-Config), Contao (DCA).
- [x] Veraltete Abhängigkeiten (`composer outdated` / PyPI-Abgleich) in kontrollierter Ausführung, keine freie Shell.
- [x] ProjectSnapshot speichern → Verlauf, „lange nicht verändert“.
- [x] Docs/ADRs der Projekte in den Wissensindex aufnehmen (Wiederverwendung Phase 4).
- [x] Coding Agent: Projektstatus, Empfehlungen für nächste Schritte.

**Abnahme:** H-008 – technisch erfüllt (Smoke-Test an hermann-ai selbst, Forgejo-Testinstanz); GitHub nur gegen nachgebildete API getestet (echter Test braucht Fine-grained Token). Offen: npm/package.json-Abhängigkeiten, bewusste Versions-Pins (z. B. `av<16`) dem Agenten erklären.

### Phase 6 – Automatisierung (ca. 2–3 Wochen)
- [x] arq-Worker mit Cron-Jobs; Workflow-Entität (aktiv/inaktiv, Zeitplan, Log).
- [x] Workflows: tägliche Kalenderübersicht, wöchentlicher Projektbericht, Git-Überwachung, neue Dokumente, veraltete Abhängigkeiten.
- [x] Benachrichtigungen (zunächst in der Weboberfläche; optional Nextcloud-Notification/E-Mail).
- [x] Automation Agent; API `GET /workflows`; UI zum Aktivieren/Deaktivieren und für Ausführungshistorie.
- [x] Automatische Aktionen nur innerhalb freigegebener Grenzen (Tool-Berechtigung `auto`).

**Abnahme:** H-009 – erfüllt (Smoke-Test 09.12.2026: Zeitplan-Tick, git_watch, outdated_dependencies, weekly_project_report mit gemma4). Nicht live getestet: tasks_from_conversations und daily_agenda gegen echte Nextcloud (nur gemockt). Benachrichtigung per Nextcloud/E-Mail: nachgezogen (ADR-0010).

### Später (nicht im MVP)
- [x] **Container-Betrieb, Stufe 1 (erledigt 08.12.2026):** `compose.yaml` (Postgres, Redis, Backend, Worker, Frontend/nginx), Images auf GHCR per GitHub Actions (`.github/workflows/ci.yml`: Tests bei Push/PR, Images bei main/Tags), Ollama auf dem Host, Sprache im Backend-Container auf CPU (ohne CUDA-Wheels). Verbindungen in der Weboberfläche (Einstellungen). Offen: Stufe 2 = Sprachdienst `hermann-speech` auf dem Host (siehe unten).
- [x] **Container-Betrieb, Stufe 2 (erledigt 09.12.2026, ADR-0009):** Sprachdienst `hermann-speech` (`uv run hermann-speech`, Standard 127.0.0.1:8001, Geheimnis `HERMANN_SPEECH_TOKEN` per Header, Pflicht bei Nicht-Loopback) läuft nativ auf dem Host mit GPU; Backend leitet `/speech/*` weiter, wenn `HERMANN_SPEECH_URL` gesetzt ist (nicht erreichbar → 503), sonst In-Process wie bisher. Compose/`.env.example` optional, Image unverändert. Doku inkl. systemd-User-Unit: `docs/development/speech.md`.
- **Komplettbetrieb in Docker/Podman** (Benutzerwunsch 08.12.2026): Images für Backend (API + `hermann-worker`, CUDA-Basis wegen Whisper) und Frontend (statischer Build hinter Caddy/nginx, `/api` → Backend); Ollama bleibt auf dem Host (Benutzerentscheidung 08.12.2026); Backend erreicht es über `HERMANN_OLLAMA_URL=http://host.containers.internal:11434` (Docker: `host.docker.internal` + `extra_hosts: host-gateway`), dafür muss Ollama auf der Bridge-Schnittstelle lauschen (`OLLAMA_HOST`), nicht nur 127.0.0.1. Compose-Datei mit Postgres, Redis, Backend, Worker, Frontend. Sprachdienst (Whisper STT + Piper TTS) läuft ebenfalls auf dem Host (Benutzerentscheidung 08.12.2026) → kein GPU-Zugriff in Containern nötig. Dafür wird die Sprachverarbeitung aus dem Backend in einen eigenen kleinen Dienst ausgelagert (`hermann-speech`, gleiche Routen wie `/speech/*`, nur lokal erreichbar), das Backend leitet per `HERMANN_SPEECH_URL` weiter; ohne gesetzte URL bleibt der bisherige In-Process-Betrieb. Zu beachten: Volumes für `data_dir` (inkl. `secret.key`), Modelle (Ollama, Whisper, Piper), Wissensquellen als read-only-Mounts (Pfade im Container ≠ Host-Pfade, bei Umzug Quellen neu registrieren), Migrationen beim Start, Token-CLI per `docker compose exec`. Erst nach Phase 4 sinnvoll, weil dann alle Prozesse feststehen.
  - **Geändert 16.12.2026 (Benutzerwunsch: keine Ports nach außen, interne Netze):** Ollama läuft jetzt als Container mit GPU (CDI) ohne Port, Backend nutzt `http://ollama:11434`; Host-Modelle optional per `HERMANN_OLLAMA_MODELS=/var/lib/ollama`. Host-Ollama nur noch für `./dev.sh`, auf `127.0.0.1` gebunden.
- [x] **MCP-Client und MCP-Server (erledigt 11.12.2026, ADR-0012):** Externe MCP-Server (stdio oder Streamable HTTP, Geheimnisse verschlüsselt) in den Einstellungen; ihre Werkzeuge laufen als `mcp_<server>_<werkzeug>` über das Tool Gateway – standardmäßig mit Freigabe, ohne nur per Freischaltliste, immer im Audit-Log; Zeitlimit, Ausgabelimit, kaputte Server werden übersprungen. Hermann selbst als MCP-Server: `uv run hermann-mcp` (stdio) und `/mcp` (API-Token) mit lesenden Tools, schreibende nur als Freigabe. Doku: `docs/development/mcp.md`. Offen: MCP-Werkzeuge in Workflows.
- [x] **Schreibzugriff auf GitHub/Forgejo (erledigt 09.12.2026):** Issues anlegen und Issues/PRs kommentieren, nur mit Freigabe (Tools `create_repo_issue`, `comment_repo_issue`, ADR-0011). Offen: weitere Hosts (GitLab).
- [x] **Benachrichtigungen per E-Mail/Nextcloud (erledigt 09.12.2026, ADR-0010):** Kanäle in den Einstellungen (SMTP mit STARTTLS/SSL; Nextcloud als Talk-Nachricht oder – nur mit Administrator-Konto – als Nextcloud-Benachrichtigung), Mindest-Stufe, Testnachricht; Zustellung als eigener Worker-Job, Fehler an der Benachrichtigung. Doku: `docs/development/notifications.md`.
- [x] **Spracheingabe nach Smusso (erledigt 11.12.2026, ADR-0013):** STT standardmäßig Parakeet TDT 0.6B v3 über onnx-asr (INT8, CPU, ~0,3–0,5 s für 5 s Audio; `HERMANN_STT_ENGINE=whisper` für faster-whisper), danach Nachbearbeitung per Ollama (Modi Bereinigt/Roh/Stichpunkte/E-Mail, Prompts aus Smusso, LLM-Fehler → Rohtext), `POST /speech/process` zum Neu-Bearbeiten, Modus in den Spracheinstellungen, Rohtranskript im Chat aufklappbar. Doku: `docs/development/speech.md`.
- Wake-Word / dauerhaft aktives Mikrofon.
- Mehrbenutzer, feines Rollenmodell (6 Stufen), OCS API.
- Betrieb auf einem Netzwerkserver (dann Anmeldung + HTTPS nötig). Option: Server ohne GPU nutzt Ollama auf dem PC über das Netzwerk.
- Memory: Vorschlagsmodus (Hermann fragt vor dem Speichern), Verknüpfungen zwischen Memories.
- LangGraph für komplexe Mehrschritt-Workflows.

---

## 2b. Abgleich mit `DefinitionOfDone.md` (11.12.2026)

Ziel zuerst: **funktionierende Alpha** = Phasen 1–6 + „Später“-Punkte, gemeinsam im Browser durchgetestet und
korrigiert (keine Versionen/Releases bis dahin). Die P0-Kriterien des Katalogs sind danach das Ziel für die
erste produktive Version.

Stand der P0-Kriterien (✓ erfüllt, ◐ teilweise, ✗ fehlt):

| ID | Kriterium | Stand |
|----|-----------|-------|
| A1 | Inbox-Triage | ✗ kein IMAP |
| A2 | Antwortentwurf in Entwürfe, nie senden | ✗ kein IMAP |
| A4 | Aufgaben aus E-Mails | ✗ (gibt es für Gespräche: Workflow „Aufgaben aus Gesprächen“) |
| A7 | Senden nur mit Freigabe | ◐ Freigabe-Mechanik vorhanden (Tool-Gateway), Mail-Versand fehlt |
| B1 | Datei finden | ◐ Suche in indexierten Dokumenten (`knowledge_search`), keine Live-Suche nach Name/Pfad in Nextcloud |
| B3 | Kalender-Kollisionen proaktiv | ✗ Termine lesen/anlegen ja, keine Kollisionsprüfung |
| B7 | Freigabelinks sicher setzen | ✗ kein Teilen |
| C1 | PR-Bewertung (Diff, Stil, Sicherheit, Breaking Changes) | ✗ PRs werden nur gelistet |
| C5 | CI-Fehlerdiagnose aus Logs | ◐ roter CI-Status erkannt, Logs werden nicht gelesen |
| C7 | Secrets im Diff markieren, nie ausgeben | ✗ |
| D1 | Daily-Briefing (Mails, Termine, PRs/Issues) | ◐ „Tägliche Kalenderübersicht“ + „Git-Überwachung“ getrennt, Mails fehlen |
| D5 | Rechtliches/Personal → eskalieren | ◐ alle Schreibaktionen brauchen Freigabe; keine inhaltliche Erkennung |
| E1 | Nur lokal verarbeitet | ✓ Ollama lokal; Datenschutz-Dokument fehlt |
| E2 | Audit-Trail für den User nachprüfbar | ◐ Audit-Log in der DB, keine Ansicht |
| E3 | Latenz ≤ 5 s / ≤ 60 s mit Fortschritt | ? nicht systematisch gemessen |
| E4 | Klare Meldung bei Ausfall | ◐ deutsche Fehlermeldungen, Retry nur teilweise |
| E5 | „nicht gefunden“ statt Erfindung | ? Prompt-Regeln, nicht systematisch geprüft |
| E6 | Rechte/Autonomie pro System | ◐ Verbindungen + Tool-Berechtigungen (Freigabe/automatisch), Stufe „nur lesen“ pro System fehlt |

Neue Phasen nach der Alpha (Reihenfolge nach Nutzen, Vorschlag des Katalogs):

- **Phase 7 – E-Mail (IMAP/SMTP):** Verbindungstyp IMAP; lesen/suchen; Triage-Workflow (sofort/wichtig/wartend/FYI/Spam);
  Aufgaben- und Terminvorschläge aus Mails; Antwortentwürfe per IMAP APPEND in „Entwürfe“ (Freigabe); Senden nur mit
  Freigabe; Thread-Zusammenfassung. → A1–A5, A7
- **Phase 8 – Code-Review & CI:** PR-Diff holen und bewerten (Stil, Sicherheit, Breaking Changes), CI-Logs holen und
  Ursache benennen, Secret-Scanner (Muster wie gitleaks) für Diffs und als Ausgabefilter. → C1, C2, C5, C7
- **Phase 9 – Nextcloud & Briefing:** Live-Dateisuche (WebDAV SEARCH), Kalender-Kollisionen mit Alternativen, Teilen
  mit sicheren Voreinstellungen (nie öffentlich ohne ausdrückliche Angabe), Daily-Briefing aus Mails + Terminen + PRs. → B1, B3, B7, D1
- **Phase 10 – Vertrauen:** Audit-Ansicht in der Weboberfläche, Autonomie pro System (lesen/vorschlagen/automatisch),
  Eskalation bei rechtlichen/personellen Themen, Eval-Set für Halluzinationen und Latenzmessung, Datenschutz-Dokument. → D5, E1–E6

P1/P2-Punkte (A3, A5, A6, B2, B4–B6, C3, C4, C6, D2–D4) werden in diesen Phasen mitgenommen, wo sie billig sind.

---

## 3. Querschnittsthemen (laufend)
- Tests: Unit-Tests pro Adapter, Integrationstests mit Containern (Postgres, Nextcloud), Eval-Set für Agentenantworten.
- Dokumentation: ADR pro Entscheidung, OpenAPI automatisch durch FastAPI.
- Sicherheit: Secrets nie im Repo, read-only Mounts für Datenquellen, Audit für jeden Tool-Aufruf.
- Backup: regelmäßiger DB-Dump; Index ist aus Quellen rekonstruierbar, **Memory und Gesprächsverlauf nicht** – diese müssen gesichert werden.

## 4. Grobzeitplan
| Phase | Dauer (Schätzung, 1 Entwickler) | Kumuliert |
|---|---|---|
| 0 | 1 Woche | 1 |
| 1 | 2–3 Wochen | 4 |
| 1b | 2 Wochen | 6 |
| 2 | 2 Wochen | 8 |
| 3 | 3 Wochen | 11 |
| 4 | 3–4 Wochen | 15 |
| 5 | 3–4 Wochen | 19 |
| 6 | 2–3 Wochen | 22 |

## 5. Sofort anstehende Entscheidungen
1. Chat- und Embedding-Modell (nach Eval in Phase 0).
2. Memory-Kategorien bestätigen/anpassen.
3. Testinstanz für Nextcloud (eigener Container oder Staging-Account).
4. Liste der Forgejo-Instanzen und welche GitHub-/Forgejo-Repos zuerst angebunden werden.

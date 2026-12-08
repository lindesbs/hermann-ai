# Vertrag Phase 4 – Wissensassistent

Grundlage: ADR-0006. Alle Routen unter `/api/v1`, Token-Auth, deutsche Fehlermeldungen (`{"detail": "…"}`).

## Datenmodell
- `DataSource`: id, name, kind (`local|webdav`), path, connection (Name, nur webdav), include (Glob-Liste, leer = alle unterstützten), exclude (Glob-Liste, zusätzlich zu Standard-Ausschlüssen), enabled, status (`idle|queued|indexing|error`), last_indexed_at, last_error, created_at.
- `Document`: id, source_id, path (relativ zur Quelle), title, content_type, size, mtime, sha256, chunk_count, error (z. B. „Kein Text gefunden“), indexed_at.
- `DocumentChunk`: id, document_id, ord, text, heading (Pfad „Kapitel › Abschnitt“), page (nullable), embedding vector(1024), embedding_model, tsv (german).

## API
| Methode | Route | Funktion |
|---|---|---|
| GET | `/sources` | Liste; je Quelle zusätzlich `document_count`, `chunk_count`, `error_count` |
| POST | `/sources` | `{name, kind, path, connection?, include?, exclude?}` → 201, Indexierung wird eingereiht (`status: queued`). Lokaler Pfad muss absolut, existierend, lesbares Verzeichnis sein, sonst 422; webdav ohne vorhandene Connection → 422 |
| GET | `/sources/{id}` | Einzelne Quelle, 404 |
| PATCH | `/sources/{id}` | `{name?, include?, exclude?, enabled?}` |
| DELETE | `/sources/{id}` | 204, entfernt Index (nie Originaldateien) |
| POST | `/sources/{id}/reindex` | 202 `{status: "queued"}`; `?full=true` erzwingt Neuaufbau |
| GET | `/sources/{id}/documents?q=&errors=true` | Dokumentliste (Pfad, Titel, Größe, chunk_count, error, indexed_at) |
| POST | `/knowledge/search` | `{query, source_ids?, limit=10}` → `[{chunk_id, document_id, source_id, source_name, path, title, heading, page, snippet, score}]`, score 0–1 absteigend |
| GET | `/documents/{id}` | Metadaten |
| GET | `/documents/{id}/file` | Originaldatei (lokal oder über WebDAV geladen) mit passendem Content-Type, `Content-Disposition: inline`; nur Dateien, die im Index stehen |

## Chat
- Tool `knowledge_search(query, source?: str)` (lesend, ohne Freigabe). Ergebnis an das Modell nummeriert `[1] Titel – Abschnitt (S. 3): Text…`.
- Neues SSE-Event `sources` `{"items": [{"n": 1, "document_id", "title", "path", "heading", "page", "source_name"}]}` direkt nach dem Tool-Ergebnis. Nummern sind innerhalb einer Antwort fortlaufend (mehrere Suchen → 1..k, k+1..).
- Hermann zitiert mit `[n]`; ohne Treffer sagt er das, statt zu raten.
- Gespeicherte Nachrichten: Quellen werden in den Metadaten der Assistenten-Nachricht gespeichert und von `GET /conversations/{id}` je Nachricht als `sources` (Liste wie oben, sonst `[]`) zurückgegeben, damit Quellen auch nach dem Neuladen sichtbar sind.

## Hintergrund
- arq-Worker: `uv run arq app.worker.WorkerSettings` (Skript `hermann-worker`). Job `index_source(source_id, full=False)`; je Quelle höchstens ein Lauf gleichzeitig. Fortschritt in `DataSource.status`.
- CLI zusätzlich: `hermann source index <name|id> [--full]` läuft synchron ohne Redis (für Tests/Fehlersuche).

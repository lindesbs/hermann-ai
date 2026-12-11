# API-Vertrag Phase 1 + 2

Verbindlich für Backend und Frontend. Basis: `http://127.0.0.1:8000/api/v1`.
Alle Routen außer `/health` verlangen `Authorization: Bearer <token>` → sonst `401 {"detail": "..."}`.
IDs sind UUID-Strings, Zeiten ISO-8601 (UTC).

## Health
`GET /health` → `200 {"status": "ok"}`

## Chat (SSE über fetch)
`POST /chat`
```json
{"conversation_id": "uuid|null", "message": "Text", "mode": "think|fast", "source": "text|voice"}
```
- `conversation_id` null → neues Gespräch. `mode` default `think` (gemma4 mit Thinking), `fast` ohne Thinking.
- `source` nur informativ (wird an der Nachricht gespeichert).

Antwort: `text/event-stream`. Jedes Event: `event: <typ>\ndata: <json>\n\n`

| event | data | Bedeutung |
|---|---|---|
| `conversation` | `{"id": "uuid", "title": "..."}` | immer zuerst |
| `token` | `{"text": "..."}` | Textstück der Antwort |
| `tool_call` | `{"name": "...", "args": {...}}` | Tool wird ausgeführt (nur lesende/freie Tools) |
| `approval_required` | `{"approval_id": "uuid", "tool": "...", "args": {...}, "summary": "Lesbarer Satz"}` | Schreibendes Tool wartet auf Freigabe |
| `done` | `{"message_id": "uuid"}` | Antwort fertig gespeichert |
| `error` | `{"detail": "..."}` | Fehler, Stream endet |

## Gespräche
- `GET /conversations` → `[{"id", "title", "created_at", "updated_at"}]` (neueste zuerst)
- `GET /conversations/{id}` → `{"id", "title", "created_at", "updated_at", "messages": [{"id", "role": "user|assistant|tool", "content", "source", "created_at"}]}`; 404 wenn unbekannt
- `DELETE /conversations/{id}` → `204`

## Freigaben (H-010)
- `GET /approvals?status=pending` → `[{"id", "conversation_id", "tool", "args", "summary", "status": "pending|approved|rejected|executed|failed", "created_at"}]`
- `POST /approvals/{id}/approve` → führt das Tool **serverseitig** aus → `{"id", "status": "executed|failed", "result": "..."}`; Ergebnis wird als `tool`-Nachricht im Gespräch gespeichert.
- `POST /approvals/{id}/reject` → `{"id", "status": "rejected"}`
- Erneutes approve/reject einer nicht-pending Freigabe → `409`.

## Sprache (Phase 2)
- `POST /speech/transcribe` – `multipart/form-data`, Feld `file` (webm/opus aus MediaRecorder, wav, mp3, ogg).
  Optional Feld `language` (default `de`). → `{"text": "...", "language": "de", "duration": 3.2}`. Leere Aufnahme → `{"text": ""}`.
  Seit ADR-0013 zusätzlich Feld `mode` (`clean` Standard, `raw`, `structured`, `email`) und in der Antwort
  `raw` (Rohtranskript), `mode`, `timings` (`asr_ms`, `llm_ms`, `total_ms`), bei LLM-Fehler `warning` (`text` = Rohtext).
- `POST /speech/process` – `{"raw": "...", "mode": "clean"}` → gleiche Felder ohne `language`/`duration`.
- `POST /speech/synthesize` – `{"text": "...", "voice": "optional"}` → `audio/wav` (Bytes). Leerer Text → 422.
- `GET /speech/voices` → `[{"id": "de_DE-thorsten-medium", "default": true}, ...]`

## Frontend-Verhalten (Phase 2)
- Push-to-Talk-Button (gedrückt halten oder Klick start/stop) → MediaRecorder → `/speech/transcribe` → erkannter Text
  wird im Eingabefeld angezeigt und automatisch gesendet (`source: "voice"`).
- Antwort auf Spracheingabe wird nach `done` per `/speech/synthesize` vorgelesen (abschaltbar).
- Stop-Button bricht Wiedergabe sofort ab; neue Spracheingabe bricht laufende Wiedergabe ebenfalls ab.

## Präzisierungen nach Umsetzung (08.12.2026)
- Der Chat-Stream endet nach `approval_required` normal mit `done`; das Modell sagt, dass die Aktion zur Freigabe liegt.
  Nach Freigabe wird das Ergebnis als `tool`-Nachricht gespeichert; Hermann antwortet erst bei der nächsten Nachricht darauf.
- Die Freigabe existiert in der DB, bevor `approval_required` gesendet wird. Status `approved` wird derzeit nicht verwendet
  (approve führt sofort aus → `executed|failed`).
- Unbekannte `conversation_id` bei `POST /chat` → `404` vor Stream-Beginn. `DELETE` unbekannter Gespräche → `404`.
- `GET /approvals` ohne `status` → alle, neueste zuerst.
- `/speech/transcribe`: leere Aufnahme → `{"text": "", "language", "duration"}`; nicht dekodierbar → `422`; > 25 MB → `413`.
  `/speech/synthesize`: unbekannte Stimme → `404`.
- Bei `error` nach bereits gestreamtem Text wird der Teiltext nicht garantiert gespeichert.

---

# API-Vertrag Phase 1b – Memory

Kategorien (ADR-0004, fest, Reihenfolge = Anzeige): `Person`, `Projekt`, `Vorliebe`, `Fakt`, `Entscheidung`, `Termin/Routine`, `Sonstiges`.

Memory-Objekt:
```json
{"id": "uuid", "category": "Vorliebe", "title": "Kaffee", "content": "Trinkt Kaffee immer schwarz.",
 "tags": ["essen"], "source": "conversation|manual", "conversation_id": "uuid|null",
 "created_at": "...", "updated_at": "..."}
```

| Methode | Route | Funktion |
|---|---|---|
| GET | `/memories?category=&tag=&q=` | Liste. Ohne `q`: neueste zuerst. Mit `q`: nach Relevanz (semantisch + Textsuche), Feld `score` (0–1) zusätzlich |
| GET | `/memories/categories` | `[{"id": "Person", "count": 3}, …]` alle 7 Kategorien, auch mit count 0 |
| GET | `/memories/{id}` | Einzelnes Memory, 404 |
| POST | `/memories` | `{category, title, content, tags?}` → `201` Memory (`source: "manual"`); unbekannte Kategorie → 422 |
| PATCH | `/memories/{id}` | Teil-Update `{category?, title?, content?, tags?}` → Memory |
| DELETE | `/memories/{id}` | `204` |
| GET | `/memories/export?format=md|json` | Download (`text/markdown` gruppiert nach Kategorie, bzw. JSON-Liste) |

Chat-SSE: neues Event `memory_saved` `{"id", "category", "title", "action": "created|updated"}`, wenn Hermann im Gespräch etwas speichert/ändert.

Verhalten:
- Hermann speichert selbstständig (Tools `memory_save`, `memory_update`, `memory_search`, keine Freigabe nötig), jeder Vorgang im Audit-Log.
- Vor jeder Chat-Antwort werden die relevantesten Memories (semantisch) in den Kontext geladen.
- Sehr ähnliches vorhandenes Memory → aktualisieren statt Duplikat anlegen.

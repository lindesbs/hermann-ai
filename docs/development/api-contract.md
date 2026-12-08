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

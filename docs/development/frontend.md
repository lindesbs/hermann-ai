# Frontend (Vue 3 + TypeScript + Vite)

Ordner `frontend/`. Abhängigkeiten: `vue`, `vue-router`, `markdown-it` (HTML deaktiviert → kein XSS aus Modellantworten).
Kein Pinia, keine UI-Bibliothek; geteilter Zustand liegt in `src/stores/auth.ts` und den Composables.

## Starten

```bash
cd frontend
pnpm install
pnpm dev        # http://127.0.0.1:5173, /api wird an http://127.0.0.1:8000 weitergeleitet
pnpm build      # vue-tsc Typprüfung + Produktionsbuild nach dist/
pnpm test       # vitest (SSE-Parser, streamChat mit fetch-Mock, Markdown-Strip, Memory-Client/-Helfer, memory_saved im Chat)
```

Beim ersten Aufruf (und bei jedem 401) fragt ein Dialog nach dem API-Token.
Token erzeugen: `uv run hermann token create <name>` im Ordner `backend`. Das Token liegt in `localStorage`
(`hermann.token`) und kann über *Einstellungen → Token vergessen* entfernt werden.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `src/services/api.ts` | Typen + Client für alle Routen aus `api-contract.md` (Bearer-Header, 401 → Token-Dialog) |
| `src/services/sse.ts` | `SseParser` (inkrementell, chunk-sicher) und `streamChat()` (POST `/chat` per fetch, Abbruch über `AbortSignal`) |
| `src/services/memory.ts` | Reine Helfer fürs Gedächtnis: Gruppierung/Sortierung nach Kategorie, Tags parsen, Validierung (deutsch), Datum de-DE |
| `src/services/markdown.ts` | Markdown-Rendering und `stripMarkdown()` für die Sprachausgabe |
| `src/stores/auth.ts` | Token-Zustand |
| `src/composables/useChat.ts` | Gespräche, Streaming, Tool-Hinweise, Freigaben (H-010), Modus think/fast |
| `src/composables/useVoice.ts` | MediaRecorder → `/speech/transcribe`, `/speech/synthesize` → Wiedergabe, Stopp, Einstellungen |
| `src/views/ChatView.vue` | Chat-Ansicht (Route `/` und `/c/:id`) |
| `src/views/MemoryView.vue` | Gedächtnis (Route `/gedaechtnis`, Detail `/gedaechtnis/:id`) |
| `src/components/` | Gesprächsliste, Nachricht, Freigabekarte, Mikrofon-Button, Token-Dialog, Spracheinstellungen, Memory-Karte, Memory-Dialog |

## Sprache

- Mikrofon-Button: **gedrückt halten** = Push-to-Talk; **kurz tippen** bzw. Enter/Leertaste = Aufnahme an/aus.
- Erkannter Text erscheint im Eingabefeld und wird mit `source: "voice"` gesendet.
- Nach `done` wird die Antwort vorgelesen, wenn *Antworten vorlesen* aktiv ist (`localStorage` `hermann.tts`, Stimme in `hermann.voice`).
- „Vorlesen stoppen“ und jede neue Aufnahme brechen die Wiedergabe sofort ab.
- Mikrofon funktioniert ohne HTTPS nur auf `localhost`/`127.0.0.1`.

## Gedächtnis (Phase 1b)

- Navigation oben: *Chat* / *Gedächtnis*. Ohne Suche werden Memories nach Kategorie gruppiert
  (feste Reihenfolge aus `api-contract.md`, unbekannte Kategorien alphabetisch dahinter), leere Kategorien als „Noch leer: …“.
- Filter: Kategorie-Chips mit Zählern aus `/memories/categories`, Klick auf einen Tag filtert nach Tag (erneuter Klick / ✕ hebt auf).
  Beides wird serverseitig gefiltert (`category`, `tag`).
- Suche (300 ms entprellt, Parameter `q`): **flache Trefferliste in Relevanzreihenfolge** mit Score in % und Kategorie je Karte –
  eine Gruppierung würde das Ranking zerstören. Kategorie-/Tag-Filter gelten zusätzlich.
- Anlegen/Bearbeiten im Dialog (Kategorie, Titel, Inhalt, Tags kommagetrennt), Löschen mit Bestätigung, Export Markdown/JSON als Download.
- Quelle: „aus Gespräch“ verlinkt auf `/c/:conversation_id`, sonst „manuell“.
- Chat: SSE-Event `memory_saved` erzeugt einen kleinen Hinweis „Gemerkt: …“ / „Aktualisiert: …“ mit Link auf `/gedaechtnis/:id`
  (Detailkarte oben in der Gedächtnis-Ansicht). Der Hinweis ist nur live sichtbar; beim erneuten Öffnen eines Gesprächs
  kommt er nicht aus der Historie.

# Frontend (Vue 3 + TypeScript + Vite)

Ordner `frontend/`. Abhängigkeiten: `vue`, `vue-router`, `markdown-it` (HTML deaktiviert → kein XSS aus Modellantworten).
Kein Pinia, keine UI-Bibliothek; geteilter Zustand liegt in `src/stores/auth.ts` und den Composables.

## Starten

```bash
cd frontend
pnpm install
pnpm dev        # http://127.0.0.1:5173, /api wird an http://127.0.0.1:8000 weitergeleitet
pnpm build      # vue-tsc Typprüfung + Produktionsbuild nach dist/
pnpm test       # vitest (SSE-Parser, streamChat mit fetch-Mock, Markdown-Strip)
```

Beim ersten Aufruf (und bei jedem 401) fragt ein Dialog nach dem API-Token.
Token erzeugen: `uv run hermann token create <name>` im Ordner `backend`. Das Token liegt in `localStorage`
(`hermann.token`) und kann über *Einstellungen → Token vergessen* entfernt werden.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `src/services/api.ts` | Typen + Client für alle Routen aus `api-contract.md` (Bearer-Header, 401 → Token-Dialog) |
| `src/services/sse.ts` | `SseParser` (inkrementell, chunk-sicher) und `streamChat()` (POST `/chat` per fetch, Abbruch über `AbortSignal`) |
| `src/services/markdown.ts` | Markdown-Rendering und `stripMarkdown()` für die Sprachausgabe |
| `src/stores/auth.ts` | Token-Zustand |
| `src/composables/useChat.ts` | Gespräche, Streaming, Tool-Hinweise, Freigaben (H-010), Modus think/fast |
| `src/composables/useVoice.ts` | MediaRecorder → `/speech/transcribe`, `/speech/synthesize` → Wiedergabe, Stopp, Einstellungen |
| `src/views/ChatView.vue` | Chat-Ansicht (Route `/` und `/c/:id`) |
| `src/components/` | Gesprächsliste, Nachricht, Freigabekarte, Mikrofon-Button, Token-Dialog, Spracheinstellungen |

## Sprache

- Mikrofon-Button: **gedrückt halten** = Push-to-Talk; **kurz tippen** bzw. Enter/Leertaste = Aufnahme an/aus.
- Erkannter Text erscheint im Eingabefeld und wird mit `source: "voice"` gesendet.
- Nach `done` wird die Antwort vorgelesen, wenn *Antworten vorlesen* aktiv ist (`localStorage` `hermann.tts`, Stimme in `hermann.voice`).
- „Vorlesen stoppen“ und jede neue Aufnahme brechen die Wiedergabe sofort ab.
- Mikrofon funktioniert ohne HTTPS nur auf `localhost`/`127.0.0.1`.

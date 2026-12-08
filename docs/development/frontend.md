# Frontend (Vue 3 + TypeScript + Vite)

Ordner `frontend/`. Abhängigkeiten: `vue`, `vue-router`, `markdown-it` (HTML deaktiviert → kein XSS aus Modellantworten).
Kein Pinia, keine UI-Bibliothek; geteilter Zustand liegt in `src/stores/auth.ts` und den Composables.

## Starten

```bash
cd frontend
pnpm install
pnpm dev        # http://127.0.0.1:5173, /api wird an http://127.0.0.1:8000 weitergeleitet
pnpm build      # vue-tsc Typprüfung + Produktionsbuild nach dist/
pnpm test       # vitest (SSE-Parser, streamChat mit fetch-Mock, Markdown-Strip, Memory-Client/-Helfer, memory_saved im Chat, Wissen-Client/-Helfer, Zitat-Links, sources im Chat)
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
| `src/services/knowledge.ts` | Helfer fürs Wissen: Status-Labels, Polling-Entscheidung, Globs parsen, Quellen-Label/-Zusammenführung, Validierung, `openDocument()` |
| `src/services/markdown.ts` | Markdown-Rendering (optional mit klickbaren `[n]`-Zitaten) und `stripMarkdown()` für die Sprachausgabe |
| `src/stores/auth.ts` | Token-Zustand |
| `src/composables/useChat.ts` | Gespräche, Streaming, Tool-Hinweise, Freigaben (H-010), Modus think/fast |
| `src/composables/useVoice.ts` | MediaRecorder → `/speech/transcribe`, `/speech/synthesize` → Wiedergabe, Stopp, Einstellungen |
| `src/views/ChatView.vue` | Chat-Ansicht (Route `/` und `/c/:id`) |
| `src/views/MemoryView.vue` | Gedächtnis (Route `/gedaechtnis`, Detail `/gedaechtnis/:id`) |
| `src/views/KnowledgeView.vue` | Wissen (Route `/wissen`): Quellen, Dokumente, Suche |
| `src/components/` | Gesprächsliste, Nachricht, Freigabekarte, Mikrofon-Button, Token-Dialog, Spracheinstellungen, Memory-Karte, Memory-Dialog, Quellen-Karte, Quellen-Dialog |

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

## Wissen (Phase 4)

Vertrag: `phase4-contract.md`, ADR-0006.

- Navigation *Chat* / *Gedächtnis* / *Wissen*. Ohne Quellen erklärt ein Leerzustand, wie man einen Ordner hinzufügt.
- Quellenkarte: Status (*Bereit*, *Eingereiht*, *Indexiert gerade…*, *Fehler*), Dokumente/Abschnitte/Fehlerzahl,
  „zuletzt indexiert“ (de-DE), `last_error`. Aktionen: *Neu indexieren*, *Vollständig neu aufbauen* (`?full=true`, mit Rückfrage),
  *Bearbeiten* (Name, Include/Exclude, aktiv), *Entfernen* (Rückfrage: nur der Index wird gelöscht, nie die Originaldateien).
- Solange eine Quelle `queued`/`indexing` ist, wird `/sources` alle 3 s neu geladen (`shouldPoll()`); Stopp, sobald alle
  fertig sind oder die Ansicht verlassen wird.
- *Quelle hinzufügen*: lokal (absoluter Pfad) oder Nextcloud (Verbindungsname aus `hermann connection list` + Ordner).
  Globs komma- oder zeilengetrennt. 422-Meldungen des Servers (z. B. Pfad fehlt, Verbindung unbekannt) erscheinen im Dialog.
- Je Quelle aufklappbare Dokumentliste (optional nur Dokumente mit Fehler); lädt nach Abschluss einer Indexierung neu.
- Suche (`POST /knowledge/search`, Enter/Knopf): Titel – Abschnitt, S. x, Snippet, Score in %, Quelle und Pfad.
- Dokument öffnen: `/documents/{id}/file` braucht den Auth-Header, daher Blob → Object-URL in neuem Tab (Tab wird vor dem
  Laden geöffnet, sonst greift der Popup-Blocker). PDFs springen per `#page=N` zur Seite. Die Object-URL wird nach 10 min freigegeben.

### Quellen im Chat

- SSE `sources` wird in eine Liste pro Antwort gesammelt (`mergeSources`, Nummern laufen über mehrere Suchen fort).
  Alle Antwortsegmente einer Antwort (Text vor/nach Werkzeugaufrufen) teilen sich diese Liste; die Liste *Quellen*
  („[n] Titel – Abschnitt, S. x“) erscheint nur unter dem letzten Segment (`sourceListKeys`).
- `[n]` im Antworttext wird über eine markdown-it-Core-Regel zu einem Link mit Tooltip (nur bekannte Nummern, nicht in Code);
  Klick öffnet das Dokument (PDF an der Seite).
- Beim erneuten Öffnen eines Gesprächs kommen die Quellen aus `messages[].sources` (fehlt das Feld → keine Quellen).

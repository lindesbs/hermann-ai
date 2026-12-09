# Frontend (Vue 3 + TypeScript + Vite)

Ordner `frontend/`. Abhängigkeiten: `vue`, `vue-router`, `markdown-it` (HTML deaktiviert → kein XSS aus Modellantworten).
Kein Pinia, keine UI-Bibliothek; geteilter Zustand liegt in `src/stores/auth.ts` und den Composables.

## Starten

```bash
cd frontend
pnpm install
pnpm dev        # http://127.0.0.1:5173, /api wird an http://127.0.0.1:8000 weitergeleitet
pnpm build      # vue-tsc Typprüfung + Produktionsbuild nach dist/
pnpm test       # vitest (SSE-Parser, streamChat mit fetch-Mock, Markdown-Strip, Memory-Client/-Helfer, memory_saved im Chat, Wissen-Client/-Helfer, Zitat-Links, sources im Chat, Projekte-Client/-Helfer, Verbindungen-Client/-Helfer, Automatisierung: Cron→Text, Parameter, Benachrichtigungs-Helfer, Client)
```

Beim ersten Aufruf (und bei jedem 401) fragt ein Dialog nach dem API-Token.
Token erzeugen: `uv run hermann token create <name>` im Ordner `backend`. Das Token liegt in `localStorage`
(`hermann.token`) und kann über *Abmelden* in der Kopfleiste entfernt werden.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `src/services/api.ts` | Typen + Client für alle Routen aus `api-contract.md` (Bearer-Header, 401 → Token-Dialog) |
| `src/services/sse.ts` | `SseParser` (inkrementell, chunk-sicher) und `streamChat()` (POST `/chat` per fetch, Abbruch über `AbortSignal`) |
| `src/services/memory.ts` | Reine Helfer fürs Gedächtnis: Gruppierung/Sortierung nach Kategorie, Tags parsen, Validierung (deutsch), Datum de-DE |
| `src/services/knowledge.ts` | Helfer fürs Wissen: Status-Labels, Polling-Entscheidung, Globs parsen, Quellen-Label/-Zusammenführung, Validierung, `openDocument()` |
| `src/services/projects.ts` | Helfer für Projekte: Status-/CI-/Severity-Labels, Polling-Entscheidung, relative Zeit (de-DE), Filter/Sortierung, Abhängigkeiten nach Schwere, Repo-Filter, Validierung, Verlaufsreihen + Balkengeometrie |
| `src/services/connections.ts` | Helfer für Verbindungen: Typ-/Status-Labels, Secret-Hinweise je Typ, Validierung, POST-Body, PATCH-Body nur mit geänderten Feldern |
| `src/services/automation.ts` | Helfer für Automatisierung: Cron → deutscher Text, Lauf-Status-Labels, Polling-Entscheidung, Parameterfelder aus `params_schema`, Params bauen, Validierung, Benachrichtigungs-Helfer |
| `src/services/markdown.ts` | Markdown-Rendering (optional mit klickbaren `[n]`-Zitaten) und `stripMarkdown()` für die Sprachausgabe |
| `src/stores/auth.ts` | Token-Zustand |
| `src/composables/useChat.ts` | Gespräche, Streaming, Tool-Hinweise, Freigaben (H-010), Modus think/fast |
| `src/composables/useVoice.ts` | MediaRecorder → `/speech/transcribe`, `/speech/synthesize` → Wiedergabe, Stopp, Einstellungen |
| `src/views/ChatView.vue` | Chat-Ansicht (Route `/` und `/c/:id`) |
| `src/views/MemoryView.vue` | Gedächtnis (Route `/gedaechtnis`, Detail `/gedaechtnis/:id`) |
| `src/views/KnowledgeView.vue` | Wissen (Route `/wissen`): Quellen, Dokumente, Suche |
| `src/views/ProjectsView.vue` | Projekte (Route `/projekte`): Liste, Filter, Sortierung |
| `src/views/ProjectDetailView.vue` | Projektdetail (Route `/projekte/:id`) |
| `src/views/AutomationView.vue` | Automatisierung (Route `/automatisierung`): Workflows |
| `src/views/SettingsView.vue` | Einstellungen (Route `/einstellungen`): Verbindungen, Automatische Aktionen, Sprache |
| `src/components/` | Gesprächsliste, Nachricht, Freigabekarte, Mikrofon-Button, Token-Dialog, Spracheinstellungen, Memory-Karte, Memory-Dialog, Quellen-Karte, Quellen-Dialog, Projekt-Karte, Projekt-Dialog, Verbindungs-Karte, Verbindungs-Dialog, Workflow-Karte, Workflow-Dialog, Benachrichtigungs-Glocke |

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

## Projekte (Phase 5)

Vertrag: `phase5-contract.md`, ADR-0007. Hermann liest Projekte nur, ändert nie etwas.

- Navigation *… / Projekte*. Ohne Projekte erklärt ein Leerzustand, was ein Projekt ist (lokal und/oder GitHub/Forgejo).
- Projektkarte: Name (Link zum Detail), Beschreibung, Ort (lokal/Remote), Status (*Bereit*, *Eingereiht*,
  *Synchronisiert gerade…*, *Fehler*, *Rate-Limit erreicht*), *lange inaktiv*, letzter Commit relativ („vor 3 Tagen“,
  `Intl.RelativeTimeFormat`, Tooltip mit de-DE-Datum), Zähler (offene Issues, PRs, uncommitted Änderungen, veraltete
  Abhängigkeiten; `null` → „–“), `sync_error`. Aktionen: *Synchronisieren*, *Bearbeiten*, *Entfernen* (Rückfrage: Verlauf,
  Spiegel-Klon und Wissensquelle werden gelöscht, lokale Dateien bleiben unberührt).
- Filter-Chips *Alle / Inaktiv / mit offenen PRs / mit Updates* mit Zählern, Sortierung nach Name oder letztem Commit
  (Projekte ohne Commit-Datum immer zuletzt). Beides clientseitig.
- Polling wie bei Wissen: solange ein Projekt `queued`/`syncing` ist, alle 3 s (`shouldPollProjects()`, `POLL_MS`), in Liste und Detail.
- *Projekt hinzufügen*: Name, Beschreibung, lokaler Pfad (absolut) und/oder Remote. Verbindungen aus `GET /connections`
  (nur `github`/`forgejo`), danach Repos aus `/connections/{name}/repos` als Auswahlliste mit Filterfeld; die Wahl eines
  Repos füllt leeren Namen/leere Beschreibung vor. Checkbox *Dokumentation in Wissensbasis aufnehmen* (`index_docs`, nur beim Anlegen).
  422/409-Meldungen des Servers erscheinen im Dialog. *Bearbeiten* schickt per PATCH nur geänderte Felder; geleerte Felder als `null`.
- Detail `/projekte/:id`: Übersicht (Snapshot-`summary`, Ort, letzter Sync, Fehler); Git (Branch, letzter Commit,
  Commits 30 Tage, Branch-Tabelle mit vor/zurück, uncommitted Dateien aufklappbar); Remote (CI-Badge, letztes Release,
  Tabs Issues/Pull Requests aus `remote.items`, Links in neuem Tab mit `rel="noopener noreferrer"`); Stack (Sprachen,
  Symfony + Bundles, Contao + DCA-Tabellen, composer/pyproject); Abhängigkeiten (Tabelle, Major zuerst); Verlauf
  (Balken-SVG für Commits 30 Tage und offene Issues aus `/snapshots?limit=30`, ohne Chart-Bibliothek, ab 2 Snapshots).
  Jeder Snapshot-Teil darf `null` sein → „Kein Remote verbunden“, „Noch nicht geprüft“ usw.; ohne Snapshot „Noch nicht analysiert“.
- *Im Chat fragen* öffnet `/?frage=<Text>`: ChatView übernimmt den Text („Wie ist der aktuelle Entwicklungsstand von <Name>?“)
  ins Eingabefeld (ohne zu senden) und entfernt den Parameter wieder aus der URL.
- Mobil (≤ 720 px) bekommt die Hauptnavigation eine eigene Zeile in der Kopfleiste.

## Einstellungen → Verbindungen

Vertrag: `connections-contract.md`.

- Navigationseintrag *Einstellungen* (`/einstellungen`), Abschnitt *Verbindungen*. Leerzustand erklärt den Zweck
  (Nextcloud: Kalender/Aufgaben/Kontakte/Dateien; GitHub/Forgejo: Projekte).
- Karte je Verbindung: Name, Typ, URL, Benutzer, Status (*Nicht geprüft*, *Verbunden*, *Fehler*), zuletzt geprüft.
  Aktionen *Prüfen* (`POST …/test`), *Bearbeiten*, *Entfernen* (Rückfrage; 409 „wird noch benutzt“ erscheint als Fehlermeldung).
- Dialog: Dienst und Name nur beim Anlegen; URL (GitHub vorbelegt mit `https://github.com`), Benutzername (Pflicht bei Nextcloud),
  App-Passwort/Token als Passwortfeld (`autocomplete="new-password"`) mit typabhängigem Hinweis. Beim Bearbeiten bleibt das
  Secret-Feld leer = unverändert; PATCH enthält nur geänderte Felder (`connectionPatch()`).
- Eine fehlgeschlagene Prüfung ist kein HTTP-Fehler: die Verbindung ist gespeichert, `check_error` aus der Antwort von
  Anlegen/Bearbeiten/Prüfen wird auf der Karte als Fehler angezeigt (nur in dieser Sitzung, `GET` liefert ihn nicht).

## Automatisierung (Phase 6)

Vertrag: `phase6-contract.md`, ADR-0008.

- Navigation *… / Automatisierung* (`/automatisierung`). Karte je Workflow: Name, Art (Label aus `/workflow-kinds`),
  Zeitplan lesbar (`cronToText()`: „täglich 07:00“, „montags 08:00“, „werktags 06:30“, „stündlich“, „alle 15 Minuten“,
  „monatlich am 1. um 09:00“; sonst der rohe Ausdruck, Tooltip immer roh), nächster Lauf, letzter Lauf (Status-Badge,
  relative Zeit, Zusammenfassung/Fehler). Schalter *Aktiv* (PATCH `enabled`; die Checkbox zeigt nur den Serverstand),
  *Jetzt ausführen* (409/503-Meldungen erscheinen oben), *Bearbeiten*, *Entfernen* (Rückfrage).
- Nach *Jetzt ausführen* bzw. solange ein letzter Lauf `queued`/`running` ist, wird alle 3 s `/workflows/{id}/runs?limit=1`
  abgefragt; danach wird die Liste neu geladen (nächster Lauf usw.).
- *Verlauf anzeigen*: die letzten 20 Läufe (`/runs`) mit Status, Zeit, Auslöser, Zusammenfassung/Fehler; lädt neu, wenn sich
  der letzte Lauf ändert.
- Dialog: Art wählen (nur beim Anlegen) → Name und Standard-Zeitplan werden vorbelegt. Zeitplan-Feld mit Live-Vorschau.
  Parameter aus `params_schema.properties`: `project_ids`/`source_ids` als Checkbox-Liste (keine Auswahl = alle),
  Booleans als Checkbox; andere Typen werden nicht angezeigt und beim Bearbeiten unverändert mitgeschickt.
  Clientseitig nur Name (1–100) und 5 Felder geprüft; die echte Cron-Prüfung macht der Server (422 im Dialog;
  FastAPI-Validierungslisten werden zu lesbarem Text zusammengefügt).

### Benachrichtigungen

- Glocke in der Kopfleiste mit Zähler (`/notifications/unread-count` alle 30 s, pausiert bei verstecktem Tab, beim
  Zurückkehren sofort neu). Klick öffnet die Liste (letzte 50): Titel, Zeit, Markdown-Text (gleicher Renderer wie im Chat,
  HTML wird escaped), *Gelesen*, *Alle gelesen*, *Löschen*. Ungelesene haben einen farbigen Rand, `warning` einen orangen.
- Mit `approval_id`: *Freigeben*/*Ablehnen* über `/approvals/{id}/approve|reject`, solange die Freigabe noch offen ist
  (abgeglichen mit der Liste offener Freigaben); danach Ergebnis anzeigen, als gelesen markieren, Freigaben-Zähler aktualisieren.
- Workflow-Freigaben haben kein Gespräch (`conversation_id: null`); im Freigaben-Popover erscheinen sie ohne Link.

### Einstellungen

- *Automatische Aktionen*: je freigabepflichtigem Tool (`/tool-permissions`) Auswahl *Immer nachfragen* /
  *In Workflows automatisch* (PUT sofort, „automatisch“ mit Rückfrage), Warnhinweis.
- *Sprache*: die Spracheinstellungen (vorher im Kopfleisten-Popover „Einstellungen“, das doppelt zum Navigationseintrag war).
  In der Kopfleiste bleibt nur *Abmelden* (Token vergessen).

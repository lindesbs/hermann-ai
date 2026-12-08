# Wissensindex (Phase 4) – Backend

Grundlage: ADR-0006, Vertrag `phase4-contract.md`.
Code: `backend/app/services/knowledge/` (`parsers.py` Text + Chunking, `files.py` Dateizugriff, `indexer.py`
Indexierung, `__init__.py` Prüfung + Suche), `app/worker.py` (arq), `app/api/routes/knowledge.py` (API),
`app/tools/knowledge.py` (Chat-Tool), Migration `0004` (inkl. `messages.meta`).

## Betrieb
```bash
cd backend
uv run alembic upgrade head
uv run hermann-worker                      # = uv run arq app.worker.WorkerSettings (braucht Redis, settings.redis_url)
uv run hermann source add docs /pfad/zu/ordner [--include '*.pdf'] [--exclude 'archiv/*']
uv run hermann source add nc /Dokumente --kind webdav --connection nextcloud
uv run hermann source list
uv run hermann source index docs [--full]  # synchron, ohne Redis/Worker (Tests, Fehlersuche)
uv run hermann source remove docs          # löscht nur den Index, nie Dateien
```
Die API (`POST /sources`, `PATCH` mit geänderten Filtern bzw. Reaktivierung, `POST /sources/{id}/reindex`) reiht den
Job `index_source(source_id, full)` ein (Job-ID `index_source:{id}` → je Quelle höchstens ein Job in der Queue).
Ist Redis nicht erreichbar: `POST /sources` legt die Quelle trotzdem an (`status: error`, Meldung in `last_error`),
`reindex` antwortet 503. Ein Lauf hält einen Postgres-Advisory-Lock je Quelle (gilt auch zwischen Worker und CLI);
ist er belegt, wird der Worker-Job nach 15 s erneut versucht.

## Pipeline
1. **Auflisten** (`files.py`): lokal per `os.walk` (Symlink-Ordner werden nicht betreten, Datei-Symlinks nach außen
   verworfen), WebDAV rekursiv per PROPFIND. Standard-Ausschlüsse: versteckte Dateien/Ordner, `.git`,
   `node_modules`, `vendor`, `.venv`, `__pycache__`, > 50 MB, nicht unterstützte Endungen. Danach `exclude`, dann
   `include` (Glob auf relativen Pfad oder Dateinamen).
2. **Änderungserkennung** (`indexer.py`): gleiche mtime + Größe → unverändert. Sonst Datei lesen, SHA-256; gleicher
   Hash → nur Zeitstempel aktualisieren. Neu/geändert → neu parsen. Nicht mehr gelistete Dateien werden aus dem Index
   gelöscht. Ist die Quelle nicht lesbar, bleibt der Index erhalten (`status: error`).
3. **Parsen** (`parsers.py`): Ergebnis sind Blöcke mit Überschriftenpfad und Seite.
   | Format | Bibliothek | Struktur |
   |---|---|---|
   | PDF | `pypdf` | je Seite ein Block (`page`), Titel aus den Metadaten; Seiten ohne Text fallen weg → „Kein Text gefunden“ (Scan, OCR später) |
   | DOCX | `python-docx` | Überschriften-Formatvorlagen („Heading n“/„Überschrift n“, „Title“), Tabellen als `a \| b` |
   | ODT | `odfpy` | `text:h` mit `outline-level` |
   | XLSX | `openpyxl` (read-only, Werte) | je Tabellenblatt ein Block „Tabelle {Name}“, Zeilen als `a \| b` |
   | Markdown | – | `#`-Überschriften (nicht in Code-Fences), Titel = erste H1 |
   | Text/Quellcode | – | UTF-8 (BOM), sonst cp1252; NUL-Bytes → „Binärdatei, kein Text“ |
   Fehler landen gekürzt in `Document.error`, der Lauf geht weiter.
4. **Chunking**: `CHUNK_SIZE` 1200 Zeichen, `CHUNK_OVERLAP` 150 (nur innerhalb eines Abschnitts), nie über
   Überschriften- oder Seitengrenzen. Abschnitte < `MIN_CHUNK` (200) werden mit dem vorigen Abschnitt derselben Seite
   zusammengelegt (Unterüberschrift wird Text). Lange Absätze werden an Satz-, sonst Wortgrenzen geteilt.
   `heading` = Pfad „Kapitel › Abschnitt“.
5. **Embeddings**: `qwen3-embedding:0.6b`, Batches à 16, Text `"{Titel}\n{Überschrift}\n\n{Text}"` (ohne Präfix),
   Modellname je Chunk. Fällt Ollama aus, bleiben Chunks ohne Embedding (per Volltext auffindbar); der nächste Lauf
   holt fehlende bzw. mit anderem Modell erzeugte Embeddings nach. Commit nach jedem Dokument.
6. **Volltext**: generierte Spalte `tsv` = `german`-tsvector aus Titel + Überschrift (Gewicht A) und Text (B), GIN-Index.

## Suche (`knowledge.search`)
- **Vektor**: Anfrage mit Präfix `Instruct: Given a question, retrieve passages from the user's documents that answer
  it\nQuery: …`, Kosinus über HNSW (`ef_search` 100, `iterative_scan = strict_order`, damit Filter die Kandidaten
  nicht unbemerkt kürzen), nur Treffer mit Ähnlichkeit ≥ `VECTOR_THRESHOLD`, max. 50.
- **Volltext**: `plainto_tsquery('german')` mit ODER statt UND verknüpft (Fragen enthalten viele Wörter, die nicht
  wörtlich vorkommen), Rang `ts_rank_cd(…, 1)`, max. 50.
- **Fusion**: Reciprocal Rank Fusion `Σ 1/(60 + Rang)`; `score` = Summe / bestmögliche Summe (Platz 1 in beiden
  Listen = 1,0; nur in einer Liste ≤ 0,5). Danach höchstens `PER_DOCUMENT` (2) Chunks je Dokument.
- Snippet per `ts_headline` (≤ 300 Zeichen). Nur aktivierte Quellen.

| Konstante | Wert | Begründung |
|---|---|---|
| `VECTOR_THRESHOLD` | 0,45 | Eval: bester Chunk passender Fragen 0,58–0,80; fremde Fragen (Apfelkuchen, Fußball-WM) 0,36–0,38. Vorher 0,35 → fremde Fragen lieferten Vektortreffer. |
| `PER_DOCUMENT` | 2 | Der Dokumenttitel steckt (Gewicht A) in jedem Chunk; ohne Begrenzung füllte `phase4-contract.md` alle Top-3-Plätze und verdrängte die richtige Antwort (Arbeitsplan). |
| `RRF_K` | 60 | Standardwert. |
| Tool `RESULTS` | 6 | Treffer je `knowledge_search` an das Modell, Text je Treffer ≤ 1500 Zeichen. |

## Eval (08.12.2026)
Korpus: `docs/` (13 Dateien), `idea.md`, `ARBEITSPLAN.md`, ADR-0006 als erzeugtes PDF (2 Seiten), `memory.md` als
DOCX mit Überschriften → 17 Dokumente, 134 Chunks, Indexierung 3 s (inkl. Embeddings). Treffer = erwartetes Dokument
unter den ersten 3 bzw. 6 Ergebnissen.

| Frage | erwartet | Rang vorher | Rang nachher |
|---|---|---|---|
| Welche Parser verwendet Hermann für PDFs? | ADR-0006 (md/pdf) | > 3 | 5 |
| Warum wurde PyMuPDF nicht genommen? | ADR-0006 | 1 | 1 |
| Welches Sprachmodell wird für Text-to-Speech verwendet? | ADR-0002 | 2 | 2 |
| Wie viel VRAM braucht der Normalbetrieb? | ADR-0002 | 1 | 1 |
| Welche Memory-Kategorien gibt es? | ADR-0004 | 1 | 1 |
| Ab welcher Ähnlichkeit gelten zwei Memories als Duplikat? | memory.md/.docx | 1 | 1 |
| Womit werden Hintergrundjobs ausgeführt? | ADR-0003 | 1 | 1 |
| Wie greift Hermann auf Nextcloud zu und wo liegen die Zugangsdaten? | ADR-0005/nextcloud.md/phase3-contract | 2 | 2 |
| Welche Berechtigungsstufen sieht das Sicherheitskonzept vor? | idea.md | 1 | 1 |
| Wie lange soll Phase 4 Wissensassistent dauern? | ARBEITSPLAN.md | > 3 | 3 |
| *Wie backe ich einen Apfelkuchen?* (fremd) | – | 2 Treffer (0,50) | keine |
| *Wer hat die Fußball-WM 2014 gewonnen?* (fremd) | – | 3 Treffer (≤ 0,50) | 3 Volltexttreffer (≤ 0,50) |

**hit@3 vorher 8/10 → nachher 9/10, hit@6 10/10.** Fremde Fragen erreichen höchstens 0,5 (nur eine Liste),
passende Top-Treffer 0,93–1,0. Verbleibende Schwäche: „PDFs“ wird vom `german`-Stemmer nicht auf „PDF“
zurückgeführt, und „Hermann“ steht in vielen Titeln; der ADR-Chunk ist breit (alle Entscheidungen in einem Chunk).
Rang 5 reicht für den Chat (6 Treffer je Suche).

## Smoke-Test (08.12.2026, gemma4:e4b think, uvicorn + `hermann-worker`)
`POST /sources` → `queued` → Worker indexiert 17 Dateien in 2,3 s → `idle`. Chat ‚Welche Parser verwendet Hermann
für PDFs?‘: Im ersten Versuch hat das Modell nicht gesucht („kein Zugriff“), weil es die Frage auf sich selbst bezog.
Darauf wurden `KNOWLEDGE_RULES` ergänzt (Hermanns eigene Doku gehört zur Wissensbasis, im Zweifel suchen). Danach
2/2: `tool_call` → `sources` (6 Treffer, PDF mit Seite 1) → „pypdf … [3][6]“. Frage ohne Treffer (Apfelkuchen):
ehrlich „nichts gefunden“. `GET /conversations/{id}` liefert die `sources`; `GET /documents/{id}/file` liefert das PDF
byte-identisch (`inline`, `application/pdf`); `reindex?full=true` → 202.

## Chat
Tool `knowledge_search(query, source?)` (lesend, ohne Freigabe; `source` = Quellenname, Groß-/Kleinschreibung egal).
Ergebnis an das Modell: `[n] Titel – Abschnitt (S. 3): Text…`; Nummern laufen über alle Suchen einer Antwort
(`ChatDeps.sources`). Direkt nach dem Tool-Ergebnis SSE-Event `sources`; die Liste wird in `messages.meta.sources`
gespeichert und von `GET /conversations/{id}` je Nachricht als `sources` geliefert. Im Verlauf für Folgefragen
wird an Assistenten-Nachrichten eine Zeile „Quellen: [1] Titel – Abschnitt; …“ angehängt. Prompt-Regeln:
`KNOWLEDGE_RULES` im Orchestrator (suchen bei Fragen zu eigenen Dokumenten, jede Aussage mit `[n]` belegen, ohne
Treffer ehrlich sagen).

## Sicherheit
- Quellen werden nur gelesen. `DELETE` entfernt nur den Index.
- `GET /documents/{id}/file` liefert nur Dateien aus dem Index; der Pfad wird erneut aufgelöst und muss (auch über
  Symlinks) in der Quelle liegen, sonst 403. Header `X-Content-Type-Options: nosniff`; HTML/XML zusätzlich
  `Content-Security-Policy: sandbox` (keine Skripte im API-Origin; für PDF nicht gesetzt, weil das den
  Browser-PDF-Viewer blockiert).

## Tests
`tests/test_knowledge.py` (Fake-Embeddings aus `conftest.py`): Parser je Format, Chunking, Indexierung inkl.
Ausschlüsse/Symlinks, Änderungserkennung, fehlende Embeddings, Lock, Suche/RRF/Filter/Dokument-Limit, API,
Datei-Endpunkt, Worker-Einreihen, Chat-Tool + `sources`, WebDAV gegen die Nextcloud-Testinstanz (`HERMANN_TEST_NC_*`),
echter Ollama-Test mit `HERMANN_TEST_OLLAMA=1`.

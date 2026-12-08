# Memory (Phase 1b) – Backend

Code: `backend/app/services/memory.py` (Logik), `app/integrations/ollama/` (Embeddings), `app/tools/` (Tools),
`app/agents/orchestrator.py` (Kontext/Prompt), `app/api/routes/memories.py` (API, Vertrag: `api-contract.md`).

## Datenmodell
Tabelle `memories` (Migration `0002`): `category`, `title`, `content`, `tags` (Text-Array, klein geschrieben),
`source` (`conversation|manual`), `conversation_id`, `message_id` (auslösende **Benutzer**nachricht),
`embedding vector(1024)` + `embedding_model`, HNSW-Index mit `vector_cosine_ops`.
`embedding` darf NULL sein: schlägt Ollama beim Speichern fehl, wird trotzdem gespeichert (nur per Textsuche
auffindbar). Beim nächsten Update wird neu eingebettet.

## Embeddings
`qwen3-embedding:0.6b` über `POST {ollama_url}/api/embed` (Batch).
- Dokumente (Memories): ohne Präfix, Text `"{category}: {title}\n{content}"`. Re-Embedding bei Änderung von
  Kategorie, Titel oder Inhalt.
- Anfragen (Chat-Nachricht, Suche): mit Präfix
  `Instruct: Given a question or statement, retrieve relevant personal memories\nQuery: …`.
  Gemessen (8 Memories, 9 passende + 7 unpassende Fragen): passende Treffer min 0,371 → **0,436**,
  Mittel 0,562 → 0,620; Top-1 in beiden Fällen 9/9. Unpassende Fragen max 0,309–0,395 → 0,368. Der Abstand
  zwischen „passend“ und „unpassend“ wird mit Präfix positiv (0,436 > 0,368), ohne nicht (0,371 < 0,395).

## Schwellen (Cosinus-Ähnlichkeit)
| Konstante | Wert | Begründung |
|---|---|---|
| `CONTEXT_THRESHOLD` | 0,40 | Fragen↔Memory: passende ≥ 0,436, unpassende ≤ 0,368 („Wie spät ist es?“ vs. Teammeeting). Mitte. |
| `SEARCH_THRESHOLD` | 0,33 | Einzelwörter in der Suche liegen niedriger (Kaffee 0,52, Montag 0,34, Golf 0,36; fremde Wörter ≤ 0,29). Höhere Trefferquote, Textsuche ergänzt. |
| `DUPLICATE_THRESHOLD` | 0,82 | Dokument↔Dokument: echte Dubletten/Umformulierungen 0,824–0,969; verschiedene Fakten zum selben Thema max 0,783 (Lena Alter vs. Geburtstag), sonst ≤ 0,72. |

Bewusst eher hoch beim Duplikat: ein falsches Zusammenführen überschreibt eine Information (Datenverlust), ein
übersehenes Duplikat ist nur sichtbar und löschbar. Korrekturen („wohnt jetzt in Dresden“ statt Leipzig: 0,79)
fallen knapp darunter – dafür gibt es `memory_update` mit ID; der Prompt weist darauf hin.
Werte nachmessen, wenn das Embedding-Modell wechselt (`embedding_model` steht an jedem Eintrag).

## Suche (`GET /memories?q=`, Tool `memory_search`)
Treffer = Cosinus ≥ `SEARCH_THRESHOLD` **oder** wörtlicher Treffer (`ILIKE '%q%'` auf Titel, Inhalt, Tags;
`%`/`_` werden escaped). `score = min(1, max(cos, 0) + 0,3 · wörtlicher_Treffer)`, sortiert absteigend.
Ist Ollama nicht erreichbar, bleibt die Textsuche (Score 0,3).

## Speichern und Duplikate
- `POST /memories` (manuell): immer neu, keine Duplikatprüfung (der Benutzer hat es ausdrücklich angelegt).
- Tool `memory_save`: nächstes Memory per Vektorsuche; Ähnlichkeit ≥ 0,82 → dieses wird aktualisiert
  (Kategorie/Titel/Inhalt neu, Tags vereinigt, Herkunft = aktuelles Gespräch), Event-Aktion `updated`.
- Tools laufen über das Tool Gateway (ohne Freigabe, Audit `tool.execute`), in einem Savepoint – ein
  fehlgeschlagenes Tool hinterlässt keine halben Änderungen. API-Änderungen landen als `memory.create|update|delete`
  im Audit-Log.
- SSE: Tools legen Events in `ToolContext.events` ab; der Orchestrator sendet sie nach dem Tool-Ergebnis
  (`memory_saved {id, category, title, action}`), wie `approval_required`.

## Kontext und Prompt
Vor jeder Antwort: Benutzernachricht einbetten (mit Präfix), Top-5 Memories mit Ähnlichkeit ≥ 0,40 (HNSW,
`ORDER BY distance LIMIT 5`) → in die Instructions als
`Bekannte Informationen über den Benutzer …: - [id] Kategorie: Titel – Inhalt` (ID, damit `memory_update` geht).
Fehler beim Embedding → Warnung im Log, Antwort ohne Memories.

Feste Regeln in den Instructions (`MEMORY_RULES`): von sich aus speichern bei persönlichen Fakten, Vorlieben,
Entscheidungen, Personen, Projekten, Terminen/Routinen und auf Bitte („merk dir“); nicht bei einmaligen Fragen,
Allgemeinwissen, Smalltalk oder bereits Bekanntem; genau eine der 7 Kategorien (zusätzlich Enum im Tool-Schema);
geänderte Infos per `memory_update`; kurze Bestätigung.

## Smoke-Test (gemma4:e4b, fast, 08.12.2026)
„Merk dir bitte: Ich trinke meinen Kaffee immer schwarz.“ → `tool_call memory_save` (Vorliebe, „Kaffee-Vorliebe“)
→ `memory_saved created`. Dieselbe Bitte erneut → Duplikat erkannt, weiter genau 1 Memory. Neues Gespräch
„Wie trinke ich meinen Kaffee?“ → „… dass du deinen Kaffee immer schwarz trinkst.“ (gemma4 rief zusätzlich
`memory_search` auf, obwohl die Info schon im Kontext stand).

## Tests
`tests/test_memory.py`; Embeddings werden in `conftest.py` durch ein deterministisches Bag-of-Words-Embedding ersetzt.
`HERMANN_TEST_OLLAMA=1 uv run pytest -m ollama` prüft mit echten Embeddings deutsche Umschreibungen
(„Wie nehme ich meinen Kaffee?“, „Wer kümmert sich um meine Steuererklärung?“, „Welches Fahrzeug habe ich?“).

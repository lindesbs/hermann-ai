# ADR-0002: Modellwahl (Chat, Embedding, STT, TTS)

- **Status:** vorgeschlagen (Phase 0, 08.12.2026) – Bestätigung durch Benutzer ausstehend
- **Hardware:** RTX 5060 Ti 16 GB, 64 GB RAM, 16 Kerne; Ollama 0.40.21. Desktop belegt ~1,1 GB VRAM.

## Kontext
Hermann braucht ein Chatmodell mit zuverlässigem Tool-Calling auf Deutsch, ein Embedding-Modell für den
Wissensindex und lokale Sprachmodelle. Alles muss gleichzeitig in 16 GB VRAM passen.

Messung mit `eval/llm_eval.py`, `eval/embedding_eval.py`, `eval/speech_eval.py`; Rohdaten in `eval/results/`.
Die Testsätze sind klein (10 Tool-Fälle, 6 Text-/Code-Fälle, 13 Retrieval-Fragen) – Tendenzen, keine Benchmarks.

## Ergebnisse

### Chatmodelle (temperature 0, num_ctx 8192)
| Modell | Tools | Text/Code | Ø s/Anfrage | Ø tok/s | VRAM GB | auf GPU |
|---|---|---|---|---|---|---|
| **gemma4:e4b (think)** | **10/10** | 5/6 | 1,98 | 206 | 5,1 | 100 % |
| gemma4:e4b | 9/10 | 5/6 | 0,49 | 176 | 5,1 | 100 % |
| qwen3.5:4b (think) | 10/10 | 5/6 | 7,8 | 100 | 4,2 | 100 % |
| qwen3.5:4b | 9/10 | 5/6 | 0,77 | 94 | 4,2 | 100 % |
| ornith:latest | 10/10 | 4/6 | 8,4 | 71 | 5,8 | 100 % |
| mimo-v2.6:latest | 9/10 | 5/6 | 8,9 | 70 | 6,9 | 100 % |
| qwen2.5:14b-instruct | 7/10 | 5/6 | 1,9 | 44 | 10,5 | 100 % |
| qwen3.8:27b | 10/10 | 6/6 | 11,5 | 8 | 12,2 | 60 % (Rest CPU) |

Beobachtungen:
- Ohne Thinking fragt gemma4 bei „Freitag 14 Uhr“ nach, statt das Datum selbst aufzulösen; mit Thinking korrekt.
- qwen2.5:14b löst „Freitag“ falsch auf (9.12.) und lässt zwei Tools aus → ausgeschieden.
- Kein kleines Modell wusste, dass DCA-Dateien in Contao 5 unter `contao/dca/` liegen → Contao-Wissen muss über
  den Wissensindex (Doku, eigene Projekte) kommen, nicht aus dem Modell.
- qwen3.8:27b ist inhaltlich am besten, passt aber nicht ganz in den VRAM (8 tok/s).

### Embeddings
| Modell | Recall@1 | MRR | Ø Abstand richtig↔bester falscher | Dim. |
|---|---|---|---|---|
| **qwen3-embedding:0.6b** | 13/13 | 1,0 | 0,255 | 1024 |
| embeddinggemma | 13/13 | 1,0 | 0,224 | 768 |
| bge-m3 | 13/13 | 1,0 | 0,171 | 1024 |
| nomic-embed-text | 11/13 | 0,90 | 0,046 | 768 |

Der Abstand ist zwischen Modellen nur grob vergleichbar (unterschiedliche Ähnlichkeitsverteilungen).

### Sprache
Piper (CPU), Echtzeitfaktor: kerstin-low 0,02 · thorsten-medium 0,02 · thorsten-high 0,10 (alle deutlich schneller als Echtzeit).

faster-whisper (CUDA, float16) auf Piper-Audio (TTS→STT-Rundlauf):
| Modell | Ø WER | RTF | VRAM MB |
|---|---|---|---|
| small | 10,0 % | 0,12 | 786 |
| medium | 11,1 % | 0,07 | 1930 |
| **large-v3-turbo** | **5,1 %** | 0,07 | 2090 |
| large-v3 | 5,9 % | 0,10 | 3754 |

Fehler betreffen fast nur Eigennamen („Agent Forge“ statt „AgentForge“).

## Entscheidung (Vorschlag)
| Aufgabe | Modell | Begründung |
|---|---|---|
| Standard-Chat + Tools | `gemma4:e4b`, Thinking an | 10/10 Tools, ~2 s, nur 5 GB VRAM |
| Schnelle Antworten (Sprache, einfache Fragen) | `gemma4:e4b`, Thinking aus | 0,5 s; dasselbe geladene Modell |
| Aufwendige Hintergrundjobs (Wochenbericht, Projektanalyse) | `qwen3.8:27b` | beste Qualität; Latenz egal; nur wenn Chat nicht aktiv |
| Embeddings | `qwen3-embedding:0.6b` (1024 Dim.) | beste Trennschärfe, mehrsprachig, klein |
| Speech-to-Text | faster-whisper `large-v3-turbo` | beste WER, schnell, ~2 GB |
| Text-to-Speech | Piper `de_DE-thorsten-medium` | schnell auf CPU, hält die GPU frei; `thorsten-high` als Qualitätsoption |

VRAM im Normalbetrieb: gemma4 5,1 + Whisper 2,1 + Embedding ~1 + Desktop 1,1 ≈ **9–10 GB** → Reserve vorhanden.

## Konsequenzen
- Modelle sind pro Aufgabe konfigurierbar (`core/config.py`), nicht fest verdrahtet.
- pgvector-Spalte `vector(1024)`; Modellname wird je Chunk gespeichert, damit ein Wechsel per Re-Index möglich ist.
- Whisper bekommt Eigennamen (Projekte, Kontakte) als `hotwords`/`initial_prompt`.
- faster-whisper braucht Python ≤ 3.13 (ctranslate2), `av<16` und die pip-Pakete `nvidia-cublas-cu12`,
  `nvidia-cudnn-cu12==9.*`. Das Projekt-venv ist Python 3.14 → **Backend auf Python 3.12/3.13** festlegen
  oder Sprache als eigenen Dienst/Container betreiben.
- qwen3.8:27b und gemma4 gleichzeitig passen nicht in den VRAM → Hintergrundjobs mit dem großen Modell
  dürfen nur laufen, wenn kein Dialog aktiv ist (Ollama lädt um, das kostet ~10–20 s).

## Offen
- Test mit echten Mikrofonaufnahmen: `eval/audio/<name>.wav` + `<name>.txt` ablegen, `eval/speech_eval.py` erneut starten.
- Größeres Eval-Set mit echten eigenen Dokumenten (Phase 4).

# ADR-0013: Spracheingabe mit Parakeet und LLM-Nachbearbeitung (nach Smusso)

Status: angenommen · Datum: 11.12.2026

## Kontext
Whisper `large-v3-turbo` braucht für brauchbare Latenz die GPU (~2 GB VRAM, im Container nur langsame CPU).
Rohtranskripte enthalten Füllwörter („ähm“) und Selbstkorrekturen („morgen, nein, übermorgen“). Das Projekt
Smusso des Benutzers löst beides mit Parakeet TDT 0.6B v3 (INT8-ONNX, schnell auf CPU) und einer
Nachbearbeitung durch ein kleines LLM.

## Entscheidung
- **STT-Standard Parakeet** über `onnx-asr` (`nemo-parakeet-tdt-0.6b-v3`, INT8, `CPUExecutionProvider`),
  `HERMANN_STT_ENGINE=parakeet|whisper`; faster-whisper bleibt als Option. Dekodierung weiter per PyAV auf
  16 kHz mono float. Modell im HF-Cache (~640 MB), Lazy-Singleton mit Lock.
- **Nur CPU:** onnxruntime-gpu verträgt sich nicht mit `onnxruntime` (Abhängigkeit von Piper, gleicher
  Modulname). In einer Test-Umgebung war CUDA mit dem INT8-Modell nicht schneller (0,2–0,3 s für 5 s Audio wie
  CPU, 3 s statt 4 s für 72 s); das FP32-Modell lädt mit onnxruntime 1.32 nicht aus dem HF-Cache. CPU lässt den
  VRAM für Ollama frei.
- **Nachtrag 16.12.2026: FP32 statt INT8.** Das INT8-Modell liefert mit onnxruntime 1.32 / onnx-asr 0.13 nur Unsinn
  („Hallo Hermann …“ → „Hollow have mistraed.“; gefunden beim E2E-Test der Spracheingabe, `test_roundtrip` schlug
  fehl). FP32 lädt inzwischen aus dem HF-Cache, erkennt korrekt und ist gleich schnell (0,33 s für 4,4 s Audio, CPU);
  Kosten: größerer Download und mehr RAM.
- **Lange Aufnahmen:** ab 180 s Silero-VAD-Abschnitte (`model.with_vad`); ein Durchlauf scheitert ab ~9 min und
  wird quadratisch langsamer, VAD-Abschnitte erkennen bei kurzen Aufnahmen aber schlechter (gemessen).
- **Nachbearbeitung** (`app/speech/cleanup.py`): Prompts und Few-Shots aus Smusso unverändert, Transkript in
  `<transkript>`-Tags, Schutz gegen Anweisungen im Diktat, Temperatur 0. Modi `clean` (Standard), `raw`,
  `structured`, `email`. `POST /speech/process` bearbeitet ein Rohtranskript neu. LLM-Fehler → Rohtext +
  `warning`; das Transkript geht nie verloren.
- **Modell: Chat-Modell statt qwen2.5:3b** (`HERMANN_SPEECH_CLEANUP_MODEL`, leer = `chat_model`). Gemessen
  (RTX 5060 Ti, VRAM knapp): qwen2.5:3b verdrängte `gemma4:e4b` und lief zu 83 % auf der CPU (1,5–2 s), löste
  Selbstkorrekturen schlechter auf und ließ „Ähm“/„quasi“ stehen; `gemma4:e4b` ist ohnehin geladen
  (0,15 s warm) und lieferte in allen Proben das richtige Ergebnis. Kein eigenes `keep_alive`.
- **Weiterleitung (ADR-0009):** `hermann-speech` macht nur die Spracherkennung (Backend schickt `mode=raw`), die
  Nachbearbeitung läuft immer im Backend – eine Stelle für Modell und Ollama-Adresse.
- **Frontend:** Auswahl „Nachbearbeitung“ in den Spracheinstellungen (localStorage), bereinigter Text geht wie
  bisher in den Chat, Rohtranskript aufklappbar. Leertaste als Push-to-Talk (Smusso) nicht übernommen – kollidiert
  mit dem Tippen im Eingabefeld.

## Folgen
- Brauchbare Spracheingabe im Container ohne GPU und ohne Host-Dienst; `hermann-speech` nur noch für Whisper/GPU.
- Neue Abhängigkeit `onnx-asr[hub]`. Parakeet ignoriert `language` (erkennt die Sprache selbst) und kennt keine
  Hotwords.
- Jede Spracheingabe kostet einen zusätzlichen LLM-Aufruf (~0,2 s warm); Modus `raw` überspringt ihn.

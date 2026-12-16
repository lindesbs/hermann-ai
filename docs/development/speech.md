# Sprache (Phase 2) – Backend

Code: `backend/app/speech/` (`stt.py`, `cleanup.py`, `tts.py`), Routen: `backend/app/api/routes/speech.py`
(Vertrag: `api-contract.md`, Abschnitt „Sprache (Phase 2)“), Tests: `backend/tests/test_speech.py`, `test_speech_cleanup.py`.

## Modelle
- **STT (Standard, ADR-0013):** Parakeet TDT 0.6B v3 über `onnx-asr` (`HERMANN_PARAKEET_MODEL`), FP32 auf der
  CPU (INT8 erkennt mit onnxruntime 1.32 nur Unsinn, ADR-0013), wird beim ersten Aufruf in den HF-Cache geladen
  (dazu Silero-VAD ~2 MB). Satzzeichen und
  Groß-/Kleinschreibung kommen vom Modell; die Sprache erkennt es selbst (`language` wird nur durchgereicht),
  Hotwords gibt es nicht. Aufnahmen über 180 s werden per VAD in Abschnitte geteilt (ein Durchlauf scheitert ab
  ~9 min). `HERMANN_STT_ENGINE=whisper` schaltet auf faster-whisper zurück.
  GPU: bewusst nicht – `onnxruntime-gpu` kollidiert mit Pipers `onnxruntime`, und CUDA war nicht schneller.
- **STT (Option):** faster-whisper `settings.whisper_model` (Standard `large-v3-turbo`), CUDA float16, `beam_size=5`,
  `vad_filter=True`. Wird beim ersten `/speech/transcribe` geladen (Singleton) und bleibt im Speicher.
  Belegt ~2 GB VRAM. Eine Transkription gleichzeitig (Lock), läuft per `asyncio.to_thread`.
  Wenn CUDA beim Laden fehlschlägt → Warnung im Log und Fallback auf CPU int8 (deutlich langsamer).
  `HERMANN_WHISPER_DEVICE=cpu` erzwingt CPU.
  Eigennamen: `stt.transcribe(..., hotwords=..., initial_prompt=...)` (noch nicht über die Route erreichbar).
- **Nachbearbeitung:** `cleanup.process(raw, mode)` über Ollama `/api/chat`, Modell
  `HERMANN_SPEECH_CLEANUP_MODEL` (leer = `HERMANN_CHAT_MODEL`). Modi: `clean` (Füllwörter, Selbstkorrekturen,
  Grammatik), `raw` (kein LLM), `structured` (Stichpunkte), `email`. Prompts/Few-Shots aus Smusso, Temperatur 0,
  Transkript in `<transkript>`-Tags. Fehler (Ollama weg, leere Antwort) → `text` = Rohtext plus `warning`.
  `POST /speech/process {raw, mode}` bearbeitet neu, ohne neue Aufnahme.
- **TTS:** Piper auf der CPU (`use_cuda=False`), Stimmen werden pro ID gecacht.
- Eingabeformate: webm/opus (MediaRecorder), wav, ogg, mp3 – dekodiert über PyAV.
  Upload-Limit 25 MB → 413, nicht dekodierbare Datei → 422, leere Datei → `{"text": ""}`.

## CUDA-Bibliotheken
ctranslate2 braucht cuBLAS 12 und cuDNN 9. Die kommen aus den pip-Paketen `nvidia-cublas-cu12` und
`nvidia-cudnn-cu12`; `stt._preload_cuda_libs()` lädt sie per `ctypes` (RTLD_GLOBAL) **vor** dem Import von
`faster_whisper` – kein `LD_LIBRARY_PATH` nötig. Python ≤ 3.13 (ctranslate2-Wheels), `av<16`.

## Stimme ändern
Stimmen-Verzeichnis: `<data_dir>/voices/` falls vorhanden, sonst `eval/models/piper/`.
Neue Stimme: `python -m piper.download_voices --download-dir <verzeichnis> de_DE-thorsten-high`
(`.onnx` + `.onnx.json`). Standard per `HERMANN_PIPER_VOICE=de_DE-thorsten-high`; pro Anfrage über `voice`.
`GET /speech/voices` listet alle `*.onnx` im Verzeichnis.

## Latenz Parakeet vs. Whisper (11.12.2026, Ryzen 16 Threads, RTX 5060 Ti)
Probe: Piper-Satz „Ähm, also ich wollte, äh, morgen, nein, übermorgen um drei kommen.“ (4,8 s).

| | erster Aufruf | warm, 4,8 s Audio | 72 s Audio |
|---|---|---|---|
| Parakeet CPU INT8 | 62 s (Download) bzw. ~2,5 s (Laden) | 0,30 s | 3,9–4,5 s (mit VAD 6,6 s) |
| Parakeet CUDA INT8 (Test-venv) | 8,2 s | 0,20–0,31 s | 3,1 s |
| Whisper GPU float16 | 3,3 s | 0,23 s | 6,8 s |
| Whisper CPU int8 (GPU voll → Fallback) | 13–20 s | 7,7 s | – |

Im Backend-Image (`podman build`, CPU, ohne Host-Dienst): Parakeet 2,5 s erster Aufruf, warm 0,37 s.
Über die Route (`/speech/transcribe`, `mode=clean`, `gemma4:e4b` geladen): Parakeet 0,47 s + LLM 0,17 s = 0,63 s.
Roh: „Ehm. Also ich wollte eh morgen. Nein, übermorgen um drei kommen.“ → bereinigt: „Ich wollte übermorgen um
drei kommen.“ (Whisper-CPU roh: „Ehen. Also ich wollte? E. Morgen. Nein. Übermorgen um drei kommen.“ → bereinigt
wie oben bzw. in einem Lauf „Ich wollte morgen kommen. Nein, übermorgen um drei.“)
`qwen2.5:3b` (Smusso-Standard) im Vergleich: verdrängte `gemma4:e4b` aus dem VRAM (dort lief zusätzlich ein
fremder llama-server mit 10,5 GB), lief zu 83 % auf der CPU (1,5–2 s) und lieferte z. B. „Also wollte ich morgen
kommen. Übermorgen um drei.“ bzw. ließ „Ähm … quasi“ stehen → Standard ist das Chat-Modell.

## Latenz TTS/Whisper (RTX 5060 Ti, Ollama parallel geladen)
| Schritt | erster Aufruf | warm |
|---|---|---|
| TTS thorsten-medium, ~3 s Audio | 0,58 s (inkl. Laden der Stimme) | 0,09 s |
| STT large-v3-turbo, ~2,5 s Audio | 2,6 s (inkl. Modell-Laden) | 0,21 s |

## Sprachdienst auf dem Host (`hermann-speech`, ADR-0009)
Seit ADR-0013 nur noch nötig, wenn Whisper auf der GPU laufen soll – Parakeet ist im Container auf der CPU schnell
genug. Mit `HERMANN_SPEECH_URL` macht der Dienst nur die Spracherkennung (Backend sendet `mode=raw`), die
Nachbearbeitung läuft immer im Backend. Sprache läuft dann nativ auf dem Host, das Backend im Container leitet
`/speech/*` weiter. Code: `backend/app/speech_service.py`, Weiterleitung in `routes/speech.py` (`_forward`),
Tests: `backend/tests/test_speech_proxy.py`.

```bash
cd backend
# nur lokal (Backend ebenfalls auf dem Host):
uv run hermann-speech                                   # 127.0.0.1:8001, Token optional
# für Container: auf der Docker-Brücke lauschen, Token Pflicht
HERMANN_SPEECH_HOST=172.17.0.1 HERMANN_SPEECH_TOKEN=<geheim> uv run hermann-speech
```
Podman (rootless, pasta): `host.containers.internal` zeigt auf den Host; je nach Netzwerk `HERMANN_SPEECH_HOST`
entsprechend wählen (`0.0.0.0` nur mit Token und Firewall). Im Backend: `HERMANN_SPEECH_URL=http://host.docker.internal:8001`
und dasselbe `HERMANN_SPEECH_TOKEN`. Prüfen: `curl http://127.0.0.1:8001/health`.

systemd-User-Unit `~/.config/systemd/user/hermann-speech.service`:
```ini
[Unit]
Description=Hermann Sprachdienst (Whisper/Piper)

[Service]
WorkingDirectory=%h/PythonProject/hermann-ai/backend
Environment=HERMANN_SPEECH_HOST=172.17.0.1
EnvironmentFile=%h/.config/hermann-speech.env
ExecStart=%h/.local/bin/uv run hermann-speech
Restart=on-failure

[Install]
WantedBy=default.target
```
`~/.config/hermann-speech.env` (chmod 600): `HERMANN_SPEECH_TOKEN=<geheim>`. Aktivieren:
`systemctl --user daemon-reload && systemctl --user enable --now hermann-speech`. Startet der Dienst vor der
Docker-Brücke, schlägt das Binden an 172.17.0.1 fehl – `Restart=on-failure` fängt das ab.

Fehler im Backend: Dienst nicht erreichbar → 503 „Sprachdienst nicht erreichbar“, falsches Token → 502.
Gemessen (09.12.2026, RTX 5060 Ti, über Backend → hermann-speech): STT warm 0,38 s für 1,9 s Audio.

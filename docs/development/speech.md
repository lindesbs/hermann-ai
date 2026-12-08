# Sprache (Phase 2) – Backend

Code: `backend/app/speech/` (`stt.py`, `tts.py`), Routen: `backend/app/api/routes/speech.py`
(Vertrag: `api-contract.md`, Abschnitt „Sprache (Phase 2)“), Tests: `backend/tests/test_speech.py`.

## Modelle
- **STT:** faster-whisper `settings.whisper_model` (Standard `large-v3-turbo`), CUDA float16, `beam_size=5`,
  `vad_filter=True`. Wird beim ersten `/speech/transcribe` geladen (Singleton) und bleibt im Speicher.
  Belegt ~2 GB VRAM. Eine Transkription gleichzeitig (Lock), läuft per `asyncio.to_thread`.
  Wenn CUDA beim Laden fehlschlägt → Warnung im Log und Fallback auf CPU int8 (deutlich langsamer).
  `HERMANN_WHISPER_DEVICE=cpu` erzwingt CPU.
  Eigennamen: `stt.transcribe(..., hotwords=..., initial_prompt=...)` (noch nicht über die Route erreichbar).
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

## Latenz (RTX 5060 Ti, Ollama parallel geladen)
| Schritt | erster Aufruf | warm |
|---|---|---|
| TTS thorsten-medium, ~3 s Audio | 0,58 s (inkl. Laden der Stimme) | 0,09 s |
| STT large-v3-turbo, ~2,5 s Audio | 2,6 s (inkl. Modell-Laden) | 0,21 s |

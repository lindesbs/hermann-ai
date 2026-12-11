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

## Sprachdienst auf dem Host (`hermann-speech`, ADR-0009)
Für den Container-Betrieb: Sprache läuft nativ auf dem Host mit GPU, das Backend im Container leitet `/speech/*`
weiter. Code: `backend/app/speech_service.py`, Weiterleitung in `routes/speech.py` (`_forward`),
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

# ADR-0009: Sprachdienst auf dem Host (Container-Betrieb, Stufe 2)

Status: angenommen · Datum: 09.12.2026

## Kontext
Im Container-Betrieb hat das Backend keine GPU; Whisper läuft dort auf der CPU und ist langsam. Ollama läuft
bereits auf dem Host (Benutzerentscheidung 08.12.2026), die Sprachverarbeitung soll das ebenfalls.

## Entscheidung
- **Eigener Prozess `hermann-speech`** (`backend/app/speech_service.py`, Skript in `pyproject.toml`): FastAPI mit
  nur `/health` und dem bestehenden Speech-Router (`/speech/transcribe`, `/speech/synthesize`, `/speech/voices`),
  gleicher Code (`app/speech/`). Standard `127.0.0.1:8001` (`HERMANN_SPEECH_HOST/PORT`).
- **Gemeinsames Geheimnis** `HERMANN_SPEECH_TOKEN` im Header `X-Hermann-Speech-Token`. Gesetzt → Pflicht bei jeder
  Speech-Anfrage; beim Lauschen auf einer Nicht-Loopback-Adresse (z. B. Docker-Brücke) startet der Dienst ohne
  Token nicht. Kein Datenbank-Token, damit der Dienst ohne Postgres läuft.
- **Backend leitet weiter**, wenn `HERMANN_SPEECH_URL` gesetzt ist (httpx, Timeout 120 s). Größenlimit und
  Leer-Prüfungen bleiben im Backend. 4xx des Dienstes werden durchgereicht, nicht erreichbar → 503
  „Sprachdienst nicht erreichbar“, falsches Token → 502, sonstige Fehler → 502. Antwortformate unverändert.
- **Ohne URL** bleibt alles In-Process (lokale Entwicklung unverändert).
- **Image bleibt vorerst unverändert** (Sprach-Abhängigkeiten bleiben drin, CPU-Fallback ohne Host-Dienst).

## Folgen
- Zusätzlicher Prozess auf dem Host (systemd-User-Unit, siehe `docs/development/speech.md`).
- Später möglich: Sprach-Abhängigkeiten aus dem Image entfernen, wenn der Host-Dienst Standard ist.

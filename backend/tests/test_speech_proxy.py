"""Weiterleitung /speech/* an den Sprachdienst hermann-speech (ADR-0009). STT/TTS sind gefälscht."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import speech_service
from app.api.routes import speech
from app.core.config import settings
from app.speech import cleanup, stt, tts

app = FastAPI()
app.include_router(speech.router, prefix="/api/v1")
client = TestClient(app)
calls: list[tuple] = []


@pytest.fixture(autouse=True)
def proxy(monkeypatch):
    """Backend im Weiterleitungsmodus; der Dienst läuft per ASGITransport mit gefälschten Modellen."""
    calls.clear()

    async def fake_cleanup(raw, mode):
        calls.append(("llm", raw, mode))
        return {"text": raw if mode == "raw" else raw.capitalize(), "raw": raw, "mode": mode, "timings": {"llm_ms": 1}}

    monkeypatch.setattr(cleanup, "process", fake_cleanup)

    def fake_transcribe(data, language):
        calls.append(("stt", data, language))
        return {"text": "hallo welt", "language": language, "duration": 1.5}

    def fake_synthesize(text, voice):
        if voice == "nope":
            raise ValueError("Unbekannte Stimme: nope")
        calls.append(("tts", text, voice))
        return b"RIFFfake"

    monkeypatch.setattr(stt, "transcribe", fake_transcribe)
    monkeypatch.setattr(tts, "synthesize", fake_synthesize)
    monkeypatch.setattr(tts, "list_voices", lambda: [{"id": "v1", "default": True}])
    monkeypatch.setattr(settings, "speech_token", "geheim")

    monkeypatch.setattr(settings, "speech_url", "http://speech")
    real_client = speech._client
    monkeypatch.setattr(speech, "_client", lambda: _with_transport(real_client(), _ServiceTransport()))


def _with_transport(c: httpx.AsyncClient, transport) -> httpx.AsyncClient:
    """Echten Client (base_url, Token-Header) übernehmen, nur den Transport tauschen."""
    return httpx.AsyncClient(transport=transport, base_url=c.base_url, headers=c.headers)


class _ServiceTransport(httpx.AsyncBaseTransport):
    """Ruft speech_service.app auf und schaltet dabei settings.speech_url ab (wie im echten Dienst-Prozess)."""

    async def handle_async_request(self, request):
        url, settings.speech_url = settings.speech_url, None
        try:
            return await httpx.ASGITransport(app=speech_service.app).handle_async_request(request)
        finally:
            settings.speech_url = url


def test_transcribe_forwarded():
    r = client.post(
        "/api/v1/speech/transcribe", files={"file": ("a.webm", b"audio", "audio/webm")}, data={"language": "en"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body.pop("timings").keys() == {"asr_ms", "llm_ms", "total_ms"}
    assert body == {"text": "Hallo welt", "raw": "hallo welt", "mode": "clean", "language": "en", "duration": 1.5}
    # hermann-speech macht nur ASR (mode=raw), die Nachbearbeitung läuft genau einmal im Backend
    assert calls == [("stt", b"audio", "en"), ("llm", "hallo welt", "raw"), ("llm", "hallo welt", "clean")]


def test_synthesize_forwarded():
    r = client.post("/api/v1/speech/synthesize", json={"text": "Hallo", "voice": "v1"})
    assert r.status_code == 200 and r.content == b"RIFFfake" and r.headers["content-type"] == "audio/wav"
    assert calls == [("tts", "Hallo", "v1")]


def test_voices_forwarded():
    assert client.get("/api/v1/speech/voices").json() == [{"id": "v1", "default": True}]


def test_service_error_passed_through():
    r = client.post("/api/v1/speech/synthesize", json={"text": "Hallo", "voice": "nope"})
    assert r.status_code == 404 and r.json()["detail"] == "Unbekannte Stimme: nope"


def test_local_checks_before_forwarding():
    assert client.post("/api/v1/speech/synthesize", json={"text": "  "}).status_code == 422
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.webm", b"", "audio/webm")})
    assert r.json()["text"] == "" and not [c for c in calls if c[0] != "llm"]


def test_wrong_token(monkeypatch):
    patched = speech._client

    def wrong_client():
        c = patched()
        c.headers[speech.TOKEN_HEADER] = "falsch"
        return c

    monkeypatch.setattr(speech, "_client", wrong_client)
    r = client.get("/api/v1/speech/voices")
    assert r.status_code == 502 and "Token" in r.json()["detail"]


def test_unreachable(monkeypatch):
    monkeypatch.setattr(speech, "_client", lambda: httpx.AsyncClient(base_url="http://127.0.0.1:1", timeout=2))
    r = client.get("/api/v1/speech/voices")
    assert r.status_code == 503 and r.json()["detail"] == "Sprachdienst nicht erreichbar"


def test_service_requires_token(monkeypatch):
    monkeypatch.setattr(settings, "speech_url", None)
    svc = TestClient(speech_service.app)
    assert svc.get("/health").status_code == 200
    assert svc.get("/speech/voices").status_code == 401
    assert svc.get("/speech/voices", headers={speech.TOKEN_HEADER: "geheim"}).json() == [{"id": "v1", "default": True}]


def test_loopback_check():
    assert speech_service._is_loopback("127.0.0.1") and speech_service._is_loopback("localhost")
    assert not speech_service._is_loopback("172.17.0.1") and not speech_service._is_loopback("0.0.0.0")

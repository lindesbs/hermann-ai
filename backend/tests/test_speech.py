"""Tests für das Sprachmodul. Eigene Mini-App ohne Token-Auth, nur der Speech-Router."""

import io
import wave

import av
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from huggingface_hub import try_to_load_from_cache

from app.api.routes import speech
from app.core.config import settings
from app.speech import cleanup

SENTENCE = "Was steht morgen in meinem Kalender?"

app = FastAPI()
app.include_router(speech.router, prefix="/api/v1")
client = TestClient(app)

whisper_cached = any(
    isinstance(try_to_load_from_cache(f"{org}/faster-whisper-{settings.whisper_model}", "model.bin"), str)
    for org in ["Systran", "mobiuslabsgmbh"]
)
needs_whisper = pytest.mark.skipif(not whisper_cached, reason="Whisper-Modell nicht im HF-Cache")
parakeet_cached = isinstance(
    try_to_load_from_cache("istupakov/parakeet-tdt-0.6b-v3-onnx", "encoder-model.int8.onnx"), str
)
needs_parakeet = pytest.mark.skipif(not parakeet_cached, reason="Parakeet-Modell nicht im HF-Cache")


@pytest.fixture(scope="module")
def wav_bytes() -> bytes:
    r = client.post("/api/v1/speech/synthesize", json={"text": SENTENCE})
    assert r.status_code == 200
    return r.content


def test_synthesize_returns_wav(wav_bytes):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        assert w.getnframes() / w.getframerate() > 1


def test_voices_default():
    voices = client.get("/api/v1/speech/voices").json()
    assert {"id": "de_DE-thorsten-medium", "default": True} in voices
    assert sum(v["default"] for v in voices) == 1


@pytest.mark.parametrize("text", ["", "   "])
def test_synthesize_empty_text(text):
    assert client.post("/api/v1/speech/synthesize", json={"text": text}).status_code == 422


def test_synthesize_unknown_voice():
    r = client.post("/api/v1/speech/synthesize", json={"text": "Hallo", "voice": "../nope"})
    assert r.status_code == 404


def test_transcribe_too_large():
    big = b"\0" * (speech.MAX_UPLOAD_BYTES + 1)
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.wav", big, "audio/wav")})
    assert r.status_code == 413


def test_transcribe_empty():
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.webm", b"", "audio/webm")})
    assert r.json()["text"] == ""


@pytest.fixture(autouse=True)
def no_cleanup_llm(monkeypatch):
    """Hier wird nur STT geprüft; die Nachbearbeitung testet test_speech_cleanup.py."""

    async def raw(text, mode):
        return {"text": text, "raw": text, "mode": mode, "timings": {"llm_ms": 0}}

    monkeypatch.setattr(cleanup, "process", raw)


def test_transcribe_garbage():
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.webm", b"kein audio", "audio/webm")})
    assert r.status_code == 422


def to_webm(wav: bytes) -> bytes:
    """WAV → webm/opus, wie es der Browser-MediaRecorder liefert."""
    out = io.BytesIO()
    with av.open(io.BytesIO(wav)) as src, av.open(out, "w", format="webm") as dst:
        stream = dst.add_stream("libopus", rate=48000)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
        for frame in src.decode(audio=0):
            for f in resampler.resample(frame):
                dst.mux(stream.encode(f))
        dst.mux(stream.encode(None))
    return out.getvalue()


@pytest.mark.parametrize(
    "engine", [pytest.param("parakeet", marks=needs_parakeet), pytest.param("whisper", marks=needs_whisper)]
)
@pytest.mark.parametrize("fmt", ["wav", "webm"])
def test_roundtrip(wav_bytes, fmt, engine, monkeypatch):
    monkeypatch.setattr(settings, "stt_engine", engine)
    data = wav_bytes if fmt == "wav" else to_webm(wav_bytes)
    r = client.post(
        "/api/v1/speech/transcribe", files={"file": (f"a.{fmt}", data, f"audio/{fmt}")}, data={"language": "de"}
    )
    assert r.status_code == 200
    body = r.json()
    assert body["language"] == "de" and body["duration"] > 1
    assert {"morgen", "kalender"} <= set(body["text"].lower().replace("?", "").split())

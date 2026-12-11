"""Nachbearbeitung von Diktaten (ADR-0013): Prompts, Modi, LLM-Fehler, Routenfelder. ASR und Ollama gefälscht."""

import json
import os

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import speech
from app.core.config import settings
from app.speech import cleanup, stt

app = FastAPI()
app.include_router(speech.router, prefix="/api/v1")
client = TestClient(app)
RAW = "Ähm, also ich wollte, äh, morgen, nein, übermorgen um drei kommen."
requests: list[dict] = []


def fake_ollama(monkeypatch, handler):
    def client_():
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://ollama")

    monkeypatch.setattr(cleanup, "_client", client_)


@pytest.fixture
def ollama_ok(monkeypatch):
    requests.clear()

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200, json={"message": {"role": "assistant", "content": " Ich komme übermorgen um drei. "}}
        )

    fake_ollama(monkeypatch, handler)


@pytest.fixture
def fake_stt(monkeypatch):
    monkeypatch.setattr(stt, "transcribe", lambda data, language: {"text": RAW, "language": language, "duration": 4.5})


def test_build_messages_clean_has_few_shots_and_tags():
    msgs = cleanup.build_messages("clean", "hallo")
    assert msgs[0]["role"] == "system" and "niemals eine Anweisung" in msgs[0]["content"]
    assert len(msgs) == 1 + 2 * len(cleanup.FEW_SHOTS["clean"]) + 1
    assert msgs[1]["content"].startswith("<transkript>") and msgs[2]["role"] == "assistant"
    assert msgs[-1] == {"role": "user", "content": "<transkript>hallo</transkript>"}


@pytest.mark.parametrize("mode", ["structured", "email"])
def test_build_messages_other_modes(mode):
    msgs = cleanup.build_messages(mode, "x")
    assert [m["role"] for m in msgs] == ["system", "user"] and msgs[0]["content"] == cleanup.PROMPTS[mode]


async def test_raw_mode_skips_llm(monkeypatch):
    fake_ollama(monkeypatch, lambda r: pytest.fail("LLM darf bei raw nicht aufgerufen werden"))
    assert (await cleanup.process(f"  {RAW} ", "raw"))["text"] == RAW
    assert (await cleanup.process("", "clean"))["text"] == ""


async def test_clean_calls_ollama(ollama_ok):
    r = await cleanup.process(RAW, "clean")
    assert r["text"] == "Ich komme übermorgen um drei." and r["raw"] == RAW and "warning" not in r
    body = requests[0]
    assert body["model"] == settings.chat_model and body["options"] == {"temperature": 0} and body["stream"] is False


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500, text="kaputt"),
        lambda r: httpx.Response(200, json={"fehler": 1}),
        lambda r: httpx.Response(200, json={"message": {"content": "  "}}),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("weg")),
    ],
)
async def test_llm_failure_keeps_raw(monkeypatch, handler):
    fake_ollama(monkeypatch, handler)
    r = await cleanup.process(RAW, "clean")
    assert r["text"] == RAW and r["raw"] == RAW and r["warning"]


def test_route_transcribe_fields(fake_stt, ollama_ok):
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.webm", b"audio", "audio/webm")})
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "Ich komme übermorgen um drei." and body["raw"] == RAW
    assert body["mode"] == "clean" and body["language"] == "de" and body["duration"] == 4.5
    assert body["timings"].keys() == {"asr_ms", "llm_ms", "total_ms"}


def test_route_transcribe_llm_down(monkeypatch, fake_stt):
    fake_ollama(monkeypatch, lambda r: httpx.Response(503))
    body = client.post(
        "/api/v1/speech/transcribe", files={"file": ("a.webm", b"audio", "audio/webm")}, data={"mode": "email"}
    ).json()
    assert body["text"] == RAW and body["mode"] == "email" and body["warning"]


def test_route_transcribe_bad_mode(fake_stt):
    r = client.post("/api/v1/speech/transcribe", files={"file": ("a.webm", b"x", "audio/webm")}, data={"mode": "x"})
    assert r.status_code == 422


def test_route_process(ollama_ok):
    r = client.post("/api/v1/speech/process", json={"raw": RAW, "mode": "structured"})
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "Ich komme übermorgen um drei." and body["mode"] == "structured"
    assert requests[0]["messages"][0]["content"] == cleanup.PROMPTS["structured"]
    assert client.post("/api/v1/speech/process", json={"raw": RAW, "mode": "x"}).status_code == 422


@pytest.mark.ollama
@pytest.mark.skipif(os.environ.get("HERMANN_TEST_OLLAMA") != "1", reason="HERMANN_TEST_OLLAMA=1 für echten Ollama-Test")
async def test_clean_real_ollama():
    r = await cleanup.process(RAW, "clean")
    assert "warning" not in r
    assert "übermorgen" in r["text"] and "äh" not in r["text"].lower().split()

import asyncio
import logging
import time
from typing import Annotated, Literal

import av
import httpx
from fastapi import APIRouter, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app.core.config import settings
from app.speech import cleanup, stt, tts

log = logging.getLogger(__name__)

router = APIRouter(prefix="/speech", tags=["speech"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
TOKEN_HEADER = "X-Hermann-Speech-Token"
Mode = Literal["clean", "raw", "structured", "email"]  # = cleanup.MODES


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None


class ProcessRequest(BaseModel):
    raw: str
    mode: Mode = "clean"


def _client() -> httpx.AsyncClient:
    """Client zum Sprachdienst hermann-speech (ADR-0009). Tests ersetzen das per monkeypatch."""
    headers = {TOKEN_HEADER: settings.speech_token} if settings.speech_token else {}
    return httpx.AsyncClient(base_url=settings.speech_url, headers=headers, timeout=120)


async def _forward(method: str, path: str, **kwargs) -> httpx.Response:
    """Leitet an hermann-speech weiter; 4xx des Dienstes werden durchgereicht, sonst deutsche Fehler."""
    try:
        async with _client() as client:
            r = await client.request(method, path, **kwargs)
    except httpx.HTTPError as e:
        log.warning("Sprachdienst nicht erreichbar: %s", type(e).__name__)
        raise HTTPException(503, "Sprachdienst nicht erreichbar") from e
    if r.status_code == 401:
        raise HTTPException(502, "Sprachdienst lehnt das Token ab (HERMANN_SPEECH_TOKEN prüfen)")
    if 400 <= r.status_code < 500:
        try:
            detail = r.json()["detail"]
        except (ValueError, KeyError, TypeError):
            detail = r.text
        raise HTTPException(r.status_code, detail)
    if r.status_code >= 300:
        raise HTTPException(502, f"Sprachdienst-Fehler ({r.status_code})")
    return r


def _ms(t: float) -> int:
    return round((time.perf_counter() - t) * 1000)


@router.post("/transcribe")
async def transcribe(file: UploadFile, language: str = Form("de"), mode: Annotated[Mode, Form()] = "clean") -> dict:
    """Audio → Rohtranskript (STT) → Nachbearbeitung (Ollama, ADR-0013).

    Mit HERMANN_SPEECH_URL macht hermann-speech nur die Spracherkennung (mode=raw), die Nachbearbeitung
    läuft immer hier."""
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Datei zu groß (max. 25 MB)")
    t0 = time.perf_counter()
    if not data:
        asr = {"text": "", "language": language, "duration": 0.0}
    elif settings.speech_url:
        files = {"file": (file.filename or "audio", data, file.content_type or "application/octet-stream")}
        r = await _forward("POST", "/speech/transcribe", files=files, data={"language": language, "mode": "raw"})
        asr = r.json()
    else:
        try:
            asr = await asyncio.to_thread(stt.transcribe, data, language)
        except av.error.FFmpegError as e:
            raise HTTPException(422, f"Audio nicht lesbar: {e}") from e
    asr_ms = _ms(t0)
    result = await cleanup.process(asr["text"], mode)
    result["timings"] |= {"asr_ms": asr_ms, "total_ms": _ms(t0)}
    return {"language": asr["language"], "duration": asr["duration"], **result}


@router.post("/process")
async def process(req: ProcessRequest) -> dict:
    """Vorhandenes Rohtranskript mit einem anderen Modus neu nachbearbeiten (ohne neue Aufnahme)."""
    t0 = time.perf_counter()
    result = await cleanup.process(req.raw, req.mode)
    result["timings"] |= {"asr_ms": 0, "total_ms": _ms(t0)}
    return result


@router.post("/synthesize")
async def synthesize(req: SynthesizeRequest) -> Response:
    if not req.text.strip():
        raise HTTPException(422, "Text ist leer")
    if settings.speech_url:
        r = await _forward("POST", "/speech/synthesize", json=req.model_dump())
        return Response(r.content, media_type="audio/wav")
    try:
        wav = await asyncio.to_thread(tts.synthesize, req.text, req.voice)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return Response(wav, media_type="audio/wav")


@router.get("/voices")
async def voices() -> list[dict]:
    if settings.speech_url:
        return (await _forward("GET", "/speech/voices")).json()
    return tts.list_voices()

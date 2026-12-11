import asyncio
import logging

import av
import httpx
from fastapi import APIRouter, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app.core.config import settings
from app.speech import stt, tts

log = logging.getLogger(__name__)

router = APIRouter(prefix="/speech", tags=["speech"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
TOKEN_HEADER = "X-Hermann-Speech-Token"


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None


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


@router.post("/transcribe")
async def transcribe(file: UploadFile, language: str = Form("de")) -> dict:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Datei zu groß (max. 25 MB)")
    if not data:
        return {"text": "", "language": language, "duration": 0.0}
    if settings.speech_url:
        files = {"file": (file.filename or "audio", data, file.content_type or "application/octet-stream")}
        return (await _forward("POST", "/speech/transcribe", files=files, data={"language": language})).json()
    try:
        return await asyncio.to_thread(stt.transcribe, data, language)
    except av.error.FFmpegError as e:
        raise HTTPException(422, f"Audio nicht lesbar: {e}") from e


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

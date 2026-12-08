import asyncio

import av
from fastapi import APIRouter, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app.speech import stt, tts

router = APIRouter(prefix="/speech", tags=["speech"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1)
    voice: str | None = None


@router.post("/transcribe")
async def transcribe(file: UploadFile, language: str = Form("de")) -> dict:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Datei zu groß (max. 25 MB)")
    if not data:
        return {"text": "", "language": language, "duration": 0.0}
    try:
        return await asyncio.to_thread(stt.transcribe, data, language)
    except av.error.FFmpegError as e:
        raise HTTPException(422, f"Audio nicht lesbar: {e}") from e


@router.post("/synthesize")
async def synthesize(req: SynthesizeRequest) -> Response:
    if not req.text.strip():
        raise HTTPException(422, "Text ist leer")
    try:
        wav = await asyncio.to_thread(tts.synthesize, req.text, req.voice)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return Response(wav, media_type="audio/wav")


@router.get("/voices")
async def voices() -> list[dict]:
    return tts.list_voices()

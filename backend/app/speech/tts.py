"""Text-to-Speech mit Piper auf der CPU (ADR-0002): hält die GPU frei und ist trotzdem schneller als Echtzeit."""

import io
import threading
import wave
from functools import cache
from pathlib import Path

from app.core.config import settings

_REPO_VOICES = Path(__file__).resolve().parents[3] / "eval/models/piper"
_lock = threading.Lock()


def voices_dir() -> Path:
    d = settings.data_dir / "voices"
    return d if d.is_dir() else _REPO_VOICES


def list_voices() -> list[dict]:
    return [{"id": p.stem, "default": p.stem == settings.piper_voice} for p in sorted(voices_dir().glob("*.onnx"))]


@cache
def _load(voice_id: str):
    from piper_tts import PiperVoice

    return PiperVoice.load(str(voices_dir() / f"{voice_id}.onnx"), use_cuda=False)


def synthesize(text: str, voice: str | None = None) -> bytes:
    """Text → WAV-Bytes. Unbekannte Stimme → ValueError."""
    voice = voice or settings.piper_voice
    if voice not in {v["id"] for v in list_voices()}:
        raise ValueError(f"Unbekannte Stimme: {voice}")
    buf = io.BytesIO()
    with _lock, wave.open(buf, "wb") as w:
        _load(voice).synthesize_wav(text, w)
    return buf.getvalue()

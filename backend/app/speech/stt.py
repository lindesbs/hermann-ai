"""Speech-to-Text mit faster-whisper (ADR-0002). Modell wird beim ersten Aufruf geladen."""

import ctypes
import io
import logging
import sys
import threading
from pathlib import Path

from app.core.config import settings

log = logging.getLogger(__name__)

_model = None
_load_lock = threading.Lock()
_gpu_lock = threading.Lock()  # eine Transkription gleichzeitig – GPU wird mit Ollama geteilt


def _preload_cuda_libs() -> None:
    """CUDA-Bibliotheken aus den pip-Paketen nvidia-cublas-cu12 / nvidia-cudnn-cu12 laden (statt LD_LIBRARY_PATH)."""
    for lib in ["cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12", "cudnn/lib/libcudnn.so.9"]:
        for sp in map(Path, sys.path):
            if (sp / "nvidia" / lib).exists():
                ctypes.CDLL(str(sp / "nvidia" / lib), mode=ctypes.RTLD_GLOBAL)
                break


def get_model():
    global _model
    with _load_lock:
        if _model is None:
            _preload_cuda_libs()  # muss vor dem Import von ctranslate2 passieren
            from faster_whisper import WhisperModel

            if settings.whisper_device == "cuda":
                try:
                    _model = WhisperModel(settings.whisper_model, device="cuda", compute_type="float16")
                except Exception as e:  # noqa: BLE001 – z. B. keine GPU, VRAM voll, CUDA-Libs fehlen
                    log.warning("Whisper auf CUDA nicht verfügbar (%s) – Fallback auf CPU int8", e)
            if _model is None:
                _model = WhisperModel(settings.whisper_model, device="cpu", compute_type="int8")
    return _model


def transcribe(
    audio_bytes: bytes, language: str = "de", hotwords: str | None = None, initial_prompt: str | None = None
) -> dict:
    """Audio (webm/opus, wav, ogg, mp3 – Dekodierung via PyAV) → {"text", "language", "duration"}."""
    model = get_model()
    with _gpu_lock:
        segments, info = model.transcribe(
            io.BytesIO(audio_bytes),
            language=language,
            beam_size=5,
            vad_filter=True,
            hotwords=hotwords,
            initial_prompt=initial_prompt,
        )
        text = " ".join(s.text.strip() for s in segments).strip()  # Generator: Dekodieren passiert erst hier
    return {"text": text, "language": info.language, "duration": round(info.duration, 2)}

"""Speech-to-Text: Parakeet TDT über onnx-asr (Standard, ADR-0013) oder faster-whisper (ADR-0002).

Modelle werden beim ersten Aufruf geladen (HF-Cache) und bleiben im Speicher. Auswahl: HERMANN_STT_ENGINE.
"""

import ctypes
import io
import logging
import sys
import threading
from pathlib import Path

import av
import numpy as np

from app.core.config import settings

log = logging.getLogger(__name__)

_model = None
_parakeet = None
_vad = None
_load_lock = threading.Lock()
_gpu_lock = threading.Lock()  # eine Transkription gleichzeitig – GPU wird mit Ollama geteilt
SAMPLE_RATE = 16_000
VAD_FROM_S = 180  # länger: Silero-VAD-Abschnitte (ab ~9 min scheitert ein Durchlauf, Laufzeit wächst quadratisch)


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


def get_parakeet():
    global _parakeet, _vad
    with _load_lock:
        if _parakeet is None:
            import onnx_asr

            # CPU: lässt den VRAM für Ollama frei (ADR-0013). Kein INT8 – liefert mit onnxruntime 1.32 nur Unsinn
            # („Hollow have mistraed.“), FP32 ist ebenso schnell (0,3 s für 4 s Audio).
            _parakeet = onnx_asr.load_model(settings.parakeet_model, providers=["CPUExecutionProvider"])
            _vad = onnx_asr.load_vad("silero", providers=["CPUExecutionProvider"])
    return _parakeet, _vad


def decode(audio_bytes: bytes) -> np.ndarray:
    """Beliebiges Audio (PyAV) → 16 kHz mono float32. Nicht lesbar → av.error.FFmpegError."""
    with av.open(io.BytesIO(audio_bytes)) as container:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
        frames = [f for frame in container.decode(audio=0) for f in resampler.resample(frame)]
        frames += resampler.resample(None)
    if not frames:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate([f.to_ndarray().reshape(-1) for f in frames]).astype(np.float32)


def _transcribe_parakeet(audio_bytes: bytes, language: str) -> dict:
    audio = decode(audio_bytes)
    duration = len(audio) / SAMPLE_RATE
    if duration < 0.1:
        return {"text": "", "language": language, "duration": round(duration, 2)}
    model, vad = get_parakeet()
    with _gpu_lock:
        if duration > VAD_FROM_S:
            text = " ".join(s.text.strip() for s in model.with_vad(vad).recognize(audio, sample_rate=SAMPLE_RATE))
        else:
            text = model.recognize(audio, sample_rate=SAMPLE_RATE)
    # Parakeet v3 erkennt die Sprache selbst; `language` wird nur durchgereicht
    return {"text": text.strip(), "language": language, "duration": round(duration, 2)}


def transcribe(
    audio_bytes: bytes, language: str = "de", hotwords: str | None = None, initial_prompt: str | None = None
) -> dict:
    """Audio (webm/opus, wav, ogg, mp3 – Dekodierung via PyAV) → {"text", "language", "duration"}.

    hotwords/initial_prompt wirken nur bei Whisper."""
    if settings.stt_engine != "whisper":
        return _transcribe_parakeet(audio_bytes, language)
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

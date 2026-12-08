"""Phase 0: Sprach-Pipeline testen – Piper (TTS) und faster-whisper (STT), lokal auf der GPU.

Läuft in eigener Umgebung (faster-whisper/ctranslate2 hat noch keine Wheels für Python 3.14):
    uv venv -p 3.12 eval/.venv-speech && VIRTUAL_ENV=eval/.venv-speech uv pip install faster-whisper piper-tts
    eval/.venv-speech/bin/python -m piper.download_voices --download-dir eval/models/piper de_DE-thorsten-high ...
    eval/.venv-speech/bin/python eval/speech_eval.py

1. Piper erzeugt die Testsätze mit jeder Stimme (Echtzeitfaktor RTF = Rechenzeit / Audiolänge).
2. Whisper-Modelle transkribieren diese Audios (WER gegen Originaltext, RTF, VRAM).
Eigene Aufnahmen: eval/audio/<name>.wav + eval/audio/<name>.txt (Referenztext) werden zusätzlich transkribiert.
Hinweis: TTS→STT-Rundlauf ist ein Mindesttest; echte Mikrofonaufnahmen sind aussagekräftiger.
"""
import ctypes
import gc
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

# CUDA-Bibliotheken aus den pip-Paketen nvidia-cublas-cu12 / nvidia-cudnn-cu12 vorladen (statt LD_LIBRARY_PATH).
for lib in ["cublas/lib/libcublasLt.so.12", "cublas/lib/libcublas.so.12", "cudnn/lib/libcudnn.so.9"]:
    for sp in map(Path, sys.path):
        if (sp / "nvidia" / lib).exists():
            ctypes.CDLL(str(sp / "nvidia" / lib), mode=ctypes.RTLD_GLOBAL)
            break

from faster_whisper import WhisperModel
from piper import PiperVoice

HERE = Path(__file__).parent
VOICES = sorted((HERE / "models/piper").glob("*.onnx"))
OUT = HERE / "results/tts"
WHISPER = ["small", "medium", "large-v3-turbo", "large-v3"]
SENTENCES = [
    "Was steht morgen in meinem Kalender?",
    "Trag mir für Freitag um vierzehn Uhr einen Termin beim Zahnarzt ein.",
    "Wie ist der aktuelle Entwicklungsstand von AgentForge?",
    "Welche Abhängigkeiten im Composer-Projekt sollten aktualisiert werden?",
    "Erinnere mich bitte am Donnerstag daran, die Steuererklärung abzugeben.",
    "Fasse mir die wichtigsten Punkte aus dem Mietvertrag zusammen.",
]


def words(t):
    return re.sub(r"[^\wäöüß ]", " ", t.lower()).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
    return d[len(h)] / max(len(r), 1)


def duration(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def gpu_mb():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True).stdout
    return int(out.split()[0])


def tts():
    OUT.mkdir(parents=True, exist_ok=True)
    samples = []
    print("| Stimme | Ø RTF (kleiner = schneller) |\n|---|---|")
    for v in VOICES:
        voice = PiperVoice.load(str(v), use_cuda=False)  # CPU reicht und hält die GPU frei
        rtfs = []
        for i, s in enumerate(SENTENCES):
            path = OUT / f"{v.stem}_{i}.wav"
            t = time.monotonic()
            with wave.open(str(path), "wb") as w:
                voice.synthesize_wav(s, w)
            rtfs.append((time.monotonic() - t) / duration(path))
            samples.append((path, s))
        print(f"| {v.stem} | {sum(rtfs) / len(rtfs):.3f} |")
    for wav in sorted((HERE / "audio").glob("*.wav")):
        samples.append((wav, wav.with_suffix(".txt").read_text()))
    return samples


def stt(samples):
    print("\n| Whisper | Ø WER | Ø WER eigene Aufnahmen | Ø RTF | VRAM MB |\n|---|---|---|---|---|")
    for name in WHISPER:
        base = gpu_mb()
        model = WhisperModel(name, device="cuda", compute_type="float16")
        model.transcribe(str(samples[0][0]), language="de")  # Warmup
        wers, own, rtfs = [], [], []
        for path, ref in samples:
            t = time.monotonic()
            segs, _ = model.transcribe(str(path), language="de", beam_size=5, vad_filter=True)
            hyp = " ".join(s.text for s in segs)
            rtfs.append((time.monotonic() - t) / duration(path))
            (own if path.parent.name == "audio" else wers).append(wer(ref, hyp))
            if wers and wers[-1] > 0.2 and path.parent.name != "audio":
                print(f"|  ↳ {path.stem}: {hyp.strip()!r} | | | | |")
        mb = gpu_mb() - base
        avg = lambda xs: f"{sum(xs) / len(xs):.1%}" if xs else "–"
        print(f"| {name} | {avg(wers)} | {avg(own)} | {sum(rtfs) / len(rtfs):.3f} | {mb} |", flush=True)
        del model
        gc.collect()
        time.sleep(2)


if __name__ == "__main__":
    stt(tts())

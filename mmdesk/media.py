"""Hearing a video: fetch, decode, transcribe. Shared by the reels and the catalogue scripts.

Nothing here talks to a cloud service. The audio is decoded by ffmpeg and transcribed on this
machine by faster-whisper, and every segment keeps the second it was said at.

On Windows, ctranslate2 loads its CUDA libraries (cublas, cudnn) lazily from the PATH, and they
are not always where it looks: a torch install keeps them under ``torch/lib``. `make_model` tries
the folders `mmdesk.gpu` knows about — including one named by ``MMDESK_CUDA_LIB`` — and falls back
to the CPU when none of them works, saying so.
"""

from __future__ import annotations

import contextlib
import importlib
import shutil
import subprocess
import sys
import wave
from pathlib import Path

INITIAL_PROMPT = "Stock Talk Live, tickers, risk reward, position sizing, NYSE, NASDAQ."
MEDIA_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".m4a", ".opus", ".ogg", ".mp3", ".wav",
             ".aac", ".flac"}


def ytdlp_command(tool: str = "yt-dlp") -> list[str]:
    """How to reach yt-dlp: the one on the PATH, else the one installed beside this interpreter."""
    if shutil.which(tool):
        return [tool]
    with contextlib.suppress(ImportError):
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    raise RuntimeError("yt-dlp is not installed: pip install -r requirements-reels.txt")


def find_media(folder: Path, stem: str) -> Path | None:
    """The media file for `stem` in `folder`, whatever its extension."""
    return next((p for p in sorted(folder.glob(f"{stem}.*")) if p.suffix.lower() in MEDIA_EXT), None)


def to_wav(path: Path, workdir: Path) -> Path:
    """16 kHz mono PCM: what the model expects, decoded by ffmpeg from whatever the file is."""
    workdir.mkdir(parents=True, exist_ok=True)
    wav = workdir / (path.stem + ".wav")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(path),
         "-vn", "-ar", "16000", "-ac", "1", "-sample_fmt", "s16", str(wav)],
        check=True, capture_output=True, timeout=1800,
    )
    return wav


def load_wav(path: Path):
    import numpy as np

    with wave.open(str(path), "rb") as fh:
        if fh.getnchannels() != 1 or fh.getframerate() != 16000 or fh.getsampwidth() != 2:
            raise RuntimeError(f"{path.name} is not 16 kHz mono 16-bit")
        raw = fh.readframes(fh.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def make_model(name: str, device: str = "auto"):
    """A faster-whisper model, on the GPU when that works and on the CPU when it does not."""
    from faster_whisper import WhisperModel

    if device in ("auto", "cuda"):
        try:
            from mmdesk import gpu

            gpu.enable_cuda_dlls()
            if gpu.cuda_available():
                return WhisperModel(name, device="cuda", compute_type="float16"), f"{name}/cuda"
            if device == "cuda":
                raise RuntimeError("no CUDA device is visible to ctranslate2")
        except Exception as exc:
            print(f"gpu unavailable ({type(exc).__name__}: {str(exc)[:120]}); using the cpu",
                  file=sys.stderr)
            if device == "cuda":
                raise
    return WhisperModel(name, device="cpu", compute_type="int8"), f"{name}/cpu"


def transcribe(path: Path, model, workdir: Path, language: str = "en",
               batch_size: int = 0) -> dict:
    """Timestamped segments for one audio or video file, or a clear error. Never a guess.

    `batch_size` above zero uses faster-whisper's batched pipeline, which is several times faster
    on a GPU and meant for long recordings; a short reel does not need it.
    """
    wav = to_wav(path, workdir)
    try:
        audio = load_wav(wav)
        if batch_size:
            from faster_whisper import BatchedInferencePipeline

            segments, info = BatchedInferencePipeline(model=model).transcribe(
                audio, language=language, batch_size=batch_size, vad_filter=True,
                initial_prompt=INITIAL_PROMPT)
        else:
            segments, info = model.transcribe(
                audio, language=language, vad_filter=True, beam_size=5,
                initial_prompt=INITIAL_PROMPT)
        rows = [{"start": round(float(s.start), 2), "end": round(float(s.end), 2),
                 "text": s.text.strip()} for s in segments if s.text.strip()]
    finally:
        # The decoded audio is a by-product; the file it came from is the record.
        wav.unlink(missing_ok=True)
    return {"segments": rows, "duration": round(float(info.duration or 0), 1),
            "language": info.language,
            "language_probability": round(float(info.language_probability or 0), 2)}


def legacy_windowing():
    """The windowing the first transcripts were cut with, loaded from the file that cut them."""
    root = Path(__file__).resolve().parent.parent / "legacy" / "build_index.py"
    spec = importlib.util.spec_from_file_location("mmdesk_legacy_build_index", root)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

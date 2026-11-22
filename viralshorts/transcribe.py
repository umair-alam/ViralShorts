import os
import site
import warnings

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
warnings.filterwarnings("ignore", module="huggingface_hub")
import sys
import time
from pathlib import Path

from .util import log, read_json, run, write_json


def _add_cuda_dlls() -> None:
    """Make pip-installed CUDA libs (nvidia-cublas-cu12 / nvidia-cudnn-cu12) loadable on Windows."""
    bases = list(site.getsitepackages()) + [site.getusersitepackages(), str(Path(sys.prefix) / "Lib" / "site-packages")]
    for base in bases:
        nv = Path(base) / "nvidia"
        if not nv.is_dir():
            continue
        for b in nv.glob("*/bin"):
            try:
                os.add_dll_directory(str(b))
            except (OSError, AttributeError):
                pass
            os.environ["PATH"] = str(b) + os.pathsep + os.environ.get("PATH", "")


def extract_audio(video: Path, wav: Path) -> None:
    if wav.exists():
        return
    log("Extracting audio...")
    run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav])


def _run_whisper(wav: Path, model_name: str, device: str, compute: str, language: str, duration: float) -> dict:
    from faster_whisper import WhisperModel

    log(f"Transcribing with {model_name} on {device} ({compute})...")
    model = WhisperModel(model_name, device=device, compute_type=compute)
    segments, info = model.transcribe(
        str(wav), language=language or None, vad_filter=True, word_timestamps=True,
        beam_size=5, condition_on_previous_text=False,
    )
    out, t0, last_pct = [], time.time(), -10
    for seg in segments:
        words = [{"s": round(w.start, 2), "e": round(w.end, 2), "w": w.word.strip()}
                 for w in (seg.words or []) if w.word.strip()]
        out.append({"start": round(seg.start, 2), "end": round(seg.end, 2),
                    "text": seg.text.strip(), "words": words})
        pct = int(100 * seg.end / max(duration, 1))
        if pct >= last_pct + 10:
            last_pct = pct
            log(f"  transcribed {pct}% ({time.time() - t0:.0f}s)")
    return {"language": info.language, "segments": out}


def transcribe(wav: Path, out_json: Path, cfg: dict, duration: float) -> dict:
    if out_json.exists():
        log("Using cached transcript")
        return read_json(out_json)
    tc = cfg["transcribe"]
    _add_cuda_dlls()
    try:
        import ctranslate2
        has_cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        has_cuda = False
    result = None
    if has_cuda:
        try:
            result = _run_whisper(wav, tc["model"], "cuda", "float16", tc.get("language", ""), duration)
        except Exception as e:
            log(f"GPU transcription failed ({e}); falling back to CPU. Run setup.bat to install CUDA libs.")
    if result is None:
        result = _run_whisper(wav, tc.get("cpu_model", "small"), "cpu", "int8", tc.get("language", ""), duration)
    write_json(out_json, result)
    return result


def all_words(transcript: dict) -> list[dict]:
    words = [w for s in transcript["segments"] for w in s["words"]]
    words.sort(key=lambda w: w["s"])
    return words

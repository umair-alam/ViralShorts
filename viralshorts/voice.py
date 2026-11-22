import asyncio
import time
from pathlib import Path

from .util import log, probe, run


def synth(text: str, path: Path, voice: str, rate: str) -> float | None:
    """Generate speech with Microsoft Edge neural voices (free). Returns duration or None.

    The service intermittently rejects its own rate parameter, so speech is generated at normal
    speed and sped up locally with ffmpeg's atempo.
    """
    import edge_tts

    if not text or not text.strip():
        return None
    try:
        tempo = 1 + float(str(rate or "0").strip().rstrip("%").lstrip("+")) / 100
    except ValueError:
        tempo = 1.0
    tempo = max(0.5, min(2.0, tempo))
    raw = path.with_suffix(".raw.mp3")
    backup = "en-US-ChristopherNeural" if voice != "en-US-ChristopherNeural" else "en-US-GuyNeural"
    voices = [voice, voice, backup, voice, backup]  # the free service sometimes refuses one voice for a while
    for attempt, v in enumerate(voices):
        try:
            asyncio.run(edge_tts.Communicate(text.strip(), v).save(str(raw)))
            if abs(tempo - 1) > 0.01:
                run(["ffmpeg", "-y", "-i", raw, "-filter:a", f"atempo={tempo:.3f}", path])
                raw.unlink(missing_ok=True)
            else:
                raw.replace(path)
            return probe(path)["duration"]
        except Exception as e:
            if attempt == len(voices) - 1:
                log(f"  Voice generation failed, clip will have no voice line: {e}")
            else:
                time.sleep(2.0 * (attempt + 1))
    raw.unlink(missing_ok=True)
    return None

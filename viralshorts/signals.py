"""Non-transcript hype signals: audio loudness spikes and live-chat activity spikes."""
import json
import wave
from pathlib import Path

import numpy as np

from .util import log


def loudness_per_sec(wav_path: Path) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        vals = []
        while True:
            buf = w.readframes(sr * 60)
            if not buf:
                break
            x = np.frombuffer(buf, dtype=np.int16).astype(np.float32) / 32768.0
            n = len(x) // sr
            if n == 0:
                break
            rms = np.sqrt(np.mean(x[: n * sr].reshape(n, sr) ** 2, axis=1) + 1e-10)
            vals.append(20 * np.log10(rms))
    return np.concatenate(vals) if vals else np.zeros(1)


def _chat_text(action: dict) -> str:
    try:
        item = action["addChatItemAction"]["item"]
        r = item.get("liveChatTextMessageRenderer") or item.get("liveChatPaidMessageRenderer") or {}
        return "".join(run.get("text", "") for run in r.get("message", {}).get("runs", []))
    except (KeyError, TypeError):
        return ""


def chat_per_sec(chat_path: str | None, duration: float):
    """Returns (counts per second, {second: [messages]})."""
    n = int(duration) + 1
    counts = np.zeros(n)
    msgs: dict[int, list[str]] = {}
    if not chat_path or not Path(chat_path).exists():
        return counts, msgs
    with open(chat_path, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
                r = d["replayChatItemAction"]
                t = int(int(r["videoOffsetTimeMsec"]) / 1000)
            except (ValueError, KeyError):
                continue
            if 0 <= t < n:
                for a in r.get("actions", []):
                    counts[t] += 1
                    txt = _chat_text(a)
                    if txt:
                        msgs.setdefault(t, []).append(txt[:60])
    log(f"Loaded {int(counts.sum())} chat messages")
    return counts, msgs


def _z(x: np.ndarray, win: int) -> np.ndarray:
    if len(x) < 3 or np.std(x) == 0:
        return np.zeros_like(x)
    k = np.ones(win) / win
    s = np.convolve(x, k, mode="same")
    # compare against a slow local baseline (5 min) so quiet/loud sections both get peaks
    base = np.convolve(x, np.ones(300) / 300, mode="same") if len(x) > 300 else np.full_like(x, x.mean())
    d = s - base
    return (d - d.mean()) / (d.std() + 1e-9)


def peaks(z: np.ndarray, k: int, min_gap: int, thresh: float = 1.5) -> list[tuple[int, float]]:
    order = np.argsort(-z)
    out: list[tuple[int, float]] = []
    for i in order:
        if z[i] < thresh or len(out) >= k:
            break
        if all(abs(i - j) >= min_gap for j, _ in out):
            out.append((int(i), float(z[i])))
    return sorted(out)


def compute(wav_path: Path, chat_path: str | None, duration: float) -> dict:
    loud = loudness_per_sec(wav_path)
    loud_z = _z(loud, 3)
    chat, msgs = chat_per_sec(chat_path, duration)
    chat_z = _z(chat, 6) if chat.sum() > 50 else np.zeros_like(chat)
    n = min(len(loud_z), len(chat_z))
    combined = loud_z[:n] + 1.3 * chat_z[:n]
    per_hour = max(8, int(duration / 3600 * 25))
    comb = peaks(combined, per_hour, 30, 1.5) or peaks(combined, 3, 30, -99.0)  # calm video: loudest points
    return {
        "loud_peaks": peaks(loud_z, per_hour, 20, 2.0),
        "chat_peaks": peaks(chat_z, per_hour, 20, 2.0),
        "combined_peaks": comb,
        "chat_msgs": msgs,
        "chat_z": chat_z,
    }


def replay_peaks(heatmap: list | None, k: int = 10) -> list[tuple[float, float, float]]:
    """Spikes in YouTube's "Most replayed" graph: (start, end, strength 0-1). The graph always starts high
    (everyone sees the opening), so the first 3% is ignored. A peak must stand clearly above the typical
    level of the video; neighbouring high segments are merged into one span."""
    if not heatmap or len(heatmap) < 10:
        return []
    starts = np.array([h[0] for h in heatmap])
    ends = np.array([h[1] for h in heatmap])
    v = np.array([h[2] for h in heatmap], dtype=float)
    dur = ends[-1]
    ok = starts >= dur * 0.03
    base, spread = np.median(v[ok]), np.std(v[ok]) + 1e-6
    thresh = max(base + 1.0 * spread, base * 1.25)
    out, i = [], 0
    while i < len(v):
        if ok[i] and v[i] >= thresh:
            j = i
            while j + 1 < len(v) and v[j + 1] >= thresh:
                j += 1
            top = float(v[i:j + 1].max())
            out.append((float(starts[i]), float(ends[j]), round(float((top - base) / (1 - base + 1e-6)), 2)))
            i = j + 1
        else:
            i += 1
    return sorted(sorted(out, key=lambda p: -p[2])[:k])

"""Smart 9:16 tracking crop for landscape gameplay.

Samples the clip at a few frames per second and finds where the action is. Local motion counts, with the
camera's own panning removed. The crop is pulled gently toward the centre, where third-person games keep
the player. The path is then smoothed so it holds still, ignores small movements and pans at a limited speed.
If the action is too spread out to fit in a vertical strip, the clip is flagged "wide" so the caller
can fall back to the blur layout.
"""
import subprocess
from pathlib import Path

import numpy as np

from .util import log, read_json, write_json

FPS = 4          # analysis samples per second
PW = 320         # analysis frame width (pixels)


def _frames(src: Path, start: float, dur: float, ph: int):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
           "-vf", f"fps={FPS},scale={PW}:{ph}:flags=area,format=gray", "-f", "rawvideo", "pipe:"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (PW * ph)
    return np.frombuffer(raw[: n * PW * ph], np.uint8).reshape(n, ph, PW).astype(np.float32)


def _median(x: np.ndarray, k: int) -> np.ndarray:
    pad = np.pad(x, k // 2, mode="edge")
    return np.array([np.median(pad[i:i + k]) for i in range(len(x))])


def _gauss(x: np.ndarray, sigma: float) -> np.ndarray:
    r = int(sigma * 3)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    return np.convolve(np.pad(x, r, mode="edge"), k, mode="valid")


def _rdp(t: np.ndarray, x: np.ndarray, tol: float) -> list[int]:
    """Indices of the points that keep the path within tol (Ramer-Douglas-Peucker)."""
    keep = {0, len(t) - 1}
    stack = [(0, len(t) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        line = x[a] + (x[b] - x[a]) * (t[a + 1:b] - t[a]) / (t[b] - t[a])
        err = np.abs(x[a + 1:b] - line)
        i = int(np.argmax(err))
        if err[i] > tol:
            m = a + 1 + i
            keep.add(m)
            stack += [(a, m), (m, b)]
    return sorted(keep)


def analyse(src: Path, start: float, end: float, W: int, H: int, crop_w: int, mask, tc: dict) -> dict:
    ph = max(2, int(round(PW * H / W / 2)) * 2)
    fr = _frames(src, start, end - start, ph)
    sx = PW / W
    cwp = max(4, int(round(crop_w * sx)))
    centre = PW / 2
    if len(fr) < 3 or cwp >= PW:
        return {"wide": False, "keys": [[start, W / 2], [end, W / 2]], "active": 0, "motion": 0, "wide_share": 0}

    import cv2
    region = np.ones((ph, PW), np.float32)
    if mask:  # never track the facecam (it always moves)
        x, y, w, h = mask
        region[max(0, int(y * sx) - 2):int((y + h) * sx) + 2, max(0, int(x * sx) - 2):int((x + w) * sx) + 2] = 0
    region[: int(ph * 0.04)] = 0       # thin borders: letterboxing / ticker noise
    region[-int(ph * 0.04):] = 0

    pull = tc.get("centre_pull", 0.6)
    targets, fracs, active, panning = [], [], [], 0
    xc = np.arange(PW - cwp + 1) + cwp / 2
    prior = pull * ((xc - centre) / centre) ** 2
    for i in range(1, len(fr)):
        d = cv2.GaussianBlur(np.abs(fr[i] - fr[i - 1]), (5, 5), 0) * region
        col = d.sum(axis=0)
        # Moving camera (third-person chase cam, flying, driving): the whole world scrolls while the player
        # stays put in the middle, so motion points AWAY from the subject. Hold the centre instead.
        cols = np.sort(col)
        moving_cam = cols[len(cols) // 4] > 0.3 * (col.mean() + 1e-6)
        panning += moving_cam
        res = np.maximum(col - np.median(col), 0)   # remove leftover global shake
        if moving_cam or res.sum() / (ph * PW) < 0.5:  # camera moving, or nothing local is moving
            targets.append(None)
            continue
        box = np.convolve(res / res.sum(), np.ones(cwp), mode="valid")  # share of the action captured
        score = box - prior
        j = int(np.argmax(score))
        targets.append(xc[j])
        fracs.append(box[j])
        active.append(i)

    # fill quiet samples: hold, drifting slowly back to centre
    path, cur = [], centre
    for tg in targets:
        cur = tg if tg is not None else cur + 0.12 * (centre - cur)
        path.append(cur)
    path = np.array([path[0]] + path)              # sample 0 has no diff; reuse the first target

    path = _median(path, 9)                        # only follow action that lasts > ~1 s
    dead = tc.get("dead_zone", 0.08) * PW          # ignore small moves
    held, cur = [], path[0]
    for v in path:
        if abs(v - cur) > dead:
            cur = v - np.sign(v - cur) * dead * 0.5
        held.append(cur)
    path = _gauss(np.array(held), 2.0)             # ~0.5 s ease in/out
    vmax = tc.get("max_pan_per_sec", 0.22) * PW / FPS  # pan speed limit
    for rng in (range(1, len(path)), range(len(path) - 2, -1, -1)):
        for i in rng:
            p = i - 1 if rng.step == 1 else i + 1
            path[i] = np.clip(path[i], path[p] - vmax, path[p] + vmax)
    path = np.clip(path, cwp / 2, PW - cwp / 2)

    xs = path / sx                                 # source pixels (crop centre)
    ts = start + np.arange(len(xs)) / FPS
    keep = _rdp(ts, xs, 0.004 * W)
    keys = [[round(float(ts[i]), 3), round(float(xs[i]), 1)] for i in keep]
    keys[-1][0] = max(keys[-1][0], end)

    frac = np.array(fracs)
    share_active = len(active) / max(1, len(fr) - 1)
    # anything on screen moving, camera pans included (sports broadcasts follow the ball): only a truly
    # still picture (slides, screen recordings) is "static"
    share_motion = (len(active) + panning) / max(1, len(fr) - 1)
    wide_share = float((frac < tc.get("wide_fraction", 0.5)).mean()) if len(frac) else 0.0
    wide = share_active > 0.2 and wide_share > tc.get("wide_share", 0.4)
    return {"wide": bool(wide), "keys": keys, "active": round(share_active, 2),
            "motion": round(share_motion, 2), "wide_share": round(wide_share, 2)}


def track(src: Path, start: float, end: float, W: int, H: int, crop_w: int, mask, cache_dir: Path,
          tc: dict) -> dict:
    cache = cache_dir / f"track_{start:.2f}_{end:.2f}_{crop_w}.json"
    if cache.exists() and "motion" in (res := read_json(cache)):
        return res
    res = analyse(src, start, end, W, H, crop_w, mask, tc)
    cache_dir.mkdir(parents=True, exist_ok=True)
    write_json(cache, res)
    log(f"  tracking: action in {res['active']:.0%} of samples, motion in {res['motion']:.0%}, spread-out {res['wide_share']:.0%}, "
        f"{len(res['keys'])} keyframes{' -> too wide for a crop' if res['wide'] else ''}")
    return res


def x_expr(keys: list, t0: float, crop_w: int, W: int) -> str:
    """ffmpeg expression for the crop's left edge over clip time t (piecewise linear, telescoping sum)."""
    lo, hi = 0, W - crop_w
    pts = [(t - t0, min(hi, max(lo, x - crop_w / 2))) for t, x in keys]
    terms = [f"{xb - xa:.1f}*clip((t-{ta:.3f})/{tb - ta:.3f},0,1)"
             for (ta, xa), (tb, xb) in zip(pts, pts[1:]) if abs(xb - xa) >= 0.5 and tb > ta]

    def tree(ts: list) -> str:
        # ffmpeg's expression parser fails past ~95 chained "+"; a balanced sum stays shallow (long videos)
        if len(ts) == 1:
            return ts[0]
        m = len(ts) // 2
        return f"({tree(ts[:m])}+{tree(ts[m:])})"

    return f"{pts[0][1]:.1f}" + (f"+{tree(terms)}" if terms else "")


def x_at(keys: list, t: float, crop_w: int, W: int) -> float:
    ts, xs = zip(*keys)
    return float(min(W - crop_w, max(0, np.interp(t, ts, xs) - crop_w / 2)))

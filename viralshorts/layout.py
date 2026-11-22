"""Decide how a 16:9 stream becomes 9:16.

Modes:
  track - full-screen 9:16 crop that follows the action (default for gameplay; see track.py).
          Clips whose action is too spread out fall back to blur.
  blur  - gameplay centred over a blurred copy of itself
  split - facecam on top, gameplay below (only when layout.hide_facecam is false)
  crop  - 9:16 crop around a full-frame camera face
With layout.hide_facecam (default), a detected facecam overlay is blurred out of the gameplay and never shown.
"""
from pathlib import Path

import numpy as np

from .util import log, read_json, write_json


def _find_face_region(video: Path, duration: float, W: int, H: int) -> dict:
    import cv2

    log("Detecting facecam...")
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    cap = cv2.VideoCapture(str(video))
    faces, n_read = [], 0
    samples = 48
    for i in range(samples):
        cap.set(cv2.CAP_PROP_POS_MSEC, duration * (i + 0.5) / samples * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        n_read += 1
        scale = 640 / frame.shape[1]
        gray = cv2.cvtColor(cv2.resize(frame, None, fx=scale, fy=scale), cv2.COLOR_BGR2GRAY)
        for (x, y, w, h) in cascade.detectMultiScale(gray, 1.1, 6, minSize=(20, 20)):
            faces.append([x / scale, y / scale, w / scale, h / scale])
    cap.release()

    if not faces or not n_read:
        return {"kind": "none"}
    f = np.array(faces)
    cx, cy = f[:, 0] + f[:, 2] / 2, f[:, 1] + f[:, 3] / 2
    cells = (cx // (W / 8)).astype(int) * 8 + (cy // (H / 8)).astype(int)
    sel = f[cells == np.bincount(cells).argmax()]
    if len(sel) < max(5, 0.3 * n_read):  # faces that move around = game characters, not a cam
        return {"kind": "none"}
    fx, fy, fw, fh = np.median(sel, axis=0)
    fcx, fcy = fx + fw / 2, fy + fh / 2
    if fw > 0.16 * W:
        return {"kind": "fullcam", "face_x": float(fcx)}
    cw, ch = fw * 3.4, fh * 3.0
    x = int(np.clip(fcx - cw / 2, 0, W - cw))
    y = int(np.clip(fcy - ch * 0.45, 0, H - ch))
    return {"kind": "overlay", "cam": [x, y, int(min(cw, W)), int(min(ch, H))]}


def detect(video: Path, duration: float, W: int, H: int, cache: Path, cfg: dict) -> dict:
    lc = cfg["layout"]
    hide = lc.get("hide_facecam", True)
    niche = str(cfg.get("niche") or "auto").lower()
    if lc.get("facecam"):
        region = {"kind": "overlay", "cam": list(lc["facecam"])}
    elif cache.exists() and "kind" in (c := read_json(cache)):
        region = c
    else:
        region = _find_face_region(video, duration, W, H)
        write_json(cache, region)
    if hide and not lc.get("facecam") and niche != "gaming":
        # outside gaming the person on screen IS the content: only hide a small face fixed in a corner
        # (a streamer's facecam) when the niche is unknown, never for podcasts, vlogs, sports...
        corner = False
        if niche == "auto" and region["kind"] == "overlay":
            x, y, w, h = region["cam"]
            cx, cy = (x + w / 2) / W, (y + h / 2) / H
            corner = (cx < 0.25 or cx > 0.75) and (cy < 0.3 or cy > 0.7) and w < 0.3 * W
        if not corner:
            hide = False
            if region["kind"] == "overlay":
                log("A face was found, but it is part of the video for this niche; it is kept visible.")
                region = {"kind": "none"}

    want = lc.get("mode", "auto")
    portrait = W < H * 0.75  # already (near) vertical: nothing to crop
    if portrait or want in ("auto", "blur", "split"):
        gameplay = {"mode": "blur"}
    elif want == "dual":
        gameplay = {"mode": "track", "style": "dual"}
    else:  # crop
        gameplay = {"mode": "track", "fallback": lc.get("crop_fallback_blur", True)}
    if region["kind"] == "overlay":
        if hide:
            res = {**gameplay, "mask": region["cam"]}
        elif want in ("auto", "split"):
            res = {"mode": "split", "cam": region["cam"]}
        else:
            res = {**gameplay, "cam": region["cam"]}
    elif region["kind"] == "fullcam" and not hide and (want in ("auto", "crop") or
                                                         (want == "dual" and niche == "gaming")):
        res = {"mode": "crop", "face_x": region["face_x"]}
    elif region["kind"] == "fullcam" and want == "dual" and niche != "gaming":
        res = gameplay  # talking head in dual: full frame + close-up of the person
    elif region["kind"] == "fullcam":
        res = {"mode": "blur"}
        if hide:
            log("The whole video is a camera shot; there is no overlay to hide, so the full frame is used.")
    else:
        res = gameplay
    if want == "split" and res["mode"] != "split":
        log(f"Requested layout '{want}' isn't possible here; using '{res['mode']}'.")
    log(f"Layout: {res}")
    return res


DUAL_BAND = 300  # dual layout: height of the title band at the top


def dual_crop(W: int, H: int, zoom: float) -> tuple[int, int]:
    """Source box for the dual layout's close-up panel (zoom = how much closer than the full frame)."""
    close_h = 1920 - DUAL_BAND - 608
    ch = even(min(H, H / max(1.0, zoom)))
    cw = even(min(W, ch * 1080 / close_h))
    return cw, ch


def even(v) -> int:
    return int(v) // 2 * 2


def crop_width(W: int, H: int, widen: float = 1.0) -> int:
    """Width of the 9:16 strip cut from the source (widen > 1 keeps more and adds thin blurred bars)."""
    return even(min(W, H * 9 / 16 * max(1.0, widen)))


def video_filter(lay: dict, W: int, H: int, cam_ratio: float, zoom: float = 1.0,
                 t0: float = 0.0, at: float | None = None) -> tuple[str, dict]:
    """Return (filter_complex video part ending in [base], caption positions).

    For the "crop" mode with tracking keys: t0 is the clip start in source seconds. `at` (source
    seconds) gives a still crop at that moment, for the cover.
    """
    pre = ""
    src = "[0:v]"
    if lay.get("mask"):  # blur the facecam overlay out of the frame
        x, y, w, h = lay["mask"]
        pad = 0.12
        x, y = max(0, x - w * pad), max(0, y - h * pad)
        w, h = min(W - x, w * (1 + 2 * pad)), min(H - y, h * (1 + 2 * pad))
        x, y, w, h = even(x), even(y), even(w), even(h)
        r = max(2, min(40, min(w, h) // 4 - 1))
        pre = (f"[0:v]split=2[m0][p0];[p0]crop={w}:{h}:{x}:{y},boxblur={r}:6[pb];"
               f"[m0][pb]overlay={x}:{y}[clean];")
        src = "[clean]"

    if lay["mode"] == "split":
        x, y, w, h = lay["cam"]
        th = even(1920 * cam_ratio)
        gh_out = 1920 - th
        gw = even(min(W, H * 1080 / gh_out))
        gx = even((W - gw) / 2)
        f = (f"{src}split=2[c][g];"
             f"[c]crop={even(w)}:{even(h)}:{even(x)}:{even(y)},scale=1080:{th}:force_original_aspect_ratio=increase,"
             f"crop=1080:{th},setsar=1[cam];"
             f"[g]crop={gw}:{even(H)}:{gx}:0,scale=1080:{gh_out}:force_original_aspect_ratio=increase,"
             f"crop=1080:{gh_out},setsar=1[game];"
             f"[cam][game]vstack=inputs=2[base]")
        return pre + f, {"hook_y": th + 150, "cap_y": th + int(gh_out * 0.62)}
    if lay["mode"] == "dual":  # title band, full frame (nothing cut), big close-up of the action below
        from .track import x_at, x_expr
        cw, ch = lay["crop_w"], lay["crop_h"]
        band, full_h = DUAL_BAND, 608
        close_h = 1920 - band - full_h
        x = f"{even(x_at(lay['keys'], at, cw, W))}" if at is not None else f"'{x_expr(lay['keys'], t0, cw, W)}'"
        cy = even((H - ch) * 0.5)
        f = (f"{src}split=3[bg][full][cl];"
             "[bg]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,boxblur=18:2,"
             "eq=brightness=-0.12,scale=1080:1920,setsar=1[bgb];"
             f"[full]scale=1080:{full_h}:flags=lanczos,setsar=1[fs];"
             f"[cl]crop=w={cw}:h={ch}:x={x}:y={cy},scale=1080:{close_h}:flags=lanczos,setsar=1[cs];"
             f"[bgb][fs]overlay=0:{band}[t1];[t1][cs]overlay=0:{band + full_h}[base]")
        return pre + f, {"hook_y": band // 2 + 10, "hook_persist": True,
                         "cap_y": band + full_h + int(close_h * 0.62)}
    if lay["mode"] == "crop" and lay.get("keys"):  # tracked gameplay crop
        from .track import x_at, x_expr
        cw = lay["crop_w"]
        if at is not None:
            x = f"{even(x_at(lay['keys'], at, cw, W))}"
        else:
            x = f"'{x_expr(lay['keys'], t0, cw, W)}'"
        crop = f"{src}crop=w={cw}:h={even(H)}:x={x}:y=0"
        if cw <= even(H * 9 / 16) + 2:  # true full screen
            f = f"{crop},scale=1080:1920:flags=lanczos,setsar=1[base]"
            return pre + f, {"hook_y": 330, "cap_y": 1380}
        fg_h = even(1080 * H / cw)  # widened strip: thin blurred bars above and below
        f = (f"{crop},split=2[bg][fg];"
             "[bg]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,boxblur=18:2,"
             "scale=1080:1920,setsar=1[bgb];"
             f"[fg]scale=1080:{fg_h}:flags=lanczos,setsar=1[fgs];"
             "[bgb][fgs]overlay=(W-w)/2:(H-h)/2[base]")
        top = (1920 - fg_h) // 2
        return pre + f, {"hook_y": max(200, top + 120), "cap_y": min(1700, top + int(fg_h * 0.72))}
    if lay["mode"] == "crop":
        cw = even(H * 9 / 16)
        cx = even(np.clip(lay["face_x"] - cw / 2, 0, W - cw))
        f = f"{src}crop={cw}:{even(H)}:{cx}:0,scale=1080:1920,setsar=1[base]"
        return pre + f, {"hook_y": 330, "cap_y": 1380}
    # blur: gameplay (optionally zoomed, sides trimmed) centred over a blurred copy of itself
    zoom = max(1.0, min(2.0, zoom))
    fg_h = even(1080 * zoom * H / W)
    f = (f"{src}split=2[bg][fg];"
         "[bg]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,boxblur=18:2,"
         "scale=1080:1920,setsar=1[bgb];"
         f"[fg]scale={even(1080 * zoom)}:{fg_h},crop=1080:{fg_h},setsar=1[fgs];"
         "[bgb][fgs]overlay=(W-w)/2:(H-h)/2[base]")
    top = (1920 - fg_h) // 2
    return pre + f, {"hook_y": max(200, top - 170), "cap_y": min(1700, top + fg_h + 180)}

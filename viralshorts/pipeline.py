import re
import shutil
from pathlib import Path

import numpy as np

from . import brain, captions, cover, layout, render, schedule, signals, track, transcribe, voice
from .download import fetch
from .util import fmt_ts, log, read_json, slug, with_tags, write_json

PLATFORMS = {
    "short": ("youtube_short.mp4", "YouTube Shorts + Instagram Reels"),
    "long": ("tiktok_facebook_long.mp4", "TikTok (Creator Rewards) + Facebook"),
}
CLIP_DIR = re.compile(r"^(\d\d)_score\d+_")


def _upload_kit(m: dict, info: dict, files: dict) -> str:
    tags = m.get("hashtags", [])
    url = info.get("url", "")
    at = (m.get("short") or m.get("long") or [0])[0]
    if url and info.get("platform", "youtube") == "youtube":
        src = f"{url}{'&' if '?' in url else '?'}t={int(at)}s"
    else:
        src = f"{url or info['path']}  (moment at {fmt_ts(at)})"
    if m.get("whole"):
        return _whole_kit(m, src, files)
    lines = [
        f"SCORE {m['score']}/100  |  {m.get('category', '')}  |  {m.get('game', '')}",
        f"Why: {m.get('reason', '')}",
        f"Source: {src}",
        "Cover photo: cover.jpg (alternative: cover_alt.jpg). Upload as the TikTok / Instagram / Facebook cover; YouTube app: Shorts thumbnail.",
        "",
        "=== YOUTUBE SHORTS  (file: youtube_short.mp4) ===",
        f"Title: {m['title']}",
        f"Description: {m.get('facebook_caption', '')}\nFull stream: {info.get('url', '')}\n{with_tags('', tags + ['shorts'])}",
        "Tip: in the Shorts upload screen set 'Related video' to the full stream/VOD.",
        "",
    ]
    if "long" in files:
        lines += [
            "=== TIKTOK  (file: tiktok_facebook_long.mp4 - over 60s so it qualifies for Creator Rewards) ===",
            with_tags(m.get('tiktok_caption', ''), tags),
            "",
            "=== FACEBOOK REELS  (file: tiktok_facebook_long.mp4) ===",
            with_tags(m.get('facebook_caption', ''), tags),
            "",
        ]
    lines += [
        "=== INSTAGRAM REELS  (file: youtube_short.mp4) ===",
        with_tags(m.get('tiktok_caption', ''), tags),
    ]
    return "\n".join(lines) + "\n"


def make_clip(n: int, m: dict, info: dict, words: list, lay: dict, cfg: dict, out_root: Path) -> dict:
    folder = out_root / f"{n:02d}_score{m['score']}_{slug(m['title'], 40)}"
    folder.mkdir(parents=True, exist_ok=True)
    cc = cfg["commentary"]
    src = Path(info["path"])
    W, H, lc = info["width"], info["height"], cfg["layout"]
    if info.get("credit"):  # someone else's Creative Commons video: credit them in every caption
        for k in ("tiktok_caption", "facebook_caption"):
            if info["credit"] not in (m.get(k) or ""):
                m[k] = f"{m.get(k, '')}\n{info['credit']}".strip()
    lay = _clip_layout(m, lay, info, cfg)
    m["layout_used"] = "tracking crop" if lay["mode"] == "crop" and lay.get("keys") else lay["mode"]

    def vfilter(t0=0.0, at=None, zoom=lc.get("blur_zoom", 1.0)):
        return layout.video_filter(lay, W, H, lc["cam_height_ratio"], zoom, t0=t0, at=at)

    intro_dur = None
    if cc["enabled"] and m.get("intro_voice"):
        intro_dur = voice.synth(m["intro_voice"], folder / "voice_intro.mp3", cc["voice"], cc["rate"])
    react = m.get("reaction") if cc["enabled"] and cc.get("reactions") else None
    react_dur = None
    if isinstance(react, dict) and react.get("text"):
        react_dur = voice.synth(react["text"], folder / "voice_reaction.mp3", cc["voice"], cc["rate"])

    files = {}
    for kind in ("short", "long"):
        rng = m.get(kind)
        if not rng or not (cfg["clips"][kind]["enabled"] or m.get("whole")):
            continue
        start, end = rng
        voices = []
        if intro_dur:
            voices.append((folder / "voice_intro.mp3", 0.25, intro_dur))
        if react_dur:
            off = float(react["time"]) - start
            first_ok = 0.25 + (intro_dur or 0) + 1.5
            if first_ok <= off <= (end - start) - react_dur - 1:
                voices.append((folder / "voice_reaction.mp3", off, react_dur))
        hook_dur = min(4.5, max(2.8, (intro_dur or 0) + 0.6))
        vf, pos = vfilter(t0=start)
        ass_name = f"{kind}.ass"
        (folder / ass_name).write_text(
            captions.build_ass(words, start, end, m.get("hook_text", ""), hook_dur, pos, cfg), encoding="utf-8")
        fname, _ = PLATFORMS[kind]
        log(f"  rendering {fname} ({end - start:.0f}s, {fmt_ts(start)} -> {fmt_ts(end)})")
        render.render(src, start, end, folder / fname, vf, ass_name, voices, info["has_audio"], cfg)
        files[kind] = fname

    _make_covers(m, info, lay, cfg, folder, files)
    (folder / "upload_kit.txt").write_text(_upload_kit(m, info, files), encoding="utf-8")
    res = {"folder": folder.name, **m, "files": files, "source_url": info.get("url") or "",
           "source_file": "" if info.get("url") else info.get("path", ""),
           "source_title": info.get("title", ""), "source_platform": info.get("platform", "")}
    write_json(folder / "clip.json", res)
    return res


def _make_covers(m: dict, info: dict, lay: dict, cfg: dict, folder: Path, files: dict) -> None:
    cc = cfg.get("cover", {})
    if not cc.get("enabled", True):
        return
    try:
        src = Path(info["path"])
        s0, s1 = m.get("short") or m["long"]
        text = m.get("cover_text") or m.get("hook_text") or m["title"]
        badge = cover.short_game(m.get("game", "")) if cc.get("badge", True) else ""
        if badge and badge.lower() in text.lower():  # headline already names the game
            badge = ""
        files.pop("cover_alt", None)
        (folder / "cover_alt.jpg").unlink(missing_ok=True)
        for i, t in enumerate(cover.best_times(src, s0, s1, 2 if cc.get("alternate", True) else 1)):
            name = "cover.jpg" if i == 0 else "cover_alt.jpg"
            cover.make_cover(src, t, _cover_filter(lay, info, t), text, folder / name,
                             cfg["captions"]["highlight_color"], badge)
            files["cover" if i == 0 else "cover_alt"] = name
            log(f"  {name} from {fmt_ts(t)}")
    except Exception as e:
        log(f"  cover failed: {e}")


def refresh_covers(source: str, cfg: dict) -> Path:
    """Re-make only the cover photos of already rendered clips (no re-render)."""
    info = fetch(source, Path(cfg["work_dir"]), False, cfg.get("download", {}).get("cookies_from_browser", ""),
                 int(cfg.get("download", {}).get("max_height", 2160)))
    out_root = Path(cfg["output_dir"]) / f"{slug(info['title'], 60)}_{info['id']}"
    lay0 = layout.detect(Path(info["path"]), info["duration"], info["width"], info["height"],
                         Path(info["work"]) / "layout.json", cfg)
    for c in _existing_clips(out_root):
        folder = out_root / c["folder"]
        log(f"Covers: {c['folder']}")
        files = dict(c.get("files", {}))
        _make_covers(c, info, _clip_layout(c, lay0, info, cfg), cfg, folder, files)
        c["files"] = files
        (folder / "upload_kit.txt").write_text(_upload_kit(c, info, files), encoding="utf-8")
        write_json(folder / "clip.json", c)
    log(f"Done -> {out_root}")
    return out_root


def _cover_filter(lay: dict, info: dict, t: float) -> str:
    """Full-screen 9:16 still for the cover. A still can be cropped (nothing moves out of frame), centred
    on where the clip's tracking says the action is; facecam stays masked."""
    W, H = info["width"], info["height"]
    if W < H * 0.75:  # already vertical
        vf, _ = layout.video_filter({"mode": "blur", **({"mask": lay["mask"]} if lay.get("mask") else {})},
                                    W, H, 0.35, 1.0)
        return vf
    cx = W / 2
    if lay.get("keys"):
        ts, xs = zip(*lay["keys"])
        cx = float(np.interp(t, ts, xs))
    cl = {"mode": "crop", "keys": [[t - 1, cx], [t + 1, cx]], "crop_w": layout.crop_width(W, H)}
    if lay.get("mask"):
        cl["mask"] = lay["mask"]
    vf, _ = layout.video_filter(cl, W, H, 0.35, 1.0, at=t)
    return vf


def _clip_layout(m: dict, lay: dict, info: dict, cfg: dict) -> dict:
    """Turn the video-level "track" layout into this clip's tracked crop, or blur if the action is too wide."""
    if lay["mode"] != "track":
        return lay
    lc = cfg["layout"]
    W, H = info["width"], info["height"]
    dual = lay.get("style") == "dual"
    if dual:
        cw, ch = layout.dual_crop(W, H, lc.get("dual_zoom", 1.6))
    else:
        widen = lc.get("crop_widen", 1.0)
        if H < 1440:
            widen = max(widen, lc.get("crop_widen_below_1440p", 1.0))
        cw = layout.crop_width(W, H, widen)
    rngs = [m[k] for k in ("short", "long") if m.get(k)]
    s0, s1 = min(r[0] for r in rngs), max(r[1] for r in rngs)
    tr = track.track(Path(info["path"]), s0, s1, W, H, cw, lay.get("mask"),
                     Path(info["work"]) / "tracks", lc.get("tracking", {}))
    mask = {"mask": lay["mask"]} if lay.get("mask") else {}
    if dual:
        return {"mode": "dual", "keys": tr["keys"], "crop_w": cw, "crop_h": ch, **mask}
    static = tr.get("motion", tr.get("active", 1)) < 0.05 and str(cfg.get("niche") or "auto").lower() != "gaming"
    if static and lay.get("fallback", True):  # slides, screen recordings: a moving crop would cut the content
        log("  almost nothing moves (slides / screen?) -> full-frame blur layout so nothing is cut")
        return {"mode": "blur", **({"mask": lay["mask"]} if lay.get("mask") else {})}
    if tr["wide"] and lay.get("fallback", True):
        log("  action is spread across the screen -> blur layout for this clip")
        return {"mode": "blur", **({"mask": lay["mask"]} if lay.get("mask") else {})}
    return {"mode": "crop", "keys": tr["keys"], "crop_w": cw,
            **({"mask": lay["mask"]} if lay.get("mask") else {})}


def _existing_clips(out_root: Path) -> list[dict]:
    out = []
    for d in sorted(out_root.iterdir()):
        if d.is_dir() and CLIP_DIR.match(d.name) and (d / "clip.json").exists():
            c = read_json(d / "clip.json")
            c["folder"] = d.name
            c.setdefault("files", {})
            out.append(c)
    return out


def process(source: str, cfg: dict, use_ai: bool = True, refresh_ai: bool = False,
            pick: list[int] | None = None, whole: bool = False) -> Path:
    work_root = Path(cfg["work_dir"])
    work_root.mkdir(parents=True, exist_ok=True)
    info = fetch(source, work_root, cfg["signals"]["use_live_chat"],
                 cfg.get("download", {}).get("cookies_from_browser", ""),
                 int(cfg.get("download", {}).get("max_height", 2160)))
    work = Path(info["work"])
    log(f"Source: {info['title']}  ({fmt_ts(info['duration'])}, {info['width']}x{info['height']})")

    wav = work / "audio.wav"
    transcribe.extract_audio(Path(info["path"]), wav)
    tr = transcribe.transcribe(wav, work / "transcript.json", cfg, info["duration"])
    words = transcribe.all_words(tr)
    log(f"Transcript: {len(tr['segments'])} segments, {len(words)} words")

    sig = signals.compute(wav, info.get("chat_path"), info["duration"])
    sig["replay_peaks"] = signals.replay_peaks(info.get("heatmap"))
    log(f"Signals: {len(sig['loud_peaks'])} loudness spikes, {len(sig['chat_peaks'])} chat spikes, "
        f"{len(sig['replay_peaks'])} 'Most replayed' peaks, {len(info.get('chapters') or [])} chapters")
    if whole:
        return _process_whole(info, tr, words, sig, cfg, use_ai)

    mpath = work / ("moments_ai.json" if use_ai else "moments_heuristic.json")
    seen = work / "moments_signals.json"  # which YouTube metadata the cached picks were made with
    now = {"replay": bool(sig["replay_peaks"]), "chapters": bool(info.get("chapters")),
           "niche": str(cfg.get("niche") or "auto").lower()}
    if mpath.exists() and not refresh_ai and use_ai:
        before = read_json(seen) if seen.exists() else {}
        if any(v and not before.get(k) for k, v in now.items() if k != "niche"):
            log("YouTube now has 'Most replayed' / chapter data for this video; re-picking moments with it.")
            refresh_ai = True
        elif before.get("niche") and before["niche"] != now["niche"]:
            log(f"Niche changed ({before['niche']} -> {now['niche']}); re-picking moments for it.")
            refresh_ai = True
    if mpath.exists() and not refresh_ai:
        raw = read_json(mpath)
        log(f"Using cached moment picks ({len(raw)}); pass --refresh-ai to re-run the AI")
    else:
        if use_ai and not cfg["gemini"]["api_key"]:
            raise SystemExit("No GEMINI_API_KEY found. Put it in the .env file in the app folder, or run with --no-ai.")
        raw = (brain.gemini_moments if use_ai else brain.heuristic_moments)(info, tr, sig, cfg)
        if use_ai and not raw:
            log("AI returned no moments; falling back to signal heuristic (not cached, AI is retried next run).")
            raw = brain.heuristic_moments(info, tr, sig, cfg)
        else:
            for i, m in enumerate(raw, 1):
                m["id"] = i
            write_json(mpath, raw)
            write_json(seen, now)

    picked = brain.select(raw, info, words, cfg, force_ids=pick)
    log(f"Selected {len(picked)} clips from {len(raw)} candidates")
    if not picked:
        log("No clip-worthy moments found in this video. Options: --refresh-ai to ask the AI again, "
            "--no-ai to cut around the loudest moments, or lower clips.min_score in config.yaml.")

    lay = layout.detect(Path(info["path"]), info["duration"], info["width"], info["height"],
                        work / "layout.json", cfg)

    out_root = Path(cfg["output_dir"]) / f"{slug(info['title'], 60)}_{info['id']}"
    out_root.mkdir(parents=True, exist_ok=True)
    if pick:  # add to the existing set, numbering after the current clips
        start_n = max((int(CLIP_DIR.match(d.name).group(1)) for d in out_root.iterdir()
                       if d.is_dir() and CLIP_DIR.match(d.name)), default=0) + 1
    else:  # fresh run: replace clips from a previous run of this video
        start_n = 1
        for old in out_root.iterdir():
            if old.is_dir() and CLIP_DIR.match(old.name):
                shutil.rmtree(old, ignore_errors=True)

    for n, m in enumerate(picked, start_n):
        log(f"Clip {n}: [{m['score']}] {m['title']}")
        try:
            make_clip(n, m, info, words, lay, cfg, out_root)
        except Exception as e:
            log(f"  FAILED: {e}")

    clips = _existing_clips(out_root)
    plan = schedule.write(out_root, clips, cfg, info["id"])
    _write_plan(out_root, info, plan)
    _write_alternates(out_root, raw, clips)
    log(f"Done -> {out_root}")
    return out_root


def _process_whole(info, tr, words, sig, cfg, use_ai) -> Path:
    """No clipping: the entire video becomes one vertical post with hook, captions, voice and covers."""
    dur = info["duration"]
    work = Path(info["work"])
    if dur > 10 * 60:
        log(f"Note: the video is {fmt_ts(dur)} long. TikTok app uploads max 10 min; Shorts and Reels max 3 min.")
    mpath = work / "whole_meta.json"
    m = read_json(mpath) if mpath.exists() else None
    nk = str(cfg.get("niche") or "auto").lower()
    if m and m.get("niche") and m["niche"] != nk:
        log(f"Niche changed ({m['niche']} -> {nk}); rewriting the hook and captions.")
        m = None
    if not m:
        m = brain.whole_meta(info, tr, sig, cfg, use_ai)
        if m.get("reason") != "Whole video":  # don't cache the no-AI fallback
            write_json(mpath, dict(m, niche=nk))
    m = dict(m, whole=True)
    # Over 60 s it is the TikTok Creator Rewards / Facebook file; 60 s or less it is a Short/Reel.
    full = [0.0, round(dur - 0.05, 2)]
    m["long"], m["short"] = (full, None) if dur > 60 else (None, full)
    lay = layout.detect(Path(info["path"]), dur, info["width"], info["height"], work / "layout.json", cfg)
    out_root = Path(cfg["output_dir"]) / f"{slug(info['title'], 60)}_{info['id']}_full"
    out_root.mkdir(parents=True, exist_ok=True)
    for old in out_root.iterdir():
        if old.is_dir() and CLIP_DIR.match(old.name):
            shutil.rmtree(old, ignore_errors=True)
    log(f"Whole video: [{m['score']}] {m['title']}")
    make_clip(1, m, info, words, lay, cfg, out_root)
    clips = _existing_clips(out_root)
    plan = schedule.write(out_root, clips, cfg, info["id"] + "_full")
    _write_plan(out_root, info, plan)
    log(f"Done -> {out_root}")
    return out_root


def _whole_kit(m: dict, src: str, files: dict) -> str:
    tags = m.get("hashtags", [])
    f = files.get("long") or files.get("short")
    dur = (m.get("long") or m.get("short"))[1]
    fits = dur <= 180  # Shorts and Reels both allow up to 3 minutes
    lines = [
        f"SCORE {m['score']}/100  |  {m.get('category', '')}  |  {m.get('game', '')}",
        f"Whole video, not clipped ({fmt_ts(dur)}).  Source: {src}",
        "Cover photo: cover.jpg (alternative: cover_alt.jpg).",
        "",
        f"=== TIKTOK  (file: {f}) ===",
        with_tags(m.get("tiktok_caption", ""), tags),
        "Qualifies for Creator Rewards length (over 1 minute)." if dur > 60 else
        "Note: 60 s or less - TikTok Creator Rewards only pays for videos over 1 minute.",
        "",
        f"=== FACEBOOK REELS  (file: {f}) ===",
        with_tags(m.get("facebook_caption", ""), tags),
        "",
    ]
    if fits:
        lines += [
            f"=== INSTAGRAM REELS  (file: {f}) ===",
            with_tags(m.get("tiktok_caption", ""), tags),
            "",
            f"=== YOUTUBE SHORTS  (file: {f}) ===",
            f"Title: {m['title']}",
            f"Description: {m.get('facebook_caption', '')}\n{with_tags('', tags + ['shorts'])}",
        ]
        if dur > 60:
            lines.append("Warning: a Short over 1 minute with ANY Content ID claim (e.g. in-game radio "
                         "music) is blocked worldwide. Post it only if it has no copyrighted music.")
    else:
        lines.append("YouTube Shorts / Instagram Reels: too long (max 3 min). Upload to YouTube as a normal video.")
    return "\n".join(lines) + "\n"


def _write_plan(out_root: Path, info: dict, plan: list) -> None:
    lines = [f"# Posting plan: {info['title']}", "",
             f"Source: {info.get('url') or info['path']}", "",
             "Exact slots are also in SCHEDULE.csv. Double-click SCHEDULE.ics to add them to your calendar",
             "with a reminder 10 minutes before each post. Times are set in config.yaml (schedule:).",
             "",
             "| When | Clip | Score | YouTube Short | TikTok/FB | Title |",
             "|---|---|---|---|---|---|"]
    for p in plan:
        lines.append(f"| {p['when']} | {p['clip']} | {p['score']} | {p['youtube_file'] or '-'} | "
                     f"{p['tiktok_facebook_file'] or '-'} | {p['youtube_title']} |")
    (out_root / "POSTING_PLAN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_alternates(out_root: Path, raw: list, clips: list) -> None:
    used = {c.get("id") for c in clips}
    alts = sorted((m for m in raw if m.get("id") not in used), key=lambda m: -m.get("score", 0))
    lines = ["# Alternate moments (not rendered)", "",
             "Render any of these later without re-running the AI, e.g.:",
             "`.venv\\Scripts\\python.exe main.py <same link> --pick 7,9`", "",
             "| ID | Score | At | Title | Why |", "|---|---|---|---|---|"]
    for m in alts:
        lines.append(f"| {m.get('id')} | {m.get('score')} | {fmt_ts(m.get('short_start', 0))} | "
                     f"{m.get('title', '')} | {m.get('reason', '')} |")
    if not alts:
        lines.append("| - | - | - | All candidates were rendered | - |")
    (out_root / "ALTERNATES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

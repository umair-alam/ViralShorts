import hashlib
import os
import shutil
from pathlib import Path

from .util import log, probe, read_json, write_json


def _ensure_deno_on_path() -> None:
    """yt-dlp needs deno for YouTube; winget installs it where already-open terminals can't see it."""
    if shutil.which("deno"):
        return
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates = [local / "Microsoft" / "WinGet" / "Links", Path.home() / ".deno" / "bin"]
    candidates += [p.parent for p in (local / "Microsoft" / "WinGet" / "Packages").glob("DenoLand.Deno*/deno.exe")]
    for d in candidates:
        if (d / "deno.exe").exists():
            os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
            return
    log("WARNING: deno not found - YouTube downloads may be low quality. Run setup.bat.")


_ensure_deno_on_path()


POT_HOME = Path(__file__).resolve().parent.parent / "tools" / "bgutil-pot" / "server"


def pot_opts() -> dict:
    """Point the bgutil PO-token plugin at the copy setup.bat installs. Tokens make YouTube traffic look
    more like a real browser: fewer 403s and bot checks, though a flagged connection can still need cookies."""
    if not (POT_HOME / "src" / "generate_once.ts").exists():
        return {}
    return {"extractor_args": {"youtubepot-bgutilscript": {"server_home": [str(POT_HOME)]}}}


def cookie_opts(setting: str) -> dict:
    """download.cookies_from_browser: a browser name (firefox, edge, chrome) or a path to a cookies.txt file."""
    setting = (setting or "").strip().strip('"')
    if not setting:
        return {}
    if setting.lower().endswith(".txt") or Path(setting).is_file():
        f = Path(setting).expanduser()
        if not f.is_file():
            raise RuntimeError(f"Cookies file not found: {f}")
        return {"cookiefile": str(f)}
    return {"cookiesfrombrowser": (setting,)}


def _format(max_h: int) -> tuple[str, list]:
    """Best video up to max_h. Prefers VP9/H.264 over AV1 (much faster to decode) and plain https
    over HLS (YouTube's HLS 4K is ~6x bigger for no visible gain)."""
    fmt = (f"bv*[height<={max_h}][protocol=https]+ba/bv*[height<={max_h}]+ba/"
           f"b[height<={max_h}]/b")
    return fmt, [f"res:{max_h}", "vcodec:vp9", "proto:https", "acodec:aac"]


def _best_height(meta: dict, max_h: int) -> int:
    hs = [f.get("height") or 0 for f in meta.get("formats", []) if f.get("vcodec", "none") != "none"]
    return max([h for h in hs if h <= max_h] or [0])


def _extra(meta: dict) -> dict:
    """Creator/viewer metadata that helps pick moments: chapters, YouTube's "Most replayed" graph,
    description and tags. Missing on most new or small videos - everything else works without it."""
    chapters = [{"start": float(c.get("start_time") or 0), "end": float(c.get("end_time") or 0),
                 "title": (c.get("title") or "").strip()} for c in (meta.get("chapters") or [])]
    heat = [[float(h["start_time"]), float(h["end_time"]), float(h["value"])]
            for h in (meta.get("heatmap") or []) if "value" in h]
    lic = meta.get("license") or ""
    credit = ""
    if "creative commons" in lic.lower():  # CC BY requires credit to the original creator
        credit = (f"Credit: original video by {meta.get('channel') or meta.get('uploader') or 'the creator'} "
                  f"- {meta.get('webpage_url', '')} (CC BY)")
    return {"chapters": chapters, "heatmap": heat, "license": lic, "credit": credit,
            "channel": meta.get("channel") or meta.get("uploader") or "",
            "description": (meta.get("description") or "")[:1500],
            "tags": list(meta.get("tags") or [])[:25]}


def fetch(source: str, work_root: Path, use_chat: bool, cookies_browser: str = "", max_height: int = 2160) -> dict:
    """Download a YouTube / Facebook URL (or register a local file). Returns a source info dict."""
    p = Path(source.strip('"'))
    if p.exists():
        vid = "local_" + hashlib.md5(str(p.resolve()).encode()).hexdigest()[:10]
        work = work_root / vid
        work.mkdir(parents=True, exist_ok=True)
        info = {"id": vid, "title": p.stem, "url": "", "path": str(p.resolve()),
                "chat_path": None, "work": str(work)}
        info.update(probe(p))
        return info

    import yt_dlp

    base = {"noplaylist": True, **pot_opts()}
    base.update(cookie_opts(cookies_browser))  # login-only videos, and YouTube's "confirm you're not a bot"
    try:
        with yt_dlp.YoutubeDL({**base, "quiet": True}) as ydl:
            meta = ydl.extract_info(source, download=False)
    except yt_dlp.utils.DownloadError as e:
        hint = ""
        if "facebook" in source.lower() or "fb.watch" in source.lower():
            hint = ("\nFacebook video could not be read. If it is private, in a group, or needs login, set "
                    "download.cookies_from_browser in config.yaml (e.g. firefox or edge) while logged in.")
        elif "not a bot" in str(e) or "Sign in to confirm" in str(e):
            hint = ("\nYouTube is asking this connection to sign in. Export your YouTube cookies to a cookies.txt "
                    "file (a 'Get cookies.txt' browser extension, while logged in to youtube.com) and set "
                    "download.cookies_from_browser in config.yaml to that file's path. Chrome/Edge cookies "
                    "can't be read directly on Windows; firefox works too if you use it.")
        raise RuntimeError(f"{e}{hint}") from None
    platform = "youtube" if meta.get("extractor_key", "").lower().startswith("youtube") else \
        meta.get("extractor_key", "web").lower()
    vid = meta["id"]
    work = work_root / vid
    work.mkdir(parents=True, exist_ok=True)
    cache = work / "info.json"
    best_h = _best_height(meta, max_height)
    if cache.exists() and Path((old := read_json(cache))["path"]).exists():
        if old.get("height", 0) >= best_h:
            log(f"Using cached download for {vid}")
            old.update(_extra(meta))  # chapters / Most replayed change over time: always take the fresh ones
            write_json(cache, old)
            return old
        log(f"Cached copy is {old['height']}p; downloading the {best_h}p version for a sharper crop.")

    log(f"Downloading: {meta.get('title')} ({vid}) at up to {best_h or max_height}p")
    fmt, sort = _format(max_height)
    opts = {**base, "format": fmt, "format_sort": sort, "merge_output_format": "mp4",
            "outtmpl": str(work / f"source_{best_h or 'best'}p.%(ext)s"), "quiet": False, "noprogress": False,
            "concurrent_fragment_downloads": 8,
            "http_chunk_size": 10 * 1024 * 1024}  # chunked requests dodge YouTube's per-connection throttling
    with yt_dlp.YoutubeDL(opts) as ydl:
        got = ydl.extract_info(source, download=True)
    path = Path(got["requested_downloads"][0]["filepath"])
    if cache.exists():  # upgraded: drop the old lower-res copy and caches that use its pixel positions
        old_path = Path(read_json(cache)["path"])
        if old_path.exists() and old_path.resolve() != path.resolve():
            old_path.unlink()
        (work / "layout.json").unlink(missing_ok=True)
        shutil.rmtree(work / "tracks", ignore_errors=True)

    chat_path = None
    if use_chat and platform == "youtube" and meta.get("live_status") == "was_live":
        log("Downloading live chat replay (can take a few minutes on long streams)...")
        try:
            copts = {**base, "skip_download": True, "writesubtitles": True, "subtitleslangs": ["live_chat"],
                     "outtmpl": str(work / "chat"), "quiet": True}
            with yt_dlp.YoutubeDL(copts) as ydl:
                ydl.download([source])
            found = next(work.glob("chat*.json"), None)
            if found:
                chat_path = str(work / "live_chat.jsonl")
                shutil.move(found, chat_path)
        except Exception as e:  # chat is optional
            log(f"Chat replay unavailable ({e.__class__.__name__}); continuing without it.")

    title = meta.get("title") or meta.get("description", "")[:60] or vid
    info = {"id": vid, "title": title, "url": meta.get("webpage_url", source), "platform": platform,
            "path": str(path), "chat_path": chat_path, "work": str(work), **_extra(meta)}
    info.update(probe(path))
    write_json(cache, info)
    return info

"""Find videos that are going viral on YouTube right now, ranked by views per hour.

Each video's licence is shown for information (Creative Commons / a channel you marked as permitted /
standard YouTube licence). Whether you have the rights to clip a video is your decision; nothing is blocked.
Creative Commons videos get the required credit added to the captions automatically.
"""
import base64
import os
import shutil
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .util import fmt_ts, log, slug

PERIODS = {"hour": 1, "today": 2, "week": 3, "month": 4, "year": 5}


def _sp(period: str, cc_only: bool) -> str:
    """YouTube search filter code (the 'sp=' URL parameter): upload date + Creative Commons."""
    f = b""
    if period in PERIODS:
        f += bytes([0x08, PERIODS[period]])
    if cc_only:
        f += bytes([0x30, 0x01])
    return base64.b64encode(bytes([0x12, len(f)]) + f).decode() if f else ""


def is_cc(meta: dict) -> bool:
    return "creative commons" in (meta.get("license") or "").lower()


def rights(meta: dict, allowed: list[str]) -> str:
    if is_cc(meta):
        return "Creative Commons"
    ids = {(meta.get(k) or "").lower().lstrip("@") for k in ("channel", "channel_id", "uploader_id", "uploader")}
    if any(a.lower().lstrip("@") in ids for a in allowed if a):
        return "Permitted channel"
    return "Standard licence"


def search(query: str, dcfg: dict, cookies_browser: str = "") -> list[dict]:
    import yt_dlp

    period = dcfg.get("period", "week")
    cc_only = dcfg.get("creative_commons_only", False)
    n = int(dcfg.get("results", 20))
    sp = _sp(period, cc_only)
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + \
          (f"&sp={urllib.parse.quote(sp)}" if sp else "")
    base = {"quiet": True, "no_warnings": True}
    from .download import cookie_opts, pot_opts
    base.update(pot_opts())
    base.update(cookie_opts(cookies_browser))
    log(f"Searching YouTube: '{query}' (uploaded this {period}"
        f"{', Creative Commons only' if cc_only else ''})")
    with yt_dlp.YoutubeDL({**base, "extract_flat": True, "playlistend": n * 2}) as ydl:
        flat = ydl.extract_info(url, download=False).get("entries") or []
    lo, hi = dcfg.get("min_minutes", 3) * 60, dcfg.get("max_minutes", 240) * 60
    ids = [e["id"] for e in flat if e.get("id") and (e.get("duration") is None or lo <= e["duration"] <= hi)]
    ids = list(dict.fromkeys(ids))[:n]
    log(f"Checking {len(ids)} videos (views, upload time, licence)...")

    # yt-dlp rewrites its cookie file when it closes; 6 threads sharing one file read it half-written
    # ("does not look like a Netscape format cookies file"). Each thread gets its own copy instead.
    tmp = tempfile.TemporaryDirectory(prefix="vs_cookies_") if base.get("cookiefile") else None
    local = threading.local()

    def opts():
        if not tmp:
            return base
        if not hasattr(local, "file"):
            local.file = os.path.join(tmp.name, f"{threading.get_ident()}.txt")
            shutil.copyfile(base["cookiefile"], local.file)
        return {**base, "cookiefile": local.file}

    def one(vid):
        try:
            with yt_dlp.YoutubeDL(opts()) as ydl:
                return ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
        except Exception:
            return None

    try:
        with ThreadPoolExecutor(6) as ex:
            metas = [m for m in ex.map(one, ids) if m]
    finally:
        if tmp:
            tmp.cleanup()
    now = time.time()
    out = []
    for m in metas:
        if m.get("live_status") in ("is_live", "is_upcoming"):
            continue
        dur = m.get("duration") or 0
        if not lo <= dur <= hi:
            continue
        hours = max(1.0, (now - (m.get("timestamp") or now - 86400)) / 3600)
        views = m.get("view_count") or 0
        out.append({
            "id": m["id"], "url": m.get("webpage_url") or f"https://www.youtube.com/watch?v={m['id']}",
            "title": m.get("title", ""), "channel": m.get("channel") or m.get("uploader") or "",
            "duration": dur, "views": views, "hours": hours, "per_hour": views / hours,
            "likes": m.get("like_count") or 0, "license": m.get("license") or "Standard YouTube licence",
            "rights": rights(m, dcfg.get("allowed_channels") or []),
        })
    return sorted(out, key=lambda r: -r["per_hour"])


def _age(h: float) -> str:
    return f"{h:.0f} h" if h < 48 else f"{h / 24:.0f} d"


def _num(x: float) -> str:
    return f"{x / 1e6:.1f}M" if x >= 1e6 else f"{x / 1e3:.0f}K" if x >= 1e3 else f"{x:.0f}"


def report(rows: list[dict], query: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"FOUND_{slug(query, 40)}.md"
    lines = [f"# Viral right now: {query}", "", f"Searched {time.strftime('%Y-%m-%d %H:%M')}. "
             "Ranked by views per hour since upload.", "",
             "| # | Views/hour | Views | Age | Length | Licence | Channel | Title |", "|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        lines.append(f"| {i} | {_num(r['per_hour'])} | {_num(r['views'])} | {_age(r['hours'])} | "
                     f"{fmt_ts(r['duration'])} | {r['rights']} | {r['channel']} | [{r['title']}]({r['url']}) |")
    lines += ["", "Licence is for your information; you decide whether you have the rights to clip each video."]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def show(rows: list[dict]) -> None:
    print()
    short = {"Creative Commons": "CC", "Permitted channel": "permit", "Standard licence": "std"}
    print(f"{'#':>3}  {'views/h':>8}  {'views':>7}  {'age':>5}  {'length':>8}  {'lic.':<6}  title / channel")
    for i, r in enumerate(rows, 1):
        print(f"{i:>3}  {_num(r['per_hour']):>8}  {_num(r['views']):>7}  {_age(r['hours']):>5}  "
              f"{fmt_ts(r['duration']):>8}  {short.get(r['rights'], '?'):<6}  {r['title'][:60]}  ({r['channel'][:25]})")
    print("  lic.: CC = Creative Commons (credit added to captions), permit = in discover.allowed_channels,"
          " std = standard YouTube licence")
    print()

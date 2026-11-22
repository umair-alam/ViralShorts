"""ViralShorts - turn stream VODs / long videos into monetizable vertical clips.

Usage:
  python main.py <youtube-url-or-file> [more ...]
  python main.py --list urls.txt
Options:
  --no-ai          pick moments from loudness/chat spikes only (no Gemini key needed)
  --refresh-ai     ignore cached AI picks and ask Gemini again
  --max-clips N    clips per video (default from config.yaml)
  --no-voice       skip AI voice commentary
  --covers-only    re-make cover photos of already rendered clips (fast)
  --whole          don't clip: turn the entire video into one vertical post (hook, captions, voice, covers)
  --find "QUERY"   find videos going viral on YouTube now, then pick which ones to clip
  --period P       for --find: hour | today | week | month | year (default from config.yaml)
  --layout MODE    auto | blur | dual | crop | split
  --short-only / --long-only
"""
import argparse
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):  # Windows consoles can't print emoji from AI titles; never crash on it
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass

from viralshorts.pipeline import process, refresh_covers
from viralshorts.util import load_config, log, override


def find_sources(query: str, cfg: dict, period: str | None) -> list[str]:
    """Search, show the ranked list, ask which ones to clip. Rights are the user's decision."""
    from viralshorts import discover

    dcfg = dict(cfg.get("discover", {}))
    if period:
        dcfg["period"] = period
    rows = discover.search(query, dcfg, cfg.get("download", {}).get("cookies_from_browser", ""))
    if not rows:
        log("Nothing found. Try another search, a longer --period, or check discover settings in config.yaml.")
        return []
    discover.show(rows)
    rep = discover.report(rows, query, Path(cfg["output_dir"]) / "_found")
    log(f"List saved: {rep}")
    try:
        ans = input("Numbers to clip (e.g. 1,3 or 2-5), A = all, Enter = stop: ").strip()
    except EOFError:
        ans = ""
    if ans.lower() in ("a", "all"):
        return [r["url"] for r in rows]
    nums = []
    for x in ans.replace(" ", ",").split(","):
        if "-" in x and all(p.isdigit() for p in x.split("-", 1)):
            a0, a1 = map(int, x.split("-", 1))
            nums += range(a0, a1 + 1)
        elif x.isdigit():
            nums.append(int(x))
    return [rows[i - 1]["url"] for i in dict.fromkeys(nums) if 1 <= i <= len(rows)]


def main() -> None:
    ap = argparse.ArgumentParser(description="Turn long videos into viral Shorts/TikToks.")
    ap.add_argument("sources", nargs="*", help="YouTube URLs or local video files")
    ap.add_argument("--list", type=Path, help="text file with one URL/path per line")
    ap.add_argument("--config", type=Path)
    ap.add_argument("--no-ai", action="store_true")
    ap.add_argument("--refresh-ai", action="store_true")
    ap.add_argument("--max-clips", type=int)
    ap.add_argument("--pick", help="render these alternate moment IDs (see ALTERNATES.md), e.g. 7,9")
    ap.add_argument("--no-voice", action="store_true")
    ap.add_argument("--covers-only", action="store_true", help="re-make cover photos of rendered clips only")
    ap.add_argument("--whole", action="store_true", help="convert the whole video, no clipping")
    ap.add_argument("--find", metavar="QUERY", help="find viral YouTube videos, then choose which to clip")
    ap.add_argument("--period", choices=["hour", "today", "week", "month", "year"])
    ap.add_argument("--layout", choices=["auto", "split", "blur", "crop", "dual"])
    ap.add_argument("--niche", help="kind of video: auto, gaming, podcast, sports, comedy, education, news, "
                    "cooking, fitness, tech, motivation, vlog, music")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--short-only", action="store_true")
    g.add_argument("--long-only", action="store_true")
    a = ap.parse_args()

    sources = list(a.sources)
    if a.list:
        sources += [l.strip() for l in a.list.read_text(encoding="utf-8").splitlines()
                    if l.strip() and not l.startswith("#")]
    cfg0 = load_config(a.config)
    if a.find:
        found = find_sources(a.find, cfg0, a.period)
        if not found:
            sys.exit(0)
        sources += found
    if not sources:
        ap.print_help()
        sys.exit(1)

    cfg = load_config(a.config)
    patch: dict = {}
    if a.max_clips:
        patch.setdefault("clips", {})["max_clips"] = a.max_clips
    if a.no_voice:
        patch["commentary"] = {"enabled": False}
    if a.layout:
        patch["layout"] = {"mode": a.layout}
    if a.niche:
        patch["niche"] = a.niche.lower()
    if a.short_only:
        patch.setdefault("clips", {})["long"] = {"enabled": False}
    if a.long_only:
        patch.setdefault("clips", {})["short"] = {"enabled": False}
    cfg = override(cfg, patch)

    for src in sources:
        try:
            pick = [int(x) for x in a.pick.split(",") if x.strip()] if a.pick else None
            if a.covers_only:
                refresh_covers(src, cfg)
            else:
                process(src, cfg, use_ai=not a.no_ai, refresh_ai=a.refresh_ai, pick=pick, whole=a.whole)
        except SystemExit:
            raise
        except Exception as e:
            log(f"ERROR processing {src}: {e}")


if __name__ == "__main__":
    main()

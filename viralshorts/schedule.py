"""Turn ranked clips into dated posting slots: SCHEDULE.csv + a calendar file (.ics) with reminders.

Slots continue after the last slot of previously processed videos, so several videos never collide.
"""
import csv
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .util import read_json, with_tags, write_json


def _slots(cfg: dict, n: int, state: dict, vid: str) -> list[datetime]:
    sc = cfg.get("schedule", {})
    times = sorted(datetime.strptime(t, "%H:%M").time() for t in sc.get("times", ["13:00", "19:00"]))
    start = sc.get("start", "next_day")
    day = date.today() + timedelta(days=1) if start == "next_day" else date.fromisoformat(str(start))
    after = None
    others = [v for k, v in state.get("videos", {}).items() if k != vid]  # re-runs reuse their own slots
    if sc.get("continue_after_previous", True) and others:
        after = datetime.fromisoformat(max(others))
    now = datetime.now()
    out, d = [], day
    while len(out) < n:
        for t in times:
            slot = datetime.combine(d, t)
            if slot > now and (after is None or slot > after) and len(out) < n:
                out.append(slot)
        d += timedelta(days=1)
    return out


def _ics_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


def write(out_root: Path, results: list, cfg: dict, vid: str) -> list:
    if not results:
        return []
    state_file = Path(cfg["output_dir"]) / "schedule_state.json"
    state = read_json(state_file) if state_file.exists() else {}
    rows = sorted(results, key=lambda r: -r["score"])
    slots = _slots(cfg, len(rows), state, vid)
    plan = []
    for r, slot in zip(rows, slots):
        f = r["files"]
        plan.append({
            "when": slot.strftime("%Y-%m-%d %H:%M"),
            "clip": r["folder"],
            "score": r["score"],
            "youtube_file": f.get("short", ""),
            "tiktok_facebook_file": f.get("long", ""),
            "cover": f.get("cover", ""),
            "youtube_title": r["title"],
            "tiktok_caption": with_tags(r.get("tiktok_caption", ""), r.get("hashtags", [])),
            "facebook_caption": with_tags(r.get("facebook_caption", ""), r.get("hashtags", [])),
        })

    with open(out_root / "SCHEDULE.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(plan[0]))
        w.writeheader()
        w.writerows(plan)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ev = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//ViralShorts//EN", "CALSCALE:GREGORIAN"]
    for p in plan:
        t0 = datetime.strptime(p["when"], "%Y-%m-%d %H:%M")
        folder = out_root / p["clip"]
        desc = (f"Folder: {folder}\n\nYOUTUBE ({p['youtube_file']}): {p['youtube_title']}\n\n"
                f"TIKTOK + FACEBOOK ({p['tiktok_facebook_file']}): {p['tiktok_caption']}\n\n"
                f"Cover: {p['cover']}  |  Full captions: upload_kit.txt")
        ev += ["BEGIN:VEVENT", f"UID:{uuid.uuid4()}@viralshorts", f"DTSTAMP:{stamp}",
               f"DTSTART:{t0:%Y%m%dT%H%M%S}", f"DTEND:{t0 + timedelta(minutes=15):%Y%m%dT%H%M%S}",
               f"SUMMARY:{_ics_escape('Post clip: ' + p['youtube_title'])}",
               f"DESCRIPTION:{_ics_escape(desc)}",
               "BEGIN:VALARM", "TRIGGER:-PT10M", "ACTION:DISPLAY", "DESCRIPTION:Post clip", "END:VALARM",
               "END:VEVENT"]
    ev.append("END:VCALENDAR")
    (out_root / "SCHEDULE.ics").write_bytes(("\r\n".join(ev) + "\r\n").encode("utf-8"))

    state.setdefault("videos", {})[vid] = datetime.strptime(plan[-1]["when"], "%Y-%m-%d %H:%M").isoformat()
    write_json(state_file, state)
    return plan

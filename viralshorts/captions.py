"""Word-by-word karaoke captions + hook box, written as an ASS subtitle file."""
import re


def _ass_color(hex_rgb: str) -> str:
    h = hex_rgb.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _t(sec: float) -> str:
    sec = max(0.0, sec)
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _clean(w: str, upper: bool) -> str:
    w = re.sub(r"[{}\\]", "", w).strip()
    w = w.rstrip(",.;:")
    return w.upper() if upper else w


def _wrap(text: str, width: int) -> str:
    lines, cur = [], ""
    for word in text.split():
        if cur and len(cur) + 1 + len(word) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return r"\N".join(lines)


def build_ass(words: list[dict], clip_start: float, clip_end: float, hook: str, hook_dur: float,
              pos: dict, cfg: dict) -> str:
    cc = cfg["captions"]
    font, size = cc["font"], cc["size"]
    base, hi = _ass_color(cc["color"]), _ass_color(cc["highlight_color"])
    upper = cc.get("uppercase", True)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{size},{base},&H000000FF,&H00000000,&H90000000,-1,0,0,0,100,100,1,0,1,7,4,5,40,40,0,1
Style: Hook,{font},{int(size * 0.72)},&H00101010,&H000000FF,&H00FFFFFF,&H00FFFFFF,-1,0,0,0,100,100,0,0,3,22,0,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if hook:
        if pos.get("hook_persist"):  # layouts with a title band keep the hook up for the whole clip
            hook_dur = clip_end - clip_start
        ev.append(f"Dialogue: 1,{_t(0)},{_t(hook_dur)},Hook,,0,0,0,,"
                  f"{{\\pos(540,{pos['hook_y']})\\fad(120,200)}}{_wrap(_clean(hook, True), 20)}")

    ws = [dict(w, w=_clean(w["w"], upper)) for w in words
          if w["e"] > clip_start and w["s"] < clip_end and _clean(w["w"], upper)]
    groups, cur = [], []
    n = cc["words_per_group"]
    for w in ws:
        if cur and (len(cur) >= n or w["s"] - cur[-1]["e"] > 0.5
                    or sum(len(x["w"]) for x in cur) + len(w["w"]) > 18
                    or cur[-1]["w"][-1:] in "?!"):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    cy = pos["cap_y"]
    dur = clip_end - clip_start
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"] + 0.25
        if gi + 1 < len(groups):
            g_end = min(g_end, groups[gi + 1][0]["s"])
        for i, w in enumerate(g):
            s = w["s"] - clip_start
            e = (g[i + 1]["s"] if i + 1 < len(g) else g_end) - clip_start
            s, e = max(0.0, s), min(dur, e)
            if e <= s:
                continue
            parts = [f"{{\\c{hi}}}{x['w']}{{\\c{base}}}" if j == i else x["w"] for j, x in enumerate(g)]
            pop = r"\fscx82\fscy82\t(0,90,\fscx100\fscy100)" if i == 0 else ""
            ev.append(f"Dialogue: 0,{_t(s)},{_t(e)},Cap,,0,0,0,,{{\\pos(540,{cy}){pop}}}{' '.join(parts)}")
    return head + "\n".join(ev) + "\n"

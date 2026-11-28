"""Moment selection: Gemini (primary) or a signal-only heuristic (fallback / --no-ai)."""
import json
import time
from bisect import bisect_left, bisect_right

from .util import fmt_ts, log


# Niche presets: what a great moment looks like, what to skip, and the broad hashtags for each kind of video.
# "auto" lets the AI work out the niche from the title, description and transcript.
NICHES = {
    "auto": dict(
        label="Auto-detect",
        editor="a viral short-form clip channel. First work out the niche of this video (gaming, podcast, sports, "
               "comedy, education, news, cooking, fitness, tech, motivation, vlog, music...) from the title, "
               "description and transcript, then judge every moment by what goes viral in THAT niche. You turn "
               "long videos",
        good="the strongest moments for this niche: funny or shocking lines, big reactions, hot takes, surprising "
             "facts, clutch or fail moments, emotional beats, satisfying results, unexpected twists",
        bad="needs outside context, slow setup, dead air, intros/outros, sponsor reads, menus or loading screens",
        tags="fyp, viral, the niche (e.g. gaming, podcast, sports)",
        broad=["fyp", "viral"]),
    "gaming": dict(
        label="Gaming / streams",
        editor="a viral gaming clip channel. You turn long Twitch/YouTube stream VODs and gameplay videos",
        good="fails, clutch plays, rage, jump scares, funny lines, unexpected twists, chat going crazy, hot takes",
        bad="needs outside context, slow setup, menus/loading, dead air, the stream intro/outro",
        tags="gaming, gamingclips, the game name",
        broad=["gaming", "gamingclips", "fyp"]),
    "podcast": dict(
        label="Podcast / interview / talk",
        editor="a viral podcast clip channel. You turn long podcasts, interviews and talk shows",
        good="hot takes, controversial opinions, a guest's best story, funny exchanges, surprising facts or "
             "numbers, emotional confessions, strong advice in one breath, heated disagreements",
        bad="rambling, inside jokes that need earlier context, sponsor reads, intros/outros, cross-talk with no point",
        tags="podcast, podcastclips, the show or guest name",
        broad=["podcast", "podcastclips", "fyp"]),
    "sports": dict(
        label="Sports",
        editor="a viral sports highlights channel. You turn full matches, highlight reels and sports shows",
        good="goals, knockouts, buzzer beaters, huge saves, skill moves, fights and red cards, crowd eruptions, "
             "commentator going crazy, post-match reactions",
        bad="stoppages, replays of the same play with no new angle, studio filler, ad breaks",
        tags="sports, the sport, the team or player name",
        broad=["sports", "highlights", "fyp"]),
    "comedy": dict(
        label="Comedy / entertainment",
        editor="a viral comedy clip channel. You turn stand-up sets, sketches, pranks and funny videos",
        good="the funniest bits with a clear setup and punchline, crowd laughing hard, awkward moments, "
             "pranks paying off, absurd reactions",
        bad="jokes that need an earlier callback, long setups with a weak payoff, dead air",
        tags="comedy, funny, standup or the comedian's name",
        broad=["comedy", "funny", "fyp"]),
    "education": dict(
        label="Education / how-to",
        editor="a viral educational shorts channel. You turn lectures, explainers and tutorials",
        good="a mind-blowing fact, a myth busted, one clear tip or trick explained start to finish, "
             "a surprising before/after, a simple answer to a common question",
        bad="slide transitions, housekeeping, explanations that rely on an earlier part, long derivations",
        tags="learnontiktok, education, the subject",
        broad=["learnontiktok", "education", "fyp"]),
    "news": dict(
        label="News / commentary",
        editor="a viral news and commentary clip channel. You turn news segments, debates and commentary videos",
        good="the key reveal, a strong opinion, a heated exchange, a shocking statistic, a clear one-minute "
             "explanation of the story",
        bad="anchor hand-offs, recaps, ad breaks; never twist what someone said or cut it out of context",
        tags="news, the topic or person",
        broad=["news", "fyp"]),
    "cooking": dict(
        label="Cooking / food",
        editor="a viral food channel. You turn cooking videos, recipes and food reviews",
        good="the satisfying money shot (cheese pull, sizzle, the cut), a clever trick, a full quick recipe, "
             "a big taste reaction, a disaster",
        bad="shopping, long prep with no payoff, intros/outros",
        tags="food, cooking, recipe, the dish",
        broad=["food", "cooking", "fyp"]),
    "fitness": dict(
        label="Fitness / health",
        editor="a viral fitness channel. You turn workouts, coaching and health videos",
        good="one clear tip or exercise fix, a transformation, a big lift or PR, a myth busted, motivating lines",
        bad="warm-ups, repetitive sets with no talking, intros/outros",
        tags="fitness, gym, workout",
        broad=["fitness", "gym", "fyp"]),
    "tech": dict(
        label="Tech / reviews",
        editor="a viral tech channel. You turn reviews, unboxings and tech explainers",
        good="the verdict, a surprising feature or flaw, a side-by-side comparison, a price reveal, a hidden trick",
        bad="spec read-outs, unboxing with no reaction, sponsor reads",
        tags="tech, the product or brand",
        broad=["tech", "fyp"]),
    "motivation": dict(
        label="Motivation / business",
        editor="a viral motivation and business channel. You turn speeches, interviews and business talks",
        good="one quotable line with its context, a powerful story, hard-hitting advice, a money or "
             "success lesson told start to finish",
        bad="small talk, introductions, Q&A logistics",
        tags="motivation, mindset, business or success",
        broad=["motivation", "mindset", "fyp"]),
    "vlog": dict(
        label="Vlog / IRL / reactions",
        editor="a viral IRL and vlog clip channel. You turn vlogs, IRL streams and reaction videos",
        good="unexpected encounters, funny interactions with strangers, big reactions, drama, wholesome "
             "moments, something going wrong",
        bad="travelling with no talking, sponsor reads, intros/outros",
        tags="vlog, irl, the creator name",
        broad=["vlog", "irl", "fyp"]),
    "music": dict(
        label="Music / performance",
        editor="a viral music clip channel. You turn live performances, covers and music videos",
        good="the drop, the high note, the chorus, crowd singing along, an impressive solo, a surprise guest",
        bad="tuning, talking between songs, long instrumental intros",
        tags="music, live, the artist or song",
        broad=["music", "live", "fyp"]),
}


def niche(cfg) -> dict:
    return NICHES.get(str(cfg.get("niche") or "auto").lower(), NICHES["auto"])


PROMPT = """You are the head editor of {editor} into YouTube Shorts and TikToks that earn money.

Source video title: "{title}"
Creator / speaker: {streamer}
{context}This section covers {t0}s to {t1}s of the video.

Below is the transcript (each line = [start seconds] speech), followed by HYPE SIGNALS detected \
automatically (audio loudness spikes = screaming/explosions/big reactions; chat spikes = viewers \
reacting, with sample messages; MOST REPLAYED = YouTube's own data on the parts real viewers rewound and \
rewatched - the strongest evidence of all: a moment there should almost always be picked, and its cuts must \
contain the replayed span). Moments where speech, loudness and chat spikes line up are usually \
the strongest. Speech alone can also carry a clip (funny lines, rants, stories). CHAPTERS (if listed) are \
the creator's own sections: use their boundaries as natural places for a long cut to start and end.

Find up to {k} moments in THIS section that would work as standalone vertical clips. Good: {good}. \
Bad: {bad}.

For EACH moment give two cuts (absolute VOD seconds, decimals ok):
- short_start/short_end: {smin}-{smax} seconds long, for YouTube Shorts. Start 0-2s before the \
action or line that hooks; end right after the payoff so it loops. No slow lead-in.
- long_start/long_end: the COMPLETE STORY of the moment, {lmin}-{lmax} seconds, for TikTok Creator \
Rewards / Facebook (only videos over 60s earn). It must contain the short cut. Start where the story \
actually begins (the goal, the situation, the first line that sets it up) and end right after the payoff \
and the reaction, so a viewer who never saw the original video understands it fully. Use as much of the \
{lmax}s as the story needs, but never pad: no dead air, menus, loading or unrelated chatter at either end. \
If the story is short, stay near {lmin}s.

Also write:
- hook_text: on-screen hook, max 7 words, creates curiosity, no lies.
- cover_text: cover-photo headline, 2-4 punchy words (different from hook_text), e.g. "BIGFOOT IS REAL?!".
- intro_voice: one energetic commentator line spoken over the first 2-3 seconds, max 12 words, \
casual internet tone, talks about the person on screen in third person (call them {call}), never spoils \
the payoff.
- reaction: {reaction_rule}
- title: YouTube Shorts title, max 70 chars, punchy, include the main subject (game, show, person, team, \
product...) if known.
- tiktok_caption: max 150 chars, conversational, ends with a question to drive comments.
- facebook_caption: 1-2 sentences.
- hashtags: 4-6 lowercase tags without '#', mix broad ({tags}) and specific.
- game: the main subject as a short badge, 1-3 words (game name, show, person, team, product, dish...), \
or "" if unclear.
- category: one of fail, clutch, funny, rage, scare, hype, story, wholesome, insight, emotional, other.
- score: 1-100 honest prediction of viral potential (most moments are 40-70; reserve 85+ for exceptional).
- reason: one sentence why it works.

Return JSON only: {{"moments": [{{"short_start": 0, "short_end": 0, "long_start": 0, "long_end": 0, \
"hook_text": "", "cover_text": "", "intro_voice": "", "reaction": null, "title": "", "tiktok_caption": "", \
"facebook_caption": "", "hashtags": [], "game": "", "category": "", "score": 0, "reason": ""}}]}}
If nothing in this section is clip-worthy, return {{"moments": []}}.

TRANSCRIPT:
{transcript}

HYPE SIGNALS:
{signals}
"""

REACTION_ON = ('either null or {"time": <absolute seconds inside the short cut, during a pause in '
               'speech, after the hook>, "text": "<max 6 words, e.g. \\"no way he survived that\\">"}. '
               'Only add one if it genuinely adds to the moment.')
REACTION_OFF = "always null."


def _niche_vars(cfg) -> dict:
    n = niche(cfg)
    return {"editor": n["editor"], "good": n["good"], "bad": n["bad"], "tags": n["tags"]}


def _default_call(cfg) -> str:
    """How the voice refers to the person on screen when streamer_name is empty."""
    if str(cfg.get("niche") or "auto").lower() == "gaming":
        return '"bro"'
    return ('a fitting role word, e.g. "this professor", "the chef", "the guest", "the host", "this coach" '
            '(say "bro" only for gaming streams)')


def _context(info) -> str:
    """Creator metadata: description and tags (help name the game and write titles)."""
    out = []
    desc = " ".join((info.get("description") or "").split())[:600]
    if desc:
        out.append(f'Video description: "{desc}"')
    if info.get("tags"):
        out.append("Video tags: " + ", ".join(info["tags"][:15]))
    return "".join(x + "\n" for x in out)


def _window_text(transcript, sig, t0, t1, chapters=()):
    lines = [f"[{s['start']:.1f}] {s['text']}" for s in transcript["segments"]
             if t0 <= s["start"] < t1 and s["text"]]
    sl = []
    for c in chapters:
        if c["end"] > t0 and c["start"] < t1:
            sl.append(f"CHAPTER {c['start']:.0f}s-{c['end']:.0f}s: {c['title']}")
    for a, b, v in sig.get("replay_peaks", []):
        if b > t0 and a < t1:
            sl.append(f"MOST REPLAYED {a:.0f}s-{b:.0f}s (strength {v:.2f})")
    for t, z in sig["loud_peaks"]:
        if t0 <= t < t1:
            sl.append(f"LOUD SPIKE at {t}s (strength {z:.1f})")
    for t, z in sig["chat_peaks"]:
        if t0 <= t < t1:
            sample = []
            for dt in range(-3, 8):
                sample += sig["chat_msgs"].get(t + dt, [])
            sl.append(f"CHAT SPIKE at {t}s (strength {z:.1f}): " + " | ".join(sample[:8]))
    return "\n".join(lines), "\n".join(sl) or "(none detected)"


def _parse(text: str) -> list:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    a, b = text.find("{"), text.rfind("}")
    data = json.loads(text[a:b + 1] if a >= 0 else text)
    return data.get("moments", []) if isinstance(data, dict) else data


def _call_gemini(client, model, prompt, retries=4):
    from google.genai import types

    json_mode = True
    for attempt in range(retries):
        try:
            cfg = types.GenerateContentConfig(temperature=0.6,
                                              response_mime_type="application/json" if json_mode else None)
            r = client.models.generate_content(model=model, contents=prompt, config=cfg)
            return _parse(r.text)
        except json.JSONDecodeError:
            log("  Gemini returned malformed JSON; retrying")
        except Exception as e:
            msg = str(e)
            if "JSON mode" in msg and json_mode:
                json_mode = False  # API version without JSON mode: ask for plain text JSON instead
                continue
            if any(s in msg for s in ("API_KEY_INVALID", "PERMISSION_DENIED", "NOT_FOUND", "UNAUTHENTICATED")):
                raise SystemExit(f"Gemini rejected the request: {msg[:300]}\nCheck GEMINI_API_KEY in .env "
                                 f"and gemini.model in config.yaml.")
            wait = 20 * (attempt + 1)
            log(f"  Gemini error ({msg[:150]}); retry in {wait}s")
            time.sleep(wait)
    return []


def gemini_moments(info, transcript, sig, cfg) -> list[dict]:
    from google import genai
    from google.genai import types

    g, c = cfg["gemini"], cfg["clips"]
    # v1beta: the plain v1 endpoint rejects JSON mode for some key types
    client = genai.Client(api_key=g["api_key"], http_options=types.HttpOptions(api_version="v1beta"))
    dur = info["duration"]
    win = g["window_minutes"] * 60
    name = cfg.get("streamer_name") or ""
    out = []
    t0, n_win = 0.0, max(1, int(dur // win) + (1 if dur % win > 60 else 0))
    i = 0
    while t0 < dur - 20:
        i += 1
        t1 = min(dur, t0 + win)
        text, sigs = _window_text(transcript, sig, t0, t1, info.get("chapters") or [])
        if len(text) < 200 and sigs == "(none detected)":
            t0 = t1
            continue
        log(f"Gemini analysing {fmt_ts(t0)} - {fmt_ts(t1)} (window {i}/{n_win})")
        prompt = PROMPT.format(
            **_niche_vars(cfg),
            title=info["title"], streamer=name or "unknown", call=name or _default_call(cfg), context=_context(info),
            t0=int(t0), t1=int(t1), k=g["candidates_per_window"],
            smin=c["short"]["min_sec"], smax=c["short"]["max_sec"],
            lmin=c["long"]["min_sec"], lmax=c["long"]["max_sec"],
            reaction_rule=REACTION_ON if cfg["commentary"].get("reactions") else REACTION_OFF,
            transcript=text or "(no speech)", signals=sigs,
        )
        for m in _call_gemini(client, g["model"], prompt):
            try:
                m["short_start"], m["short_end"] = float(m["short_start"]), float(m["short_end"])
                m["long_start"], m["long_end"] = float(m["long_start"]), float(m["long_end"])
                m["score"] = int(m.get("score", 50))
                out.append(m)
            except (KeyError, TypeError, ValueError):
                continue
        t0 = t1
        time.sleep(4)  # stay under free-tier rate limits
    return out


def heuristic_moments(info, transcript, sig, cfg) -> list[dict]:
    """No-AI fallback: clip around the strongest loudness/chat peaks."""
    c = cfg["clips"]
    out = []
    replay = [((a + b) / 2, 2.5 + 3 * v) for a, b, v in sig.get("replay_peaks", [])]  # real rewatch data first
    peaks = replay + [p for p in sig["combined_peaks"] if all(abs(p[0] - r[0]) > 20 for r in replay)]
    for t, z in sorted(peaks, key=lambda p: -p[1]):
        segs = [s["text"] for s in transcript["segments"] if t - 15 <= s["start"] <= t + 10]
        text = " ".join(segs)
        title = (text[:60].rsplit(" ", 1)[0] + "...") if len(text) > 60 else (text or "Wait for it...")
        out.append({
            "short_start": t - c["short"]["min_sec"] * 0.6, "short_end": t + c["short"]["min_sec"] * 0.6,
            "long_start": t - c["long"]["min_sec"] * 0.55, "long_end": t + c["long"]["min_sec"] * 0.5,
            "hook_text": "WAIT FOR IT...", "intro_voice": "Okay, watch this. You are not ready.",
            "reaction": None, "title": title, "tiktok_caption": title + " Would you have survived this?",
            "facebook_caption": title, "hashtags": list(niche(cfg)["broad"]),
            "game": "", "category": "hype", "score": min(95, int(50 + z * 8)),
            "reason": f"Replay/loudness/chat spike (z={z:.1f}) at {fmt_ts(t)}",
        })
    return out


# ---------- boundary fitting ----------

class WordIndex:
    def __init__(self, words):
        self.words = words
        self.starts = [w["s"] for w in words]
        self.ends = [w["e"] for w in words]

    def snap_start(self, t):
        """Move start to the beginning of the word in progress at t (never cut a word)."""
        i = bisect_right(self.starts, t) - 1
        if i >= 0 and self.ends[i] > t:
            return max(0.0, self.starts[i] - 0.1)
        return max(0.0, t)

    def snap_end(self, t):
        """Move end to the end of the word in progress at t, plus a small tail."""
        i = bisect_left(self.ends, t)
        if i < len(self.words) and self.starts[i] < t:
            return self.ends[i] + 0.3
        return t

    def last_end_before(self, t, floor):
        i = bisect_right(self.ends, t) - 1
        if i >= 0 and self.ends[i] > floor:
            return self.ends[i] + 0.25
        return t


def fit(start, end, lo, hi, idx: WordIndex, duration):
    start = idx.snap_start(max(0.0, start))
    end = idx.snap_end(min(duration, end))
    if end - start < lo:
        need = lo - (end - start)
        end = min(duration, idx.snap_end(end + need))
        if end - start < lo:
            start = max(0.0, idx.snap_start(end - lo - 0.3))
    if end - start > hi:
        end = idx.last_end_before(start + hi, start + lo)
        end = min(end, start + hi)
    if end - start < lo:  # word snapping failed (e.g. dense speech) -> hard length
        end = min(duration, start + lo + 0.2)
        start = max(0.0, end - lo - 0.2)
    return round(start, 2), round(end, 2)


def select(moments, info, words, cfg, force_ids: list[int] | None = None) -> list[dict]:
    """Pick the best non-overlapping moments. force_ids: render exactly these candidate ids."""
    c = cfg["clips"]
    idx = WordIndex(words)
    dur = info["duration"]
    picked = []
    for i, m in enumerate(moments, 1):
        m.setdefault("id", i)
    pool = [m for m in moments if m["id"] in force_ids] if force_ids else moments
    for m in sorted(pool, key=lambda m: -m["score"]):
        if not force_ids and m["score"] < c["min_score"] and picked:
            continue
        s0, s1 = fit(m["short_start"], m["short_end"], c["short"]["min_sec"], c["short"]["max_sec"], idx, dur)
        ls, le = min(m["long_start"], s0), max(m["long_end"], s1)
        l0, l1 = fit(ls, le, c["long"]["min_sec"], c["long"]["max_sec"], idx, dur)
        if s1 - s0 < c["short"]["min_sec"] - 1 or dur < c["short"]["min_sec"]:
            continue
        overlap = any(min(s1, p["short"][1]) - max(s0, p["short"][0]) > 0.3 * (s1 - s0) for p in picked)
        if overlap and not force_ids:
            continue
        m = dict(m, short=[s0, s1], long=[l0, l1] if l1 - l0 >= c["long"]["min_sec"] - 0.5 else None)
        picked.append(m)
        if len(picked) >= c["max_clips"] and not force_ids:
            break
    return picked


# ---------- whole-video mode (no clipping) ----------

WHOLE_PROMPT = """You are the head editor of {editor} into vertical videos. This WHOLE video ({dur}s) \
will be posted as one vertical TikTok / Reel / Short, without cutting it. Write the packaging for it.

Source video title: "{title}"
Creator / speaker: {streamer}
{context}
Write:
- hook_text: on-screen hook shown at the start, max 7 words, creates curiosity, no lies.
- cover_text: cover-photo headline, 2-4 punchy words (different from hook_text), e.g. "BIGFOOT IS REAL?!".
- intro_voice: one energetic commentator line spoken over the first 2-3 seconds, max 12 words, \
casual internet tone, talks about the person on screen in third person (call them {call}), never spoils \
the payoff.
- reaction: {reaction_rule}
- title: YouTube Shorts title, max 70 chars, punchy, include the main subject (game, show, person, team, \
product...) if known.
- tiktok_caption: max 150 chars, conversational, ends with a question to drive comments.
- facebook_caption: 1-2 sentences.
- hashtags: 4-6 lowercase tags without '#', mix broad ({tags}) and specific.
- game: the main subject as a short badge, 1-3 words (game name, show, person, team, product, dish...), \
or "" if unclear.
- category: one of fail, clutch, funny, rage, scare, hype, story, wholesome, insight, emotional, other.
- score: 1-100 honest prediction of viral potential.
- reason: one sentence on what makes it watchable.

Return JSON only: {{"moments": [{{"hook_text": "", "cover_text": "", "intro_voice": "", "reaction": null, \
"title": "", "tiktok_caption": "", "facebook_caption": "", "hashtags": [], "game": "", "category": "", \
"score": 0, "reason": ""}}]}}

TRANSCRIPT:
{transcript}

HYPE SIGNALS:
{signals}
"""


def whole_meta(info, transcript, sig, cfg, use_ai=True) -> dict:
    """Hook, titles, captions and voice line for posting the entire video as one vertical clip."""
    dur = info["duration"]
    m = None
    if use_ai and cfg["gemini"]["api_key"]:
        from google import genai
        from google.genai import types

        g = cfg["gemini"]
        name = cfg.get("streamer_name") or ""
        text, sigs = _window_text(transcript, sig, 0, min(dur, 45 * 60) + 1, info.get("chapters") or [])
        client = genai.Client(api_key=g["api_key"], http_options=types.HttpOptions(api_version="v1beta"))
        log("Gemini writing the hook, titles and captions for the whole video")
        prompt = WHOLE_PROMPT.format(
            **_niche_vars(cfg), dur=int(dur), title=info["title"], streamer=name or "unknown", call=name or _default_call(cfg),
            context=_context(info),
            reaction_rule=REACTION_ON.replace("inside the short cut", "inside the video")
            if cfg["commentary"].get("reactions") else REACTION_OFF,
            transcript=text or "(no speech)", signals=sigs)
        got = _call_gemini(client, g["model"], prompt)
        m = got[0] if got else None
    if not m:
        if use_ai:
            log("AI unavailable; using a generic hook and the video title.")
        t = info["title"][:70]
        m = {"hook_text": "WAIT FOR IT...", "cover_text": "", "intro_voice": "Okay, watch this. You are not ready.",
             "reaction": None, "title": t, "tiktok_caption": t + " What would you have done?",
             "facebook_caption": t, "hashtags": list(niche(cfg)["broad"]), "game": "",
             "category": "other", "score": 50, "reason": "Whole video"}
    m["score"] = int(m.get("score") or 50)
    m["id"] = 1
    return m

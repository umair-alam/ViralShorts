"""Cover photo, thumbnail style: a full-screen hero frame, punchy colour, a game badge and a huge headline
with the last words on a tilted sticker."""
from pathlib import Path

import numpy as np

from .util import run

FONT_CANDIDATES = [r"C:\Windows\Fonts\ariblk.ttf", r"C:\Windows\Fonts\impact.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
W_OUT, H_OUT = 1080, 1920


def best_times(video: Path, start: float, end: float, n: int = 2, samples: int = 24) -> list[float]:
    """Up to n striking moments (sharp, colourful, well lit, with action), at least 3 s apart."""
    import cv2

    cap = cv2.VideoCapture(str(video))
    span = end - start
    scored = []
    for i in range(samples):
        rel = 0.08 + 0.87 * i / max(1, samples - 1)
        t = start + span * rel
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, f = cap.read()
        if not ok:
            continue
        cap.set(cv2.CAP_PROP_POS_MSEC, (t + 0.25) * 1000)
        ok2, f2 = cap.read()
        small = cv2.resize(f, (480, 270))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sharp = np.log1p(cv2.Laplacian(gray, cv2.CV_64F).var())
        b, g, r = [c.astype(float) for c in cv2.split(small)]
        color = np.log1p(np.std(r - g) + np.std(0.5 * (r + g) - b))
        light = -abs(gray.mean() - 125) / 35  # penalise very dark / blown-out frames
        action = 0.0
        if ok2:
            g2 = cv2.cvtColor(cv2.resize(f2, (480, 270)), cv2.COLOR_BGR2GRAY)
            action = min(2.0, np.abs(g2.astype(float) - gray).mean() / 12)  # something is happening
        centre = -abs(rel - 0.55) * 0.8
        scored.append((sharp + 1.2 * color + light + action + centre, t))
    cap.release()
    picks: list[float] = []
    for _, t in sorted(scored, reverse=True):
        if all(abs(t - p) >= 3 for p in picks):
            picks.append(t)
        if len(picks) == n:
            break
    return picks or [start + span * 0.5]


def _font(size: int):
    from PIL import ImageFont

    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


def _wrap(draw, words, font, max_w):
    lines, cur = [], []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and draw.textlength(trial, font=font) > max_w:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def _rgb(hexcol: str) -> tuple:
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _grade(img):
    """Thumbnail look: richer colour, more contrast, crisper detail, darker edges."""
    from PIL import Image, ImageEnhance, ImageFilter

    img = ImageEnhance.Color(img).enhance(1.35)
    img = ImageEnhance.Contrast(img).enhance(1.18)
    img = ImageEnhance.Brightness(img).enhance(1.05)
    img = img.filter(ImageFilter.UnsharpMask(radius=2.2, percent=90, threshold=2))
    w, h = img.size
    yy, xx = np.mgrid[0:h, 0:w]
    d = np.sqrt(((xx - w / 2) / (w / 2)) ** 2 + ((yy - h * 0.55) / (h * 0.62)) ** 2)
    vig = np.clip((d - 0.55) / 0.75, 0, 1) ** 1.6 * 0.6
    arr = np.asarray(img).astype(np.float32) * (1 - vig[..., None])
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def _shade(img, top_frac=0.48, strength=190):
    """Dark gradient behind the headline so it reads on any frame."""
    from PIL import Image, ImageDraw

    w, h = img.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    top = int(h * top_frac)
    for y in range(top):
        d.line([(0, y), (w, y)], fill=int(strength * (1 - y / top) ** 1.4))
    return Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), img, mask)


def _headline(text: str, highlight: str):
    """Transparent layer: white lines with heavy outline + shadow, last line on a yellow sticker."""
    from PIL import Image, ImageDraw, ImageFilter

    words = text.upper().replace("\n", " ").split() or ["WATCH"]
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_w = W_OUT - 230  # room for the outline, the sticker padding and the tilt
    size = 190
    while size > 80:
        font = _font(size)
        lines = _wrap(probe, words, font, max_w)
        if len(lines) == 1 and len(words) > 1:  # split so the last word(s) get the sticker
            k = max(1, len(words) // 2)
            lines = [" ".join(words[:k]), " ".join(words[k:])]
        widest = max(probe.textlength(l, font=font) for l in lines)
        if len(lines) <= 3 and widest <= max_w:
            break
        size -= 8
    lh = int(size * 1.12)
    layer = Image.new("RGBA", (W_OUT, lh * len(lines) + 120), (0, 0, 0, 0))
    shadow = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    d, sd = ImageDraw.Draw(layer), ImageDraw.Draw(shadow)
    stroke = max(8, size // 12)
    hi = _rgb(highlight)
    y = 40
    for i, line in enumerate(lines):
        w = d.textlength(line, font=font)
        x = (W_OUT - w) / 2
        last = i == len(lines) - 1 and len(lines) > 1
        if last:  # sticker: yellow box, black text
            pad_x, pad_y = 34, int(size * 0.10)
            box = [x - pad_x, y - pad_y + int(size * 0.08), x + w + pad_x, y + size + pad_y]
            sd.rounded_rectangle([box[0] + 12, box[1] + 14, box[2] + 12, box[3] + 14], 18, fill=(0, 0, 0, 200))
            d.rounded_rectangle(box, 18, fill=hi + (255,), outline=(0, 0, 0, 255), width=7)
            d.text((x, y), line, font=font, fill=(10, 10, 10, 255))
        else:
            sd.text((x + 10, y + 12), line, font=font, fill=(0, 0, 0, 220), stroke_width=stroke,
                    stroke_fill=(0, 0, 0, 220))
            d.text((x, y), line, font=font, fill=(255, 255, 255, 255), stroke_width=stroke,
                   stroke_fill=(0, 0, 0, 255))
        y += lh + (int(size * 0.12) if last or i == len(lines) - 2 else 0)
    shadow = shadow.filter(ImageFilter.GaussianBlur(8))
    out = Image.alpha_composite(shadow, layer)
    return out.rotate(3, resample=Image.BICUBIC, expand=True)


def _badge(text: str):
    from PIL import Image, ImageDraw

    font = _font(68)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    w = int(probe.textlength(text, font=font))
    img = Image.new("RGBA", (w + 80, 112), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w + 79, 111], 24, fill=(230, 30, 40, 255), outline=(255, 255, 255, 255), width=5)
    d.text((40, 14), text, font=font, fill=(255, 255, 255, 255))
    return img


def short_game(name: str) -> str:
    """'Grand Theft Auto 6' -> 'GTA 6' for the badge; short names stay as they are."""
    name = (name or "").strip()
    if len(name) <= 14:
        return name
    parts = name.replace(":", " ").split()
    head = "".join(p[0] for p in parts if p[0].isalpha() and not p.isdigit())
    tail = " ".join(p for p in parts if p.isdigit() or (p.upper() == p and len(p) <= 4 and not p.isalpha()))
    return f"{head} {tail}".strip()[:14]


def make_cover(video: Path, t: float, frame_filter: str, text: str, out: Path, highlight: str,
               badge: str = "") -> None:
    """frame_filter: an ffmpeg filter_complex ending in [base] that yields a full-screen 1080x1920 frame."""
    from PIL import Image

    frame = out.with_suffix(".frame.png")
    run(["ffmpeg", "-y", "-hide_banner", "-ss", f"{t:.3f}", "-i", video, "-filter_complex", frame_filter,
         "-map", "[base]", "-frames:v", "1", frame])
    img = Image.open(frame).convert("RGB").resize((W_OUT, H_OUT))
    frame.unlink(missing_ok=True)

    img = _shade(_grade(img))
    img = img.convert("RGBA")
    y = int(H_OUT * 0.115)  # below the TikTok/Shorts top bar
    if badge:
        b = _badge(badge.upper()[:18])
        img.alpha_composite(b, ((W_OUT - b.width) // 2, y))
        y += b.height + 20
    head = _headline(text, highlight)
    if head.width > W_OUT:  # the tilt widens the layer; trim the empty margins
        cut = (head.width - W_OUT) // 2
        head = head.crop((cut, 0, cut + W_OUT, head.height))
    img.alpha_composite(head, ((W_OUT - head.width) // 2, y))
    img.convert("RGB").save(out, "JPEG", quality=93, optimize=True)

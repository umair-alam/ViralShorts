import json
import os
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def log(msg: str) -> None:
    print(f"[viralshorts] {msg}", flush=True)


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: Path | None = None) -> dict:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    path = path or ROOT / "config.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    cfg["gemini"]["api_key"] = cfg["gemini"].get("api_key") or os.environ.get("GEMINI_API_KEY", "")
    for k in ("output_dir", "work_dir"):  # relative paths live inside the app folder, wherever it is cloned
        p = Path(cfg.get(k) or k.split("_")[0])
        cfg[k] = str(p if p.is_absolute() else ROOT / p)
    return cfg


def override(cfg: dict, patch: dict) -> dict:
    return _merge(cfg, patch)


def slug(text: str, n: int = 50) -> str:
    s = re.sub(r"[^\w\- ]+", "", text, flags=re.UNICODE).strip()
    s = re.sub(r"\s+", "_", s)
    return (s[:n].rstrip("_") or "clip")


def run(cmd: list, cwd: Path | None = None, quiet: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-25:])
        raise RuntimeError(f"Command failed ({cmd[0]}):\n{tail}")
    return r


def probe(path: Path) -> dict:
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", path])
    data = json.loads(r.stdout)
    v = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    return {
        "duration": float(data["format"].get("duration", 0)),
        "width": int(v["width"]) if v else 0,
        "height": int(v["height"]) if v else 0,
        "has_audio": a is not None,
    }


def read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p: Path, obj) -> None:
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def with_tags(caption: str, tags: list) -> str:
    """Append hashtags to a caption, skipping any the caption already contains (case-insensitive)."""
    caption = (caption or "").strip()
    have = {t.lower() for t in re.findall(r"#(\w+)", caption)}
    extra = []
    for t in tags or []:
        t = t.strip().lstrip("#").replace(" ", "")
        if t and t.lower() not in have:
            have.add(t.lower())
            extra.append("#" + t)
    return f"{caption} {' '.join(extra)}".strip()


def fmt_ts(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}"

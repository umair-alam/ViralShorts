"""ViralShorts local web app. Run ui.bat (or: .venv\\Scripts\\python.exe ui\\server.py) and use the browser tab.

Listens on 127.0.0.1 only, so nothing outside this PC can reach it. Jobs run main.py as a child process
(one at a time, queued), so the web app and the clip pipeline behave exactly like run.bat.
"""
import json
import mimetypes
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from viralshorts import discover  # noqa: E402
from viralshorts.util import load_config, read_json  # noqa: E402

UI = Path(__file__).resolve().parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
PORT = int(os.environ.get("VIRALSHORTS_PORT", "8765"))
CLIP_DIR = re.compile(r"^(\d\d)_score(\d+)_")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

JOBS: dict[str, dict] = {}
ORDER: list[str] = []
RUNQ: "queue.Queue[str]" = queue.Queue()
LOCK = threading.Lock()


def cfg() -> dict:
    return load_config(None)


def out_dir() -> Path:
    return Path(cfg()["output_dir"]).resolve()


# ---------------- Gemini key (Settings panel) ----------------

ENV_FILE = ROOT / ".env"
KEY_OK = re.compile(r"^[A-Za-z0-9_.\-]{20,200}$")  # newer Google keys look like "AQ.Ab8..."


def key_status() -> dict:
    """Where the key comes from and its last 4 characters. The full key never leaves this process."""
    import yaml

    raw = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    in_yaml = bool(((raw.get("gemini") or {}).get("api_key") or "").strip())
    key = cfg()["gemini"]["api_key"]
    return {"has_key": bool(key), "hint": ("…" + key[-4:]) if key else "",
            "source": "config.yaml" if in_yaml else (".env" if key else "")}


def save_key(key: str) -> None:
    """Write GEMINI_API_KEY into .env (other lines kept) and use it right away, no restart needed."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    lines = [l for l in lines if not l.strip().startswith("GEMINI_API_KEY=")]
    if key:
        lines.append(f"GEMINI_API_KEY={key}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if key:
        os.environ["GEMINI_API_KEY"] = key  # load_dotenv never overrides, and jobs inherit this env
    else:
        os.environ.pop("GEMINI_API_KEY", None)


def test_key(key: str) -> tuple[bool, str]:
    """One free metadata call: checks the key works and can use the configured model."""
    from google import genai
    from google.genai import types

    model = cfg()["gemini"]["model"]
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(api_version="v1beta", timeout=20000))
        client.models.get(model=model)
        return True, f"Key works ({model} is available)."
    except Exception as e:
        msg = str(e)
        if "API_KEY_INVALID" in msg or "API key not valid" in msg:
            return False, "Google rejected this key. Copy it again from aistudio.google.com/apikey."
        if "PERMISSION_DENIED" in msg or "403" in msg:
            return False, "The key is valid but not allowed to use Gemini (check the project in AI Studio)."
        return False, "Could not check the key: " + msg[:200]


# ---------------- jobs ----------------

def new_job(kind: str, label: str, **extra) -> dict:
    jid = uuid.uuid4().hex[:10]
    job = {"id": jid, "kind": kind, "label": label, "status": "queued", "log": [], "created": time.time(),
           "started": None, "ended": None, "result": None, "proc": None, **extra}
    with LOCK:
        JOBS[jid] = job
        ORDER.append(jid)
    return job


def add_log(job: dict, line: str) -> None:
    line = ANSI.sub("", line).rstrip()
    if not line:
        return
    with LOCK:
        lg = job["log"]
        # yt-dlp progress lines replace each other instead of flooding the log
        if lg and line.startswith("[download]") and lg[-1].startswith("[download]") and "%" in line:
            lg[-1] = line
        else:
            lg.append(line)
        if len(lg) > 3000:
            del lg[:500]


def run_worker() -> None:
    """Clip jobs run one at a time (they share the GPU)."""
    while True:
        jid = RUNQ.get()
        job = JOBS.get(jid)
        if not job or job["status"] == "cancelled":
            continue
        job["status"], job["started"] = "running", time.time()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        try:
            p = subprocess.Popen([str(PY), "-u", str(ROOT / "main.py"), *job["args"]], cwd=str(ROOT),
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            job["proc"] = p
            buf = b""
            while True:
                ch = p.stdout.read(1)
                if not ch:
                    break
                if ch in (b"\n", b"\r"):
                    add_log(job, buf.decode("utf-8", "replace"))
                    buf = b""
                else:
                    buf += ch
            add_log(job, buf.decode("utf-8", "replace"))
            code = p.wait()
            if job["status"] != "cancelled":
                errs = any("ERROR processing" in l or "FAILED" in l for l in job["log"][-400:])
                job["status"] = "done" if code == 0 and not errs else "error"
                m = [l for l in job["log"] if "Done ->" in l]
                job["result"] = [l.split("Done ->", 1)[1].strip() for l in m]
        except Exception as e:
            add_log(job, f"Could not start: {e}")
            job["status"] = "error"
        finally:
            job["ended"], job["proc"] = time.time(), None


def find_worker(job: dict) -> None:
    job["status"], job["started"] = "running", time.time()
    try:
        c = cfg()
        d = dict(c.get("discover", {}))
        d.update({k: v for k, v in job["params"].items() if v not in (None, "")})
        add_log(job, f"Searching YouTube for '{job['query']}' (uploaded this {d.get('period', 'week')}"
                     f"{', Creative Commons only' if d.get('creative_commons_only') else ''})...")
        rows = discover.search(job["query"], d, c.get("download", {}).get("cookies_from_browser", ""))
        discover.report(rows, job["query"], out_dir() / "_found")
        job["result"] = rows
        add_log(job, f"Found {len(rows)} videos.")
        job["status"] = "done"
    except Exception as e:
        add_log(job, f"Search failed: {e}")
        add_log(job, traceback.format_exc()[-600:])
        job["status"] = "error"
    job["ended"] = time.time()


def cancel(job: dict) -> None:
    if job["status"] == "queued":
        job["status"] = "cancelled"
    elif job["status"] == "running" and job.get("proc"):
        job["status"] = "cancelled"
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(job["proc"].pid)], capture_output=True)
        add_log(job, "Cancelled.")


def job_view(job: dict, since: int = 0) -> dict:
    with LOCK:
        lg = job["log"]
        return {k: job[k] for k in ("id", "kind", "label", "status", "created", "started", "ended", "result")} | {
            "log": lg[since:] if since <= len(lg) else lg[-200:], "log_len": len(lg),
            "position": _position(job)}


def _position(job: dict) -> int:
    if job["status"] != "queued":
        return 0
    return sum(1 for j in ORDER if JOBS[j]["kind"] == "clip" and JOBS[j]["status"] in ("queued", "running")
               and JOBS[j]["created"] < job["created"])


def build_args(p: dict) -> list[str]:
    args = [s.strip().strip('"') for s in p.get("sources", []) if s and s.strip()]
    if p.get("whole"):
        args.append("--whole")
    if p.get("niche") and p["niche"] != "default":
        args += ["--niche", str(p["niche"])]
    if p.get("layout") and p["layout"] != "default":
        args += ["--layout", p["layout"]]
    if p.get("no_voice"):
        args.append("--no-voice")
    if p.get("no_ai"):
        args.append("--no-ai")
    if p.get("refresh_ai"):
        args.append("--refresh-ai")
    if p.get("cuts") == "short":
        args.append("--short-only")
    elif p.get("cuts") == "long":
        args.append("--long-only")
    if str(p.get("max_clips") or "").isdigit() and int(p["max_clips"]) > 0:
        args += ["--max-clips", str(int(p["max_clips"]))]
    return args


# ---------------- library ----------------

def _kit_source(kit: Path) -> str:
    try:
        for line in kit.read_text(encoding="utf-8").splitlines():
            if line.startswith("Source: "):
                return line[8:].split("  (")[0].strip()
            if "Source: " in line:
                return line.split("Source: ", 1)[1].split("  (")[0].strip()
    except OSError:
        pass
    return ""


def _source_link(c: dict, kit: Path) -> str:
    url = c.get("source_url") or ""
    rng = c.get("short") or c.get("long") or [0]
    if url.startswith("http"):
        if "youtube.com" in url or "youtu.be" in url:
            url = re.sub(r"[&?]t=\d+s?", "", url)
            return f"{url}{'&' if '?' in url else '?'}t={int(rng[0])}s"
        return url
    k = _kit_source(kit)
    return k if k.startswith("http") else ""


def _local_source(c: dict, video_dir: Path) -> str:
    """Original file on this PC for clips made from a local video (clip.json, else the work-folder cache)."""
    f = c.get("source_file") or ""
    if not f:
        m = re.search(r"(local_[0-9a-f]{10})(_full)?$", video_dir.name)
        info = Path(cfg()["work_dir"]) / m.group(1) / "info.json" if m else None
        if info and info.exists():
            try:
                f = read_json(info).get("path", "")
            except Exception:
                f = ""
    return f if f and Path(f).is_file() else ""


def library() -> list[dict]:
    root = out_dir()
    vids = []
    if not root.exists():
        return vids
    for vd in root.iterdir():
        if not vd.is_dir() or vd.name.startswith("_"):
            continue
        clips = []
        for d in sorted(vd.iterdir()):
            if not (d.is_dir() and CLIP_DIR.match(d.name) and (d / "clip.json").exists()):
                continue
            try:
                c = read_json(d / "clip.json")
            except Exception:
                continue
            rel = d.relative_to(root).as_posix()
            files = {k: f"{rel}/{v}" for k, v in (c.get("files") or {}).items() if (d / v).exists()}
            kit = d / "upload_kit.txt"
            local = "" if _source_link(c, kit) else _local_source(c, vd)
            clips.append({
                "folder": rel, "local_source": local, "title": c.get("title", d.name), "score": c.get("score"),
                "category": c.get("category", ""), "game": c.get("game", ""), "reason": c.get("reason", ""),
                "hook": c.get("hook_text", ""), "short": c.get("short"), "long": c.get("long"),
                "whole": bool(c.get("whole")), "files": files, "source": _source_link(c, kit),
                "tiktok_caption": c.get("tiktok_caption", ""), "facebook_caption": c.get("facebook_caption", ""),
                "hashtags": c.get("hashtags", []), "kit": kit.read_text(encoding="utf-8") if kit.exists() else "",
                "mtime": (d / "clip.json").stat().st_mtime,
            })
        if clips:
            src = next((c["source"] for c in clips if c["source"]), "")
            vids.append({"folder": vd.name, "title": _title(vd.name), "clips": clips,
                         "local_source": next((c["local_source"] for c in clips if c["local_source"]), ""),
                         "source": re.sub(r"[&?]t=\d+s?$", "", src), "mtime": max(c["mtime"] for c in clips),
                         "plan": (vd / "POSTING_PLAN.md").exists()})
    return sorted(vids, key=lambda v: -v["mtime"])


def _title(folder: str) -> str:
    t = re.sub(r"_(local_)?[A-Za-z0-9_-]{6,16}(_full)?$", "", folder)
    return t.replace("_", " ") + ("  (whole video)" if folder.endswith("_full") else "")


# ---------------- http ----------------

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet console
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _local_only(self) -> bool:
        # Block other websites open in the browser from driving the app (they can't read, but could POST).
        origin = self.headers.get("Origin") or ""
        host = self.headers.get("Host") or ""
        ok_hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        if host not in ok_hosts or (origin and urllib.parse.urlparse(origin).netloc not in ok_hosts):
            self._json({"error": "forbidden"}, 403)
            return False
        return True

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._local_only():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        if path in ("/", "/index.html"):
            return self._send(200, (UI / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/settings":
            c = cfg()
            from viralshorts.brain import NICHES
            return self._json({"layout": c["layout"]["mode"], "max_clips": c["clips"]["max_clips"],
                               "niche": str(c.get("niche") or "auto").lower(),
                               "niches": {k: v["label"] for k, v in NICHES.items()},
                               "voice": c["commentary"]["enabled"], "discover": c.get("discover", {}),
                               "output_dir": str(out_dir()), **key_status()})
        if path == "/api/jobs":
            with LOCK:
                ids = list(ORDER)[-30:]
            return self._json([job_view(JOBS[i], 10 ** 9) | {"log": []} for i in reversed(ids)])
        if path.startswith("/api/jobs/"):
            job = JOBS.get(path.rsplit("/", 1)[1])
            if not job:
                return self._json({"error": "not found"}, 404)
            return self._json(job_view(job, int((q.get("since") or ["0"])[0])))
        if path == "/api/library":
            return self._json(library())
        if path.startswith("/files/"):
            return self._file(urllib.parse.unquote(path[len("/files/"):]))
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._local_only():
            return
        path = urllib.parse.urlparse(self.path).path
        try:
            b = self._body()
        except json.JSONDecodeError:
            return self._json({"error": "bad json"}, 400)
        if path in ("/api/key", "/api/key/test"):
            key = str(b.get("key") or "").strip().strip('"').strip("'")
            if path == "/api/key/test":
                key = key or cfg()["gemini"]["api_key"]
                if not key:
                    return self._json({"error": "No key to test. Paste one first."}, 400)
                ok, msg = test_key(key)
                return self._json({"ok": ok, "message": msg})
            if key and not KEY_OK.match(key):
                return self._json({"error": "That doesn't look like an API key (letters, numbers, ., - and _ only)."}, 400)
            if key_status()["source"] == "config.yaml":
                return self._json({"error": "config.yaml has gemini.api_key set, which overrides .env. "
                                            "Clear it there first (set it to \"\")."}, 409)
            save_key(key)
            return self._json({"ok": True, **key_status()})
        if path == "/api/find":
            query = (b.get("query") or "").strip()
            if not query:
                return self._json({"error": "Type something to search for."}, 400)
            params = {"period": b.get("period"), "creative_commons_only": bool(b.get("cc_only")),
                      "results": int(b.get("results") or 20)}
            if b.get("min_minutes") not in (None, ""):
                params["min_minutes"] = float(b["min_minutes"])
            if b.get("max_minutes") not in (None, ""):
                params["max_minutes"] = float(b["max_minutes"])
            job = new_job("find", f"Search: {query}", query=query, params=params)
            threading.Thread(target=find_worker, args=(job,), daemon=True).start()
            return self._json({"id": job["id"]})
        if path == "/api/run":
            args = build_args(b)
            srcs = [s for s in b.get("sources", []) if s and s.strip()]
            if not srcs:
                return self._json({"error": "Add a link or a file path."}, 400)
            label = (b.get("label") or (srcs[0] if len(srcs) == 1 else f"{len(srcs)} videos"))[:90]
            job = new_job("clip", ("Whole video: " if b.get("whole") else "Clips: ") + label, args=args)
            add_log(job, "Queued: main.py " + " ".join(f'"{a}"' if " " in a else a for a in args))
            RUNQ.put(job["id"])
            return self._json({"id": job["id"]})
        if path.startswith("/api/jobs/") and path.endswith("/cancel"):
            job = JOBS.get(path.split("/")[3])
            if job:
                cancel(job)
            return self._json({"ok": True})
        if path == "/api/open_source":  # play the original local video of a clip in the default player
            clip = self._safe(b.get("folder", ""))
            if clip and (clip / "clip.json").exists():
                f = _local_source(read_json(clip / "clip.json"), clip.parent)
                if f:
                    os.startfile(f)
                    return self._json({"ok": True})
            return self._json({"error": "Original file not found (moved or deleted?)"}, 404)
        if path == "/api/open":
            target = self._safe(b.get("path", ""))
            if target and target.exists():
                os.startfile(str(target))  # opens Explorer (folder) or the default app (file)
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)
        self._json({"error": "not found"}, 404)

    def _safe(self, rel: str) -> Path | None:
        root = out_dir()
        p = (root / rel).resolve() if rel else root
        return p if p == root or root in p.parents else None

    def _file(self, rel: str):
        p = self._safe(rel)
        if not p or not p.is_file():
            return self._json({"error": "not found"}, 404)
        size = p.stat().st_size
        ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if p.suffix.lower() in (".txt", ".md", ".ass", ".csv"):
            ctype += "; charset=utf-8"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        length = end - start + 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-cache")
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with open(p, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass


def main() -> None:
    threading.Thread(target=run_worker, daemon=True).start()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print(f"ViralShorts is already running: http://127.0.0.1:{PORT}")
        webbrowser.open(f"http://127.0.0.1:{PORT}")
        return
    url = f"http://127.0.0.1:{PORT}"
    print(f"ViralShorts app: {url}   (keep this window open; close it to stop the app)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

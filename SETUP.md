# Setup guide

This guide takes a fresh Windows PC to your first clip in about 15 minutes. Most of that time is spent downloading.

## 1. What you need

| | Required? | Notes |
|---|---|---|
| Windows 10 or 11 | Yes | The `.bat` launchers are Windows-only. The Python code itself is cross-platform. |
| Python 3.10+ (3.13 recommended) | Yes | https://www.python.org/downloads/. Tick **"Add python.exe to PATH"** in the installer. |
| ffmpeg | Yes | `winget install Gyan.FFmpeg` |
| Git | To clone | `winget install Git.Git`. Or download the ZIP from GitHub. |
| Deno | Auto | `setup.bat` installs it. yt-dlp needs it for full-quality YouTube downloads. |
| NVIDIA GPU | Optional | Fast transcription and NVENC encoding. Without one, the app falls back to CPU, which is slower but works. |
| Gemini API key (free) | Recommended | AI moment picking, hooks and captions. Without one, run with `--no-ai` (loudness and chat spikes only). |
| Disk space | ~5 GB free | 4K downloads are about 3-4 GB per 40 minutes of video. |

After installing ffmpeg or Python with winget, **open a new terminal** so the PATH change takes effect.

## 2. Get the code

```
git clone https://github.com/<your-username>/ViralShorts.git
cd ViralShorts
```

The app works from any folder. Output and cache folders are created inside it.

## 3. Install

Double-click **`setup.bat`**. It:

1. checks for ffmpeg and installs Deno if missing,
2. creates a Python virtual environment in `.venv`,
3. installs the packages from `requirements.txt` plus the CUDA libraries for GPU transcription,
4. creates `.env` from `.env.example`.

The first run downloads about 2 GB of packages.

## 4. Add your Gemini key

1. Get a free key at https://aistudio.google.com/apikey.
2. Double-click **`ui.bat`**. If no key is saved, the **Settings** panel opens by itself (later: the **⚙ Settings**
   button, top right). Paste the key and press **Save key**. The app checks it with Google first and only saves a
   working key, and it is used right away, with no restart.

Prefer a file? Open `.env` in Notepad and add `GEMINI_API_KEY=your-key-here`. Both ways write the same file.
`.env` is git-ignored, so your key is never committed, and the app never shows it again in full (only the last
4 characters).

## 5. First run

**Web app (recommended):** double-click **`ui.bat`**. Your browser opens at http://127.0.0.1:8765.

1. Go to **Make clips**, paste a YouTube link, and press **Start**.
2. Watch the log at the bottom.
3. When the job finishes, open **Library** to play the clips, copy captions, and open the original source.

**Console:** double-click **`run.bat`** and paste a link.

**Command line:**
```
.venv\Scripts\python.exe main.py https://www.youtube.com/watch?v=XXXX
.venv\Scripts\python.exe main.py "D:\Videos\stream.mp4" --niche podcast
.venv\Scripts\python.exe main.py --find "premier league goals" --period today
```

The first run also downloads the Whisper speech model, about 1.5 GB.

## 6. Configure (optional)

Everything is in `config.yaml`. The most useful settings:

| Setting | What it does |
|---|---|
| `niche` | `auto`, `gaming`, `podcast`, `sports`, `comedy`, `education`, `news`, `cooking`, `fitness`, `tech`, `motivation`, `vlog`, `music` |
| `streamer_name` | Name the AI voice uses for the person on screen |
| `layout.mode` | `dual` (default), `blur`, `crop`, `split`, `auto` |
| `clips.max_clips` | Clips per video |
| `download.max_height` | `1080` or `1440` to save disk space |
| `download.cookies_from_browser` | `firefox` / `edge` / `chrome`, for private or members-only videos |
| `commentary.voice` | Any edge-tts voice (`.venv\Scripts\edge-tts --list-voices`) |
| `schedule:` | Posting slots for the generated plan and calendar file |

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| `ffmpeg not found` | `winget install Gyan.FFmpeg`, then open a new terminal |
| `No GEMINI_API_KEY found` | Add the key to `.env` (step 4), or run with `--no-ai` |
| YouTube download fails or only low quality | Update yt-dlp: `.venv\Scripts\python.exe -m pip install -U "yt-dlp[default]"`. Check that `deno --version` works. |
| "Sign in to confirm you're not a bot" | Set `download.cookies_from_browser: firefox` (and be logged in to YouTube there) |
| Transcription is very slow | No NVIDIA GPU was found, so it's running on the CPU. Use shorter videos or a GPU machine. |
| Port 8765 already in use | `set VIRALSHORTS_PORT=8800` before running `ui.bat` |
| Gemini rate-limit errors | The free tier is limited. Wait a minute, or use a paid key. |
| Out of disk space | Delete folders in `work\`; they are only a cache |

## 8. Updating

```
git pull
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

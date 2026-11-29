# ViralShorts

Give it a link to any long video (gaming streams, podcasts, sports, comedy, tutorials, news, cooking, fitness, tech, vlogs, music...). You get back ready-to-post vertical clips with:

- **Any niche.** Set `niche:` in `config.yaml`, choose **Niche** in the app, or pass `--niche podcast`. The AI then judges moments,
  hooks and hashtags the way that niche goes viral. The default, `auto`, works the niche out for each video.

- **AI moment picking.** Gemini reads the full transcript and also sees audio-loudness spikes and live-chat
  spikes from the stream replay. For YouTube videos it also uses the creator's chapters and YouTube's
  "Most replayed" graph (the parts viewers rewatched), when YouTube has them. Those appear only once a video
  has enough views, so running an older video again later can pick better moments. That happens
  automatically when new data shows up.
- **Dual layout (default).** A title band on top, the full gameplay frame (nothing cut), and a big close-up
  of the action below. Videos download in up to 4K so the close-up stays sharp.
- **Word-by-word subtitles** with the current word highlighted, transcribed locally on your GPU (Whisper).
- **Commentary.** An on-screen hook box, an AI voice intro, and an optional reaction line in the middle,
  with your original audio turned down while the voice talks.
- **Two cuts per moment.** A 20-55 s cut for YouTube Shorts and a 65-180 s full-story cut for TikTok and
  Facebook monetization. See [STRATEGY.md](STRATEGY.md).
- **Whole-video mode.** No clipping: a 1-3 minute video becomes one vertical post with the same hook,
  subtitles, voice and covers. In `run.bat` type `W` when asked, or pass `--whole`. Output goes to a
  folder ending in `_full`.
- **Viral finder.** Type `F` in `run.bat`, or run `main.py --find "gta 6"`, to list videos going viral on
  YouTube right now, ranked by views per hour, with each video's licence (CC / permitted / standard).
  Then type the numbers to clip (`1,3`, `2-5`, or `A` for all). Licensing is your decision; Creative Commons
  videos get the required credit added to captions automatically. The list is saved to `output\_found\`.
- **Upload kit.** Titles, captions and hashtags for each platform, plus a day-by-day posting plan.

## Quick start

Requires Windows 10/11, Python 3.10+, ffmpeg, and a free Gemini key (an NVIDIA GPU is optional).
**Full step-by-step instructions and troubleshooting: [SETUP.md](SETUP.md).**

1. `git clone` this repo (or download the ZIP) and double-click `setup.bat`.
2. Double-click `ui.bat`.
3. Get a free Gemini key at https://aistudio.google.com/apikey and paste it in **⚙ Settings** (it opens by itself
   the first time). The app tests the key and saves it to `.env` on your PC.

## App (easiest)

Double-click `ui.bat`. The app opens in your browser at http://127.0.0.1:8765 and runs only on this PC.
Keep the black window open while you use it.

- **Find viral:** search YouTube, choose the upload window and lengths, and optionally limit to Creative
  Commons. The results are ranked by views per hour and show each video's licence. Each row has
  **Watch original**, so you can check a video before using it. Tick videos (or Select all) and press
  **Process**.
- **Make clips:** paste links or file paths, one per line.
- **Options** (right side): Best clips / Whole video, niche, layout, Shorts only / TikTok-FB only, max clips,
  AI voice on/off, Gemini on/off, re-pick moments.
- **Library:** every finished clip with its cover, playback of both cuts, captions with copy buttons,
  the upload kit, the posting plan, folder buttons, and **Original source**, which opens the original at
  the exact moment the clip came from (or the original file, for local videos).
- **⚙ Settings:** paste, test, replace or remove your Gemini API key, without editing any files.
- **Jobs and log:** jobs run one after another. Watch the live log at the bottom, or cancel a job.

## Run

Double-click `run.bat`, paste a link or file path, then press Enter to find clips or type `W` to convert
the whole video. Or run:

```
.venv\Scripts\python.exe main.py https://www.youtube.com/watch?v=XXXX
.venv\Scripts\python.exe main.py --list urls.txt          # many videos, one per line
.venv\Scripts\python.exe main.py "D:\Videos\stream.mp4"   # local file
```

Useful flags: `--max-clips 15`, `--no-ai` (no key needed, uses loudness and chat spikes only),
`--refresh-ai` (pick moments again), `--no-voice`, `--layout dual|blur|crop|split` (force one look), `--covers-only` (re-make cover photos without re-rendering), `--whole` (convert the entire video, no clipping), `--niche gaming|podcast|sports|comedy|education|news|cooking|fitness|tech|motivation|vlog|music|auto`, `--find "QUERY" --period today|week|month` (find viral videos to clip), `--short-only`, `--long-only`.

## Output

```
output\<video title>_<id>\
  POSTING_PLAN.md                 which clip to post when
  SCHEDULE.csv / SCHEDULE.ics     exact posting slots; open the .ics to add calendar reminders
  ALTERNATES.md                   moments the AI found but didn't render (render later with --pick)
  01_score88_<title>\
    youtube_short.mp4             YouTube Shorts + Instagram
    tiktok_facebook_long.mp4      TikTok + Facebook (over 60 s)
    cover.jpg / cover_alt.jpg     1080x1920 cover photos (hero frame, game badge, big headline); pick one
    upload_kit.txt                copy-paste titles, captions and hashtags per platform
    clip.json                     timestamps, score, why the AI picked it
```

Posting times come from `schedule:` in `config.yaml`. Each new video is scheduled after the
slots of videos you already processed, so your calendar never double-books.
Render an alternate later: `.venv\Scripts\python.exe main.py <same link> --pick 2,4`.

Downloads, transcripts and AI picks are cached in `work\`. Re-running the same video only
re-renders, so you can tweak `config.yaml` (fonts, colours, voice, lengths, layout) and run again cheaply.
Delete `work\<video id>` to free disk space.

## Facebook videos

Facebook links work the same way (`facebook.com/.../videos/...`, `facebook.com/watch/?v=...`, `fb.watch/...`, reels).
Public videos need nothing extra. For private, friends-only or group videos, set
`download.cookies_from_browser: firefox` (or `edge` / `chrome`) in `config.yaml`. You must be logged in to Facebook
in that browser. Chrome and Edge may need to be fully closed while the download runs.

## Tuning

- **Streamer's face:** `layout.hide_facecam: true` (the default) blurs a detected facecam overlay out of the
  gameplay and never shows it, in the clips or on the covers. Set it to `false` for the facecam-on-top layout.
- **Facecam missed, or blurred in the wrong place?** Set `layout.facecam: [x, y, w, h]` (in source pixels,
  e.g. `[1440, 760, 480, 320]`) and that box is always hidden.
- **Talking-head videos (podcasts, interviews):** `--layout crop` fills the screen around the speaker, which often
  looks better than `dual`. Faces are only blurred out for gaming (a streamer facecam); in other niches the person stays visible.
- **Layout:** `layout.mode: dual` (default), `blur` (full frame over a blurred background), or `crop`
  (full-screen tracking crop, which cuts the sides). `layout.dual_zoom` sets how close the bottom close-up is.
- **Disk space:** 4K downloads are about 3-4 GB per 40 minutes. Set `download.max_height: 1440` (or 1080) to save space.
- **Change the voice:** `.venv\Scripts\edge-tts --list-voices`, then set `commentary.voice`.
- **Name the streamer in the commentary:** set `streamer_name`.
- **Speed:** a 3-hour stream takes about 6-10 min to transcribe on an RTX 2070, plus about 20-40 s to render each clip.

## Project layout

```
main.py              command line entry point
ui/server.py         local web app (stdlib HTTP server, 127.0.0.1 only)
ui/index.html        the web app's single-page front end
viralshorts/
  download.py        yt-dlp download + YouTube metadata (chapters, Most replayed, licence)
  transcribe.py      faster-whisper transcription (GPU, CPU fallback)
  signals.py         loudness, live-chat and Most-replayed peaks
  brain.py           Gemini moment picking, niche presets, boundary fitting
  layout.py          facecam detection and the vertical layouts
  track.py           action tracking for the moving crop
  captions.py        word-by-word subtitles (ASS)
  voice.py           AI voice intro / reactions (edge-tts)
  render.py          ffmpeg rendering (NVENC when available)
  cover.py           cover photos
  schedule.py        posting plan, CSV and calendar file
  discover.py        viral-video finder
  pipeline.py        ties the steps together
config.yaml          all settings
```

## Responsible use

You decide what to clip. Only post videos you own or have the rights to use. Creative Commons videos get the
required credit added to the captions automatically. Reposted clips of other creators can get Content ID claims
or "unoriginal content" strikes.

## License

[MIT](LICENSE). This covers the ViralShorts code only. The tools it installs (yt-dlp, faster-whisper, ffmpeg,
edge-tts, OpenCV and others) keep their own licences. The licence also gives no rights to the videos you
process: those belong to their creators (see Responsible use above).

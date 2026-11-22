from pathlib import Path

from .util import log, run

_ENC = None


def encoder(cfg) -> str:
    global _ENC
    want = cfg["render"]["encoder"]
    if want != "auto":
        return want
    if _ENC is None:
        try:
            run(["ffmpeg", "-hide_banner", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.2",
                 "-c:v", "h264_nvenc", "-f", "null", "-"])
            _ENC = "h264_nvenc"
        except RuntimeError:
            _ENC = "libx264"
        log(f"Video encoder: {_ENC}")
    return _ENC


def render(src: Path, start: float, end: float, out: Path, vfilter: str, ass_name: str,
           voices: list[tuple[Path, float, float]], has_audio: bool, cfg: dict) -> None:
    """voices: list of (audio file, offset in clip seconds, duration)."""
    dur = end - start
    cc = cfg["commentary"]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", src]
    for v, _, _ in voices:
        cmd += ["-i", v]

    fc = [vfilter, f"[base]ass={ass_name}[v]"]
    amap = []
    if has_audio:
        if voices:
            duck = "+".join(f"between(t,{o:.2f},{o + d + 0.15:.2f})" for _, o, d in voices)
            fc.append(f"[0:a]volume='if({duck},{cc['duck_volume']},1)':eval=frame[orig]")
            mix = ["[orig]"]
            for i, (_, o, _) in enumerate(voices, 1):
                fc.append(f"[{i}:a]adelay=delays={int(o * 1000)}:all=1,volume={cc['voice_volume']}[vo{i}]")
                mix.append(f"[vo{i}]")
            fc.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,"
                      f"loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        else:
            fc.append("[0:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        amap = ["-map", "[a]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]

    enc = encoder(cfg)
    q = str(cfg["render"]["quality"])
    vopts = (["-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", q, "-b:v", "0",
              "-maxrate", "20M", "-bufsize", "40M"]
             if enc == "h264_nvenc" else ["-c:v", "libx264", "-preset", "medium", "-crf", q])
    # the filter goes in a file: long videos have tracking formulas past Windows' 32k command-line limit
    script = out.with_name(out.stem + ".filter.txt")
    script.write_text(";".join(fc), encoding="utf-8")
    cmd += ["-/filter_complex", script.name, "-map", "[v]", *amap, *vopts,
            "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}", "-movflags", "+faststart", out.name]
    try:
        run(cmd, cwd=out.parent)
    finally:
        script.unlink(missing_ok=True)

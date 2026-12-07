"""Stitches the clips into one vertical Short with big captions."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .common import characters_by_id, log

W, H = 1080, 1920


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def has_audio(path: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    ).stdout.strip()
    return bool(out)


def _ts(t: float) -> str:
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def build_ass(scenes: list[dict], clip_durations: list[float], bible: dict, path: Path) -> Path:
    chars = characters_by_id(bible)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Line,DejaVu Sans,78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,3,2,90,90,560,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    t0 = 0.0
    for scene, dur in zip(scenes, clip_durations):
        lines = scene.get("dialogue", [])
        if lines:
            usable_start, usable_end = t0 + 0.35, t0 + dur - 0.25
            words = [max(len(str(l["line"]).split()), 1) for l in lines]
            total = sum(words)
            cur = usable_start
            for ln, n in zip(lines, words):
                span = (usable_end - usable_start) * n / total
                color = chars.get(ln["speaker"], {}).get("caption_color", "&H00FFFFFF")
                words_list = _escape(str(ln["line"])).upper().split()
                # karaoke: each word lights up in the speaker's colour as it is said
                per = max(int(span * 100 * 0.9 / max(len(words_list), 1)), 8)
                kara = " ".join(f"{{\\kf{per}}}{w}" for w in words_list)
                events.append(
                    f"Dialogue: 0,{_ts(cur)},{_ts(cur + span)},Line,,0,0,0,,{{\\1c{color}\\2c&H00FFFFFF&\\fad(60,40)}}{kara}"
                )
                cur += span
        t0 += dur
    path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return path


def assemble(clips: list[Path], scenes: list[dict], bible: dict, out: Path) -> Path:
    durs = [duration(c) for c in clips]
    ass = build_ass(scenes, durs, bible, out.with_suffix(".ass"))
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for c in clips:
        cmd += ["-i", str(c)]
    filters = []
    concat_inputs = ""
    for i, c in enumerate(clips):
        filters.append(
            f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps=30,setsar=1,format=yuv420p[v{i}]"
        )
        if has_audio(c):
            filters.append(f"[{i}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
        else:
            filters.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{durs[i]:.3f}[a{i}]")
        concat_inputs += f"[v{i}][a{i}]"
    ass_path = str(ass).replace("\\", "/").replace(":", "\\:")
    filters.append(f"{concat_inputs}concat=n={len(clips)}:v=1:a=1[vc][ac]")
    filters.append(f"[vc]subtitles='{ass_path}'[vout]")
    filters.append("[ac]loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out),
    ]
    subprocess.run(cmd, check=True)
    log(f"  [assemble] {out.name} ({sum(durs):.1f} s)")
    return out

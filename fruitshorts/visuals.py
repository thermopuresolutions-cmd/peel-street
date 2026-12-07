"""Character sheets, keyframes and animated clips (all through OpenRouter)."""
from __future__ import annotations

from pathlib import Path

from . import openrouter
from .common import CHAR_DIR, characters_by_id, log

STYLE_GUARD = (
    " Every character has a fruit head (no human heads or human faces). No on-screen text, no subtitles, "
    "no logos or brands. No knives, blenders, cutting, peeling, squishing or eating of fruit."
)


SOFTEN = (
    " This is a fictional character for a stylized animated TV drama. Fully clothed, non-violent, "
    "tasteful, suitable for a general audience."
)


def _image_with_retries(cfg: dict, budget, prompts: list[str], refs: list[Path], aspect: str, what: str) -> bytes:
    """Tries each prompt in turn when the safety filter refuses (refusals are not billed by the provider)."""
    last = None
    for i, prompt in enumerate(prompts):
        budget.charge(float(cfg["prices"]["image"]), what)
        try:
            return openrouter.image(cfg["models"]["image"], prompt, refs, aspect)
        except openrouter.ContentFiltered as e:
            last = e
            log(f"  [visuals] {what}: filtered (try {i + 1}/{len(prompts)}), rephrasing")
    raise last


def ensure_character_sheets(bible: dict, cfg: dict, budget) -> None:
    """Creates each character's reference image once; they are committed and reused forever.
    A character the filter keeps refusing is skipped (scenes then rely on its text description)."""
    CHAR_DIR.mkdir(parents=True, exist_ok=True)
    style = bible["series"]["visual_style"]
    for c in bible["characters"]:
        path = CHAR_DIR / f"{c['id']}.png"
        if path.exists():
            continue
        base = f"single full-body front view, standing pose with attitude, centered, plain soft light-grey background, no text. Style: {style}"
        prompts = [
            f"Character design reference for an animated drama: {c['look']}. {base}",
            f"Character design reference for an animated drama: {c['look']}. {base}{SOFTEN}",
            f"Character design reference: an adult humanoid character in stylish clothes whose head is a photoreal "
            f"{c['name'].split()[-1].lower()}, with an expressive human-like face. {base}{SOFTEN}",
        ]
        try:
            path.write_bytes(_image_with_retries(cfg, budget, prompts, [], "1:1", f"character sheet {c['id']}"))
            log(f"  [visuals] new character sheet: {path.name}")
        except openrouter.ContentFiltered as e:
            log(f"  [visuals] skipped {c['id']} for now: {e}")


def make_keyframe(scene: dict, bible: dict, cfg: dict, budget, out: Path) -> Path:
    chars = characters_by_id(bible)
    ids = [c for c in scene.get("characters", []) if c in chars][:3]
    who = "; ".join(f"{chars[c]['name']} ({chars[c]['look'].strip()})" for c in ids)
    refs = [CHAR_DIR / f"{c}.png" for c in ids if (CHAR_DIR / f"{c}.png").exists()]
    prompt = (
        "Use the attached character reference images to keep every character exactly on-model. "
        f"Create the opening frame of an animated scene, vertical 9:16. Location: {scene['location']}. "
        f"Characters: {who}. Shot: {scene['visual']} Style: {bible['series']['visual_style']}" + STYLE_GUARD
    )
    simple = (
        "Use the attached character reference images to keep every character on-model. "
        f"Opening frame of a cheerful animated cartoon scene, vertical 9:16, in {scene['location']}, "
        f"featuring {who}. Style: {bible['series']['visual_style']}" + SOFTEN + STYLE_GUARD
    )
    out.write_bytes(_image_with_retries(cfg, budget, [prompt, prompt + SOFTEN, simple], refs, "9:16", "keyframe"))
    _force_9_16(out)
    return out


def _force_9_16(path: Path) -> None:
    """Crops the keyframe to exactly 9:16 so the video model does not add black bars."""
    import subprocess

    tmp = path.with_name(path.stem + "-916.png")
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-vf", "crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale=1080:1920", str(tmp)],
        check=True,
    )
    tmp.replace(path)


def video_prompt(scene: dict, bible: dict) -> str:
    chars = characters_by_id(bible)
    lines = []
    for ln in scene.get("dialogue", []):
        c = chars.get(ln["speaker"], {})
        lines.append(f'{c.get("name", ln["speaker"])} ({c.get("voice", "")}) says: "{ln["line"]}"')
    talk = " Then ".join(lines) if lines else "No dialogue, only expressive reactions."
    return (
        f"{bible['series']['visual_style']} Animated scene in {scene['location']}. {scene['visual']} "
        f"{talk} Mouths move in sync with the spoken lines, clear expressive acting, smooth camera. "
        "Light ambient sound effects, no background music, no narrator." + STYLE_GUARD
    )


def make_clip(scene: dict, keyframe: Path, bible: dict, cfg: dict, budget, out: Path) -> Path:
    secs = int(cfg["daily"]["clip_seconds"])
    cost = secs * float(cfg["prices"]["video_per_second"])
    retries = int(cfg["budget"]["max_video_retries"])
    prompt = video_prompt(scene, bible)
    last_err = None
    for attempt in range(retries + 1):
        budget.charge(cost, "video clip")
        try:
            return openrouter.video(
                cfg["models"]["video"], prompt, keyframe, secs, cfg["models"]["video_resolution"], out
            )
        except Exception as e:  # noqa: BLE001
            last_err = e
            log(f"  [visuals] clip attempt {attempt + 1} failed: {e}")
            prompt += " Keep it simple, friendly and family-safe."
    raise RuntimeError(f"Clip failed: {last_err}")

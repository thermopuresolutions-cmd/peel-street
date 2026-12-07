"""Character sheets, keyframes and animated clips (all through OpenRouter)."""
from __future__ import annotations

from pathlib import Path

from . import openrouter
from .common import CHAR_DIR, characters_by_id, log

STYLE_GUARD = (
    " No on-screen text, no subtitles, no logos, no humans or human hands. "
    "No knives, blenders, cutting, peeling, squishing or eating of fruit."
)


def ensure_character_sheets(bible: dict, cfg: dict, budget) -> None:
    """Creates each character's reference image once; they are committed and reused forever."""
    CHAR_DIR.mkdir(parents=True, exist_ok=True)
    style = bible["series"]["visual_style"]
    for c in bible["characters"]:
        path = CHAR_DIR / f"{c['id']}.png"
        if path.exists():
            continue
        budget.charge(float(cfg["prices"]["image"]), f"character sheet {c['id']}")
        prompt = (
            f"Character design reference, single full-body front view of {c['name']}: {c['look']}. "
            f"Neutral friendly pose, centered, plain soft light-grey background, no text. Style: {style}"
        )
        path.write_bytes(openrouter.image(cfg["models"]["image"], prompt, [], "1:1"))
        log(f"  [visuals] new character sheet: {path.name}")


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
    budget.charge(float(cfg["prices"]["image"]), "keyframe")
    out.write_bytes(openrouter.image(cfg["models"]["image"], prompt, refs, "9:16"))
    return out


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

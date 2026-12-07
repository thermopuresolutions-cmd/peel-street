"""Character sheets, keyframes (Gemini image) and animated clips (Veo)."""
from __future__ import annotations

import time
from pathlib import Path

from .common import CHAR_DIR, characters_by_id, log, require_env

NEGATIVE = (
    "text, subtitles, captions, letters, watermark, logo, knife, blade, blender, cutting, slicing, peeling, "
    "squished fruit, juice splatter, rotten fruit, gore, humans, human hands"
)

_client_cache = None


def client():
    global _client_cache
    if _client_cache is None:
        from google import genai

        _client_cache = genai.Client(api_key=require_env("GEMINI_API_KEY"))
    return _client_cache


def _image_from_response(resp) -> bytes:
    for cand in getattr(resp, "candidates", None) or []:
        for part in getattr(cand.content, "parts", None) or []:
            data = getattr(getattr(part, "inline_data", None), "data", None)
            if data:
                return data
    raise RuntimeError("The image model returned no image")


def _generate_image(cfg: dict, parts: list, aspect: str) -> bytes:
    from google.genai import types

    resp = client().models.generate_content(
        model=cfg["models"]["image"],
        contents=parts,
        config=types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(aspect_ratio=aspect),
        ),
    )
    return _image_from_response(resp)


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
            f"Character design reference sheet, single full-body front view of {c['name']}: {c['look']}. "
            f"Neutral friendly pose, centered, plain soft light-grey background, no text. Style: {style}"
        )
        path.write_bytes(_generate_image(cfg, [prompt], "1:1"))
        log(f"  [visuals] new character sheet: {path.name}")


def _ref_parts(char_ids: list[str]) -> list:
    from google.genai import types

    parts = []
    for cid in char_ids[:3]:
        p = CHAR_DIR / f"{cid}.png"
        if p.exists():
            parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/png"))
    return parts


def make_keyframe(scene: dict, bible: dict, cfg: dict, budget, out: Path) -> Path:
    chars = characters_by_id(bible)
    who = "; ".join(f"{chars[c]['name']} ({chars[c]['look'].strip()})" for c in scene.get("characters", []) if c in chars)
    prompt = (
        "Use the attached character reference images to keep every character exactly on-model. "
        f"Create the opening frame of an animated scene, vertical 9:16. Location: {scene['location']}. "
        f"Characters: {who}. Shot: {scene['visual']} "
        f"Style: {bible['series']['visual_style']} No text anywhere in the image."
    )
    budget.charge(float(cfg["prices"]["image"]), "keyframe")
    data = _generate_image(cfg, _ref_parts(scene.get("characters", [])) + [prompt], "9:16")
    out.write_bytes(data)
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
        "Light ambient sound effects, no background music, no narrator, no on-screen text."
    )


def make_clip(scene: dict, keyframe: Path, bible: dict, cfg: dict, budget, out: Path) -> Path:
    from google.genai import types

    secs = int(cfg["daily"]["clip_seconds"])
    cost = secs * float(cfg["prices"]["video_per_second"])
    retries = int(cfg["budget"]["max_video_retries"])
    prompt = video_prompt(scene, bible)
    last_err = None
    for attempt in range(retries + 1):
        budget.charge(cost, "video clip")
        try:
            op = client().models.generate_videos(
                model=cfg["models"]["video"],
                prompt=prompt,
                image=types.Image(image_bytes=keyframe.read_bytes(), mime_type="image/png"),
                config=types.GenerateVideosConfig(
                    aspect_ratio="9:16",
                    resolution=cfg["models"]["video_resolution"],
                    negative_prompt=NEGATIVE,
                    number_of_videos=1,
                ),
            )
            started = time.time()
            while not op.done:
                if time.time() - started > 900:
                    raise TimeoutError("Veo took more than 15 minutes")
                time.sleep(10)
                op = client().operations.get(op)
            if getattr(op, "error", None):
                raise RuntimeError(f"Veo error: {op.error}")
            vids = getattr(op.response, "generated_videos", None) or []
            if not vids:
                raise RuntimeError("Veo returned no video (probably filtered)")
            client().files.download(file=vids[0].video)
            vids[0].video.save(str(out))
            log(f"  [visuals] clip ready: {out.name}")
            return out
        except Exception as e:  # noqa: BLE001
            last_err = e
            log(f"  [visuals] clip attempt {attempt + 1} failed: {e}")
            prompt = prompt + " Keep it simple, friendly and family-safe."
    raise RuntimeError(f"Clip failed: {last_err}")

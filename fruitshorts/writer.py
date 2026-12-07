"""Writes each episode with Claude, then has a second model check it."""
from __future__ import annotations

import json

import yaml

from .common import extract_json, log, require_env

EPISODE_SCHEMA = """{
  "arc_id": "short-kebab-id, reuse the open arc's id when continuing",
  "arc_title": "name of the story arc",
  "part": 1,
  "parts_total": 2,
  "format": "one of the bible formats",
  "title": "YouTube title, max 70 chars, curiosity hook, ends with '(Part N)'",
  "description": "1-2 sentences + a question that invites comments",
  "hashtags": ["#shorts", "#peelstreet", "... 3 to 5 more"],
  "summary": "2 sentences of what happens, for continuity",
  "next_part_hook": "what the next part must resolve (empty string if last part)",
  "scenes": [
    {
      "location": "one bible location",
      "characters": ["character ids on screen, max 3"],
      "visual": "English description of the shot: who is where, expressions, action, camera move. No dialogue here.",
      "dialogue": [{"speaker": "character id", "line": "max 12 words"}]
    }
  ]
}"""


def _client():
    import anthropic

    return anthropic.Anthropic(api_key=require_env("ANTHROPIC_API_KEY"))


def _ask(model: str, system: str, user: str, max_tokens: int = 3000) -> str:
    msg = _client().messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(getattr(b, "text", "") for b in msg.content)


def open_arc(history: list) -> dict | None:
    if not history:
        return None
    last = history[-1]
    if int(last.get("part", 1)) < int(last.get("parts_total", 1)):
        return last
    return None


def build_prompt(bible: dict, cfg: dict, history: list) -> tuple[str, str]:
    keep = int(cfg["history"]["keep_in_prompt"])
    recent = [
        {k: h.get(k) for k in ("date", "arc_id", "arc_title", "part", "parts_total", "format", "summary", "next_part_hook")}
        | {"locations": [s.get("location") for s in h.get("scenes", [])]}
        for h in history[-keep:]
    ]
    arc = open_arc(history)
    if arc:
        task = (
            f"CONTINUE the open arc '{arc['arc_title']}' (arc_id '{arc['arc_id']}'). "
            f"Write part {int(arc['part']) + 1} of {arc['parts_total']}. "
            f"It must resolve or escalate: {arc.get('next_part_hook', '')}. "
            "Open with a 1-second recap-hook that also works for new viewers."
        )
    else:
        task = (
            "START a NEW arc of 2 or 3 parts and write part 1. Pick a format and a main location that were "
            "NOT used in the last 5 episodes. Feature a different main character than the last arc. "
            "End on a strong cliffhanger."
        )
    if bible.get("ideas_from_tristan"):
        task += " Prioritize an unused idea from 'ideas_from_tristan' when starting a new arc."

    d = cfg["daily"]
    system = (
        "You are the head writer of a hit animated YouTube Shorts series. You write tight, funny, "
        "dramatic micro-episodes that make viewers rewatch, comment and follow for the next part. "
        "Reply with ONE JSON object only, no commentary."
    )
    user = f"""SERIES BIBLE (follow every rule):
{yaml.safe_dump(bible, sort_keys=False, allow_unicode=True)}

RECENT EPISODES (oldest first):
{json.dumps(recent, ensure_ascii=False, indent=1)}

TASK: {task}
Exactly {d['scenes']} scenes, each about {d['clip_seconds']} seconds.
Language of dialogue, title and description: English.

JSON format:
{EPISODE_SCHEMA}"""
    return system, user


def check_episode(ep: dict, bible: dict, cfg: dict, history: list) -> list[str]:
    """Local checks + a quick model review. Returns a list of problems (empty = OK)."""
    problems: list[str] = []
    d = cfg["daily"]
    ids = {c["id"] for c in bible["characters"]}
    scenes = ep.get("scenes", [])
    if len(scenes) != int(d["scenes"]):
        problems.append(f"needs exactly {d['scenes']} scenes")
    for i, s in enumerate(scenes, 1):
        if not s.get("visual"):
            problems.append(f"scene {i} has no visual")
        lines = s.get("dialogue", [])
        if len(lines) > 2:
            problems.append(f"scene {i} has more than 2 lines")
        for ln in lines:
            if ln.get("speaker") not in ids:
                problems.append(f"scene {i}: unknown speaker {ln.get('speaker')}")
            if len(str(ln.get("line", "")).split()) > 14:
                problems.append(f"scene {i}: line too long")
        for c in s.get("characters", []):
            if c not in ids:
                problems.append(f"scene {i}: unknown character {c}")
        if len(s.get("characters", [])) > 3:
            problems.append(f"scene {i}: more than 3 characters")
    if not ep.get("title") or len(ep["title"]) > 100:
        problems.append("title missing or too long")
    if problems:
        return problems

    recent = [h.get("summary", "") for h in history[-15:]]
    system = "You review micro-episodes for a YouTube Shorts series. Reply with one JSON object only."
    user = f"""Rules of the series:
{yaml.safe_dump({'rules': bible['rules']}, allow_unicode=True)}
Recent episode summaries: {json.dumps(recent, ensure_ascii=False)}

Episode to review:
{json.dumps(ep, ensure_ascii=False, indent=1)}

Check: (1) the first line hooks instantly, (2) it breaks no rule, (3) it is not a near-repeat of a recent
episode, (4) it is genuinely funny or dramatic, (5) if not the last part, it ends on a cliffhanger.
Reply: {{"ok": true/false, "problems": ["short reasons"]}}"""
    try:
        verdict = extract_json(_ask(cfg["models"]["checker"], system, user, 600))
    except Exception as e:  # the check must never block publication by itself
        log(f"  [check] review skipped: {e}")
        return []
    if not verdict.get("ok", True):
        return [str(p) for p in verdict.get("problems", [])] or ["rejected by reviewer"]
    return []


def write_episode(bible: dict, cfg: dict, history: list, budget) -> dict:
    system, user = build_prompt(bible, cfg, history)
    last_problems: list[str] = []
    for attempt in range(1, 4):
        prompt = user
        if last_problems:
            prompt += "\n\nYour previous draft was rejected for: " + "; ".join(last_problems) + ". Write a better one."
        budget.charge(float(cfg["prices"]["writer_per_episode"]), "writing")
        ep = extract_json(_ask(cfg["models"]["writer"], system, prompt))
        last_problems = check_episode(ep, bible, cfg, history)
        if not last_problems:
            log(f"  [writer] OK: {ep['title']}")
            return ep
        log(f"  [writer] attempt {attempt} rejected: {last_problems}")
    raise RuntimeError("Could not write a valid episode: " + "; ".join(last_problems))

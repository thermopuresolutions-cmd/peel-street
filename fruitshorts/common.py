"""Shared helpers: paths, config, state files."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BIBLE_DIR = ROOT / "bible"
CHAR_DIR = BIBLE_DIR / "characters"
STATE_DIR = ROOT / "state"
OUT_DIR = ROOT / "outputs"


def log(msg: str) -> None:
    print(msg, flush=True)


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_config() -> dict:
    return load_yaml(ROOT / "config.yaml")


def load_bible() -> dict:
    return load_yaml(BIBLE_DIR / "series.yaml")


def read_json(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        txt = f.read().strip()
    return json.loads(txt) if txt else default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def extract_json(text: str) -> dict:
    """Return the first JSON object found in a model reply."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("No JSON object in model reply")
    return json.loads(text[start : end + 1])


def require_env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise SystemExit(f"Secret manquant : {name}. Ajoute-le dans GitHub > Settings > Secrets and variables > Actions.")
    return val


def characters_by_id(bible: dict) -> dict:
    return {c["id"]: c for c in bible["characters"]}

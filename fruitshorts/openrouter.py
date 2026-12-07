"""One client for everything paid: text (Claude), images and video, all through OpenRouter."""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
from pathlib import Path

import requests

from .common import ROOT, log, require_env

BASE = "https://openrouter.ai/api/v1"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {require_env('OPENROUTER_API_KEY')}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/peel-street",
        "X-Title": "Peel Street",
    }


def _post(path: str, body: dict, timeout: int = 180) -> dict:
    for attempt in range(3):
        r = requests.post(f"{BASE}{path}", headers=_headers(), json=body, timeout=timeout)
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"OpenRouter {path} {r.status_code}: {r.text[:500]}")
        return r.json()
    raise RuntimeError(f"OpenRouter {path}: no answer")


def data_url(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


# ---------- text ----------

def chat(model: str, system: str, user: str, max_tokens: int = 3000) -> str:
    resp = _post(
        "/chat/completions",
        {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        },
    )
    return resp["choices"][0]["message"].get("content") or ""


# ---------- images ----------

class ContentFiltered(RuntimeError):
    """The provider's safety filter refused the request (not billed)."""


def image(model: str, prompt: str, refs: list[Path], aspect: str) -> bytes:
    content = [{"type": "image_url", "image_url": {"url": data_url(p)}} for p in refs]
    content.append({"type": "text", "text": prompt})
    resp = _post(
        "/chat/completions",
        {
            "model": model,
            "modalities": ["image", "text"],
            "image_config": {"aspect_ratio": aspect},
            "messages": [{"role": "user", "content": content}],
        },
    )
    choice = (resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    candidates = list(msg.get("images") or [])
    if isinstance(msg.get("content"), list):
        candidates += [p for p in msg["content"] if isinstance(p, dict)]
    for img in candidates:
        url = (img.get("image_url") or {}).get("url", "") if isinstance(img.get("image_url"), dict) else str(img.get("image_url") or img.get("url") or "")
        if img.get("b64_json"):
            return base64.b64decode(img["b64_json"])
        if url.startswith("data:"):
            return base64.b64decode(url.split(",", 1)[1])
        if url.startswith("http"):
            return requests.get(url, timeout=60).content
    if choice.get("finish_reason") == "content_filter" or "PROHIBITED" in str(choice.get("native_finish_reason", "")):
        raise ContentFiltered(f"image refused by safety filter ({choice.get('native_finish_reason')})")
    raise RuntimeError("The image model returned no image: " + json.dumps(resp)[:600])


# ---------- video ----------

def _public_url(frame: Path) -> str | None:
    """Fallback if the video endpoint refuses inline images: publish the frame in the (public) repo."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        return None
    pub = ROOT / "frames" / f"{frame.parent.name}-{frame.name}"
    pub.parent.mkdir(exist_ok=True)
    pub.write_bytes(frame.read_bytes())
    run = lambda *a: subprocess.run(["git", *a], cwd=ROOT, check=True, capture_output=True, text=True)  # noqa: E731
    run("add", str(pub.relative_to(ROOT)))
    run("commit", "-m", f"frame {pub.name}")
    run("push")
    sha = run("rev-parse", "HEAD").stdout.strip()
    return f"https://raw.githubusercontent.com/{repo}/{sha}/frames/{pub.name}"


def video(model: str, prompt: str, first_frame: Path, seconds: int, resolution: str, out: Path) -> Path:
    body = {
        "model": model,
        "prompt": prompt,
        "duration": seconds,
        "resolution": resolution,
        "aspect_ratio": "9:16",
        "generate_audio": True,
        "frame_images": [
            {"type": "image_url", "image_url": {"url": data_url(first_frame)}, "frame_type": "first_frame"}
        ],
    }
    try:
        job = _post("/videos", body)
    except RuntimeError as e:
        # Rejected requests are not charged. Retry with a public link to the frame.
        if " 400" not in str(e) and " 413" not in str(e):
            raise
        url = _public_url(first_frame)
        if not url:
            raise
        log("  [video] inline image refused, using a public link instead")
        body["frame_images"][0]["image_url"]["url"] = url
        job = _post("/videos", body)

    poll = job.get("polling_url") or f"/videos/{job['id']}"
    poll_url = poll if poll.startswith("http") else f"https://openrouter.ai{poll if poll.startswith('/api') else '/api/v1' + poll}"
    started = time.time()
    while True:
        if time.time() - started > 900:
            raise TimeoutError("Video took more than 15 minutes")
        time.sleep(15)
        r = requests.get(poll_url, headers=_headers(), timeout=60)
        r.raise_for_status()
        st = r.json()
        status = st.get("status")
        if status == "completed":
            break
        if status in ("failed", "cancelled", "expired"):
            raise RuntimeError(f"Video {status}: {st.get('error')}")
    urls = st.get("unsigned_urls") or [f"{BASE}/videos/{job['id']}/content?index=0"]
    r = requests.get(urls[0], headers=_headers(), timeout=300)
    r.raise_for_status()
    out.write_bytes(r.content)
    cost = (st.get("usage") or {}).get("cost")
    log(f"  [video] {out.name} ready" + (f" (cost {cost} $)" if cost is not None else ""))
    return out

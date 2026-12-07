"""Uploads a finished Short to the channel and schedules it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import log, require_env

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def publish_time(cfg: dict, slot: int, now: datetime | None = None) -> datetime | None:
    """Next occurrence of the slot's local time, at least 20 minutes from now. Returns UTC."""
    ch = cfg["channel"]
    tz = ZoneInfo(ch["timezone"])
    times = ch["publish_times"]
    hh, mm = (int(x) for x in times[slot % len(times)].split(":"))
    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target < now + timedelta(minutes=20):
        target += timedelta(days=1)
    return target.astimezone(timezone.utc)


def _credentials():
    from google.oauth2.credentials import Credentials

    return Credentials(
        token=None,
        refresh_token=require_env("YT_REFRESH_TOKEN"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=require_env("YT_CLIENT_ID"),
        client_secret=require_env("YT_CLIENT_SECRET"),
        scopes=SCOPES,
    )


def check_auth() -> None:
    """Fails fast (before any money is spent) if the YouTube authorization does not work."""
    from google.auth.transport.requests import Request

    try:
        _credentials().refresh(Request())
    except Exception as e:  # noqa: BLE001
        raise SystemExit(
            "Autorisation YouTube refusee (" + str(e)[:120] + "). Verifie les secrets YT_REFRESH_TOKEN "
            "(doit commencer par 1//), YT_CLIENT_ID et YT_CLIENT_SECRET (meme client Google)."
        )


def _service():
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=_credentials(), cache_discovery=False)


def build_body(ep: dict, cfg: dict, privacy: str, when: datetime | None) -> dict:
    ch = cfg["channel"]
    tags = [h.lstrip("#") for h in ep.get("hashtags", [])][:12]
    description = ep.get("description", "").strip() + "\n\n" + " ".join(ep.get("hashtags", []))
    status = {
        "selfDeclaredMadeForKids": bool(ch["made_for_kids"]),
        "containsSyntheticMedia": bool(ch["synthetic_media"]),
    }
    if privacy == "scheduled":
        status["privacyStatus"] = "private"
        status["publishAt"] = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        status["privacyStatus"] = privacy
    return {
        "snippet": {
            "title": ep["title"][:100],
            "description": description[:4900],
            "tags": tags,
            "categoryId": ch["category_id"],
            "defaultLanguage": ch["language"],
            "defaultAudioLanguage": ch["language"],
        },
        "status": status,
    }


def upload(video: Path, ep: dict, cfg: dict, privacy: str, slot: int) -> str:
    from googleapiclient.http import MediaFileUpload

    when = publish_time(cfg, slot) if privacy == "scheduled" else None
    body = build_body(ep, cfg, privacy, when)
    req = _service().videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload(str(video), mimetype="video/mp4", chunksize=-1, resumable=True),
    )
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    when_txt = f", publication {when.isoformat()}" if when else ""
    log(f"  [youtube] uploaded https://youtube.com/shorts/{vid} ({body['status']['privacyStatus']}{when_txt})")
    return vid

"""Peel Street: writes, animates, edits and publishes the day's Shorts.

Usage:
  python run.py                     # normal daily run (scheduled publication)
  python run.py --stories 1 --privacy unlisted
  python run.py --dry-run           # everything except the upload
"""
from __future__ import annotations

import argparse
import os
import shutil
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

from fruitshorts.budget import Budget, BudgetExceeded
from fruitshorts.common import OUT_DIR, STATE_DIR, load_bible, load_config, log, read_json, write_json
from fruitshorts.writer import open_arc, write_episode

HISTORY = STATE_DIR / "history.json"
PENDING = STATE_DIR / "pending"   # finished Shorts whose upload failed; retried at the next run


NOTES: list[str] = []


def summary_line(text: str) -> None:
    NOTES.append(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def make_episode(n: int, slot: int, args, cfg: dict, bible: dict, history: list, budget: Budget) -> dict:
    from fruitshorts import visuals
    from fruitshorts.assemble import assemble

    tz = ZoneInfo(cfg["channel"]["timezone"])
    day = datetime.now(tz).strftime("%Y-%m-%d")
    work = OUT_DIR / f"{day}-{n}"
    work.mkdir(parents=True, exist_ok=True)

    if not budget.can_afford(budget.episode_estimate()):
        raise BudgetExceeded(f"Not enough budget left for an episode (~{budget.episode_estimate():.2f} $)")

    ep = write_episode(bible, cfg, history, budget)
    arc = open_arc(history)
    if arc:  # keep the arc numbering consistent whatever the model wrote
        ep["arc_id"], ep["arc_title"] = arc["arc_id"], arc["arc_title"]
        ep["part"], ep["parts_total"] = int(arc["part"]) + 1, int(arc["parts_total"])
    write_json(work / "episode.json", ep)

    scenes = ep["scenes"]

    def scene_job(i_scene):
        i, scene = i_scene
        key = visuals.make_keyframe(scene, bible, cfg, budget, work / f"scene{i}.png")
        return visuals.make_clip(scene, key, bible, cfg, budget, work / f"scene{i}.mp4")

    with ThreadPoolExecutor(max_workers=len(scenes)) as pool:
        clips = list(pool.map(scene_job, enumerate(scenes, 1)))

    final = assemble(clips, scenes, bible, work / "short.mp4")
    # keep the 3 latest Shorts and their keyframes in the repo so they can be reviewed without the Actions logs
    latest = OUT_DIR.parent / "latest"
    latest.mkdir(exist_ok=True)
    shutil.copy(final, latest / f"{work.name}.mp4")
    for i in range(1, len(scenes) + 1):
        if (work / f"scene{i}.png").exists():
            shutil.copy(work / f"scene{i}.png", latest / f"{work.name}-scene{i}.png")
    keep = sorted({p.name.split(".")[0].split("-scene")[0] for p in latest.glob("*")})[-3:]
    for p in latest.glob("*"):
        if p.name.split(".")[0].split("-scene")[0] not in keep:
            p.unlink()
    ep["video_file"] = str(final.relative_to(OUT_DIR.parent))

    ep["date"] = day
    ep["video_id"] = None
    if args.dry_run:
        log("  [run] dry run: not uploaded")
        return ep
    try:
        from fruitshorts.youtube import upload

        ep["video_id"] = upload(final, ep, cfg, args.privacy, slot)
    except Exception as e:  # noqa: BLE001  keep the paid-for video and retry next run
        keep = PENDING / work.name
        keep.mkdir(parents=True, exist_ok=True)
        shutil.copy(final, keep / "short.mp4")
        ep["video_file"] = str((keep / "short.mp4").relative_to(OUT_DIR.parent))
        write_json(keep / "episode.json", ep)
        raise RuntimeError(f"upload failed, video kept for next run: {e}") from e
    return ep


def upload_pending(cfg: dict, args, history: list) -> None:
    from fruitshorts.youtube import upload

    for folder in sorted(PENDING.glob("*")) if PENDING.exists() else []:
        ep_file, vid = folder / "episode.json", folder / "short.mp4"
        if not (ep_file.exists() and vid.exists()):
            continue
        ep = read_json(ep_file, {})
        try:
            ep["video_id"] = upload(vid, ep, cfg, args.privacy, 0)
        except Exception as e:  # noqa: BLE001
            log(f"  [pending] {folder.name} still not uploaded: {e}")
            continue
        history.append(ep)
        write_json(HISTORY, history)
        shutil.rmtree(folder)
        summary_line(f"- Uploaded pending episode: **{ep.get('title')}** https://youtube.com/shorts/{ep['video_id']}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--stories", type=int, default=None)
    p.add_argument("--privacy", default="scheduled", choices=["scheduled", "public", "unlisted", "private"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--model", default=None, help="override the Veo model")
    args = p.parse_args()

    cfg, bible = load_config(), load_bible()
    if args.model:
        cfg["models"]["video"] = args.model
    stories = args.stories or int(cfg["daily"]["stories"])
    history = read_json(HISTORY, [])
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        today = datetime.now(ZoneInfo(cfg["channel"]["timezone"])).strftime("%Y-%m-%d")
        done = sum(1 for h in history if h.get("date") == today and h.get("video_id"))
        if done >= stories:
            log(f"Already {done} Short(s) today, nothing to do.")
            return 0
        stories -= done
    budget = Budget(cfg)
    log(f"Peel Street: {stories} episode(s), month spent so far {budget.spent_month():.2f} $")

    if not args.dry_run:
        from fruitshorts.youtube import check_auth

        check_auth()
        upload_pending(cfg, args, history)

    from fruitshorts.visuals import ensure_character_sheets

    try:
        ensure_character_sheets(bible, cfg, budget)
    except BudgetExceeded as e:
        log(str(e))
        summary_line(f"- Budget: {e}")
        return 0

    made, failed = 0, 0
    for n in range(1, stories + 1):
        log(f"Episode {n}/{stories}")
        try:
            ep = make_episode(n, n - 1, args, cfg, bible, history, budget)
        except BudgetExceeded as e:
            log(f"  stop: {e}")
            summary_line(f"- Budget: {e}")
            break
        except Exception as e:  # noqa: BLE001
            failed += 1
            log(f"  episode failed: {e}")
            traceback.print_exc()
            summary_line(f"- Episode {n} failed: {e}")
            continue
        if not args.dry_run:
            history.append(ep)
            write_json(HISTORY, history)
        made += 1
        link = f"https://youtube.com/shorts/{ep['video_id']}" if ep.get("video_id") else ep["video_file"]
        summary_line(f"- **{ep['title']}** ({ep['arc_title']}, part {ep['part']}/{ep['parts_total']}) - {link}")

    summary_line(f"\nMonth spend: {budget.spent_month():.2f} $ / {cfg['budget']['monthly_cap_usd']} $")
    log(f"Done: {made} made, {failed} failed")
    return 1 if failed and not made else 0


def _report(status: str, detail: str = "") -> None:
    """Writes state/last_run.json (committed by the workflow) so problems can be read without the Actions logs."""
    for name in ("OPENROUTER_API_KEY", "YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"):
        val = os.environ.get(name)
        if val:
            detail = detail.replace(val, "***")
    write_json(
        STATE_DIR / "last_run.json",
        {"at": datetime.now(ZoneInfo("America/Toronto")).isoformat(timespec="seconds"), "status": status, "detail": detail[-4000:]},
    )


if __name__ == "__main__":
    try:
        code = main()
        _report("ok" if code == 0 else "partial", "\n".join(NOTES))
    except SystemExit as e:
        if not isinstance(e.code, int):
            _report("error", str(e.code))
        raise
    except Exception:  # noqa: BLE001
        _report("error", traceback.format_exc())
        raise

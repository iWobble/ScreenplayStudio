"""A render is an entry (v248): each render the worker finishes is kept as a `render` entry beside the story's `video`, so the story has a history
(which file, how long, what quality, which version made it, and whether a person approved it) and two renders can be compared.

The entry is made by the render job itself, the moment its video is uploaded, not by a workflow: a workflow arrives switched off, and only the job has
the settings, the versions and the subtitle file in hand. The story's `video` is set exactly as it always was; this only adds the entry (and says that
the render it replaced is now `superseded`). Nothing here ever fails a render that was made: what could not be done is a plain line in the job's log."""

import json
import os
from datetime import datetime, timezone

from marvin_worker import marvin_api
from marvin_worker.jobs import Context

TYPE = "render"
LOOK = "look"  # a quick look at some beats: its own entry, never the story's video


def quality_of(quality: str, draft: bool, only: str) -> str:
    """What the entry says the render was: `look` (some beats only), else the quality asked for (`draft` is a quick whole-story look)."""
    return LOOK if only else "full" if quality == "full" else "draft" if draft else "preview"


def _label(quality: str, only: str) -> str:
    return f"look at beat {only}" if quality == LOOK else f"{quality} render"


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _why(error: Exception) -> str:
    """The first line of what went wrong, short enough for the job's log."""
    lines = str(error).strip().splitlines()
    return lines[0][:160] if lines else type(error).__name__


def file_render(
    ctx: Context,
    *,
    story: str,
    job: str,
    title: str,
    asset: str,
    subtitles: "str | None",
    seconds: float,
    shots: int,
    quality: str,
    beats: str,
    settings: dict,
    replaced: "str | None",
) -> "str | None":
    """Keep a finished render as a `render` entry and return its slug (None when it could not be kept: said in the job's log).

    `asset` is the uploaded video, `subtitles` the subtitle file's asset when one was made, `beats` the beats a look was asked for (empty for a
    whole story), `replaced` the asset that was the story's `video`
    until this render took its place. A whole-story render marks the entry that held `replaced` as superseded; a look never replaces a video, so it
    supersedes nothing."""
    slug = None
    try:
        types = {t["slug"]: t["id"] for t in json.loads(marvin_api.request(ctx.creds, "/api/platform/entry-types"))}
        if TYPE not in types:
            ctx.note("this workspace has no “render” entry type yet, so this render is not kept as an entry (the video is on the story all the same): apply Screenplay Studio v248 or later")
        else:
            data = {
                "story": story,
                "video": asset,
                "seconds": seconds,
                "quality": quality,
                "shots": shots,
                "job": job,
                "settings": settings,
                "status": "made",
                "made_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                **({"subtitles": subtitles} if subtitles else {}),
                **({"package_version": v} if (v := _env("STUDIO_VERSION")) else {}),
                **({"worker_version": v} if (v := _env("WORKER_VERSION")) else {}),
            }
            made = marvin_api.create_entry(ctx.creds, types[TYPE], f"{job}-render", f"{title}: {_label(quality, beats)}", data)
            slug = str(made.get("slug") or f"{job}-render")
            ctx.note(f"kept this render as the entry {slug}")
    except Exception as e:  # noqa: BLE001 — a render that was made is never failed by its entry
        ctx.note(f"could not keep this render as an entry ({_why(e)}); the video is on the story all the same")
    if quality != LOOK and replaced:
        _supersede(ctx, story, replaced, slug)
    return slug


def _supersede(ctx: Context, story: str, replaced: str, new: "str | None") -> None:
    """The render that was the story's video until now (the entry holding the asset this one replaced) is `superseded`."""
    try:
        for row in marvin_api.query(ctx.creds, {"entry_type": TYPE, "data": {"story": story, "video": replaced}}, limit=50):
            if row.get("slug") != new and (row.get("dataJson") or {}).get("status") != "superseded":
                marvin_api.update_entry(ctx.creds, row["slug"], {"status": "superseded"})
                ctx.note(f"marked the earlier render {row['slug']} superseded")
    except Exception as e:  # noqa: BLE001 — the same: tidying up never fails a video that was made
        ctx.note(f"could not mark the earlier render superseded ({_why(e)})")

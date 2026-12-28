"""The media kinds of job: what the Storyworld worker image adds to the generic base (`marvin-worker-base`). The image names this
module in WORKER_JOB_MODULES, so importing it registers them. Each is `(job, ctx) -> fields for the job's record`."""

import functools
import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
import urllib.parse
import urllib.request
from pathlib import Path

from marvin_worker import marvin_api
from marvin_worker.jobs import Context, JobError, job_kind

from . import audio_convert, audio_measure, beat_import, build, capture, captions, cards, chapters, clip, cut_ins, ffmpeg, filmstrip, formats, fountain, manifest, marvin_pull, numbering, ready, renders, script, secret_check, validate, video_notes, voices, waveform
from . import lines as speech_lines
from .looks import trash_old_looks


def story_of(job: dict) -> str:
    story = (job.get("args") or {}).get("story")
    if not isinstance(story, str) or not story.strip():
        raise JobError("this kind of job needs args.story (the story entry's slug)")
    return story.strip()


@job_kind(
    "audio-cut",
    description="Stitch a story's recorded speech lines, sound effects and scene ambience into one mp3 with a timeline naming each line",
    inputs={"story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"}},
    produces=["audio/mpeg"],
    needs=["ffmpeg"],
)
def audio_cut(job: dict, ctx: Context) -> dict:
    """The recorded lines of a story stitched into one mp3, with a timeline naming each line (see `listen`)."""
    story, name = story_of(job), job["job"]
    pulled = marvin_pull.pull(story, ctx.work / "story", creds=ctx.creds)
    ctx.note(f"pulled {pulled['lines']} recorded lines in {pulled['shots']} shots")
    m = manifest.load(Path(pulled["manifest"]), probe=ffmpeg.duration, need_stills=False)
    _note_overlaps(ctx, m)
    _note_estimates(ctx, pulled)
    result = build.listen(m, ctx.work / f"{name}.mp3")
    ctx.note(f"mixed the audio: {result['seconds']} s")
    asset = marvin_api.upload_asset(
        ctx.creds,
        Path(result["output"]),
        slug=f"{name}-audio",
        name=f"Audio cut of {story} ({name})",
        mime="audio/mpeg",
        description=f"The recorded lines of {story}, stitched with the timing a render would have.",
        metadata={"seconds": result["seconds"], "lines": pulled["lines"], "kind": "audio-cut"},
    )
    note = f"{pulled['lines']} lines, {result['seconds']} s."
    if pulled["not_recorded"]:
        note += f" Not recorded yet, so left out: {', '.join(pulled['not_recorded'])}."
    done = {"audio": asset["id"], "url": asset.get("publicUrl"), "seconds": result["seconds"], "timeline": result["timeline"], "ambience": result["ambience"]}
    listing, problems = chapters.youtube(chapters.markers(m))
    if listing:  # a story cut into chapters: the lines for the video description, and what would stop YouTube using them
        done["chapters"] = listing
        note += f" {len(listing.splitlines())} chapter markers." + "".join(f" {p}" for p in problems)
    return {"result": done, "log": note}


@job_kind(
    "convert-audio",
    description="Turn a recording held in an entry's audio field (a browser's webm or ogg) into an mp3 or m4a that plays anywhere, and point the field at the new file; the original stays in the library",
    inputs={
        "entry": {"type": "string", "description": "the entry's slug, e.g. the actor or the speech line holding the recording"},
        "field": {"type": "string", "description": "the field holding the recording, e.g. voice_sample or audio"},
        "format": {"type": "string", "required": False, "description": "mp3 (the default) or m4a"},
    },
    produces=["audio/mpeg", "audio/mp4"],
    needs=["ffmpeg"],
)
def convert_audio(job: dict, ctx: Context) -> dict:
    """A recording in an entry's asset field → mp3 or m4a; the field points at the new asset. A file already in that format is left alone."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug, field = str(args.get("entry") or "").strip(), str(args.get("field") or "").strip()
    if not slug or not field:
        raise JobError("this kind of job needs args.entry (the entry's slug) and args.field (the field holding the recording)")
    try:
        fmt = audio_convert.format_of(args.get("format"))
    except audio_convert.ConvertError as e:
        raise JobError(str(e)) from e
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    held = (row.get("dataJson") or row.get("data") or {}).get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    source = marvin_api.asset(ctx.creds, held)
    mime, name = source.get("mimeType"), source.get("name") or source.get("slug") or ""
    if audio_convert.is_already(mime, name, fmt):
        return {"result": {"entry": slug, "field": field, "format": fmt, "asset": source.get("id") or held, "converted": False}, "log": f"“{name}” is already {fmt}: nothing to do."}
    if not audio_convert.is_audio(mime, name):
        raise JobError(f"“{name}” ({mime or 'unknown type'}) is not a sound")
    ext = audio_convert.FORMATS[fmt][0]
    src = ctx.work / f"source{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, source.get("id") or held, src)
    out = ctx.work / f"converted{ext}"
    try:
        seconds = audio_convert.convert(src, out, fmt)
    except ffmpeg.FfmpegError as e:
        raise JobError(f"could not read “{name}” as sound: {e}") from e
    ctx.note(f"converted {name} to {fmt}: {seconds:.1f} s")
    base = f"{source.get('slug') or str(held)[:8]}-{fmt}"
    for attempt in range(1, 7):  # converting the same recording again (for another entry) finds the slug taken: number it
        try:
            asset = marvin_api.upload_asset(
                ctx.creds,
                out,
                slug=base if attempt == 1 else f"{base}-{attempt}",
                name=audio_convert.named(name, fmt),
                mime=audio_convert.FORMATS[fmt][1],
                description=f"{name}, converted to {fmt} for {slug}.",
                metadata={"seconds": round(seconds, 2), "kind": "converted-audio", "from": source.get("id") or held, "derived_from": source.get("id") or held},  # a version of the recording (Marvin folds it under it)
            )
            break
        except marvin_api.MarvinError as e:
            if "answered 409" not in str(e) or attempt == 6:
                raise
    marvin_api.update_entry(ctx.creds, slug, {field: asset["id"]})
    return {"result": {"entry": slug, "field": field, "format": fmt, "asset": asset["id"], "from": source.get("id") or held, "seconds": round(seconds, 2), "converted": True}, "log": f"{name} → {audio_convert.named(name, fmt)}, {seconds:.1f} s. “{field}” on {slug} now holds it; the original stays in the library."}


@job_kind(
    "measure-audio",
    description="Read how long the recording in an entry's audio field really is and write it to the entry (a browser's recording or an upload has no length stored anywhere else). Nothing is changed in the file",
    inputs={
        "entry": {"type": "string", "description": "the entry's slug, e.g. the take holding the recording"},
        "field": {"type": "string", "required": False, "description": "the field holding the recording (audio by default)"},
        "seconds_field": {"type": "string", "required": False, "description": "the number field the length is written to (duration_seconds by default)"},
    },
    produces=[],
    needs=["ffmpeg"],
)
def measure_audio(job: dict, ctx: Context) -> dict:
    """A recording in an entry's asset field → its length in seconds, written to the entry's number field."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug = str(args.get("entry") or "").strip()
    field = str(args.get("field") or "audio").strip()
    target = str(args.get("seconds_field") or "duration_seconds").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the entry's slug)")
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    held = (row.get("dataJson") or row.get("data") or {}).get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    source = marvin_api.asset(ctx.creds, held)
    name = source.get("name") or source.get("slug") or "recording"
    if not audio_convert.is_audio(source.get("mimeType"), name):
        raise JobError(f"“{name}” ({source.get('mimeType') or 'unknown type'}) is not a sound")
    src = ctx.work / f"measure{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, source.get("id") or held, src)
    try:
        seconds = round(audio_measure.seconds(src), 3)
    except ffmpeg.FfmpegError as e:
        raise JobError(f"could not read “{name}” as sound: {e}") from e
    try:
        marvin_api.update_entry(ctx.creds, slug, {target: seconds})
    except marvin_api.MarvinError as e:
        refused = _refused_as_invalid(e)
        if refused is None:
            raise
        # The measure is right and the field's limits are wrong (a Sound's length was capped at 30 s, an ElevenLabs effect's limit, and a
        # 72 s music bed was refused). The job is done: the length is in its result, and nothing is written, so the entry is left as it was.
        said = f"{name}: {seconds:.2f} s, not written: {slug} refused it in {target} ({refused}). Raise that field's limit in the content model and measure again."
        return {"result": {"entry": slug, "field": field, "seconds_field": target, "seconds": seconds, "written": False, "refused": refused}, "log": said}
    return {"result": {"entry": slug, "field": field, "seconds_field": target, "seconds": seconds}, "log": f"{name}: {seconds:.2f} s, written to {target} on {slug}"}


def _refused_as_invalid(error: Exception) -> str | None:
    """What Marvin said when it refused a write because a value broke a field's rule (a 400 or 422 naming validation), else None:
    any other failure (a lost connection, a missing entry, no permission) is not this and stays a failure."""
    text = str(error)
    said = re.match(r"Marvin answered (400|422) for \S+: (.*)", text, re.S)
    if not said or "validation" not in said.group(2).lower():
        return None
    try:
        detail = json.loads(said.group(2)).get("detail")
    except (ValueError, AttributeError):
        detail = None
    return str(detail if isinstance(detail, str) and detail else said.group(2)).strip()


@job_kind(
    "measure-level",
    description="Listen to the recording in an entry's audio field and write how loud it is: its average level and its loudest moment, in dB below full scale (a quiet one reads about -40, a very loud one about -6). A sound's page draws them as meters beside its volume slider. Nothing is changed in the file.",
    inputs={
        "entry": {"type": "string", "description": "the entry's slug, e.g. the sound holding the recording"},
        "field": {"type": "string", "required": False, "description": "the field holding the recording (audio by default)"},
        "level_field": {"type": "string", "required": False, "description": "the number field the average level is written to (level_db by default)"},
        "peak_field": {"type": "string", "required": False, "description": "the number field the loudest moment is written to (peak_db by default)"},
    },
    produces=[],
    needs=["ffmpeg"],
)
def measure_level(job: dict, ctx: Context) -> dict:
    """A recording in an entry's asset field → its average level and peak in dB, written to the entry's two number fields."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug = str(args.get("entry") or "").strip()
    field = str(args.get("field") or "audio").strip()
    level_field = str(args.get("level_field") or "level_db").strip()
    peak_field = str(args.get("peak_field") or "peak_db").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the entry's slug)")
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    held = (row.get("dataJson") or row.get("data") or {}).get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    source = marvin_api.asset(ctx.creds, held)
    name = source.get("name") or source.get("slug") or "recording"
    if not audio_convert.is_audio(source.get("mimeType"), name):
        raise JobError(f"“{name}” ({source.get('mimeType') or 'unknown type'}) is not a sound")
    src = ctx.work / f"level{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, source.get("id") or held, src)
    try:
        level, peak = audio_measure.levels(src)
    except ffmpeg.FfmpegError as e:
        raise JobError(f"could not read “{name}” as sound: {e}") from e
    marvin_api.update_entry(ctx.creds, slug, {level_field: level, peak_field: peak})
    return {"result": {"entry": slug, "field": field, "level_db": level, "peak_db": peak}, "log": f"{name}: average {level:.1f} dB, peak {peak:.1f} dB, written to {level_field} and {peak_field} on {slug}"}


@job_kind(
    "describe-audio",
    description="Listen to the recording in a take and write what it says about itself: its make (codec, rate, mono or stereo), how loud it sounds (LUFS, average level) and its loudest moment, the quietest stretch (its noise floor), whether it hit the ceiling, the silence before the first sound and after the last, and where it came from (recorded in the browser, uploaded or generated) when the take does not say. Nothing is changed in the file",
    inputs={
        "entry": {"type": "string", "description": "the entry's slug, e.g. the take holding the recording"},
        "field": {"type": "string", "required": False, "description": "the field holding the recording (audio by default)"},
    },
    produces=[],
    needs=["ffmpeg"],
)
def describe_audio(job: dict, ctx: Context) -> dict:
    """A recording in an entry's audio field → its make, loudness, peak, lead and tail silence and (when empty) its source, written to the entry."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug = str(args.get("entry") or "").strip()
    field = str(args.get("field") or "audio").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the entry's slug)")
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    data = row.get("dataJson") or row.get("data") or {}
    held = data.get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    asset = marvin_api.asset(ctx.creds, held)
    name = asset.get("name") or asset.get("slug") or "recording"
    if not audio_convert.is_audio(asset.get("mimeType"), name):
        raise JobError(f"“{name}” ({asset.get('mimeType') or 'unknown type'}) is not a sound")
    src = ctx.work / f"describe{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, asset.get("id") or held, src)
    try:
        seconds = round(audio_measure.seconds(src), 3)
        lead, tail = audio_measure.silence_edges(src, seconds)
        heard = audio_measure.loudness(src)
        _mean, peak = audio_measure.levels(src)
        make = audio_measure.format_summary(audio_measure.probe_audio(src))
        spread = audio_measure.stats(src)
    except ffmpeg.FfmpegError as e:
        raise JobError(f"could not read “{name}” as sound: {e}") from e
    found: dict = {"format": make, "peak_db": peak, "lead_silence": lead, "tail_silence": tail}
    if spread:  # the average level, the quietest stretch (what a standard calls the noise floor) and whether the loudest moment hit the ceiling
        found.update(rms_db=spread["rms_db"], noise_floor_db=spread["noise_floor_db"], clipped="yes" if peak >= audio_measure.CLIP_DB else "no")
    if heard:
        found["level_lufs"] = heard[0]
    if not str(data.get("source") or "").strip():  # a take that says where it came from is believed; one that does not is told by its file
        found["source"] = audio_measure.source_of(asset.get("metadataJson"))
    marvin_api.update_entry(ctx.creds, slug, found)
    say = f"{name}: {make}; {found.get('level_lufs', '?')} LUFS, peak {peak:.1f} dB" + (f", noise floor {found['noise_floor_db']:.1f} dB" if "noise_floor_db" in found else "") + (", clipped" if found.get("clipped") == "yes" else "") + f"; {lead:g} s of silence before, {tail:g} s after" + (f"; source {found['source']}" if "source" in found else "")
    return {"result": {"entry": slug, "field": field, **found}, "log": say}


@job_kind(
    "make-waveform",
    description="Work out a recording's waveform and write it to the entry: the loudest and quietest point of each of 240 stretches, in the audiowaveform JSON format, so the Timeline can draw the take in its block. Nothing is changed in the file.",
    inputs={
        "entry": {"type": "string", "description": "the entry's slug, e.g. the sound or the line holding the recording"},
        "field": {"type": "string", "required": False, "description": "the field holding the recording (audio by default)"},
        "wave_field": {"type": "string", "required": False, "description": "the field the waveform is written to (waveform by default)"},
    },
    produces=[],
    needs=["ffmpeg"],
)
def make_waveform(job: dict, ctx: Context) -> dict:
    """A recording in an entry's asset field → its peaks, written to the entry's json field."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug = str(args.get("entry") or "").strip()
    field = str(args.get("field") or "audio").strip()
    target = str(args.get("wave_field") or "waveform").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the entry's slug)")
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    held = (row.get("dataJson") or row.get("data") or {}).get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    source = marvin_api.asset(ctx.creds, held)
    name = source.get("name") or source.get("slug") or "recording"
    if not audio_convert.is_audio(source.get("mimeType"), name):
        raise JobError(f"“{name}” ({source.get('mimeType') or 'unknown type'}) is not a sound")
    src = ctx.work / f"wave{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, source.get("id") or held, src)
    try:
        wave = waveform.peaks(src)
    except ffmpeg.FfmpegError as e:
        raise JobError(f"could not read “{name}” as sound: {e}") from e
    marvin_api.update_entry(ctx.creds, slug, {target: wave})
    return {"result": {"entry": slug, "field": field, "wave_field": target, "points": wave["length"]}, "log": f"{name}: {wave['length']} peaks written to {target} on {slug}"}


CLIP_FACTS = ("clip_seconds", "clip_width", "clip_height", "clip_has_audio", "clip_poster")  # what describe-video writes on a beat
CLIP_HEARD = ("clip_text", "clip_words")  # what transcribe-clip writes (on the transcriber), emptied here when the clip changes
VIDEO_SUFFIXES = (".webm", ".mp4", ".mov", ".m4v", ".mkv")


def _is_video(mime: "str | None", name: str) -> bool:
    return str(mime or "").startswith("video/") or Path(name).suffix.lower() in VIDEO_SUFFIXES


def _clip_args(job: dict) -> tuple[str, str, "str | None"]:
    """(the beat's slug, the field holding the clip, the clip asked about or None): `clip` is what the beat held when the job was asked for,
    so a job for a clip since replaced does nothing."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug, field = str(args.get("entry") or "").strip(), str(args.get("field") or "clip").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the beat's slug) or args.asset (a recording's slug or id)")
    return slug, field, (str(args.get("clip") or "").strip() if "clip" in args else None)


def _rewrite_clip_facts(ctx: Context, slug: str, field: str, held: str, put: dict, drop: tuple[str, ...] = ()) -> "dict | None":
    """Write `put` and remove `drop` on the beat as it is now, only while its clip is still `held` (a clip changed meanwhile has its own job,
    and a person's edit since the job began is kept). Never writes the clip itself, so it never sets off the beat's clip workflow again.
    The beat's fields before the write, or None when the clip changed and nothing was written."""
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    before = dict(row.get("dataJson") or {})
    if str(before.get(field) or "").strip() != held:
        return None
    data = {k: v for k, v in before.items() if k not in drop}
    data.update(put)
    if data != before:
        _patch_entry(ctx, row, data)
    return before


def _trash_poster(ctx: Context, ref, slug: str) -> None:
    """Send a poster this job kind made for this beat to the Trash; anything else in the field (or one that cannot be read) is left alone."""
    if not ref or not isinstance(ref, str):
        return
    try:
        meta = marvin_api.asset(ctx.creds, ref).get("metadataJson") or {}
        if meta.get("kind") == "clip-poster" and meta.get("beat") == slug:
            marvin_api.request(ctx.creds, f"/api/platform/assets/{ref}", method="DELETE")
    except marvin_api.MarvinError as e:
        ctx.note(f"the old poster {ref} was left in the library ({str(e).splitlines()[0][:120]})")


def _queue_job(ctx: Context, slug: str, title: str, kind: str, args: dict) -> str:
    types = {t["slug"]: t["id"] for t in json.loads(marvin_api.request(ctx.creds, "/api/platform/entry-types"))}
    if "job" not in types:
        raise JobError("this workspace has no “job” entry type")
    made = marvin_api.create_entry(ctx.creds, types["job"], slug, title, {"kind": kind, "args": args, "status": "queued"})
    return str(made.get("slug") or slug)


@job_kind(
    "describe-video",
    description="Look at the video in a beat's clip field and write what it is to the beat: its length (clip_seconds), its picture's width and height as a player shows it (a phone's portrait take reads portrait), whether it has sound, and a poster frame from about a second in (a new image asset). The same facts go on the video asset's own metadata (`video`). A clip with sound is then sent to the transcriber (transcribe-clip) for what is said in it. An emptied clip field empties these fields. Or, given an asset and no entry, describe that recording on its own: a video's facts go to its metadata as `video`, a sound's (length, codec, sample rate, channels) as `audio`; no entry is written, no poster made and nothing transcribed. Nothing is changed in the file",
    inputs={
        "entry": {"type": "string", "required": False, "description": "the beat's slug (or give an asset instead)"},
        "field": {"type": "string", "required": False, "description": "the field holding the video (clip by default)"},
        "clip": {"type": "string", "required": False, "description": "the clip the beat held when this was asked for: a job for a clip since replaced does nothing"},
        "asset": {"type": "asset", "required": False, "accepts": ["video/*", "audio/*"], "description": "a recording on its own, not a beat's clip (its slug or id): described on its own metadata only"},
    },
    produces=["image/jpeg"],
    needs=["ffmpeg"],
)
def describe_video(job: dict, ctx: Context) -> dict:
    """A beat's clip → its length, size, frame rate, sound and a poster, written to the beat and to the asset's metadata; a clip with sound is
    queued for transcribing. An empty clip field empties what an earlier clip left. With `asset` and no `entry`, that recording alone (`_describe_asset`)."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    loose = str(args.get("asset") or "").strip()
    if loose and str(args.get("entry") or "").strip():
        raise JobError("give describe-video an entry (a beat whose clip to describe) or an asset (a recording on its own), not both")
    if loose:
        return _describe_asset(ctx, loose)
    slug, field, asked = _clip_args(job)
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    data = row.get("dataJson") or row.get("data") or {}
    held = str(data.get(field) or "").strip()
    if asked is not None and asked != held:
        said = f"Skipped: the clip on {slug} changed again after this was asked for; the job asked for since describes the one there now."
        return {"result": {"skipped": True, "entry": slug, "summary": said}, "log": said}
    if not held:
        return _forget_clip(ctx, slug, field)
    asset = marvin_api.asset(ctx.creds, held)
    name = asset.get("name") or asset.get("slug") or "clip"
    if not _is_video(asset.get("mimeType"), name):
        raise JobError(f"“{name}” ({asset.get('mimeType') or 'unknown type'}) is not a video")
    src = ctx.work / f"clip{Path(name).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, asset.get("id") or held, src)
    try:
        facts = clip.describe(src)
    except (ffmpeg.FfmpegError, ValueError) as e:
        raise JobError(f"could not read “{name}” as a video: {str(e).splitlines()[0][:200]}") from e
    ctx.note(f"{name}: {facts['duration_seconds']:g} s, {facts['width']}x{facts['height']}, {facts['fps'] or '?'} fps, " + ("with sound" if facts["has_audio"] else "no sound"))
    _keep_video_facts(ctx, asset, held, facts)
    base = str(job.get("job") or ctx.name or slug)  # this job's slug: names what it makes, so a second run never meets a taken name
    poster = _make_poster(ctx, src, facts["duration_seconds"], f"{base}-poster", slug, asset.get("id") or held, name)
    put = {"clip_seconds": facts["duration_seconds"], "clip_width": facts["width"], "clip_height": facts["height"], "clip_has_audio": facts["has_audio"]}
    if poster:
        put["clip_poster"] = poster
    before = _rewrite_clip_facts(ctx, slug, field, held, put, drop=CLIP_HEARD + (() if poster else ("clip_poster",)))
    if before is None:
        _trash_poster(ctx, poster, slug)
        said = f"Skipped writing: the clip on {slug} changed while {name} was being looked at; the job asked for since describes the new one."
        return {"result": {"skipped": True, "entry": slug, "summary": said}, "log": said}
    if before.get("clip_poster") != poster:
        _trash_poster(ctx, before.get("clip_poster"), slug)
    heard = _ask_for_words(ctx, f"{base}-words", slug, field, held, facts["has_audio"], str(row.get("title") or slug))
    return {"result": {"entry": slug, "field": field, "clip": held, **facts, "poster": poster, **heard}, "log": f"{name}: {facts['duration_seconds']:g} s, {facts['width']}x{facts['height']}" + (f", {facts['fps']:g} fps" if facts["fps"] else "") + f"; {heard['words']}"}


def _forget_clip(ctx: Context, slug: str, field: str) -> dict:
    before = _rewrite_clip_facts(ctx, slug, field, "", {}, drop=CLIP_FACTS + CLIP_HEARD)
    if before is None:
        said = f"Skipped: {slug} has a clip again; the job asked for since describes it."
        return {"result": {"skipped": True, "entry": slug, "summary": said}, "log": said}
    _trash_poster(ctx, before.get("clip_poster"), slug)
    gone = [k for k in CLIP_FACTS + CLIP_HEARD if k in before]
    return {"result": {"entry": slug, "field": field, "cleared": gone}, "log": f"{slug} has no clip: " + (f"emptied {', '.join(gone)}" if gone else "nothing to empty")}


def _describe_asset(ctx: Context, ref: str) -> dict:
    """A recording on its own (no beat), by slug or id → its facts on its own metadata: `video` for a file with a picture (as a beat's clip is
    described), `audio` for a sound (audio_measure.describe). A file typed audio/* is a sound even with cover art in it; a video/webm from a
    browser that holds only sound is a sound too. Writes no entry and makes no poster (an asset has no field to hold one), and transcribes
    nothing: the transcribe job does that. The other keys of the metadata are kept."""
    asset = marvin_api.asset(ctx.creds, ref)
    asset_id, mime = str(asset.get("id") or ref), str(asset.get("mimeType") or "")
    name = asset.get("name") or asset.get("slug") or ref
    if not (_is_video(mime, name) or audio_convert.is_audio(mime, name)):
        raise JobError(f"“{name}” ({mime or 'unknown type'}) is not a recording: describe-video takes a video or a sound")
    src = ctx.work / f"recording{Path(str(asset.get('originalFilename') or name)).suffix or '.bin'}"
    marvin_api.download_asset(ctx.creds, asset_id, src)
    try:
        streams = [] if mime.startswith("audio/") else ffmpeg.probe_video(src).get("streams") or []
        key = "video" if any(s.get("codec_type") == "video" for s in streams) else "audio"
        facts = clip.describe(src) if key == "video" else audio_measure.describe(src)
    except (ffmpeg.FfmpegError, ValueError) as e:
        raise JobError(f"could not read “{name}” as a recording: {str(e).splitlines()[0][:200]}") from e
    merged = {**(asset.get("metadataJson") or {}), key: facts}
    marvin_api.request(ctx.creds, f"/api/platform/assets/{asset_id}", method="PATCH", data=json.dumps({"metadata": merged}).encode(), content_type="application/json")
    if key == "video":
        said = f"{name}: {facts['duration_seconds']:g} s, {facts['width']}x{facts['height']}" + (f", {facts['fps']:g} fps" if facts["fps"] else "") + (", with sound" if facts["has_audio"] else ", no sound")
    else:
        said = f"{name}: {facts['duration_seconds']:g} s of sound" + (f", {facts['format']}" if facts["format"] else "")
    return {"result": {"asset": asset_id, "name": name, "kind": key, **facts}, "log": said + f"; written to the asset's metadata ({key})."}


def _keep_video_facts(ctx: Context, asset: dict, held: str, facts: dict) -> None:
    """The facts on the asset itself (`video`), so the same file used again elsewhere is known. One that cannot be written is said, not fatal."""
    merged = {**(asset.get("metadataJson") or {}), "video": facts}
    try:
        marvin_api.request(ctx.creds, f"/api/platform/assets/{asset.get('id') or held}", method="PATCH", data=json.dumps({"metadata": merged}).encode(), content_type="application/json")
    except marvin_api.MarvinError as e:
        ctx.note(f"could not write the facts to the video's own metadata ({str(e).splitlines()[0][:120]}); the beat has them")


def _make_poster(ctx: Context, src: Path, total: float, poster_slug: str, slug: str, clip_id: str, name: str) -> "str | None":
    """The poster frame, uploaded: its asset id, or None (said) when no frame could be pictured. The beat is described either way."""
    out = ctx.work / f"{poster_slug}.jpg"
    try:
        clip.poster(src, total, out)
        made = marvin_api.upload_asset(
            ctx.creds,
            out,
            slug=poster_slug,
            name=f"Poster: {name}",
            mime="image/jpeg",
            description=f"A frame of the clip on {slug}, about {clip.poster_at(total):g} s in.",
            metadata={"kind": "clip-poster", "beat": slug, "clip": clip_id, "derived_from": clip_id, "at": round(clip.poster_at(total), 3)},
        )
    except (ffmpeg.FfmpegError, marvin_api.MarvinError) as e:
        ctx.note(f"no poster: {str(e).splitlines()[0][:200]}")
        return None
    return str(made["id"])


def _ask_for_words(ctx: Context, job_slug: str, slug: str, field: str, held: str, has_audio: bool, title: str) -> dict:
    """Queue the transcriber for a clip with sound; say why not for one without. Never fails the job: a queue that cannot be reached is said."""
    if not has_audio:
        return {"words": "no sound in the clip, so nothing to transcribe (What you said stays empty)"}
    try:
        queued = _queue_job(ctx, job_slug, f"What was said in the clip: {title}", "transcribe-clip", {"entry": slug, "field": field, "clip": held})
    except (JobError, marvin_api.MarvinError) as e:
        return {"words": f"could not ask for the words ({str(e).splitlines()[0][:160]})"}
    return {"words": f"the words are being transcribed ({queued})", "transcribe_job": queued}


SCRIPT_FILES = {"fountain": "text/plain", "pdf": "application/pdf", "html": "text/html", "breakdown": "text/html"}


@job_kind(
    "script",
    description="Make a story's screenplay from its records: scene headings, action, voice-over and dialogue with directions, sound cues. A Fountain file, a PDF in Courier 12 and an HTML page, plus a breakdown page: who speaks and appears, where, which sounds",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"},
        "version": {"type": "string", "required": False, "description": "production (default): a production script made from the records, with the beat numbers, sound cues and directions. written: the Fountain as it was written, made again from the text each beat kept of it (for a story made from Fountain). complete: every detail the records hold (title page, characters with costume and props, scenes with place, light and ambience, beats with hold, focus and sounds, lines with direction) as a Fountain that can be brought in again"},
    },
    produces=list(dict.fromkeys(SCRIPT_FILES.values())),
    needs=["screenplain"],
)
def make_script(job: dict, ctx: Context) -> dict:
    """The story's records as a screenplay, kept as assets and named on the story (`script_fountain`, `script_pdf`, `script_html`)."""
    story, name = story_of(job), job["job"]
    try:
        records = script.pull_records(story, ctx.creds)
    except LookupError as e:
        raise JobError(str(e)) from e
    title = records["story"].get("title") or story
    ctx.note(f"read {len(records['beats'])} beats")
    version = str((job.get("args") or {}).get("version") or "production").strip().lower()
    if version not in ("production", "written", "complete"):
        raise JobError(f"version “{version}” is not production, written or complete")
    text = script.fountain_as_written(records) if version == "written" else script.fountain_complete(records) if version == "complete" else None
    if version == "written" and text is None:
        ctx.note("this story's beats hold no Fountain text of their own (it was not made from Fountain): made the production script instead")
    made = script.render(script.stamp_revision(text or script.fountain(records), records["story"]), ctx.work / "script", story)
    made["breakdown"] = ctx.work / "script" / f"{story}-breakdown.html"
    made["breakdown"].write_text(script.breakdown_html(script.breakdown(records)), encoding="utf-8")
    assets = {
        kind: marvin_api.upload_asset(
            ctx.creds,
            made[kind],
            slug=f"{name}-script-{kind}",
            name=f"{title}: script ({kind})",
            mime=mime,
            description=f"The screenplay of {title}, made from its records.",
            metadata={"kind": "script", "story": story, "format": kind},
        )
        for kind, mime in SCRIPT_FILES.items()
    }
    before = {kind: (records["story"].get("dataJson") or {}).get(f"script_{kind}") for kind in assets}
    marvin_api.update_entry(ctx.creds, story, {f"script_{kind}": asset["id"] for kind, asset in assets.items()})
    for kind, old in before.items():  # the script is made from the records, so the last copy is not kept: it goes to the Trash (restorable), not piled up beside the new one
        if old and old != assets[kind]["id"]:
            try:
                marvin_api.request(ctx.creds, f"/api/platform/assets/{old}", method="DELETE")
            except marvin_api.MarvinError:
                pass  # an old copy that cannot be trashed must not fail a script that was made
    pages = {"pdf": made["pdf"].name}
    return {
        "result": {**{kind: asset["id"] for kind, asset in assets.items()}, "urls": {kind: asset.get("publicUrl") for kind, asset in assets.items()}, "beats": len(records["beats"])},
        "log": f"{len(records['beats'])} beats, written as {', '.join(SCRIPT_FILES)}. {pages['pdf']} is the one to share.",
    }


@job_kind(
    "filmstrip",
    description="Make a story's filmstrip to review before rendering: one page that plays the story's sound while it shows each beat's still, moved as the render will move it, with captions and a strip to jump along",
    inputs={"story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"}},
    produces=["text/html"],
    needs=["ffmpeg"],
)
def make_filmstrip(job: dict, ctx: Context) -> dict:
    """The story's recorded lines and stills as a page to watch, kept on the story as `filmstrip`; the old one goes to the Trash."""
    story, name = story_of(job), job["job"]
    pulled = marvin_pull.pull(story, ctx.work / "story", creds=ctx.creds)
    ctx.note(f"pulled {pulled['shots']} shots, {pulled['lines']} recorded lines")
    if pulled.get("skipped"):
        ctx.note(f"left out, because they have no words, no sound, no hold and no picture: beat {', '.join(pulled['skipped'])}")
    m = manifest.load(Path(pulled["manifest"]), probe=ffmpeg.duration)  # stills are needed: a beat with none is named, not skipped
    _note_overlaps(ctx, m)
    _note_estimates(ctx, pulled)
    made = filmstrip.make(m, ctx.work / "filmstrip")
    ctx.note(f"mixed the sound and built the page: {made['seconds']} s, {made['shots']} shots")
    title = m.title or story
    asset = marvin_api.upload_asset(
        ctx.creds,
        made["html"],
        slug=f"{name}-filmstrip",
        name=f"{title}: filmstrip",
        mime="text/html",
        description=f"The filmstrip of {title}: its sound with each beat's still, as the render will cut it. Open it in its own tab to play it.",
        metadata={"kind": "filmstrip", "story": story, "seconds": made["seconds"], "shots": made["shots"]},
    )
    rows = marvin_pull.marvin_api.entries(ctx.creds)
    before = next(((e.get("dataJson") or {}).get("filmstrip") for e in rows if e.get("slug") == story), None)
    marvin_api.update_entry(ctx.creds, story, {"filmstrip": asset["id"]})
    if before and before != asset["id"]:
        try:
            marvin_api.request(ctx.creds, f"/api/platform/assets/{before}", method="DELETE")
        except marvin_api.MarvinError:
            pass  # an old copy that cannot be trashed must not fail a filmstrip that was made
    note = f"{made['shots']} shots, {made['seconds']} s. Open the filmstrip asset in its own tab (Open Raw) to play it."
    if pulled["not_recorded"]:
        note += f" Not recorded yet, so left out: {', '.join(pulled['not_recorded'])}."
    return {"result": {"filmstrip": asset["id"], "url": asset.get("publicUrl"), "seconds": made["seconds"], "shots": made["shots"]}, "log": note}


def _again_safely(creds, path: str, body: dict) -> object:
    """POST a call that does the same when it is sent twice (a read action, find-or-create, attach), so marvin_api sends it again after a lost
    answer instead of failing the job (`done` returning None says: nothing to look up, send it again)."""
    answer = marvin_api.request(creds, path, method="POST", data=json.dumps(body).encode(), content_type="application/json", done=lambda: None)
    return json.loads(answer) if answer.strip() else None


def _integration_action(creds, integration: str, action: str, args: dict) -> dict:
    """Run one action of a workspace's integration (named by slug) and return Marvin's answer, `{ok, result}`: what
    `marvin platform integrations run <integration> <action> --data ...` did, without the CLI (and so without Node in the image)."""
    rows = json.loads(marvin_api.request(creds, "/api/groups/integrations"))
    found = next((r for r in rows if integration in (r.get("slug"), r.get("id"))), None)
    if found is None:
        raise JobError(f"this workspace has no “{integration}” integration: connect it in Settings -> Integrations first")
    out = _again_safely(creds, f"/api/groups/integrations/{urllib.parse.quote(str(found['id']), safe='')}/actions/{urllib.parse.quote(action, safe='')}", args)
    if not isinstance(out, dict) or out.get("ok") is False:
        raise JobError(f"the {integration} integration's {action} did not work: {str((out or {}).get('result') or out)[:300]}")
    return out


def _tag_id(creds, name: str) -> str:
    """The id of the workspace tag with this name: Marvin finds it, or makes it (the same name always gives the same tag)."""
    tag = _again_safely(creds, "/api/platform/tags", {"name": name})
    if not isinstance(tag, dict) or not tag.get("id"):
        raise JobError(f"Marvin gave no tag for “{name}”")
    return str(tag["id"])


def _attach_tag(creds, tag_id: str, entry_id: str) -> None:
    """Tag an entry; tagging it again is a no-op in Marvin."""
    _again_safely(creds, f"/api/platform/tags/{urllib.parse.quote(tag_id, safe='')}/entries/{urllib.parse.quote(str(entry_id), safe='')}", {})


@job_kind(
    "import-voices",
    description="Bring the voices on the workspace's ElevenLabs key into Marvin as voice records, with a preview clip to hear and the labels (gender, age, accent, style) as tags. Voices already imported are left alone",
    inputs={
        "search": {"type": "string", "required": False, "description": "only voices whose name or labels match this (leave blank for all)"},
        "listing": {
            "type": "object",
            "required": False,
            "description": "the voices, as the ElevenLabs integration's list-voices action answers ({voices: [...]}). The workflow fetches them inside Marvin, so this worker needs no admin rights. Left out, the worker asks the integration itself, which needs an admin's token.",
        },
    },
    produces=["audio/mpeg"],
)
def import_voices(job: dict, ctx: Context) -> dict:
    """New ElevenLabs voices → `voice` records (create only, matched by ElevenLabs voice id, so running it again adds just the new ones).

    The list comes with the job (`args.listing`, put there by the workflow's own list-voices step, which runs in Marvin with the author's rights) so a
    worker whose token is capped at Editor can run it. A job without one (an older workflow, or queued by hand) calls the integration itself, which
    Marvin allows an admin's token only."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    listed = voices.listed_in(args.get("listing"))
    if listed is None:
        term = voices.search_term(args.get("search"))
        asked = {"limit": 100, **({"search": term} if term else {})}
        out = _integration_action(ctx.creds, "elevenlabs", "list_voices", asked)
        listed = ((out or {}).get("result") or out or {}).get("voices") or []
    ctx.note(f"{len(listed)} voices on the key")
    rows = marvin_api.entries(ctx.creds)
    known = {i for e in rows if (i := voices.engine_info(e)["voice_id"])}
    taken = {e.get("slug") for e in rows}
    type_id = next((t["id"] for t in json.loads(marvin_api.request(ctx.creds, "/api/platform/entry-types")) if t.get("slug") == "voice"), None)
    if type_id is None:
        raise JobError("this workspace has no “voice” entry type: install the Screenplay Studio package first")
    tag_ids: dict[str, str] = {}
    made: list[str] = []
    no_preview: list[str] = []
    for v in voices.new_voices(listed, known):
        slug = voices.slug_for(v.get("name") or "", taken)
        taken.add(slug)
        data = {"engine": voices.ELEVENLABS, "language": (v.get("labels") or {}).get("language") or ""}
        kept = {"elevenlabs": {"voice_id": v["voice_id"], **({"category": v["category"]} if v.get("category") else {})}}  # the engine's own details are metadata, not form fields
        clip = None
        if v.get("preview_url"):  # ElevenLabs' own sample clip of the voice; the file keeps its .mp3 name so Marvin types it as audio
            clip = ctx.work / f"{v['voice_id']}.mp3"
            req = urllib.request.Request(v["preview_url"], headers={"User-Agent": marvin_api.USER_AGENT})
            try:
                clip.write_bytes(urllib.request.urlopen(req, timeout=60).read())  # noqa: S310 — an https address ElevenLabs gave us
            except OSError as e:  # a clip ElevenLabs no longer serves (404), or one too slow: the voice is still worth having, and one dead clip must not stop the rest
                no_preview.append(f"{v.get('name') or slug} ({getattr(e, 'code', None) or type(e).__name__})")
                clip = None
        if clip is not None:
            asset = marvin_api.upload_asset(ctx.creds, clip, slug=f"{slug}-clip", name=f"{voices.short_name(v.get('name') or '')} (voice preview)", mime="audio/mpeg", description=f"ElevenLabs' preview clip of the voice {v.get('name')}.", metadata={"kind": "voice-preview", "voice": slug, "elevenlabs_voice_id": v["voice_id"]})
            data["preview"] = asset["id"]
        body = {"entryTypeId": type_id, "title": v.get("name") or slug, "slug": slug, "status": "draft", "summary": voices.summary_for(v.get("labels")), "dataJson": {k: x for k, x in data.items() if x}, "metadataJson": kept}
        entry = json.loads(marvin_api.request(ctx.creds, "/api/platform/entries", method="POST", data=json.dumps(body).encode(), content_type="application/json"))
        for name in voices.tags_for(v.get("labels")):
            if name not in tag_ids:
                tag_ids[name] = _tag_id(ctx.creds, name)
            _attach_tag(ctx.creds, tag_ids[name], entry["id"])
        made.append(v.get("name") or slug)
    note = f"{len(made)} new voice(s): {', '.join(made)}." if made else "No new voices: everything on the key is already in Marvin."
    result = {"listed": len(listed), "created": made, "already": len(listed) - len(made)}
    if no_preview:  # said in the result and the log, so a voice with nothing to hear is explained
        result["no_preview"] = no_preview
        note += f" No preview clip for {len(no_preview)}: {', '.join(no_preview)} (ElevenLabs did not serve it); {'that voice was' if len(no_preview) == 1 else 'those voices were'} made without one."
    return {"result": result, "log": f"{len(listed)} voices on the key. {note}"}


def _all(creds, spec: dict, page: int = 200) -> list[dict]:
    """Every record matching a spec. Marvin answers a page at a time (and caps how many), so ask page after page until one comes back empty:
    a long script has more lines than any one answer holds, and a list that stops short would make the importer make the rest twice."""
    out: list[dict] = []
    for n in range(0, 5000):
        body = json.dumps({"spec": spec, "limit": page, "offset": n * page}).encode()
        rows = json.loads(marvin_api.request(creds, "/api/platform/entries/query", method="POST", data=body, content_type="application/json")).get("entries", [])
        if not rows:
            break
        out += rows
    return out


def parse_part(text) -> "set[int] | None":
    """`all` or empty -> None (every chapter); `3` -> {3}; `2-4` -> {2, 3, 4}; `1,3,5-6` -> a mix."""
    t = str(text or "").strip().lower()
    if t in ("", "all"):
        return None
    out: set[int] = set()
    for piece in t.split(","):
        lo, _, hi = piece.strip().partition("-")
        try:
            a, b = int(lo), int(hi or lo)
        except ValueError:
            raise JobError(f"part “{text}” is not a chapter number, a range like 2-4, or a list like 1,3,5") from None
        if b < a or a < 1:
            raise JobError(f"part “{text}” is not a chapter number, a range like 2-4, or a list like 1,3,5")
        out |= set(range(a, b + 1))
    return out


def _chapter_of(story: str, slug: str) -> "int | None":
    """The chapter a record belongs to, from its slug: `<story>-beat-3012` and `<story>-line-3012-1` are chapter 3, `<story>-chapter-03` is 3."""
    rest = slug[len(story) + 1 :] if slug.startswith(story + "-") else slug
    m = re.match(r"(?:beat|line)-(\d+)", rest)
    if m:
        return int(m.group(1)) // 1000
    m = re.match(r"chapter-(\d+)", rest)
    return int(m.group(1)) if m else None


def _story_records(creds, story: str) -> tuple[list[dict], list[dict], list[dict]]:
    """The story's chapters, beats and spoken lines as Marvin holds them now."""
    ask = lambda kind: _all(creds, {"entry_type": kind, "data": {"story": story}})  # noqa: E731
    return ask("chapter"), ask("beat"), ask("speech-line")


def _yes(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "y")


MAX_FOUNTAIN_BYTES = 20_000_000


def _fountain_text(ctx: Context, story: str, story_data: dict) -> tuple[str, str]:
    """The story's Fountain and where it came from: its `fountain` text, else the file in `fountain_file` (any size a file can be uploaded at). Both a text and a file is a mistake to say, not to guess at."""
    text, asset = str(story_data.get("fountain") or ""), str(story_data.get("fountain_file") or "").strip()
    if text.strip() and asset:
        raise JobError(f"{story} has Fountain text and an uploaded Fountain file: the text is the one to edit, so empty it to read the file, or remove the file to read the text")
    if text.strip():
        return text, f"{story}'s Fountain field"
    if asset:
        file = ctx.work / "fountain.txt"
        marvin_api.download_asset(ctx.creds, asset, file)
        if file.stat().st_size > MAX_FOUNTAIN_BYTES:
            raise JobError(f"the uploaded Fountain file is {file.stat().st_size // 1_000_000} MB: that is not a screenplay (20 MB at most)")
        return file.read_text(encoding="utf-8", errors="replace"), f"{story}'s uploaded Fountain file"
    raise JobError(f"nothing to read: {story} has no Fountain. Write or paste it in the story's Fountain field, or upload a .fountain file")


def _cast_for(story: str, beat: dict, characters: list[dict], people: dict, data: dict) -> dict:
    """What a beat is missing of its cast: the Characters in its picture (who speaks in it, who its action names), and the master pictures they go by.
    A beat that has a cast is left as it is, apart from the masters when it has no reference pictures yet; one that has reference pictures keeps them
    (a picture of the place, say) and gains the masters after them. A Character with no master yet adds only to the cast, and a later import fills the rest."""
    slugs = [str((people.get(h) or {}).get("slug") or f"{story}-{h}") for h in fountain.cast_of(beat, characters)]
    have_cast = [s.strip() for s in str(data.get("cast") or "").split(",") if s.strip()]
    out: dict = {}
    if slugs and not have_cast:
        out["cast"] = ",".join(slugs)
    present = have_cast or slugs
    held = _asset_refs(data.get("references"))  # a picker's list of assets, or the comma text an older beat holds
    if not have_cast or not held:
        by_slug = {str(e.get("slug")): e for e in people.values()}
        masters = [str((by_slug[s].get("dataJson") or {}).get("master") or "").strip() for s in present if s in by_slug]
        more = [m for m in masters if m and m not in held]
        if more:
            out["references"] = held + more  # a list: the field is an asset picker, so the masters show there beside any picture the person added
    return out


def _asset_refs(value: object) -> list[str]:
    """The assets in a reference field: its list, or an older beat's comma text, without blanks."""
    items = value if isinstance(value, list) else str(value or "").split(",")
    return [str(x).strip() for x in items if str(x).strip()]


MAX_BEFORE_CHARS = 200_000  # a revision keeps the text it replaced up to this size (a long script is kept in its file)


def _setting_from(fplan) -> str:
    """Where a story is set, when its title page does not say: the first sentence of the first chapter's synopsis (`= The ship strikes the reef.`), else its first place with the
    time of day. Short and plain: the picture workflows read it as the story's setting, and it is the person's to rewrite."""
    first = next((c.summary for c in fplan.chapters if c.summary), "")
    if first:
        return re.split(r"(?<=[.!?])\s+", first.strip())[0]
    place = next(iter(fplan.places.values()), None)
    if not place:
        return ""
    where = " and ".join(place["kinds"])
    return f"{place['name']}" + (f" ({where})" if where else "") + (f", {', '.join(place['times'])}" if place["times"] else "")


def _story_drawn(fplan) -> bool:
    """Whether the screenplay has a beat the AI will draw (`ready.is_drawn`, as the readiness check judges it): not a plain card, a Screen or Clip, a terminal beat.
    The whole script is read, not the chapters being brought in, so a piece of it gives the answer the whole does."""
    for _chapter, _number, beat in fplan.rows():
        text = str(beat.get("fountain") or "")
        data = {"fountain": text, **({"shows": cards.PLAIN_CARD} if beat.get("card") else {})}
        data.update(video_notes.to_fill(data, text))  # a Screen or Clip note names what the beat shows
        if ready.is_drawn(data):
            return True
    return False


def _story_gaps(story_data: dict, drawn: bool = True) -> list[str]:
    """What a story still lacks that the picture workflows read, in words a person can act on. A world, a setting and a premise exist to feed the AI's picture
    prompts, so a film with no beat to draw (screenshots, clips, terminal clips, cards) lacks none of them (`drawn` False)."""
    asked = (("world", "no World: choose one, its rules and style decide how every picture looks"), ("setting", "no Setting: say where and when it happens (a `Setting:` line on the title page, or the Setting field)"),
             ("premise", "no Premise: one or two sentences saying what the story is about (a `Premise:` line on the title page, or the Premise field)"))
    return [why for key, why in asked if drawn and not str(story_data.get(key) or "").strip()]


def _character_slug(story: str, speaker: str, people: dict) -> str:
    """The Character a speaker is: the story's cast-member whose `speaker` is this handle, else the slug the import gives a Character it makes."""
    found = people.get(str(speaker).lower())
    return str(found["slug"]) if found and found.get("slug") else f"{story}-{str(speaker).lower()}"


def _people_fill(ctx: Context, story: str, fplan) -> list[tuple[dict, dict]]:
    """Characters made before they had Age, Sex and Age state as fields, given what the screenplay says of them. Only a field that is empty is
    filled (never one a person set), and only when the screenplay says it (a sex only when the pronouns or a word like boy or woman do)."""
    said = {c["handle"].lower(): c for c in fplan.characters}
    out: list[tuple[dict, dict]] = []
    for rec in _all(ctx.creds, {"entry_type": "cast-member", "data": {"story": story}}):
        data = rec.get("dataJson") or {}
        found = said.get(str(data.get("speaker") or "").lower())
        if not found:
            continue
        wanted = {"age": found["age"], "sex": found["sex"], "age_state": fountain.age_state(found["age"])}
        missing = {k: v for k, v in wanted.items() if v and not str(data.get(k) or "").strip()}
        if missing:
            out.append((rec, missing))
    return out


def scene_number(fplan, slug_key: str) -> str:
    """A scene's number: where its place first appears in the script (1, 2, 3...; a place seen again keeps its number), so the story lists its scenes
    in the order they play. Empty for a place the script does not name."""
    order = list(fplan.places)
    return str(order.index(slug_key) + 1) if slug_key in order else ""


def _scenes_fill(ctx: Context, story: str, fplan) -> list[tuple[dict, dict]]:
    """Scenes the story has whose place, light, set dressing or continuity is empty, given what a `[[Scene …]]` note naming them says (a complete
    script brought in again), and those with no number yet (see `scene_number`). Only an empty field is filled, never one a person set."""
    said = fountain.scenes_said(fplan)
    out: list[tuple[dict, dict]] = []
    for rec in _all(ctx.creds, {"entry_type": "scene", "data": {"story": story}}):
        key = str(rec.get("slug") or "").removeprefix(f"{story}-")
        fields = {**said.get(key, {}), **({"number": number} if (number := scene_number(fplan, key)) else {})}
        data = rec.get("dataJson") or {}
        missing = {k: v for k, v in fields.items() if not str(data.get(k) or "").strip()}
        if missing:
            out.append((rec, missing))
    return out


def _made_for_a_beat(story: str, slug: str) -> bool:
    """A Sound the import made for one beat's own words (`story-sound-1002-1`), as against a bed, a score or one that was uploaded."""
    return bool(re.fullmatch(rf"{re.escape(story)}-sound-\d+[a-z]*-\d+", slug))


def _characters_of(fplan, parts: "set[int] | None", have: "set[str]") -> list[dict]:
    """The screenplay's characters an import of `parts` deals with: every one for the whole script; for some chapters, those who speak in them and
    those the story already has. Handles and descriptions are the whole script's (`fountain.characters`), so a chapter brought in later gives a
    speaker the handle a whole import would have, and a beat is cast only with Characters that exist or are made now."""
    if parts is None:
        return fplan.characters
    spoke = {str(ln.get("speaker") or "").lower() for ch in fplan.chapters if ch.number in parts for b in ch.beats for ln in b.get("lines") or []}
    return [c for c in fplan.characters if str(c["handle"]).lower() in spoke | have]


def _implied(ctx: Context, story: str, story_row: dict, fplan, plan: dict, link: list, characters: list[dict], fresh: bool = False) -> list[tuple[str, tuple[str, str, dict]]]:
    """The characters and scenes a screenplay implies: a Character for each speaker in `characters` (see `_characters_of`), with what the screenplay
    says of them (name, age, sex, the sentences that introduce them), and a Scene for each place its headings name (inside or outside, the time of
    day), which the new beats are put in. One that exists is left as it is. Nothing is cast, dressed or lit: what the writer did not say is left empty."""
    out: list[tuple[str, tuple[str, str, dict]]] = []
    have_chars = {str((e.get("dataJson") or {}).get("speaker") or "").lower() for e in _all(ctx.creds, {"entry_type": "cast-member", "data": {"story": story}})}
    voices: dict[str, list[str]] = {}  # a voice answers to its slug and to its speaker handle: HAL (V.O.) in the script is the voice `hal`, as in the video pipeline
    for e in _all(ctx.creds, {"entry_type": "voice"}):
        for key in {str(e.get("slug") or "").lower(), str((e.get("dataJson") or {}).get("speaker") or "").lower()} - {""}:
            voices.setdefault(key, []).append(e["slug"])
    for c in characters:
        speaker = c["handle"].lower()
        if speaker in have_chars:
            continue
        who = {"female": "Woman", "male": "Man"}.get(c["sex"], "")
        role = ", ".join(x for x in (who, c["age"]) if x)
        role = f"{role}. {c['description']}" if role and c["description"] else (c["description"] or role)
        cast_id = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’]", "", c["name"].lower())).strip("-") or speaker  # an apostrophe is dropped, as in a handle: a-girls-voice
        said = {"age": c["age"], "sex": c["sex"], "age_state": fountain.age_state(c["age"])}  # what the screenplay says of them, as fields (the empty ones left out)
        data = {"cast_id": cast_id, "role": role, "speaker": speaker, "story": story, "presence": "voice only" if re.search(r"narrat|announcer|^voice$", c["cue"], re.I) else "on screen", "status": "draft"}
        match = voices.get(speaker) or []
        if len(match) == 1:  # one voice with that name: the character speaks in it (two with the same name: not guessed)
            data["voice"] = match[0]
        out.append(("cast-member", (f"{story}-{speaker}", c["name"], {**data, **{k: v for k, v in said.items() if v}})))
    want = {b[2]["scene"] for b in plan["beats"] if b[2].get("scene")} | {add["scene"] for _r, add in link if add.get("scene")}
    have_scenes = {e["slug"] for e in _all(ctx.creds, {"entry_type": "scene", "data": {"story": story}})}
    have_sounds = {e["slug"] for e in _all(ctx.creds, {"entry_type": "sound", "data": {"story": story}}) if not (fresh and _made_for_a_beat(story, e["slug"]))}
    new_numbers = {str(b[2].get("number")) for b in plan["beats"]} | {str((r.get("dataJson") or {}).get("number")) for r, add in link if add.get("sounds") or add.get("cues")}
    for _chapter, number, beat in fplan.rows():  # a Sound to click, upload to or generate for each sound the beat's words call for
        if number not in new_numbers:
            continue
        for i, cue in enumerate(beat.get("sounds") or [], 1):
            slug = f"{story}-sound-{number}-{i}"
            if slug not in have_sounds:
                out.append(("sound", (slug, cue["title"], {"story": story, "kind": cue["kind"], "prompt": cue["prompt"], "source": "generated", "status": "draft"})))  # (a `vol` option is the use's, on the placement: the Sound keeps its own level)
    score = f"{story}-score"
    if not str((story_row.get("dataJson") or {}).get("music") or "").strip() and score not in have_sounds:  # a placeholder for the music under the film: delete it if there is no score
        said = " ".join(c.summary for c in fplan.chapters if c.summary)
        out.append(("sound", (score, f"{story_row.get('title') or story} score", {"story": story, "kind": "music", "prompt": f"Background music for the film “{story_row.get('title') or story}”." + (f" What happens: {said}" if said else ""), "source": "generated", "loop": True, "status": "draft"})))
    said = fountain.scenes_said(fplan)  # what a complete script's `[[Scene …]]` note says of each place (v204)
    for slug_key, place in fplan.places.items():
        slug = f"{story}-{slug_key}"
        if slug not in want or slug in have_scenes:
            continue
        kind = fountain.kind_of_places(place["kinds"])  # INT. / EXT. kept as a field of its own, not as words in the place
        data = {"story": story, "number": scene_number(fplan, slug_key), "place": place["name"], "inside_outside": kind, "look": ", ".join(place["times"]), "status": "draft"}
        for key, value in said.get(slug_key, {}).items():  # the scene as the records had it, in place of what the heading alone would give
            if value.rstrip(".") != str(data.get(key) or ""):
                data[key] = value
        if kind == "interior":  # heard from inside: its own bed and the story's run on muffled, until someone unticks them
            data["ambience_muffled"] = True
            data["story_ambience_muffled"] = True
        bed = fplan.ambience.get(slug_key)
        if bed:  # the bed under the place: a Sound of its own, made once and named by the scene
            bed_slug = f"{story}-ambience-{slug_key}"
            data["ambience"] = bed_slug
            if bed_slug not in have_sounds:
                out.append(("sound", (bed_slug, bed["title"], {"story": story, "kind": "ambience", "prompt": bed["prompt"], "source": "generated", "loop": True, "status": "draft"})))
        out.append(("scene", (slug, place["name"], {k: v for k, v in data.items() if v not in ("", None)})))
    return out


def _made_from_the_text(ctx: Context, story: str) -> dict[str, list[dict]]:
    """Everything the current Fountain made for a story, by kind: its chapters, beats, spoken lines, the takes of those lines and the sounds made for single beats.
    Characters, scenes, ambience beds, the score and anything uploaded are not in it: they are the story's own, whatever the text says."""
    own = {"chapter": [], "beat": [], "speech-line": [], "take": [], "sound": []}
    for kind in ("chapter", "beat", "speech-line", "sound"):
        own[kind] = [e for e in _all(ctx.creds, {"entry_type": kind, "data": {"story": story}}) if kind != "sound" or _made_for_a_beat(story, e["slug"])]
    own["take"] = [e for e in _all(ctx.creds, {"entry_type": "take", "data": {"story": story}}) if str(e.get("slug") or "").startswith(f"{story}-line-")]
    return own


def _replace_note(made: dict[str, list[dict]]) -> str:
    counts = {k: len(v) for k, v in made.items()}
    return (
        f"REPLACE: applying this moves everything made from the current text to the Trash, where it can be restored ({counts['beat']} beats, {counts['speech-line']} lines, "
        f"{counts['take']} takes, {counts['sound']} sounds made for single beats and {counts['chapter']} chapters), and brings the revision in afresh, numbered from 1001. "
        "Characters, scenes, ambience beds, the score, masters and voices stay."
    )


def _retire(ctx: Context, made: dict[str, list[dict]], tag: str) -> int:
    """Move each record to the Trash under a slug of its own (`-before-rev2`): a trashed record still holds its slug, and the new beats need the same slugs."""
    done = 0
    for kind in ("take", "speech-line", "beat", "sound", "chapter"):
        for rec in made[kind]:
            body = json.dumps({"title": rec.get("title"), "slug": f"{rec['slug']}-{tag}", "dataJson": rec.get("dataJson") or {}}).encode()
            marvin_api.request(ctx.creds, f"/api/platform/entries/{rec['id']}", method="PATCH", data=body, content_type="application/json")
            marvin_api.request(ctx.creds, f"/api/platform/entries/{rec['id']}", method="DELETE")
            done += 1
    return done


def _revision_text(ctx: Context, slug: str, row: dict) -> str:
    """The Fountain a revision record holds: its `proposed` text, else the file in its `file` field (up to the same 20 MB a story's file may be)."""
    d = row.get("dataJson") or {}
    text, asset = str(d.get("proposed") or ""), str(d.get("file") or "").strip()
    if text.strip() and asset:
        raise JobError(f"the revision {slug} has both text and a file: keep one")
    if text.strip():
        return text
    if asset:
        file = ctx.work / "revision.txt"
        marvin_api.download_asset(ctx.creds, asset, file)
        if file.stat().st_size > MAX_FOUNTAIN_BYTES:
            raise JobError(f"the revision's file is {file.stat().st_size // 1_000_000} MB: that is not a screenplay (20 MB at most)")
        return file.read_text(encoding="utf-8", errors="replace")
    raise JobError(f"the revision {slug} holds no Fountain: paste it in Proposed Fountain or upload a file")


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _story_text_now(ctx: Context, story: str, story_data: dict) -> str:
    """The Fountain the story holds now ("" when it has none yet): what a revision is compared with, and what it must still match when it is applied."""
    try:
        return _fountain_text(ctx, story, story_data)[0]
    except JobError:
        return ""


def _revision_of(ctx: Context, job: dict) -> tuple[str, dict, str, dict]:
    slug = str((job.get("args") or {}).get("revision") or "").strip()
    rows = marvin_api.query(ctx.creds, {"entries": slug}, limit=1) if slug else []
    if not rows:
        raise JobError(f"no revision “{slug}” in this workspace")
    story = str((rows[0].get("dataJson") or {}).get("story") or "").strip()
    story_rows = marvin_api.query(ctx.creds, {"entries": story}, limit=1) if story else []
    if not story_rows:
        raise JobError(f"the revision {slug} names no story that exists (its Story field says “{story}”)")
    return slug, rows[0], story, story_rows[0]


ACTIVE = ("queued", "claimed", "running")  # a job record's status while it is still to do
LEFT_BEHIND = timedelta(hours=3)  # a record still "running" after this long without a word was left by a worker that stopped: it holds nothing up


def _at(value) -> "datetime | None":
    try:
        when = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _utc(when: "datetime | None") -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if when else "an unknown time"


def _working_on(ctx: Context, job: dict, story: str) -> "dict | None":
    """The job of this one's kind that was already working on the story when this one was asked for, or None.

    A second press of the same button for the same story makes a second job. One runner takes one job at a time, so that job waits until the
    first is done and then runs: by then the first is finished, so the test is whether it was still to do (queued, claimed or running) when
    this one was asked for: asked for earlier, and either not finished yet or finished (its record last written) after this one was made.
    A job asked for later waits for this one, not the other way round; one that failed is no reason not to try; one that was itself skipped
    did nothing, so the one that did the work is named; and a record a stopped worker left "running" for hours holds nothing up. A job with
    no record of its own (run by hand) is not guarded."""
    own = marvin_api.query(ctx.creds, {"entries": job.get("job")}, limit=1) if job.get("job") else []
    if not own:
        return None
    me, now = own[0], datetime.now(timezone.utc)
    kind, asked = (me.get("dataJson") or {}).get("kind"), _at(me.get("createdAt"))
    if not kind or asked is None:
        return None
    rows = marvin_api.query(ctx.creds, {"entry_type": "job", "data": {"kind": kind}, "sort": {"by": "created_at", "direction": "desc"}}, limit=100)
    for row in rows:  # newest first: the nearest one before this one
        d = row.get("dataJson") or {}
        made, touched = _at(row.get("createdAt")), _at(row.get("updateAt") or row.get("updatedAt"))
        if row.get("slug") == me.get("slug") or str((d.get("args") or {}).get("story") or "").strip() != story or made is None or made >= asked:
            continue
        if (d.get("result") or {}).get("skipped"):
            continue
        if d.get("status") in ACTIVE and not (touched and now - touched > LEFT_BEHIND):
            return row
        if d.get("status") == "done" and touched and touched > asked:
            return row
    return None


def _skip_if_busy(ctx: Context, job: dict, story: str) -> "dict | None":
    """A job's whole outcome when another of its kind already had the story (see `_working_on`): it does nothing, writes nothing, and says
    which job had it and since when. None when this one should run."""
    other = _working_on(ctx, job, story)
    if other is None:
        return None
    d = other.get("dataJson") or {}
    started, asked = _at(d.get("claimed_at")), _at(other.get("createdAt"))
    ended = _at(other.get("updateAt") or other.get("updatedAt"))
    since = f"started {_utc(started)}" if started else f"asked for {_utc(asked)}"
    now = {"queued": "waiting for a worker", "claimed": "starting", "running": "still running"}.get(str(d.get("status")), f"done {_utc(ended)[11:] if ended and started and ended.date() == started.date() else _utc(ended)}")
    said = f"Skipped: {other.get('slug')} already had {story} ({since}, {now}); nothing was done."  # the Workers page shows a log's first 120 characters
    title = str(other.get("title") or "").strip()
    more = (
        f"That job{f' ({title})' if title else ''} was asked for before this one and was still working on {story} when this one was asked for. "
        "What it found or made is on that job and on the story. To run this again, wait until that job is done, then press the button again."
    )
    return {"result": {"skipped": True, "story": story, "already": other.get("slug"), "already_since": _utc(started or asked), "summary": said}, "log": f"{said}\n{more}"}


def _says_why_it_failed(handler):
    """A job kind whose failure leaves its reason in one line on the record's `result.summary` ("Failed: …"), where a page can show it: the
    worker writes only the log of a job that fails. It is written to the job's record before the failure is passed on, which keeps it (the
    worker merges what it writes); a record that cannot be written to (a job run by hand, Marvin out of reach) changes nothing."""

    @functools.wraps(handler)
    def run(job: dict, ctx: Context) -> dict:
        try:
            return handler(job, ctx)
        except Exception as e:
            first = next((ln.strip() for ln in str(e).splitlines() if ln.strip()), "") if isinstance(e, JobError) else f"{type(e).__name__}: {e}".splitlines()[0]
            if job.get("job"):
                try:
                    said = first[:-1] + "." if first.endswith(":") else first
                    marvin_api.update_entry(ctx.creds, job["job"], {"result": {"summary": "Failed: " + (said if len(said) <= 240 else said[:239] + "…")}})
                except Exception:  # noqa: BLE001, S110 — the failure itself is what the record must say; the worker writes it next
                    pass
            raise

    return run


def _save_story(ctx: Context, story_row: dict, put: dict, fill: "dict | None" = None, log_line: str = "", title: str = "") -> None:
    """Write a job's own fields to its story, onto the story as it is now and not as it was when the job began: a long job (an import of a
    feature takes minutes) would otherwise put back everything a person changed meanwhile. `put` is written as it is; `fill` only where the
    story is still empty (a field a person filled in meanwhile is theirs); `log_line` is added to the story's `sheet_log`; `title` becomes the
    story's title only while that is still empty or a placeholder (see `fountain.title_from_page`)."""
    rows = marvin_api.query(ctx.creds, {"entries": story_row.get("id") or story_row.get("slug")}, limit=1)
    row = rows[0] if rows else story_row
    if title and fountain.title_from_page(row.get("title"), str(row.get("slug") or ""), {"title": title}) == title:
        row = {**row, "title": title}
    data = dict(row.get("dataJson") or {})
    data.update({k: v for k, v in (fill or {}).items() if not str(data.get(k) or "").strip()})
    data.update(put)
    if log_line:
        data["sheet_log"] = (str(data.get("sheet_log") or "").rstrip() + "\n" + log_line).strip()
    _patch_entry(ctx, row, data)


def _patch_entry(ctx: Context, row: dict, data: dict) -> None:
    body = json.dumps({"title": row.get("title"), "slug": row.get("slug"), "dataJson": data}).encode()
    marvin_api.request(ctx.creds, f"/api/platform/entries/{row['id']}", method="PATCH", data=body, content_type="application/json")


BEAT_DETAILS_BATCH = 10  # beats in one question to the AI
BEAT_DETAILS_LIMIT = 40  # beats in one run


def _beat_details_message(story_row: dict, characters: list[dict], batch: list[dict], lines_of: dict[str, list[str]], scenes: dict[str, str]) -> str:
    """The question: for each beat, what the people are doing and the one thing the picture is about, as a JSON list."""
    data = story_row.get("dataJson") or {}
    people = "\n".join(
        f"- {c.get('title')}: {', '.join(x for x in (str(c.get('role') or '').strip(), 'wears ' + str(c['costume']).strip() if c.get('costume') else '', 'carries ' + str(c['props']).strip() if c.get('props') else '') if x)}"
        for c in characters
        if str(c.get("presence") or "") != "voice only"
    )
    cast_names = {str(c.get("slug")): str(c.get("title")) for c in characters}
    beats = []
    for b in batch:
        who = ", ".join(cast_names.get(s.strip(), s.strip()) for s in str(b.get("cast") or "").split(",") if s.strip()) or "nobody named"
        said = "\n    ".join(lines_of.get(str(b.get("slug")), []))
        beats.append(f"BEAT {b.get('number')}\n  place: {scenes.get(str(b.get('scene')), '')}\n  people in it: {who}\n  what happens: {str(b.get('picture') or '').strip()}" + (f"\n  spoken:\n    {said}" if said else ""))
    return (
        "You write two short fields for each beat (one still picture) of a narrated, illustrated story. An image model reads them with the beat's own words.\n\n"
        f"STORY: {story_row.get('title')}. Setting: {data.get('setting') or ''} Premise: {data.get('premise') or ''}\n\nCHARACTERS\n{people or '(none)'}\n\n"
        + "\n\n".join(beats)
        + "\n\nFor each beat write:\n"
        "- expression: what the people in the frame are doing and how they look (pose, face, body), in one or two plain sentences, from the beat's words. Say nothing of the place, weather, light or clothes (other fields hold those), add nobody who is not in the beat, and keep left and right as written. When nobody is in the frame (a view of a place or an object), expression is an empty string, never a sentence saying no one is visible.\n"
        "- focus: the one object the picture is about, in a few words (a logbook, a compass, a coin); an empty string when nothing in particular.\n"
        "Use only what the beat says or clearly implies. Answer with ONLY a JSON list, one object per beat, no code fence and no other text: "
        '[{"number": "1001", "expression": "...", "focus": "..."}]'
    )


def _parse_beat_details(answer: str) -> dict[str, dict]:
    """{beat number: {expression, focus}} from the AI's answer; anything that is not a list of such objects gives nothing."""
    text = str(answer or "")
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return {}
    try:
        items = json.loads(text[start : end + 1])
    except ValueError:
        return {}
    out: dict[str, dict] = {}
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and str(item.get("number") or "").strip():
            out[str(item["number"]).strip()] = {"expression": str(item.get("expression") or "").strip()[:400], "focus": str(item.get("focus") or "").strip()[:120]}
    return out


def _ask(ctx: Context, message: str, agent: str = "chat") -> str:
    """One question to a plain-completion agent of this workspace; its answer."""
    body = json.dumps({"message": message, "register": "professional"}).encode()
    reply = json.loads(marvin_api.request(ctx.creds, f"/api/ai/agents/{agent}/run", method="POST", data=body, content_type="application/json"))
    return str(reply.get("answer") or reply.get("response") or reply.get("message") or reply.get("content") or "")


@job_kind(
    "write-beat-details",
    description="Propose what the people are doing (expression) and the one thing the picture is about (focus) for the beats of a story that lack them, from each beat's words, with the workspace AI (a plain completion, ten beats to a question). Only an empty field is filled, never one a person wrote; a person edits the result. dry_run shows what would be written. It spends no image or voice credit",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"},
        "limit": {"type": "string", "required": False, "description": f"most beats to write in one run (default {BEAT_DETAILS_LIMIT})"},
        "dry_run": {"type": "string", "required": False, "description": "yes: write nothing, say what would be written"},
        "agent": {"type": "string", "required": False, "description": "a plain-completion agent of the workspace to ask (default chat)"},
    },
    produces=[],
)
def write_beat_details(job: dict, ctx: Context) -> dict:
    story, args = story_of(job), job.get("args") or {}
    rows = marvin_api.query(ctx.creds, {"entries": story}, limit=1)
    if not rows:
        raise JobError(f"no story “{story}” in this workspace")
    story_row = {**rows[0], "title": rows[0].get("title")}
    dry = _yes(args.get("dry_run"))
    try:
        limit = max(1, int(args.get("limit") or BEAT_DETAILS_LIMIT))
    except ValueError:
        raise JobError("limit is a whole number of beats, like 20") from None
    rec = lambda e: {**(e.get("dataJson") or {}), "slug": e.get("slug"), "title": e.get("title"), "_row": e}  # noqa: E731
    beats = sorted((rec(e) for e in _all(ctx.creds, {"entry_type": "beat", "data": {"story": story}})), key=lambda b: numbering.order_key(b.get("number")))
    waiting = [b for b in beats if str(b.get("picture") or "").strip() and not cards.is_plain(b) and not video_notes.is_captured(b) and not (str(b.get("expression") or "").strip() and str(b.get("focus") or "").strip())]  # a plain card has no picture to describe
    if not waiting:
        return {"result": {"story": story, "written": 0}, "log": "Every beat that says what happens already has its expression and focus. Nothing to write."}
    todo = waiting[:limit]
    characters = [rec(e) for e in _all(ctx.creds, {"entry_type": "cast-member", "data": {"story": story}})]
    scenes = {str(e.get("slug")): str((e.get("dataJson") or {}).get("place") or "") for e in _all(ctx.creds, {"entry_type": "scene", "data": {"story": story}})}
    lines_of: dict[str, list[str]] = {}
    for e in _all(ctx.creds, {"entry_type": "speech-line", "data": {"story": story}}):
        d = e.get("dataJson") or {}
        lines_of.setdefault(str(d.get("beat")), []).append(f"{str(d.get('speaker') or '').upper()}: {str(d.get('text') or '').strip()}")
    agent = str(args.get("agent") or "chat").strip() or "chat"
    written, skipped, shown = 0, [], []
    for at in range(0, len(todo), BEAT_DETAILS_BATCH):
        batch = todo[at : at + BEAT_DETAILS_BATCH]
        answer = _parse_beat_details(_ask(ctx, _beat_details_message(story_row, characters, batch, lines_of, scenes), agent))
        for b in batch:
            found = answer.get(str(b.get("number")))
            if not found:
                skipped.append(str(b.get("number")))
                continue
            new = {k: v for k, v in found.items() if v and not str(b.get(k) or "").strip()}  # only an empty field is filled
            if not new:
                continue
            shown.append(f"{b.get('number')}: {new.get('expression', '')}" + (f" [focus: {new['focus']}]" if new.get("focus") else ""))
            if not dry:
                row = b["_row"]
                _patch_entry(ctx, row, {**(row.get("dataJson") or {}), **new})
            written += 1
    left = len(waiting) - len(todo)
    log = f"{'Would write' if dry else 'Wrote'} expression and focus for {written} beat{'s' if written != 1 else ''} of “{story_row.get('title')}”" + (" (nothing was changed)" if dry else "") + ". They are proposals: read them and edit what is off."
    if skipped:
        log += f" The AI gave nothing usable for {len(skipped)} (beats {', '.join(skipped[:8])}): run it again."
    if left:
        log += f" {left} more beat{'s' if left != 1 else ''} wait: run it again."
    return {"result": {"story": story, "written": written, "skipped": skipped, "left": left}, "log": log + "\n\n" + "\n".join(shown)}


def _plan_of(args: dict) -> dict | None:
    """The plan the run was given (a workflow looked it up), or None when it was not asked: the check then says nothing about the plan."""
    given = args.get("plan_characters_left")
    left = "" if given is None else str(given).strip()  # 0 is an answer (nothing left), not "not given"
    tier = str(args.get("plan_tier") or "").strip()
    if not left and not tier:
        return None
    return {"tier": tier, "characters_left": left, "resets_at": str(args.get("plan_resets_at") or "").strip()}


@job_kind(
    "check-ready",
    description="Say whether a story is ready to have pictures and voices made, and change nothing but the story's Readiness note: what stops a picture or a recording (no voice, an ElevenLabs voice with no id, a local voice that is not ready; and, only when a beat is one the AI will draw, no World, Setting or Premise and no actor) and what is worth a look (no costume, no set dressing, sounds with no length: asked only of the beats the AI will draw, not of screens, clips and terminal beats; a film of screenshots, clips and voices is asked for none of the picture ones). It makes no picture, calls no AI and spends nothing",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"},
        "plan_tier": {"type": "string", "required": False, "description": "the ElevenLabs plan (from its free usage lookup): with plan_characters_left, the check says whether the lines still to record fit"},
        "plan_characters_left": {"type": "number", "required": False, "description": "characters left on the plan this period (a number, 0 included)"},
        "plan_resets_at": {"type": "string", "required": False, "description": "when the plan's allowance resets"},
    },
    produces=[],
)
def check_ready(job: dict, ctx: Context) -> dict:
    story = story_of(job)
    rows = marvin_api.query(ctx.creds, {"entries": story}, limit=1)
    if not rows:
        raise JobError(f"no story “{story}” in this workspace")
    story_row = rows[0]
    row = lambda e: {**(e.get("dataJson") or {}), "slug": e.get("slug"), "title": e.get("title")}  # noqa: E731
    of_story = lambda kind: [row(e) for e in _all(ctx.creds, {"entry_type": kind, "data": {"story": story}})]  # noqa: E731
    everywhere = lambda kind: {str(e.get("slug")): row(e) for e in _all(ctx.creds, {"entry_type": kind})}  # noqa: E731
    the_voices = {str(e.get("slug")): {**row(e), **voices.engine_info(e), "engine": voices.engine_of(e.get("dataJson") or {})} for e in _all(ctx.creds, {"entry_type": "voice"})}  # the id and kind its engine keeps are in the voice's metadata: the check reads them as `voice_id` and `category`
    characters, beats, lines = of_story("cast-member"), of_story("beat"), of_story("speech-line")
    scenes, sounds = of_story("scene"), of_story("sound")
    found = ready.check(
        row(story_row), worlds=set(everywhere("world")), characters=characters, actors=everywhere("actor"), voices=the_voices,
        beats=beats, lines=lines, scenes=scenes, sounds=sounds, plan=_plan_of(job.get("args") or {}),
    )
    held: dict[str, list[dict]] = {}
    for ln in speech_lines.of_story(_all(ctx.creds, {"entry_type": "speech-line", "data": {"story": story}}), story):
        held.setdefault(str((ln.get("dataJson") or {}).get("beat")), []).append(ln)
    found += [("look", "Timing", said) for said in capture.planned_report(beats, held, story_row.get("dataJson") or {}) if not said.endswith("on time")]  # a beat that falls away from its At note (v242)
    counts = {"Characters": len(characters), "beats": len(beats), "lines": len(lines), "scenes": len(scenes), "sounds": len(sounds)}
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    text, fixes, looks = ready.report(found, counts, when)
    data = dict(story_row.get("dataJson") or {})
    data["readiness"] = text
    _patch_entry(ctx, story_row, data)
    return {"result": {"story": story, "fix": fixes, "look": looks}, "log": text}


MAX_OUTPUT_BYTES = 1024 * 1024  # what the terminal worker takes of one captured output or slide


def _text_asset(ctx: Context, asset: str, name: str) -> "tuple[str | None, str]":
    """(the text of a library asset, why not): a console output or a slide, read to be checked before it is attached. A file over the terminal worker's
    1 MB, one that cannot be read or one that is not text gives (None, the reason)."""
    target = ctx.work / f"capture-{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.txt"
    try:
        marvin_api.download_asset(ctx.creds, asset, target)
    except marvin_api.MarvinError as e:
        return None, f"could not be read ({str(e).splitlines()[0][:120]})"
    raw = target.read_bytes()
    if len(raw) > MAX_OUTPUT_BYTES:
        return None, f"is {len(raw) / 1024 / 1024:.1f} MB, and the terminal worker takes at most 1 MB of one output: shorten it"
    try:
        return raw.decode("utf-8"), ""
    except UnicodeDecodeError:
        return None, "is not UTF-8 text"


@job_kind(
    "capture-list",
    description="List the screenshots, clips and console outputs a story needs (the beats that name one with a Screen, Clip or Terminal note, and the text slides a Slide note names) as a table in the story's Capture list: the beat, the name to save it as, what to capture (for a console output the command, what it should show and whether it changes anything), where it falls on the film when the lines are recorded, and whether it is there, then what is still missing. A screenshot or clip already in the library under the name `<story>-<name>` (else `<name>`) is put into its beat's Still or Clip; a text file under that name is put into the beat's Terminal outputs (v246) once it passes a check for secret-shaped text (a private key, a bearer or Authorization value, a long hex or base64 run, password= or token= with a value, a cloud access key, and any word on the story's Mask words), and is refused, never drawn, when it fails, saying the file and line but not the value. Two assets of one name are reported, never guessed. Nothing is drawn or spent.",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"},
        "link": {"type": "string", "required": False, "description": "no: only list, link nothing. Anything else (the default) puts a file of the right name into the beat that needs it"},
        "dry_run": {"type": "string", "required": False, "description": "yes: write the list but link no file"},
    },
    produces=[],
)
def capture_list(job: dict, ctx: Context) -> dict:
    story = story_of(job)
    args = job.get("args") or {}
    rows = marvin_api.query(ctx.creds, {"entries": story}, limit=1)
    if not rows:
        raise JobError(f"no story “{story}” in this workspace")
    story_row = rows[0]
    story_data = story_row.get("dataJson") or {}
    rec = lambda e: {**(e.get("dataJson") or {}), "slug": e.get("slug"), "title": e.get("title"), "_row": e}  # noqa: E731
    beats = [rec(e) for e in _all(ctx.creds, {"entry_type": "beat", "data": {"story": story}})]
    held: dict[str, list[dict]] = {}
    for ln in speech_lines.of_story(_all(ctx.creds, {"entry_type": "speech-line", "data": {"story": story}}), story):
        held.setdefault(str((ln.get("dataJson") or {}).get("beat")), []).append(ln)
    linked, ambiguous, refused, log = 0, [], [], []
    if str(args.get("link") or "yes").strip().lower() not in ("no", "false", "0") and not _yes(args.get("dry_run")):
        refusing = secret_check.words_of(story_data)
        for found in capture.rows(beats, held, story_data):
            if found["have"]:
                continue
            kind, name = found["kind"], found["name"]
            how, asset = capture.find_asset(ctx.creds, story, kind, name) if name else ("none", None)
            if how == "ambiguous":
                ambiguous.append(name)
                log.append(f"more than one asset is called {name} (or {story}-{name}): rename the one you mean, nothing was linked for beat {', '.join(found['beats'])}")
            elif asset and kind in ("terminal", "slide"):  # a text file for a console output or a slide: checked for secrets, then put in the beat's Terminal outputs
                text, why = _text_asset(ctx, asset, name)
                file = f"{name}.txt (library asset {asset})"
                problems = [] if text is None else secret_check.scan(text, refusing)
                if text is None or problems:
                    said = f"{file} {why}" if text is None else secret_check.refusal(file, problems)
                    refused.append(said)
                    log.append(f"beat {', '.join(found['beats'])}: {said}. {secret_check.MASK_ADVICE if problems else 'Nothing was attached.'}")
                    continue
                for beat in beats:
                    if str(beat.get("number")) in found["beats"] and name not in video_notes.outputs_of(beat):
                        data = {k: v for k, v in beat.items() if k not in ("slug", "title", "_row")}
                        data["terminal_outputs"] = {**video_notes.outputs_of(beat), name: asset}
                        _patch_entry(ctx, beat["_row"], data)
                        beat["terminal_outputs"] = data["terminal_outputs"]  # the list below says it is there
                        linked += 1
                log.append(f"beat {', '.join(found['beats'])}: {name} is the library text {asset}, checked for secret-shaped text and attached")
            elif asset:
                for beat in beats:
                    if str(beat.get("number")) in found["beats"] and not str(beat.get("clip" if kind == "clip" else "still") or "").strip():
                        data = {k: v for k, v in beat.items() if k not in ("slug", "title", "_row")}
                        data["clip" if kind == "clip" else "still"] = asset
                        _patch_entry(ctx, beat["_row"], data)
                        beat["clip" if kind == "clip" else "still"] = asset  # the list below says it is there
                        linked += 1
                log.append(f"beat {', '.join(found['beats'])}: {name} is the library file {asset}")
    found = capture.rows(beats, held, story_data)
    text = capture.markdown(found, str(story_row.get("title") or story), capture.planned_report(beats, held, story_data), ambiguous=ambiguous, refused=refused)
    _save_story(ctx, story_row, {"capture_list": text})
    needed = sum(1 for r in found if not r["have"])
    return {"result": {"story": story, "needed": needed, "have": len(found) - needed, "linked": linked, "ambiguous": ambiguous, "refused": refused}, "log": "\n".join([text, *log])}


@job_kind(
    "cut-in-screens",
    description="Move a story's screenshots and clips over to cut-ins, or back: a screen or clip beat that says its seconds (a Screen note's `12s`, a clip's `end:`) is laid OVER the narration for those seconds and then the picture before it returns, instead of being a beat of its own that holds the film still. It ticks Cut in on every such beat that has none yet and has something before it to cut over (the first beat of the film and of a chapter stay as they are), and says what it changed. A beat whose Cut in a person switched off is left as it is. With undo it takes the tick off every beat of the story that has it. Nothing is drawn, recorded or spent; the pictures, notes and seconds are not touched.",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. the-last-onion"},
        "undo": {"type": "string", "required": False, "description": "yes: put the story's cut-ins back as beats of their own (take Cut in off every beat that has it)"},
        "dry_run": {"type": "string", "required": False, "description": "yes: say what would change, change nothing"},
    },
    produces=[],
)
def cut_in_screens(job: dict, ctx: Context) -> dict:
    story = story_of(job)
    args = job.get("args") or {}
    if not marvin_api.query(ctx.creds, {"entries": story}, limit=1):
        raise JobError(f"no story “{story}” in this workspace")
    rec = lambda e: {**(e.get("dataJson") or {}), "slug": e.get("slug"), "title": e.get("title"), "_row": e}  # noqa: E731
    beats = [rec(e) for e in _all(ctx.creds, {"entry_type": "beat", "data": {"story": story}})]
    undo, dry = _yes(args.get("undo")), _yes(args.get("dry_run"))
    changes, said = cut_ins.moves(beats, undo)
    if not dry:
        for beat, data in changes:
            _patch_entry(ctx, beat["_row"], data)
    changed = [str(beat.get("number")) for beat, _ in changes]
    head = (f"{'Would put' if dry else 'Put'} {len(changed)} cut-in{'s' if len(changed) != 1 else ''} back as beats of their own" if undo else f"{'Would make' if dry else 'Made'} {len(changed)} beat{'s' if len(changed) != 1 else ''} cut in over the narration") + (f": {', '.join(changed)}." if changed else ".")
    if not undo and not changed and not said:
        head += " The story has no screenshot or clip beats."
    return {"result": {"story": story, "changed": changed, "undo": undo, "dry_run": dry}, "log": "\n".join([head, *said])}


@job_kind(
    "check-fountain",
    description="Check a Fountain for mistakes before it is imported, and change nothing but a story's Fountain check note: a speaker in lower case (read as action), a note or a ( left open, a scene number used for two places, a transition without its colon, a Hold or a Sound time that is not a number, a speaker spelled two ways, characters you cannot see, a missing Setting or Premise. Each comes with its line and what to write. Reads the text only: no records are made and nothing is paid for. Give it a story (its Fountain field or uploaded file), or the text itself, or an uploaded file. A check of a story asked for while another check of it was working is skipped and says which one had it.",
    inputs={
        "story": {"type": "string", "required": False, "description": "a story's slug: check the Fountain it holds, and write the report in its Fountain check note"},
        "text": {"type": "string", "required": False, "description": "the Fountain text itself, to check before it is put anywhere (an AI's draft, a file pasted in)"},
        "asset": {"type": "string", "required": False, "description": "an uploaded file (its slug or id) holding the Fountain"},
    },
    produces=[],
)
@_says_why_it_failed
def check_fountain(job: dict, ctx: Context) -> dict:
    """A Fountain → the mistakes in it, with line numbers and fixes, as a report and as data."""
    args = job.get("args") or {}
    story, text, asset = str(args.get("story") or "").strip(), str(args.get("text") or ""), str(args.get("asset") or "").strip()
    if not (story or text.strip() or asset):
        raise JobError("this kind of job needs a story, the text, or an uploaded file to check (args.story, args.text or args.asset)")
    story_row = None
    if story and (skipped := _skip_if_busy(ctx, job, story)):
        return skipped
    if story:
        rows = marvin_api.query(ctx.creds, {"entries": story}, limit=1)
        if not rows:
            raise JobError(f"no story “{story}” in this workspace")
        story_row = rows[0]
        if not text.strip() and not asset:
            text, _ = _fountain_text(ctx, story, dict(story_row.get("dataJson") or {}))
    if not text.strip() and asset:
        file = ctx.work / "check.fountain"
        marvin_api.download_asset(ctx.creds, asset, file)
        if file.stat().st_size > MAX_FOUNTAIN_BYTES:
            raise JobError("that file is too big to be a screenplay (20 MB at most)")
        text = file.read_text(encoding="utf-8", errors="replace")
    findings = validate.check(text)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    body, errors, looks = validate.report(findings, text)
    note = f"{body}\n\nChecked {when}."
    if story_row is not None:
        _save_story(ctx, story_row, {"fountain_check": note})
    stops = len(validate.blocking(findings))
    records = validate.records_to_write(text)  # the same estimate the import says before it writes
    said = validate.verdict_line(findings) + (f" Bringing it in takes {fountain.time_to_write(records)}." if records else "")
    result = {"summary": said, "errors": errors, "looks": looks, "import_stops": stops, "report": body, "findings": [f.__dict__ for f in findings]}
    if story:
        result["story"] = story
    return {"result": result, "log": note}


@job_kind(
    "check-revision",
    description="Say what a revision would do to its story, and change nothing: the Fountain the revision holds is fitted to the beats already made by what they say, and the revision record is given the result (beats unchanged, reworded, new with their numbers, gone; lines to record; pictures to make) and the digest of the story's text it was compared with",
    inputs={"revision": {"type": "string", "description": "the revision record's slug"}},
    produces=[],
)
def check_revision(job: dict, ctx: Context) -> dict:
    slug, rev, story, story_row = _revision_of(ctx, job)
    if (rev.get("dataJson") or {}).get("status") not in (None, "", "draft"):
        raise JobError(f"the revision {slug} is already {(rev.get('dataJson') or {}).get('status')}: only a draft can be checked")
    replace = str((rev.get("dataJson") or {}).get("how") or "edit").strip().lower() == "replace"
    ran = _import_beats({"job": job["job"], "args": {"story": story, "revision": slug, "mode": "refresh", **({"fresh": "yes"} if replace else {})}}, ctx)
    res, found = ran["result"], ran["result"].get("revision") or {}
    made = _made_from_the_text(ctx, story) if replace else {}
    if replace:
        ran = {**ran, "log": _replace_note(made) + "\n\n" + ran["log"]}
        found = {"same": 0, "reworded": 0, "removed": made["beat"], "new": []}
    data = dict(rev.get("dataJson") or {})
    data.update(
        {
            "base_digest": _digest(_story_text_now(ctx, story, story_row.get("dataJson") or {})),
            "report": ran["log"],
            "same": found.get("same", 0),
            "reworded": found.get("reworded", 0),
            "removed": len(found.get("removed") or []),
            "new_beats": ", ".join(found.get("new") or []) if not replace else "numbered afresh",
            "beats_to_make": res.get("beats_to_make", 0),
            "lines_to_record": res.get("lines_to_make", 0),
            "checked": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        }
    )
    _patch_entry(ctx, rev, data)
    return {"result": {"revision": slug, "story": story, **{k: data[k] for k in ("same", "reworded", "removed", "new_beats", "beats_to_make", "lines_to_record")}}, "log": ran["log"]}


@job_kind(
    "apply-revision",
    description="Make a checked revision the story's Fountain and bring it in: the story's text becomes the revision's (its number and date are set, and shown on the printed script), the beats already made are fitted to it by what they say (new beats numbered after the beat before, nothing already made lost), and the revision is marked applied. Refuses when the story's text changed after the revision was checked",
    inputs={"revision": {"type": "string", "description": "the revision record's slug"}},
    produces=[],
)
def apply_revision(job: dict, ctx: Context) -> dict:
    slug, rev, story, story_row = _revision_of(ctx, job)
    rd, sd = dict(rev.get("dataJson") or {}), dict(story_row.get("dataJson") or {})
    if rd.get("status") not in (None, "", "draft"):
        raise JobError(f"the revision {slug} is already {rd.get('status')}")
    if not str(rd.get("base_digest") or "").strip():
        raise JobError(f"the revision {slug} has not been checked yet: run “Screenplay: check a revision” first, so you see what it would do")
    if _digest(_story_text_now(ctx, story, sd)) != rd["base_digest"]:
        raise JobError(f"the story's Fountain changed after the revision {slug} was checked: check it again, so the comparison is about what is there now")
    new_text = _revision_text(ctx, slug, rev)
    replace = str(rd.get("how") or "edit").strip().lower() == "replace"
    before = {k: sd.get(k) for k in ("fountain", "fountain_file", "revision", "revision_date")}
    replaced_text = _story_text_now(ctx, story, sd)
    rd["before"] = replaced_text if len(replaced_text) <= MAX_BEFORE_CHARS else ""  # what the story said until now: to go back, make a revision of it
    number, today = int(sd.get("revision") or 0) + 1, datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if str(rd.get("proposed") or "").strip():
        sd.update({"fountain": new_text, "fountain_file": None})
    else:
        sd.update({"fountain": "", "fountain_file": str(rd["file"])})
    sd.update({"revision": number, "revision_date": today})
    _patch_entry(ctx, story_row, sd)
    if replace:
        retired = _retire(ctx, _made_from_the_text(ctx, story), f"before-rev{number}")
        ctx.note(f"moved {retired} records made from the earlier text to the Trash")
    try:
        ran = _import_beats({"job": job["job"], "args": {"story": story, "mode": "add" if replace else "refresh"}}, ctx)
    except Exception:
        _patch_entry(ctx, story_row, {**dict(story_row.get("dataJson") or {}), **before})  # the story keeps the text it had: nothing was half applied
        if replace:
            ctx.note(f"the import failed after the earlier records went to the Trash: restore them from there (their slugs end in -before-rev{number})")
        raise
    rd.update({"status": "applied", "number": number, "applied_at": today})
    _patch_entry(ctx, rev, rd)
    ctx.note(f"revision {number} applied to {story}")
    return {"result": {"revision": slug, "story": story, "number": number, "import": ran["result"].get("revision")}, "log": ran["log"]}


@job_kind(
    "import-beats",
    description="Read a story's Fountain (its `fountain` text, or the file in `fountain_file`) and make what it implies, with no AI: the chapters, beats and spoken lines (each holding its own part of the text), a Character for each speaker, a Scene for each place, and a draft Sound for each sound the words call for. Makes what is missing and leaves what is there alone; `dry_run` only says what it would make. One asked for while another import of the same story was working is skipped and says which one had it",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug, e.g. devils-due-one-small-boat"},
        "revision": {"type": "string", "required": False, "description": "a revision record's slug: read the Fountain that revision holds instead of the story's own and say what bringing it in would do. Always a preview: nothing is written to the story"},
        "part": {"type": "string", "required": False, "description": "which chapters to make, so a long script is brought in a piece at a time: all (default), 3, 2-4, or 1,3,5. Anything in Marvin outside these chapters is left alone, whatever the mode, and Characters are made only for those who speak in these chapters"},
        "chapter_pages": {"type": "string", "required": False, "description": "when the Fountain has no `#` section lines: about how many pages a chapter should be (default 12); a chapter always ends between two scenes"},
        "dry_run": {"type": "string", "required": False, "description": "yes: say what would be made or changed, write nothing"},
        "accept_errors": {"type": "string", "required": False, "description": "yes: go on although the Fountain check found mistakes the import would read differently from what was meant (see the check-fountain job); by default the import stops and lists them"},
        "mode": {"type": "string", "required": False, "description": "add (default): make what is missing, change nothing that exists. refresh: also bring existing beats and lines nothing has been made from (no still, no recording) in line with the Fountain"},
    },
    produces=[],
)
@_says_why_it_failed
def import_beats(job: dict, ctx: Context) -> dict:
    """The records a story's Fountain implies: chapters, beats and spoken lines, characters, scenes and sounds. Skipped when another import of
    the story (an import, a preview or a revision check) was already working on it when this one was asked for. One that loses the line to
    Marvin partway says how far it got and that running it again carries on: it makes only what is missing."""
    try:
        return _skip_if_busy(ctx, job, story_of(job)) or _import_beats(job, ctx)
    except marvin_api.MarvinUnreachable as e:  # a failure of the line, not of the screenplay or a record (those fail as they are)
        written = getattr(e, "written", 0)
        args = job.get("args") or {}
        again = "Run it again." if _yes(args.get("dry_run")) or args.get("revision") else RESUME
        so_far = f"after {written} records" if written else "before it wrote anything"
        raise JobError(f"lost the connection to Marvin {so_far}. {again}\n\n{e}") from e


RESUME = "Run Bring these chapters in again: it carries on from where it stopped."


class _LostConnection(marvin_api.MarvinUnreachable):
    """The line to Marvin failed partway through an import's writes, after `written` records."""

    def __init__(self, written: int, cause: Exception):
        self.written = written
        super().__init__(f"{cause} (after {written} records)")


def _score_waiting(ctx: Context, story: str, story_data: dict) -> bool:
    """The story has no music and its score placeholder is there, made by an import that stopped before it could point the story at it: the
    run that carries on points it there, as a run that does not stop does."""
    return not str(story_data.get("music") or "").strip() and bool(marvin_api.query(ctx.creds, {"entries": f"{story}-score"}, limit=1))


def _text_unchanged(fplan, made: dict[str, str]) -> bool:
    """Each beat already made holds the piece of the Fountain the beat of its number holds now: an import that stopped partway and is run
    again, or a chapter brought in after another. Nothing is to be fitted to them (`fountain.align` would number the rest after the last made,
    1010a, as if inserted), so the missing beats take their own numbers."""
    now = {str(number): beat.get("fountain") or "" for _chapter, number, beat in fplan.rows()}
    return all(n in now and fountain._sameness(now[n]) == fountain._sameness(piece) for n, piece in made.items())


def _import_beats(job: dict, ctx: Context) -> dict:
    """The import itself, as the revision jobs run it too (they hold the story themselves, so they are not skipped)."""
    story, args = story_of(job), job.get("args") or {}
    rows_of_story = marvin_api.query(ctx.creds, {"entries": story}, limit=1)
    if not rows_of_story:
        raise JobError(f"no story “{story}” in this workspace")
    story_row = rows_of_story[0]
    story_data = dict(story_row.get("dataJson") or {})
    report, parts, part_text = "", None, ""
    revision_slug = str(args.get("revision") or "").strip()
    if _yes(args.get("dry_run")) or revision_slug:
        ctx.note("Preview only: nothing was made.")  # the first line of the job's log, where the Workers page shows it
    if revision_slug:  # checking a proposed revision: its text stands in for the story's, and nothing is written to the story
        rows_of_revision = marvin_api.query(ctx.creds, {"entries": revision_slug}, limit=1)
        if not rows_of_revision:
            raise JobError(f"no revision “{revision_slug}” in this workspace")
        screenplay, fountain_where = _revision_text(ctx, revision_slug, rows_of_revision[0]), f"the revision {revision_slug}"
    else:
        screenplay, fountain_where = _fountain_text(ctx, story, story_data)
    found = validate.check(screenplay)
    stop = validate.blocking(found)
    if stop and not (_yes(args.get("dry_run")) or revision_slug or _yes(args.get("accept_errors"))):  # a preview and a revision check only say; making records stops
        raise JobError(
            "the Fountain has mistakes the import would read differently from what was meant, so nothing was made:\n\n"
            + validate.report(stop, screenplay)[0]
            + "\n\nFix them (the Check the Fountain step, or `python -m storyrender check file.fountain`) or run the import again with accept_errors: yes"
        )
    part_text = args.get("part") or story_data.get("import_part")  # asked for in the run, else what the story says to bring in
    parts = parse_part(part_text)
    try:
        pages = float(args.get("chapter_pages") or fountain.CHAPTER_PAGES)
    except ValueError:
        raise JobError("chapter_pages is a number of pages, like 12") from None
    fresh = _yes(args.get("fresh"))  # a replace: what was made before is being retired, so nothing is fitted to it and the numbers start again
    have = {e["slug"]: e for kind_ in ("beat", "speech-line") for e in ([] if fresh else _all(ctx.creds, {"entry_type": kind_, "data": {"story": story}}))}
    cast_before = _all(ctx.creds, {"entry_type": "cast-member", "data": {"story": story}})  # (a replace keeps the Characters that are there: see `_implied`)
    speakers = {str((e.get("dataJson") or {}).get("speaker") or "").strip().lower() for e in [*cast_before, *have.values()]} - {""}  # the handles its records use, kept (see `fountain.handles`)
    fplan = fountain.cut(fountain.parse(screenplay, lines=True), chapter_pages=pages, text=screenplay, speakers=speakers)
    if not fplan.chapters:
        raise JobError(fplan.warnings[0])
    meta = fountain.title_page(screenplay)
    page_title = fountain.title_from_page(story_row.get("title"), story, meta)  # a story with no title of its own (or only its slug) is called what its title page says
    if page_title:
        story_row = {**story_row, "title": page_title}  # (what is made below, the score's name, reads it)
    if fplan.single:
        parts = None  # one chapter is the whole story: there is nothing to pick between
    elif parts is not None and (absent := sorted(parts - {c.number for c in fplan.chapters})):
        have_nums = ", ".join(str(c.number) for c in fplan.chapters)
        raise JobError(f"there is no chapter {', '.join(map(str, absent))} in the screenplay; its chapters are {have_nums}.\n\n{fplan.report()}")
    report = fplan.report(parts)
    if lost := fountain.check(fplan):
        raise JobError("the cut would lose part of the screenplay, so nothing was made: " + "; ".join(lost) + "\n\n" + report)
    made_pieces, made_count = {}, 0  # the beats already made from this Fountain, and the piece of it each holds: a revised Fountain is fitted to them by what it says
    for e in ([] if fresh else _all(ctx.creds, {"entry_type": "beat", "data": {"story": story}})):
        d_ = e.get("dataJson") or {}
        if isinstance(d_.get("starts_during"), dict):
            continue  # a picture that comes in at a word (v211) has no piece of its own: it is made again from its line's Pic note
        made_count += 1
        if str(d_.get("number") or "").strip() and str(d_.get("fountain") or "").strip():
            made_pieces[str(d_["number"]).strip()] = str(d_["fountain"])
    try:  # only when every beat made has its piece: a story made before beats kept them is matched by number, as it was
        revised = made_count and len(made_pieces) == made_count and not _text_unchanged(fplan, made_pieces)
        revision = fountain.align(fplan, made_pieces) if revised else None
    except ValueError as e:
        raise JobError(str(e)) from e
    if revision and (revision["new"] or revision["reworded"] or revision["removed"]):
        report += (
            f"\n\nRevision of what was brought in before: {revision['same']} beats unchanged, {revision['reworded']} reworded (they keep their number, picture and recording; a refresh updates or flags them), "
            f"{len(revision['new'])} new ({', '.join(revision['new'][:12])}{'…' if len(revision['new']) > 12 else ''}: numbered after the beat before, so nothing is renumbered), {len(revision['removed'])} gone from the text."
        )
    text, where = fplan.sheet(parts), fountain_where + (f" (chapters {part_text})" if parts is not None else "")
    if not text.strip():
        raise JobError(f"nothing to read: {where} is empty (write the Fountain in the story's Fountain field, or upload a `.fountain` file as its Fountain file)")
    kind, rows = beat_import.parse_any(text)
    if not rows:
        raise JobError(
            f"found no beats in {where}: is this Fountain? A scene starts with a heading like `INT. KITCHEN - DAY`"
        )
    fountain.mark_cards(rows, fplan)  # centred text is a plain card: the beat shows its words and no picture is described, so none is ever made
    ctx.note(f"read {len(rows)} beats from {where}")
    chapters_have = {e["slug"]: e for e in ([] if fresh else _all(ctx.creds, {"entry_type": "chapter", "data": {"story": story}}))}
    # A chapter inserted before others shifts their numbers (unless every title carries its own number), and the beats made under the old
    # numbers would then no longer match the screenplay. Say so in the plan, before anything is made.
    wrote = {c.number: c.title.strip().lower() for c in fplan.chapters}
    moved = sorted(
        (n, str(rec.get("title") or ""), next(c.title for c in fplan.chapters if c.number == n))
        for slug, rec in chapters_have.items()
        if (n := _chapter_of(story, slug)) in wrote and str(rec.get("title") or "").strip().lower() not in ("", wrote[n])
    )
    if moved and not fplan.single:
        lines = "; ".join(f"chapter {n} is “{old}” in Marvin but “{new}” in the screenplay" for n, old, new in moved[:6])
        report += (
            f"\n\nCheck the numbering: {lines}{'…' if len(moved) > 6 else ''}. If a chapter was inserted or moved, the chapters after it have new numbers, "
            "and bringing them in would add beats beside the old ones. Number the section titles in the screenplay (`## 03 The heist`) so a chapter keeps its "
            "number wherever it sits; if the title was only reworded, ignore this."
        )
    if parts is not None:  # a piece of the story: what is in the other pieces is not this run's to keep, trash or change
        have = {k: v for k, v in have.items() if _chapter_of(story, k) in parts}
        chapters_have = {k: v for k, v in chapters_have.items() if _chapter_of(story, k) in parts}
    refresh = str(args.get("mode") or "").strip().lower() == "refresh"
    plan = beat_import.import_plan(story, rows, have, refresh=refresh, chapters=chapters_have)
    dry = _yes(args.get("dry_run")) or bool(revision_slug)
    fill: list[tuple[dict, dict]] = []  # chapters that already exist but hold none of the Fountain text or summary yet, with what they should hold
    fountain.attach_source(plan, fplan, story)  # every beat and line made holds its own piece of the text, and the transition written before it
    video_notes.attach(plan, fplan, story_data)  # and the screenshot or clip its Screen or Clip note names (v241), its Pause, At and Fit notes (v242)
    chapter_summaries = {c.number: c.summary for c in fplan.chapters if c.summary}
    slices = fountain.chapter_texts(screenplay, fplan) if fplan.has_chapters else None
    if slices is None and fplan.has_chapters:
        ctx.note("could not match the Fountain text to its chapters one for one, so no chapter holds its own text: the story's Fountain stays whole")
    wanted = {n: t for n, t in (slices or {}).items() if parts is None or n in parts}
    extras = {n: {k: v for k, v in (("fountain", wanted.get(n)), ("summary", chapter_summaries.get(n))) if v} for n in {*wanted, *chapter_summaries} if parts is None or n in parts}
    plan["chapters"] = [(slug, title, {**extras.get(n, {}), **data} if (n := _chapter_of(story, slug)) in extras else data) for slug, title, data in plan["chapters"]]
    fill = [
        (rec, missing)
        for slug, rec in chapters_have.items()
        if (n := _chapter_of(story, slug)) in extras and (missing := {k: v for k, v in extras[n].items() if not str((rec.get("dataJson") or {}).get(k) or "").strip()})
    ]
    people = {str((e.get("dataJson") or {}).get("speaker") or "").lower(): e for e in _all(ctx.creds, {"entry_type": "cast-member", "data": {"story": story}})}
    characters = _characters_of(fplan, parts, set(people))  # some chapters: the people who speak in them, beside those the story has
    extra: list[tuple[str, tuple[str, str, dict]]] = []  # the characters and scenes the screenplay implies that this story does not have yet
    link: list[tuple[dict, dict]] = []  # records that are already there and lack something the Fountain gives them (a Scene, sounds, their own piece of the text), with what to add
    hand_set: list[str] = []  # beats whose transition a person changed, so the script's line is not followed
    moved: list[str] = []  # sounds of notes among a line's words that an earlier import placed from the beat's start
    numbers = {id(b): n for _c, n, b in fplan.rows()}
    for _chapter, number, beat in fplan.rows():
        place = fountain.place_of(beat.get("place", ""))
        rec = have.get(f"{story}-beat-{number}")
        data = rec.get("dataJson") or {} if rec else {}
        add = {}
        if place and not str(data.get("scene") or "").strip():
            add["scene"] = f"{story}-{place['slug']}"
        if (placed := fountain.own_sounds(beat, story, number)) and not data.get("sounds"):
            add["sounds"] = placed
        if rec and not data.get("cues") and (cues := fountain.beat_cues(beat, story, number, numbers)):
            already = {str(x.get("sound")) for x in (data.get("sounds") if isinstance(data.get("sounds"), list) else []) if isinstance(x, dict)}
            for cue in cues:
                if cue.get("sound") in already:  # an import before v211 placed this note's sound from the beat's start: it stays there, never twice
                    moved.append(f"beat {number}: {cue.pop('sound')} is in its Sound effects from the start; move it to the word by hand if you want it there")
                    cue.pop("ring", None)  # (its Ring went with its sound)
            if kept := [c for c in cues if set(c) - {"line", "word"}]:
                add["cues"] = kept  # the notes among its lines' words reach a beat that has none (v211)
        if rec and beat.get("fountain") and (not str(data.get("fountain") or "").strip() or (revision is not None and str(data.get("fountain")).strip() != beat["fountain"].strip())):
            add["fountain"] = beat["fountain"]  # a beat made before it kept its own piece of the text gets it; a revised text gives the beat it is the new piece (it is made from the text, not edited)
        if rec:
            followed, said = fountain.follow_transition(data, beat)
            add.update(followed)
            if said:
                hand_set.append(f"beat {number} {said}")
            if (seconds := fountain.transition_seconds(beat)) and not data.get("transition_seconds"):
                add["transition_seconds"] = seconds
            if beat.get("direction") and not str(data.get("direction") or "").strip():
                add["direction"] = beat["direction"]  # a Pic note's words reach a beat with no Shot direction; one a person wrote is theirs
            add.update(fountain.notes_to_fill(data, beat.get("fountain") or ""))  # so do its Info card and Changes notes, the same way
            add.update(video_notes.to_fill({**data, **add}, beat.get("fountain") or ""))  # and its Screen or Clip note (v241)
            add.update(video_notes.timing_to_fill({**data, **add}, beat, story_data))  # and its At and Pause notes (v242)
            add.update(video_notes.terminal_to_fill(data, beat, was=_steps_then(story, number, data, have) if revision is not None else None))  # and its Terminal, Clear, Slide and Keys notes (v246)
            add.update(_cast_for(story, beat, characters, people, data))
        if rec and add:
            link.append((rec, add))
        for i, ln in enumerate(beat.get("lines") or [], 1):
            line_rec = have.get(f"{story}-line-{number}-{i}")
            held = str((line_rec.get("dataJson") or {}).get("fountain") or "").strip() if line_rec else ""
            line_add: dict = {}
            if line_rec and ln.get("fountain") and (not held or (revision is not None and held != ln["fountain"].strip())):
                line_add = {"fountain": ln["fountain"], **({"simultaneous": True} if ln.get("dual") else {})}
            if line_rec and ln.get("speaker") and not str((line_rec.get("dataJson") or {}).get("character") or "").strip():
                line_add["character"] = _character_slug(story, ln["speaker"], people)  # a line made before lines named their Character gets it
            if line_rec and ln.get("nudge") and (line_rec.get("dataJson") or {}).get("nudge") in (None, ""):
                line_add["nudge"] = ln["nudge"]  # a `[[Nudge: …]]` note reaches a line with none; one a person set is theirs
            if line_rec:
                line_add.update(video_notes.line_to_fill(line_rec.get("dataJson") or {}, beat, i - 1))  # its Pause (with its Nudge) and Fit notes (v242)
            if line_add:
                link.append((line_rec, line_add))  # one change per record: a PATCH replaces dataJson, so two would undo each other
    rows_by_number = {str(number): beat for _chapter, number, beat in fplan.rows()}
    for _slug, _title, data in plan["beats"]:  # a beat made now is cast the same way: who speaks in it and who its action names, with their masters
        if beat := rows_by_number.get(str(data.get("number"))):
            data.update(_cast_for(story, beat, characters, people, data))
    for _slug, _title, data in plan["lines"]:  # a line made now names its Character, so a setup can offer "just the narrator's lines"
        if data.get("speaker"):
            data.setdefault("character", _character_slug(story, str(data["speaker"]), people))
    extra = _implied(ctx, story, story_row, fplan, plan, link, characters, fresh=fresh)
    people = [] if fresh else _people_fill(ctx, story, fplan)  # a replace starts afresh: its Characters are made new
    people += [] if fresh else _scenes_fill(ctx, story, fplan)  # and its Scenes; one there with an empty field gets what the Scene note says
    writes = len(extra) + len(plan["chapters"]) + len(plan["beats"]) + len(plan["lines"]) + len(plan["updates"]) + len(link) + len(fill) + len(people) + len(plan["trash"])
    if writes:  # said once, before the first write: a feature takes minutes, and the page shows only that the job is running
        there = plan["have"]["beats"] + plan["have"]["lines"] + plan["have"]["chapters"]
        if there and not dry and (plan["beats"] or plan["lines"] or plan["chapters"]):  # a run after one that stopped partway makes only the rest
            ctx.note(f"Carrying on: {there} records already there")
        ctx.note(f"{'Bringing this in would write' if dry else 'Writing'} {writes} records: {fountain.time_to_write(writes)} at this speed ({fountain.RECORDS_PER_SECOND} a second).")
    wrote = 0
    if not dry and (plan["beats"] or plan["lines"] or plan["updates"] or plan["chapters"] or extra or link or people):
        types = {t["slug"]: t["id"] for t in json.loads(marvin_api.request(ctx.creds, "/api/platform/entry-types"))}
        for needed in ("beat", "speech-line") + (("chapter",) if plan["chapters"] else ()):
            if needed not in types:
                raise JobError(f"this workspace has no “{needed}” entry type: install the Screenplay Studio package first")
        extra = [(t, r) for t, r in extra if t in types]  # an older workspace without these types simply goes without
        wrote = _write(ctx, types, extra, plan, link, fill, people)
    verb, uverb = ("would make", "would update") if dry else ("made", "updated")
    whose = "" if parts is None else f" (the speakers of chapter{'s' if len(parts) > 1 else ''} {str(part_text).strip()})"  # a part makes only its own speakers' Characters
    note = f"{verb} {len(plan['beats'])} beats and {len(plan['lines'])} spoken lines"
    held = sum(1 for c in plan["chapters"] if c[2].get("fountain")) + sum(1 for _r, m in fill if m.get("fountain"))
    if held:
        note += f" (each of {held} chapters {'would hold' if dry else 'holds'} its own part of the Fountain text)"
    if plan["chapters"] or plan["have"]["chapters"]:
        note += f" and {len(plan['chapters'])} chapters ({plan['have']['chapters']} already there)"
    if extra:
        made = {t: [r[1] for u, r in extra if u == t] for t in ("cast-member", "scene", "sound")}
        note += f", {len(made['cast-member'])} characters{whose} ({', '.join(made['cast-member'])}), {len(made['scene'])} scenes ({', '.join(made['scene'])}) and {len(made['sound'])} sounds to fill in ({', '.join(made['sound'][:8])}{'…' if len(made['sound']) > 8 else ''})"
    if link:
        note += f", and {'would fill' if dry else 'filled'} in {len(link)} records made earlier (their scene, sounds, cast, reference pictures and own piece of the Fountain)"
    if refresh:
        note += f"; {uverb} {len(plan['updates'])} that nothing had been made from; {plan['same']} already matched"
    note += f". {plan['have']['beats']} beats and {plan['have']['lines']} lines were already there" + (" (the rest left alone)." if not refresh else ".")
    if plan["kept"]:
        note += f" Kept as they are, because a still or recording was made from them ({len(plan['kept'])}): " + "; ".join(f"{s} ({why})" for s, why in plan["kept"][:6]) + ("…" if len(plan["kept"]) > 6 else ".")
    short = lambda slug: slug.replace(f"{story}-", "", 1).replace("-", " ")  # noqa: E731  "beat 07", "line 07 1", "chapter 03"
    if plan["trash"]:
        note += f" {'Would move' if dry else 'Moved'} to the Trash, no longer in the script and nothing made from them ({len(plan['trash'])}): " + ", ".join(short(s) for s, _ in plan["trash"][:10]) + ("…" if len(plan["trash"]) > 10 else ".")
    if plan["orphans_kept"]:
        note += f" Gone from the script but kept, because something was made from them ({len(plan['orphans_kept'])}): " + "; ".join(f"{short(s)} ({why})" for s, why in plan["orphans_kept"][:8]) + ("…" if len(plan["orphans_kept"]) > 8 else ".")
    if plan["gone"] and not refresh:
        note += f" In Marvin but not in the script, not touched in Add mode ({len(plan['gone'])}): " + ", ".join(short(s) for s in plan["gone"][:8]) + ("…" if len(plan["gone"]) > 8 else ".")
    if plan["sounds"]:
        note += f" {len(plan['sounds'])} sound cues were not imported (sounds are placed from the library): " + "; ".join(plan["sounds"][:5]) + ("…" if len(plan["sounds"]) > 5 else "")
    if plan["problems"]:
        note += " " + "; ".join(plan["problems"]) + "."
    if moved:
        note += " Kept where they are: " + "; ".join(moved[:6]) + ("…" if len(moved) > 6 else ".")
    if hand_set:
        note += " Transitions kept as they are: " + "; ".join(hand_set[:8]) + ("…" if len(hand_set) > 8 else ".")
    result = {
        "format": kind,
        "mode": "refresh" if refresh else "add",
        "dry_run": dry,
        "beats_made": len(plan["beats"]),
        "lines_made": len(plan["lines"]),
        "chapters_made": [c[0] for c in plan["chapters"]],
        "characters_made": [r[0] for t, r in extra if t == "cast-member"],
        "scenes_made": [r[0] for t, r in extra if t == "scene"],
        "sounds_made": [r[0] for t, r in extra if t == "sound"],
        "records_filled_in": len(link),
        "updated": [u[0] for u in plan["updates"]],
        "already_matched": plan["same"],
        "kept_because_worked_on": [{"slug": s, "why": why} for s, why in plan["kept"]],
        "not_in_the_sheet": plan["gone"],
        "trashed": [s for s, _ in plan["trash"]],
        "kept_though_gone": [{"slug": s, "why": why} for s, why in plan["orphans_kept"]],
        "beats_existing": plan["have"]["beats"],
        "lines_existing": plan["have"]["lines"],
        "sound_cues_not_imported": plan["sounds"],
        "problems": plan["problems"],
        "part": str(part_text or "all"),
        "revision": revision,
        "split_report": report,
    }
    changed = plan["beats"] or plan["lines"] or plan["chapters"] or plan["updates"] or plan["trash"]
    anything = changed or extra or link or fill or people  # a run that makes or changes nothing says so, and is not logged as an import
    of = lambda kind: sum(1 for t, _r in extra if t == kind)  # noqa: E731
    counted = [(len(plan["chapters"]), "chapter", "chapters"), (len(plan["beats"]), "beat", "beats"), (len(plan["lines"]), "spoken line", "spoken lines")]
    counted += [(of("cast-member"), "character" + whose, "characters" + whose), (of("scene"), "scene", "scenes"), (of("sound"), "sound to fill in", "sounds to fill in")]
    said = [f"{n} {one if n == 1 else many}" for n, one, many in counted if n]
    said_text = ", ".join(said[:-1]) + " and " + said[-1] if len(said) > 1 else "".join(said)
    if dry:
        summary = "Preview only: nothing was made." + (f" It would make {said_text}." if said_text else " There is nothing new to make.")
    elif anything:
        summary = (f"Done: made {said_text}." if said_text else "Done: made nothing new.") + (f" Filled in {len(link)} records made earlier." if link else "")
        summary += (f" Updated {len(plan['updates'])}." if plan["updates"] else "") + (f" Moved {len(plan['trash'])} to the Trash." if plan["trash"] else "")
    else:
        summary = f"Nothing new: {plan['have']['beats']} beats and {plan['have']['lines']} lines were already there, so nothing was made."
    if dry:  # a preview names what it would make, never what it made
        result = {(k[: -len("_made")] + "_to_make" if k.endswith("_made") else k): v for k, v in result.items()}
    result = {"summary": summary, **result}
    credits = ("credit", "author", "source", "draft_date", "contact", "copyright", "setting", "premise")  # the title page is the story's credits; a field already filled in is the person's and is kept
    filled = {k: meta[k] for k in credits if meta.get(k) and not str(story_data.get(k) or "").strip()}
    settings = {**fountain.story_settings(meta), **({"end_transition": fplan.end_transition} if fplan.end_transition else {})}  # the cards and transitions the script says: the same rule
    filled.update({k: v for k, v in settings.items() if not str(story_data.get(k) or "").strip()})
    shape = str(meta.get("format") or "").strip().lower()
    took_shape = shape in formats.SHAPES and not plan["have"]["beats"] and str(story_data.get("format") or "").strip().lower() in ("", formats.DEFAULT_SHAPE)
    if took_shape:  # the first import only, and only where the person chose no shape (the form's own default is no choice): `Format: wide-16x9` on the title page
        filled["format"] = shape
    if not str(story_data.get("setting") or "").strip() and "setting" not in filled and (setting := _setting_from(fplan)):
        filled["setting"] = setting  # nothing said where it is set: the first scene's synopsis, else its place; the person's own words replace it
    gaps = _story_gaps({**story_data, **filled}, _story_drawn(fplan))
    if gaps:
        note += "\n\nThe story still lacks: " + "; ".join(gaps) + "."
    if filled.get("setting") and not meta.get("setting"):
        note += f"\n\nSetting taken from the screenplay: “{filled['setting'][:160]}”."
    if took_shape:
        note += f"\n\nFormat taken from the title page: {shape} (the film's picture shape; change it in the story's Where it is going)."
    if page_title:
        note += f"\n\nTitle taken from the title page: “{page_title}”."
    result["story_gaps"] = gaps
    log = summary + "\n\n" + ((report + "\n\n" + note) if report else note)
    if revision_slug:  # a check says what it found and leaves the story as it is
        return {"result": result, "log": log}
    fill_in: dict = {}  # what the import gives the story only where it is still empty
    if not dry:
        fill_in.update({k: v for k, v in filled.items() if k != "format"})
        other = "\n".join(f"{k}: {v}" for k, v in meta.items() if k not in ("title", *credits, *fountain.SETTING_KEYS, *(("format",) if took_shape else ())))
        if other:
            fill_in["title_page_other"] = other
        if any(t == "sound" and r[0] == f"{story}-score" for t, r in extra):
            fill_in["music"] = f"{story}-score"  # the placeholder is the story's music until a recording or a generated take replaces it, or it is deleted
        if fplan.front.strip():
            fill_in["fountain_front"] = fplan.front  # what the writer put before the first beat, as written: the export writes it back first
        if names := video_notes.names_in(screenplay):
            fill_in["terminal_vars"] = names  # the placeholders the Terminal commands use (`[[Names: NS=demo]]`), where the story has none yet (v246)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    what = "Preview only: nothing was made" if dry else "import" if anything else "import, nothing new"
    split_plan = f"{stamp} · {what}, chapters {part_text or 'all'}\n\n{summary}\n\n{report}\n\n{note}"  # kept on the story, where a wizard step (or the person) reads it before and after importing
    bits = [f"+{len(plan['beats'])} beats, +{len(plan['lines'])} lines" + (f", +{len(plan['chapters'])} chapters" if plan["chapters"] else "") + (f", +{n} character{'' if n == 1 else 's'}{whose}" if (n := of("cast-member")) else "")]
    if plan["updates"]:
        bits.append(f"{len(plan['updates'])} updated")
    if plan["trash"]:
        bits.append("trashed: " + ", ".join(short(s) for s, _ in plan["trash"][:12]) + ("…" if len(plan["trash"]) > 12 else ""))
    if plan["orphans_kept"]:
        bits.append("kept though gone from the script (something was made from them): " + ", ".join(short(s) for s, _ in plan["orphans_kept"][:8]))
    if plan["kept"]:
        bits.append("differ from the script but kept (a picture or recording was made): " + ", ".join(short(s) for s, _ in plan["kept"][:8]))
    entry = ""
    if changed and not dry:
        via = f" · from the Fountain{' (chapters ' + str(part_text) + ')' if parts is not None else ''}"
        entry = f"{stamp} · {'refresh' if refresh else 'add'}{via} · " + " · ".join(bits)
    try:
        if not dry and "music" not in fill_in and _score_waiting(ctx, story, story_data):
            fill_in["music"] = f"{story}-score"
        _save_story(ctx, story_row, {"split_plan": split_plan, **({"format": shape} if took_shape and not dry else {})}, fill_in, entry, title="" if dry else page_title)  # (the shape is put, not filled: the form's default is there already)  # onto the story as it is now: what a person changed while this ran is kept
    except marvin_api.MarvinUnreachable as e:
        raise _LostConnection(wrote, e) from e
    return {"result": result, "log": log}



def _steps_then(story: str, number: str, data: dict, have: dict) -> "list[dict] | None":
    """The steps a beat's Terminal notes gave before a revision replaced its text, from the text and lines it holds now (so a field that still says
    that has not been changed by hand and follows the revision). None when the beat holds no text of its own."""
    if not str(data.get("fountain") or "").strip():
        return None
    held = []
    for i in range(1, 500):
        rec = have.get(f"{story}-line-{number}-{i}")
        if rec is None:
            break
        held.append((str((rec.get("dataJson") or {}).get("text") or ""), str((rec.get("dataJson") or {}).get("fountain") or "")))
    return video_notes.steps_of(video_notes.head_of(str(data["fountain"])), held)


def _write(ctx: Context, types: dict, extra: list, plan: dict, link: list, fill: list, people: list) -> int:
    """An import's writes, in an order a run stopped partway leaves whole: what beats point at (characters, scenes, sounds) and their chapters
    first, then the beats, then their lines, then the changes to what was there. Each record made is made once (`create_entry` looks a lost
    answer up by its slug), and a failure of the line says how many were written (`_LostConnection`)."""
    written = 0

    def patch(record_id: str, body: dict) -> None:
        nonlocal written
        marvin_api.request(ctx.creds, f"/api/platform/entries/{record_id}", method="PATCH", data=json.dumps(body).encode(), content_type="application/json")
        written += 1

    try:
        for type_slug, (slug, title, data) in extra + [("chapter", c) for c in plan["chapters"]] + [("beat", b) for b in plan["beats"]] + [("speech-line", ln) for ln in plan["lines"]]:
            marvin_api.create_entry(ctx.creds, types[type_slug], slug, title, data)
            written += 1
            if written % 10 == 0:
                ctx.note(f"{written} records written")
        for slug, record_id, title, data in plan["updates"]:  # a PATCH replaces dataJson and renames by title unless the slug is named: send both whole
            patch(record_id, {"title": title, "slug": slug, "dataJson": data})
        refreshed = {slug: (title, data) for slug, _id, title, data in plan["updates"]}  # what a record holds after the updates above: the base of any further change to it
        for rec, add in link:  # a beat made before the scenes and sounds were: put it in its scene and place its sounds (a PATCH replaces dataJson, so send it whole)
            title, held = refreshed.get(rec["slug"], (rec.get("title"), rec.get("dataJson") or {}))
            merged = {k: v for k, v in {**held, **add}.items() if not (v is None and k in add)}  # None takes a field out (a transition whose line is gone)
            patch(rec["id"], {"title": title, "slug": rec["slug"], "dataJson": merged})
        for rec, missing in fill:  # a chapter made before chapters held their own text and summary gets them; a PATCH replaces dataJson, so send it whole
            patch(rec["id"], {"title": rec.get("title"), "slug": rec["slug"], "dataJson": {**(rec.get("dataJson") or {}), **missing}})
        for rec, missing in people:  # a Character made before Age and Sex were fields gets them from the screenplay, a Scene what its note says (a PATCH replaces dataJson, so send it whole)
            patch(rec["id"], {"title": rec.get("title"), "slug": rec["slug"], "dataJson": {**(rec.get("dataJson") or {}), **missing}})
        for _slug, record_id in plan["trash"]:  # DELETE moves an entry to the Trash, where it can be restored
            marvin_api.request(ctx.creds, f"/api/platform/entries/{record_id}", method="DELETE")
            written += 1
    except marvin_api.MarvinUnreachable as e:
        raise _LostConnection(written, e) from e
    return written


def _note_estimates(ctx: Context, pulled: dict) -> None:
    """Say which cues on a word were placed from the text because their line's take has no word timings (v211)."""
    if pulled.get("estimated"):
        ctx.note(f"placed from the text, as the take has no word timings: {', '.join(pulled['estimated'][:8])}" + ("…" if len(pulled["estimated"]) > 8 else ""))


def _note_overlaps(ctx: Context, m: manifest.Manifest) -> None:
    """Say which lines a nudge has laid wholly over another (one voice hidden under the other), so a nudge gone too far is seen."""
    for one, other, seconds in manifest.overlaps(manifest.plan(m)):
        ctx.note(f"line {other} lies wholly over line {one} ({seconds:g} s together): check their nudges")


# The copy that goes to Marvin keeps the film's own shape: 720 on the short side (a vertical Short 720x1280, a wide film 1280x720, a square 720x720).
# It was a fixed 720:1280, which squashed a wide film into a vertical frame.
PREVIEW_SCALE = "scale='if(gt(iw,ih),-2,720)':'if(gt(iw,ih),720,-2)'"
# Its encode: at CRF 28 a slow move over a textured still (stars, grain) froze the texture and let it jump, a shimmer; at 22 the copy follows the
# move (on a noisy test still, 0.63 of the motion against 0.26). The cap keeps the worst picture under Marvin's 100 MB upload for a 5-minute film:
# (2.2 + 0.096) Mbit/s x 300 s is about 86 MB; an ordinary story is far under it.
PREVIEW_ENCODE = ["-c:v", "libx264", "-crf", "22", "-preset", "medium", "-maxrate", "2.2M", "-bufsize", "4.4M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k"]


def _keep_subtitles(ctx: Context, story: str, name: str, title: str, text: str) -> "str | None":
    """The captions as a subtitle file (SubRip) kept on the story as `subtitles`, for a platform that takes them as a file; the previous one goes to
    the Trash. Returns the file's asset id. A story with no captions gets none (None), and a failure here never fails a video that was made."""
    if not text.strip():
        return None
    file = ctx.work / f"{name}.srt"
    file.write_text(text, encoding="utf-8")
    try:
        asset = marvin_api.upload_asset(ctx.creds, file, slug=f"{name}-subtitles", name=f"{title}: subtitles", mime="application/x-subrip", description=f"The captions of {title} as a subtitle file.", metadata={"kind": "subtitles", "story": story})
        before = next((((e.get("dataJson") or {}).get("subtitles")) for e in marvin_api.query(ctx.creds, {"entries": story}, limit=1)), None)
        marvin_api.update_entry(ctx.creds, story, {"subtitles": asset["id"]})
        if before and before != asset["id"]:
            try:
                marvin_api.request(ctx.creds, f"/api/platform/assets/{before}", method="DELETE")
            except marvin_api.MarvinError:
                pass  # an old file that cannot be trashed must not fail the render
        ctx.note("kept the captions as a subtitle file on the story")
        return str(asset["id"])
    except marvin_api.MarvinError as e:
        ctx.note(f"could not keep the subtitle file ({e})")
        return None


def _no_stills(shots: list[str]) -> str:
    """A full render's refusal in plain words: every beat that has no picture (a shot is `b` and the beat's number), named once, with what to do."""
    beats = [i[1:] if re.fullmatch(r"b\d\S*", i) else i for i in shots]
    shown = ", ".join(beats[: manifest.MissingStills.SHOWN]) + (f" and {len(beats) - manifest.MissingStills.SHOWN} more" if len(beats) > manifest.MissingStills.SHOWN else "")
    many = len(beats) != 1
    return (
        f"A full render needs a picture on every beat, and {len(beats)} beat{'s have' if many else ' has'} none yet: {shown}. "
        f"Make {'them' if many else 'it'} (a beat that waits for a screenshot, a clip or a console output needs its file: the capture list names each), "
        "or render a draft, which shows a plain card in place of a missing picture."
    )


def _chapter_beats(ctx: Context, story: str, ref: str) -> str:
    """The beats range of the story's chapter `ref` (a quick look at one chapter): what a person typed names the chapter, the beats that name it
    are the range."""
    try:
        chapter = chapters.find_chapter(_all(ctx.creds, {"entry_type": "chapter", "data": {"story": story}}), ref)
        found = _all(ctx.creds, {"entry_type": "beat", "data": {"story": story, "chapter": chapter["slug"]}})
        spec = chapters.beats_of([(b.get("dataJson") or {}).get("number") for b in sorted(found, key=lambda b: str((b.get("dataJson") or {}).get("number") or ""))])
    except chapters.ChapterError as e:
        raise JobError(str(e)) from e
    if not spec:
        raise JobError(f"the chapter “{chapter.get('title') or ref}” has no beats yet: nothing to render")
    return spec


@job_kind(
    "render",
    description="Make a story's video from its approved stills and recorded lines (1080x1920, captions burned in) and keep it on the story as `video`, and as a `render` entry of its own (the story's history of renders). By default a smaller copy (720 on the short side, in the film's own shape) goes to Marvin (its upload limit is 100 MB) and the full-quality file is kept in the worker's output folder; `approve_beats` first marks every beat of the story approved, which is what approving the filmstrip means",
    inputs={
        "story": {"type": "string", "description": "the story entry's slug"},
        "quality": {"type": "string", "required": False, "description": "draft: a quick look to check an overlay or a level (fast encode, a small copy in the film's own shape, replaces the story's video; no full-quality file is kept). preview (default): upload a copy 720 on the short side. full: upload the 1080x1920 file (Marvin refuses an upload over its asset limit, 100 MB by default)"},
        "beats": {"type": "string", "required": False, "description": "only these beats, as a quick look: 3, 2-4, 1,3,5 or 4a (an inserted beat). Always a draft; it is kept as its own video file and a `render` entry of quality look, and never replaces the story's video"},
        "approve_beats": {"type": "string", "required": False, "description": "yes: mark every beat of the story approved before rendering"},
        "chapter": {"type": "string", "required": False, "description": "only this chapter's beats, as a quick look like `beats` (its number, title or slug; `beats` wins when both are given)"},
    },
    produces=["video/mp4"],
    needs=["ffmpeg"],
)
def render_video(job: dict, ctx: Context) -> dict:
    """The story as a vertical narrated video, kept as the story's `video` (the previous one goes to the Trash) and as a `render` entry (the earlier
    render's entry becomes superseded)."""
    story, name, args = story_of(job), job["job"], job.get("args") or {}
    only = str(args.get("beats") or "").strip()  # a quick look at some beats: 3, 2-4, 1,3,5
    if not only and str(args.get("chapter") or "").strip():  # …or at one chapter: its beats, as the range they make
        only = _chapter_beats(ctx, story, str(args["chapter"]))
        ctx.note(f"chapter “{args['chapter']}”: beats {only}")
    if _yes(args.get("approve_beats")) and not only:
        marked = 0
        for beat in marvin_api.query(ctx.creds, {"entry_type": "beat", "data": {"story": story}}, limit=1000):
            if (beat.get("dataJson") or {}).get("status") != "approved":
                marvin_api.update_entry(ctx.creds, beat["slug"], {"status": "approved"})
                marked += 1
        ctx.note(f"marked {marked} beats approved")
    quality = str(args.get("quality") or "preview").strip().lower()
    draft = quality == "draft" or bool(only)  # a quick look: fast encode, a smaller copy, no full-quality file kept (some beats are always one)
    try:  # what a person can fix (no recorded lines, a beat with no still) is said in the job's message, not as a traceback
        pulled = marvin_pull.pull(story, ctx.work / "story", creds=ctx.creds, **({"beats": only} if only else {}), **({"placeholders": True} if draft else {}))
    except marvin_pull.PullError as e:
        raise JobError(str(e)) from e
    ctx.note(f"pulled {pulled['shots']} shots, {pulled['lines']} recorded lines")
    if pulled.get("placeholders"):
        ctx.note(f"no still yet for beat {', '.join(pulled['placeholders'])}: a plain card stands in for it in this draft")
    try:
        m = manifest.load(Path(pulled["manifest"]), probe=ffmpeg.duration)
    except manifest.MissingStills as e:
        raise JobError(_no_stills(e.ids)) from e
    except manifest.ManifestError as e:
        raise JobError(str(e)) from e
    for note in [*pulled.get("notes", []), *m.notes]:  # what was left out and why (a beat's clip that could not be read)
        ctx.note(note)
    _note_overlaps(ctx, m)
    _note_estimates(ctx, pulled)
    full = ctx.work / f"{name}.mp4"
    made = build.render(m, full, draft=draft)
    size_mb = full.stat().st_size / 1e6
    ctx.note(f"rendered {made['measured_seconds']} s, {made['shots']} shots, {size_mb:.0f} MB")
    kept = ""
    out_dir = os.environ.get("STUDIO_OUT_DIR", "").strip()
    if out_dir and not draft:
        try:  # a copy that cannot be kept (a folder the worker may not write to) must not fail a video that was made
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            keep = Path(out_dir) / f"{story}-{name}.mp4"
            shutil.copyfile(full, keep)
            kept = str(keep)
            ctx.note(f"kept the full-quality file at {kept}")
        except OSError as e:
            ctx.note(f"could not keep the full-quality file in {out_dir} ({e.strerror or e}); the video goes to Marvin without it. Make that folder writable by the worker's user")
    upload = full
    if quality != "full":
        upload = ctx.work / f"{name}-preview.mp4"
        ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(full), "-vf", PREVIEW_SCALE, *PREVIEW_ENCODE, "-movflags", "+faststart", str(upload)])
        ctx.note(f"made the smaller copy for Marvin (720 on the short side): {upload.stat().st_size / 1e6:.0f} MB")
    title = m.title or story
    try:
        asset = marvin_api.upload_asset(
            ctx.creds,
            upload,
            slug=f"{name}-video",
            name=f"{title}: video" + (f" (draft of beat {only})" if only else "" if quality == "full" else " (draft)" if draft else " (preview quality)"),
            mime="video/mp4",
            description=f"The video of {title}, rendered from its approved stills and recorded lines.",
            metadata={"kind": "video", "story": story, "seconds": made["measured_seconds"], "shots": made["shots"], "quality": "full" if quality == "full" and not only else "draft" if draft else "preview", **({"beats": only} if only else {})},
        )
    except marvin_api.MarvinError as e:
        raise JobError(f"the video was made but Marvin would not take the upload ({e}). " + (f"The full-quality file is at {kept}. " if kept else "") + "Use quality preview, or raise Marvin's asset size limit") from e
    before = None
    if not only:  # a look at some beats is its own file in the library: it never replaces the story's video
        before = next((((e.get("dataJson") or {}).get("video")) for e in marvin_api.query(ctx.creds, {"entries": story}, limit=1)), None)
        marvin_api.update_entry(ctx.creds, story, {"video": asset["id"]})
    if before and before != asset["id"]:
        try:
            marvin_api.request(ctx.creds, f"/api/platform/assets/{before}", method="DELETE")
        except marvin_api.MarvinError:
            pass  # an old copy that cannot be trashed must not fail a video that was made
    if only:  # looks at some beats pile up: the story's older ones beyond the newest few go to the Trash
        trash_old_looks(ctx, story, asset["id"])
    subtitles = None
    if not only:  # a look at some beats makes no subtitle file of its own
        subtitles = _keep_subtitles(ctx, story, name, title, captions.srt(manifest.plan(m)))
    story_data = (next(iter(marvin_api.query(ctx.creds, {"entries": story}, limit=1)), None) or {}).get("dataJson") or {}
    kept_as = renders.quality_of(quality, draft, only)  # the render is also an entry of its own, whatever happens to the story's video later
    entry = renders.file_render(
        ctx,
        story=story,
        job=name,
        title=title,
        asset=asset["id"],
        subtitles=subtitles,
        seconds=made["measured_seconds"],
        shots=made["shots"],
        quality=kept_as,
        beats=only,
        settings={"captions": str((m.caption or {}).get("style") or "classic") != "none", "format": str(story_data.get("format") or formats.DEFAULT_SHAPE), "size": f"{m.size[0]}x{m.size[1]}", **({"beats": only} if only else {})},
        replaced=before,
    )
    warning = None if only else formats.length_warning(made["measured_seconds"], story_data)  # past what the platform takes, in plain words
    note = f"{made['measured_seconds']} s, {made['shots']} shots." + (f" Full-quality file: {kept}." if kept else "") + (f" {warning}" if warning else "")
    if pulled["not_recorded"]:
        note += f" Not recorded yet, so left out: {', '.join(pulled['not_recorded'])}."
    return {"result": {"video": asset["id"], "url": asset.get("publicUrl"), "seconds": made["measured_seconds"], "shots": made["shots"], "quality": "full" if quality == "full" and not only else "draft" if draft else "preview", "kept": kept, **({"beats": only} if only else {}), **({"render": entry} if entry else {}), **({"warning": warning} if warning else {})}, "log": note}

"""The `transcribe` kind of job: an audio (or video) asset in Marvin to text, with faster-whisper on this machine's CPU. Free: no service, no key.

The text is kept as assets (the words, the words with times, and the same as JSON), named on the job's result, so a transcript is something to open,
download or hand to the next step (a script). The model is read once per worker and cached on disk (`HF_HOME`, a volume in the container), so
only the first job after a new model is chosen waits for a download.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from marvin_worker import marvin_api
from marvin_worker.jobs import Context, JobError, job_kind

# The model (WHISPER_MODEL, default small; WHISPER_THREADS cores, 0 for all), read once per worker and kept, and whether a file has a sound
# stream at all: the Media package's since P6 (mediajobs/transcribe.py, moved there unchanged), so one worker keeps ONE copy of a model for
# these kinds and Media's media-transcribe. The names stay here (`jobs.load_model` is what a test replaces). How the model is run stays
# Studio's own below: `transcribe` runs it without word times and `time-words`/`transcribe-clip` with them, as before.
from mediajobs.recording import HEARD
from mediajobs.transcribe import MODEL, has_sound, load_model

from . import align, text


def transcribe_file(model, audio: Path, out: Path, *, language: str | None = None, hotwords: str | None = None, note=lambda _t: None, every: int = 50) -> dict:
    """Run `model` over `audio`, writing `out`.txt as the segments arrive (a failure part-way leaves what was heard), then the timestamped,
    paragraph and JSON forms. Returns {language, seconds, segments, files}."""
    segments_iter, info = model.transcribe(str(audio), language=language or None, hotwords=hotwords or None, vad_filter=True, beam_size=5)
    note(f"{info.language} ({info.language_probability:.0%}), {info.duration:.0f} s of audio")
    segments: list[dict] = []
    started = time.monotonic()
    partial = out.with_suffix(".txt")
    with partial.open("w", encoding="utf-8") as live:
        for s in segments_iter:
            row = {"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
            segments.append(row)
            live.write(row["text"] + "\n")
            live.flush()
            if len(segments) % every == 0:
                note(f"{s.end:.0f} of {info.duration:.0f} s heard, {time.monotonic() - started:.0f} s in")
    files = {
        "text": partial,
        "timestamped": out.with_name(out.name + ".timestamped.txt"),
        "paragraphs": out.with_name(out.name + ".paragraphs.txt"),
        "json": out.with_name(out.name + ".json"),
    }
    files["timestamped"].write_text(text.timestamped(segments), encoding="utf-8")
    files["paragraphs"].write_text(text.paragraphs(segments), encoding="utf-8")
    files["json"].write_text(json.dumps({"language": info.language, "duration": info.duration, "segments": segments}, ensure_ascii=False), encoding="utf-8")
    return {"language": info.language, "seconds": round(info.duration, 1), "segments": len(segments), "files": files}


MIME = {"text": "text/plain", "timestamped": "text/plain", "paragraphs": "text/plain", "json": "application/json"}
LABEL = {"text": "transcript", "timestamped": "transcript with times", "paragraphs": "transcript in paragraphs", "json": "transcript (JSON)"}


@job_kind(
    "transcribe",
    description="Turn a recording into text with faster-whisper, on this machine's CPU (free). The words, the words with times, the words in paragraphs, and the same as JSON, kept as files. The result names the recording by its asset id (source_id) and name (source_name), whichever of slug or id it was given, so a Transcript can point at it",
    inputs={
        "audio": {"type": "asset", "accepts": ["audio/*", "video/*"], "description": "the recording: an audio or video asset (its slug or id)"},
        "language": {"type": "string", "required": False, "description": "the spoken language as a code, e.g. en; empty to detect it"},
        "hotwords": {"type": "string", "required": False, "description": "names and unusual words to listen for, e.g. the characters' names, so they are spelled right"},
        "model": {"type": "string", "required": False, "description": "tiny, base, small, medium or large-v3 (default small)"},
    },
    produces=["text/plain", "application/json"],
    needs=["python:faster_whisper"],
)
def transcribe(job: dict, ctx: Context) -> dict:
    """An asset's speech as text, kept as assets and named on the job's result, with the recording's own id (`source_id`): the job may be
    asked with a slug, and an asset field (a Transcript's Recording) keeps only an id."""
    args = job.get("args") or {}
    ref, name = str(args.get("audio") or "").strip(), job["job"]
    if not ref:
        raise JobError("transcribe needs an audio asset")
    record = marvin_api.asset(ctx.creds, ref)
    asset_id = str(record.get("id") or ref)
    title = record.get("name") or record.get("slug") or ref
    ext = Path(str(record.get("originalFilename") or "audio.wav")).suffix or ".wav"
    source = ctx.work / f"source{ext}"
    marvin_api.download_asset(ctx.creds, asset_id, source)
    ctx.note(f"downloaded {title} ({source.stat().st_size / 1e6:.1f} MB)")
    model = load_model(str(args.get("model") or MODEL))
    made = transcribe_file(model, source, ctx.work / name, language=str(args.get("language") or "") or None, hotwords=str(args.get("hotwords") or "") or None, note=ctx.note)
    uploaded = {}
    for kind, path in made["files"].items():
        asset = marvin_api.upload_asset(
            ctx.creds,
            path,
            slug=f"{name}-{kind}",
            name=f"{LABEL[kind].capitalize()}: {title}",
            mime=MIME[kind],
            description=f"Speech in {title}, as text (faster-whisper).",
            metadata={"kind": "transcript", "source": asset_id, "derived_from": asset_id, "language": made["language"], "seconds": made["seconds"]},
        )
        uploaded[kind] = {"id": asset["id"], "url": asset.get("publicUrl")}
    ctx.note(f"{made['segments']} segments")
    result = {
        "source_id": asset_id, "source_name": title, "language": made["language"], "seconds": made["seconds"], "segments": made["segments"], "files": uploaded,
        "url": uploaded["paragraphs"]["url"],
    }  # fmt: skip
    return {"result": result, "log": f"{made['segments']} segments, {made['language']}, {made['seconds']} s of audio."}


def heard_words(model, audio: Path, *, language: str | None = None, hotwords: str | None = None) -> tuple[list[dict], str]:
    """Every word faster-whisper hears in `audio` with its own start and end ([{text, start, end}]), and the language."""
    segments, info = model.transcribe(str(audio), language=language or None, hotwords=hotwords or None, vad_filter=True, beam_size=5, word_timestamps=True)
    words = [{"text": str(w.word).strip(), "start": float(w.start), "end": float(w.end)} for s in segments for w in (getattr(s, "words", None) or []) if str(w.word).strip()]
    return words, str(getattr(info, "language", "") or "")


@job_kind(
    "time-words",
    description="Listen to the recording in a take and write when each word is spoken to the recording's metadata, so a caption follows the voice exactly (a take made by ElevenLabs has this already; an uploaded or recorded one does not). The words shown are the line's own written words: what is heard only gives their times",
    inputs={
        "entry": {"type": "string", "description": "the take's slug (or any entry with a recording in its audio field)"},
        "field": {"type": "string", "required": False, "description": "the field holding the recording (audio by default)"},
        "language": {"type": "string", "required": False, "description": "the spoken language as a code, e.g. en; empty to detect it"},
        "model": {"type": "string", "required": False, "description": "tiny, base, small, medium or large-v3 (default small)"},
        "report": {"type": "string", "required": False, "description": "yes to also write what was heard on the entry: the words (heard), the language, the pace (words_per_minute) and how much of the written text was said (match, percent)"},
    },
    produces=[],
    needs=["python:faster_whisper"],
)
def time_words(job: dict, ctx: Context) -> dict:
    """A take's recording → the time of each word of its text, written into the recording's metadata as `words`."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug = str(args.get("entry") or "").strip()
    field = str(args.get("field") or "audio").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the take's slug)")
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    data = row.get("dataJson") or row.get("data") or {}
    held = data.get(field)
    if not held or not isinstance(held, str):
        raise JobError(f"“{slug}” has nothing in “{field}”: record or upload a sound there first")
    script = str(data.get("spoken") or data.get("text") or "").strip()
    if not script and data.get("line"):  # a take says what its line says
        line = next(iter(marvin_api.query(ctx.creds, {"entries": str(data["line"])}, limit=1)), None)
        script = str(((line or {}).get("dataJson") or {}).get("text") or "").strip()
    record = marvin_api.asset(ctx.creds, held)
    ext = Path(str(record.get("originalFilename") or "audio.wav")).suffix or ".wav"
    source = ctx.work / f"timing{ext}"
    marvin_api.download_asset(ctx.creds, record.get("id") or held, source)
    heard, language = heard_words(load_model(str(args.get("model") or MODEL)), source, language=str(args.get("language") or "") or None, hotwords=script or None)
    words = align.script_times(script, heard)
    if not words:
        raise JobError(f"no speech was heard in “{record.get('name') or held}”")
    merged = {**(record.get("metadataJson") or {}), "words": words, "words_from": "faster-whisper", "words_language": language}
    marvin_api.request(ctx.creds, f"/api/platform/assets/{record.get('id') or held}", method="PATCH", data=json.dumps({"metadata": merged}).encode(), content_type="application/json")
    told = ""
    if str(args.get("report") or "").strip().lower() in ("yes", "true", "1"):
        report = {"heard": " ".join(str(h["text"]) for h in heard).strip(), "language": language, "words_per_minute": align.words_per_minute(heard)}
        if script:
            report["match"] = align.match_percent(script, heard)
        marvin_api.update_entry(ctx.creds, slug, report)
        told = f"; {report['words_per_minute']} words a minute" + (f", {report['match']}% of the written words said" if "match" in report else "")
    note = f"{len(words)} words timed in {record.get('name') or held}" + ("" if script else " (heard, as the take has no written text)") + told
    ctx.note(note)
    return {"result": {"entry": slug, "asset": record.get("id") or held, "words": len(words), "language": language, "from_text": bool(script)}, "log": note + "."}


def _clip_now(ctx: Context, slug: str, field: str) -> tuple[dict, str]:
    row = next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)
    if row is None:
        raise JobError(f"no entry “{slug}”")
    return row, str((row.get("dataJson") or row.get("data") or {}).get(field) or "").strip()


@job_kind(
    "transcribe-clip",
    description="Listen to the video in a beat's clip field (faster-whisper, on this machine's CPU, free) and write what is said in it to the beat: the words as text (clip_text) and each word with its start and end in seconds from the start of the recording (clip_words), the same clock as the clip's start and stop fields. A clip with no sound or no speech leaves them empty and says so. Queued by describe-video",
    inputs={
        "entry": {"type": "string", "description": "the beat's slug"},
        "field": {"type": "string", "required": False, "description": "the field holding the video (clip by default)"},
        "clip": {"type": "string", "required": False, "description": "the clip the beat held when this was asked for: a job for a clip since replaced does nothing"},
        "language": {"type": "string", "required": False, "description": "the spoken language as a code, e.g. en; empty to detect it"},
        "model": {"type": "string", "required": False, "description": "tiny, base, small, medium or large-v3 (default small)"},
    },
    produces=[],
    needs=["python:faster_whisper"],
)
def transcribe_clip(job: dict, ctx: Context) -> dict:
    """A beat's clip → what is said in it, as `clip_text` and `clip_words` ([{word, start, end}]) on the beat, while the beat still holds that clip."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    slug, field = str(args.get("entry") or "").strip(), str(args.get("field") or "clip").strip()
    if not slug:
        raise JobError("this kind of job needs args.entry (the beat's slug)")
    _row, held = _clip_now(ctx, slug, field)
    asked = str(args.get("clip") or "").strip() if "clip" in args else held
    if not held or held != asked:
        said = f"Skipped: the clip on {slug} changed after this was asked for; nothing was written."
        return {"result": {"skipped": True, "entry": slug, "summary": said}, "log": said}
    record = marvin_api.asset(ctx.creds, held)
    name = record.get("name") or held
    source = ctx.work / f"clip{Path(str(record.get('originalFilename') or name)).suffix or '.webm'}"
    marvin_api.download_asset(ctx.creds, record.get("id") or held, source)
    words, language = [], ""
    if has_sound(source):
        heard, language = heard_words(load_model(str(args.get("model") or MODEL)), source, language=str(args.get("language") or "") or None)
        words = [{"word": w["text"], "start": round(w["start"], 3), "end": round(w["end"], 3)} for w in heard]
        said = f"{len(words)} words heard in {name} ({language})" if words else f"no speech heard in {name}: What you said stays empty"
    else:
        said = f"{name} has no sound: What you said stays empty"
    ctx.note(said)
    _row, now = _clip_now(ctx, slug, field)
    if now != held:
        said = f"Skipped writing: the clip on {slug} changed while {name} was being listened to."
        return {"result": {"skipped": True, "entry": slug, "summary": said}, "log": said}
    marvin_api.update_entry(ctx.creds, slug, {"clip_text": " ".join(w["word"] for w in words), "clip_words": words})
    return {"result": {"entry": slug, "clip": held, "words": len(words), "language": language}, "log": said + "."}


# ── report-heard: what Media heard in a take, written onto the take ──────────────────────────────────────────────────────────────────────────
OWN_FILE = ("uploaded", "recorded")  # a person's own take: `time-words` listens to it (with the written words as hotwords) and writes the same fields
NOT_SPOKEN = re.compile(r"\[[^\]]*\]|\{[^}]*\}")  # a [tag] or a {speaker} in the words is read by the voice's setup, never said aloud


def _data(row: dict) -> dict:
    return dict(row.get("dataJson") or row.get("data") or {})


def _entry(ctx: Context, slug: str) -> dict | None:
    return next(iter(marvin_api.query(ctx.creds, {"entries": slug}, limit=1)), None)


def _words_asked(ctx: Context, take: dict) -> str:
    """What the take was asked to say, as one line without its tags: its own words (`spoken`), else its line's text, as `time-words` takes them."""
    script = str(take.get("spoken") or "").strip()
    if not script and take.get("line"):
        script = str(_data(_entry(ctx, str(take["line"])) or {}).get("text") or "").strip()
    return re.sub(r"\s+", " ", NOT_SPOKEN.sub(" ", script)).strip()


def _words_of(recording: dict) -> tuple[list[dict], bool]:
    """(the Recording's words as [{text, start, end}], whether they have times). Media keeps the words with their times on the Recording up to a
    limit; past it only the plain text is there, which still gives what was heard and the match, but no pace."""
    words = [w for w in recording.get("words") or [] if isinstance(w, dict) and str(w.get("text") or "").strip()]
    if words:
        return words, True
    return [{"text": t, "start": 0.0, "end": 0.0} for t in str(recording.get("text") or "").split()], False


def _what_was_heard(script: str, heard: list[dict], timed: bool, language: str) -> dict:
    """The fields of a take: the words heard, the language, the pace (words a minute) and how much of the written words were said (percent)."""
    report: dict = {"heard": " ".join(str(h["text"]).strip() for h in heard)}
    if heard and language:
        report["language"] = language
    if heard and timed:
        report["words_per_minute"] = align.words_per_minute(heard)
    if script:
        report["match"] = align.match_percent(script, heard)  # 0 when nothing was heard
    return report


@job_kind(
    "report-heard",
    description="Write what the Media package heard in a take onto the take: the words (heard), the language, the pace (words_per_minute) and how much of the line's written text the take says, in order (match, percent). Nothing is listened to: the words are the take's Recording's (its text and its words with their times), which Media's media-transcribe wrote; the match and the pace are worked out as time-words works them out. Given a Recording, every take that names it is written; given a take, that take. A take is left alone when its file is not the one the Recording heard, and a take someone uploaded or recorded is left to time-words",
    inputs={
        "recording": {"type": "string", "required": False, "description": "the Recording entry's slug: every take that names it in its `recording` field is written"},
        "entry": {"type": "string", "required": False, "description": "or a take's slug: only that take is written, its Recording found from it"},
    },
    produces=[],
    needs=[],
)
def report_heard(job: dict, ctx: Context) -> dict:
    """A Recording heard by Media → its words, the match against the line and the pace on the takes that name it."""
    args = (job.get("args") or {}) if isinstance(job.get("args"), dict) else {}
    rec_slug, take_slug = str(args.get("recording") or "").strip(), str(args.get("entry") or "").strip()
    if not rec_slug and not take_slug:
        raise JobError("this kind of job needs args.recording or args.entry (a Recording's or a take's slug)")
    only = None
    if take_slug:
        only = _entry(ctx, take_slug)
        if only is None:
            raise JobError(f"no take “{take_slug}”")
        rec_slug = rec_slug or str(_data(only).get("recording") or "").strip()
        if not rec_slug:
            raise JobError(f"“{take_slug}” names no Recording yet: Media makes it once the take has its sound (switch on Screenplay: link a take's audio to its recording)")
    recording = _entry(ctx, rec_slug)
    if recording is None:
        raise JobError(f"no Recording “{rec_slug}”")
    rec = _data(recording)
    if rec.get("status") not in HEARD:
        said = f"{rec_slug} is not heard yet (it is {rec.get('status') or 'new'}): nothing written. It is written when Media has heard it"
        return {"result": {"recording": rec_slug, "skipped": True, "summary": said}, "log": said + "."}
    takes = [only] if only is not None else marvin_api.query(ctx.creds, {"entry_type": "take", "data": {"recording": rec_slug}}, limit=50)
    written: list[str] = []
    left_out: list[dict] = []
    told: list[str] = []
    for row in takes:
        slug, take = str(row["slug"]), _data(row)
        if take.get("source") in OWN_FILE:
            left_out.append({"take": slug, "why": "its own file: time-words writes what it says"})
            continue
        if str(take.get("audio") or "") != str(rec.get("asset") or ""):
            left_out.append({"take": slug, "why": "its file is not the one this Recording heard (it changed since)"})
            continue
        script = _words_asked(ctx, take)
        heard, timed = _words_of(rec)
        report = _what_was_heard(script, heard, timed, str(rec.get("language") or ""))
        facts = [f"{report['words_per_minute']} words a minute"] if "words_per_minute" in report else []
        facts += [f"{report['match']}% of the written words said"] if "match" in report else []
        told.append(f"{slug}: " + (", ".join(facts) or "heard") if heard else f"{slug}: nothing was heard")
        if changes := {k: v for k, v in report.items() if take.get(k) != v}:  # an unchanged write would still be an update for every workflow to weigh
            marvin_api.update_entry(ctx.creds, slug, changes)
            written.append(slug)
    said = f"{len(takes)} take(s) name {rec_slug}: " + ("; ".join(told) if told else "none to write") + (f" ({len(left_out)} left alone)" if left_out else "")
    if takes and not written and told:
        said += ": they held it already"
    ctx.note(said)
    return {"result": {"recording": rec_slug, "takes": written, "left_out": left_out, "summary": said}, "log": said + "."}

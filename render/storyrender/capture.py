"""The capture list (v241): the screenshots and clips a story needs, as a table a person can work down, and which of them are already there.

Pure functions over the story's records; the job that reads them from Marvin and writes the list to the story is `jobs.capture_list`."""

from pathlib import Path

from . import manifest, numbering, video_notes
from .marvin_pull import timing_of, transition_of


def _d(row: dict) -> dict:
    return row.get("dataJson") or row.get("data") or row


def seconds_text(seconds: "float | None") -> str:
    """A length or a place on the film as `1:15`; empty when nobody knows."""
    if seconds is None:
        return ""
    total = round(seconds)
    return f"{total // 60}:{total % 60:02d}"


def positions(beats: list[dict], lines_by_beat: dict[str, list[dict]], story: dict) -> dict[str, float]:
    """Where each beat's picture starts on the film, by beat number, as the render lays it (`manifest.plan`), from the lengths of the takes. A beat
    is placed only while every line before it is recorded: the first beat with a line that has no take is the last one placed (it starts where
    the beat before ends, but nobody can say where anything after it falls). Sound effects that ring over are not counted, so a place is the render's to the nearest second or so."""
    shots: list[manifest.Shot] = []
    numbers: list[str] = []
    for beat in sorted(beats, key=lambda b: numbering.order_key(b.get("number"))):
        held = lines_by_beat.get(str(beat.get("slug") or ""), [])
        unknown = any(not float(_d(ln).get("duration_seconds") or 0) for ln in held)  # a line with no take: how long the beat lasts is not known
        timing = timing_of(beat, story)
        transition = transition_of(beat, story)
        lines = [manifest.Line(str(_d(ln).get("text") or ""), duration=float(_d(ln).get("duration_seconds") or 0), nudge=float(_d(ln).get("nudge") or 0)) for ln in held]
        shots.append(
            manifest.Shot(
                id=str(beat.get("number")), still=Path(), hold=float(beat.get("hold_seconds") or 0), lines=lines,
                lead=timing.get("lead", manifest.LEAD), gap=timing.get("gap", manifest.GAP), tail=timing.get("tail", manifest.TAIL),
                **{k: v for k, v in transition.items() if k in ("transition", "transition_seconds")},
            )
        )
        numbers.append(str(beat.get("number")))
        if unknown:
            break  # this beat starts where the ones before it end, but nothing after it can be placed
    if not shots:
        return {}
    timeline = manifest.plan(manifest.Manifest("", (1080, 1920), 30, shots))
    return {number: planned.start for number, planned in zip(numbers, timeline.shots, strict=True)}


def _kind_and_name(beat: dict) -> tuple[str, str]:
    clip = str(beat.get("clip_name") or "").strip()
    return ("clip", clip) if clip else ("screen", str(beat.get("screen") or "").strip())


def rows(beats: list[dict], lines_by_beat: dict[str, list[dict]], story: dict) -> list[dict]:
    """One row for each file to capture, in the order of its first beat: {kind, name, beats, at, seconds, transition, words, have}. A name used by
    several beats (a screen that comes back) is one row naming all of them; it is there when every one of those beats has it."""
    where = positions(beats, lines_by_beat, story)
    out: dict[tuple[str, str], dict] = {}
    for beat in sorted(beats, key=lambda b: numbering.order_key(b.get("number"))):
        if not video_notes.is_captured(beat):
            continue
        kind, name = _kind_and_name(beat)
        number = str(beat.get("number"))
        has = bool(str(beat.get("clip" if kind == "clip" else "still") or "").strip())
        if kind == "clip":
            start, end = beat.get("clip_start"), beat.get("clip_end")
            try:
                seconds = round(float(end) - float(start or 0), 2) if end not in (None, "") else None
            except (TypeError, ValueError):
                seconds = None
        else:
            seconds = float(beat["hold_seconds"]) if beat.get("hold_seconds") not in (None, "") else None
        row = out.setdefault((kind, name), {"kind": kind, "name": name, "beats": [], "at": where.get(number), "seconds": seconds, "transition": str(beat.get("transition") or ""), "words": [], "have": True})
        row["beats"].append(number)
        row["have"] = row["have"] and has
        words = " ".join(str(beat.get("capture") or "").split())
        if words and words not in row["words"]:
            row["words"].append(words)
    return list(out.values())


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def markdown(found: list[dict], title: str, planned: "list[str] | None" = None) -> str:
    """The list as Markdown: a line of counts, then a table with a row for each file."""
    if not found:
        return f"# Capture list: {title}\n\nNothing to capture: no beat names a screenshot or a clip."
    needed = [r for r in found if not r["have"]]
    shots, clips = sum(1 for r in found if r["kind"] == "screen"), sum(1 for r in found if r["kind"] == "clip")
    out = [
        f"# Capture list: {title}",
        "",
        f"{len(needed)} to capture, {len(found) - len(needed)} already there ({shots} screenshot{'s' if shots != 1 else ''}, {clips} clip{'s' if clips != 1 else ''} in all).",
        "Save each screenshot as a PNG and each clip as a WEBM or MP4 with the name given, then upload it into the beat's Still (a screenshot) or Clip (a clip), or into the library under that name or `<story>-<name>` and run this again.",
        "",
        "| Beat | Save as | Kind | Falls at | Seconds | Transition | What to capture | Status |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in found:
        saved = f"`{r['name']}.png`" if r["kind"] == "screen" else f"`{r['name']}.webm`"
        seconds = "" if r["seconds"] is None else f"{r['seconds']:g}"
        out.append(
            f"| {', '.join(r['beats'])} | {saved} | {'screenshot' if r['kind'] == 'screen' else 'clip'} | {seconds_text(r['at'])} | {seconds} | {_cell(r['transition'])} | {_cell(' / '.join(r['words']))} | {'have it' if r['have'] else 'needed'} |"
        )
    if planned:  # where the beats fall against the outline's At notes (the film is not changed by them)
        out += ["", "Planned starts (from the At notes), against where each beat falls on the film:", *[f"- {line}" for line in planned]]
    return "\n".join(out)


def asset_candidates(story: str, name: str) -> list[str]:
    """The names an asset may go by for a file: `<story>-<name>` first, then the bare `<name>`."""
    return [f"{story}-{name}", name]


def find_asset(creds: tuple[str, str], story: str, kind: str, name: str) -> tuple[str, "str | None"]:
    """The library asset for a file to capture: the one whose slug or name is exactly `<story>-<name>`, else `<name>` ("found", its id). More than
    one of the same name is ("ambiguous", None) and is never guessed at; none is ("none", None). A picture is wanted for a screenshot and a video
    for a clip: an asset of the other kind is not a match."""
    import json
    import urllib.parse

    from marvin_worker import marvin_api

    want = "image/" if kind == "screen" else "video/"
    for ref in asset_candidates(story, name):
        found = json.loads(marvin_api.request(creds, "/api/platform/assets?q=" + urllib.parse.quote(ref)))
        hits = [a for a in found if ref in (a.get("slug"), a.get("name")) and str(a.get("mimeType") or want).startswith(want)]
        if len(hits) > 1:
            return "ambiguous", None
        if hits:
            return "found", str(hits[0]["id"])
    return "none", None


def planned_report(beats: list[dict], lines_by_beat: dict[str, list[dict]], story: dict) -> list[str]:
    """For each beat with a planned start (an At note), where it falls on the film against where it was planned: `beat 03 is planned at 0:10 and
    falls at 0:11: 1 s late`. Only beats whose place is known (the lines before them are recorded); nothing is changed by it."""
    where = positions(beats, lines_by_beat, story)
    out: list[str] = []
    for beat in sorted(beats, key=lambda b: numbering.order_key(b.get("number"))):
        planned, number = beat.get("planned_start"), str(beat.get("number"))
        if planned in (None, "") or number not in where:
            continue
        gap = round(where[number] - float(planned))
        verdict = "on time" if gap == 0 else f"{abs(gap)} s {'late' if gap > 0 else 'early'}"
        out.append(f"beat {number} is planned at {video_notes.clock(float(planned))} and falls at {video_notes.clock(where[number])}: {verdict}")
    return out

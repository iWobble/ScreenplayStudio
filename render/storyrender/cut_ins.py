"""Cut-ins (v245) as the story's records say them: which beats are screens or clips that can cut in over the narration, and the move of a whole story
from one way to the other. Pure functions over the beats' data, like `video_notes` (which reads the notes) and `capture`.

A cut-in beat (`cut_in` ticked) keeps everything a Screen or Clip beat has: its screen or clip name, what to capture, its still or clip, its seconds
(`hold_seconds`), its transition. Only how the picture is laid changes (see `manifest.plan`): over the narration for its seconds, adding no time, the
picture before it running on underneath. Nothing makes one by itself on a story that exists: the import ticks `cut_in` on the beats it makes from a
note that gives seconds, and `moves` ticks it on a story already brought in (or unticks it again)."""

from . import numbering


def is_on(value: object) -> bool:
    """Whether a beat's `cut_in` is ticked, as the Timeline reads a checkbox: true, or the text "true" or "yes"."""
    return value is True or value in ("true", "yes")


def _empty(value: object) -> bool:
    return value in (None, "") or (isinstance(value, str) and not value.strip())


def _positive(value: object) -> bool:
    try:
        return float(value) > 0  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def is_picture(beat: dict) -> bool:
    """Whether the beat is a screenshot or a clip someone captures (it names one with a Screen or Clip note)."""
    return any(str(beat.get(k) or "").strip() for k in ("screen", "clip_name"))  # (as video_notes.is_captured: that module reads this one)


def has_seconds(beat: dict) -> bool:
    """Whether the beat says how long its picture is up: a screen's seconds (`hold_seconds`); a clip's too, or the part of the video it plays
    (`clip_end`) or its length once the file is attached (`clip_seconds`). One that says nothing is left alone: nothing says how long it would be up."""
    if _positive(beat.get("hold_seconds")):
        return True
    return bool(str(beat.get("clip_name") or "").strip()) and (not _empty(beat.get("clip_end")) or _positive(beat.get("clip_seconds")))


def asks_for_it(note: dict) -> bool:
    """Whether a Screen or Clip note gives its seconds: `Screen: name | 12s`, or a clip with an `end:` (its part of the video). Such a note, brought in
    fresh, makes a cut-in; one that gives none makes a beat as before."""
    if note["kind"] == "screen":
        return (note.get("seconds") or 0) > 0
    return note.get("end") is not None


def openers(beats: list[dict]) -> set[str]:
    """The numbers of the beats that have nothing to cut over: the first of the film and the first of each chapter. (The beat after a title card is the
    first of the film too: the card is not a beat.) `beats` are in any order."""
    out: set[str] = set()
    before: dict | None = None
    for beat in sorted(beats, key=lambda b: numbering.order_key(b.get("number"))):
        chapter = str(beat.get("chapter") or "").strip()
        if before is None or (chapter and chapter != str(before.get("chapter") or "").strip()):
            out.add(str(beat.get("number")))
        before = beat
    return out


def moves(beats: list[dict], undo: bool = False) -> tuple[list[tuple[dict, dict]], list[str]]:
    """What moving a story over to cut-ins changes: [(beat, its data as it should be)], and the lines to report. Beats are the records' data with their
    `slug`. Making: every screen or clip beat that says its seconds, has no `cut_in` value yet (one a person unticked stays as it is) and has
    something before it to cut over, gets `cut_in` ticked. Undoing: every beat with it ticked has the value taken away (a beat of its own again; the
    next make may tick it once more)."""
    ordered = sorted(beats, key=lambda b: numbering.order_key(b.get("number")))
    first = openers(beats)
    changes: list[tuple[dict, dict]] = []
    said: list[str] = []
    for beat in ordered:
        number = str(beat.get("number"))
        name = str(beat.get("clip_name") or beat.get("screen") or "").strip()
        label = f"beat {number}" + (f" ({name})" if name else "")
        data = {k: v for k, v in beat.items() if k not in ("slug", "title", "_row")}
        if undo:
            if is_on(beat.get("cut_in")):
                data.pop("cut_in")
                changes.append((beat, data))
                said.append(f"{label}: a beat of its own again")
            continue
        if not is_picture(beat):
            continue
        if is_on(beat.get("cut_in")):
            said.append(f"{label}: already cuts in")
        elif not _empty(beat.get("cut_in")):
            said.append(f"{label}: left as it is (Cut in is switched off on it)")
        elif number in first:
            said.append(f"{label}: left as a beat of its own (nothing comes before it to cut over)")
        elif not has_seconds(beat):
            said.append(f"{label}: left as a beat of its own (it says no seconds: give it `| 12s` in its Screen note, or its Seconds)")
        else:
            data["cut_in"] = True
            changes.append((beat, data))
            up = beat.get("hold_seconds") or "its clip's length"
            said.append(f"{label}: now cuts in, up for {up if isinstance(up, str) else f'{float(up):g} s'}")
    return changes, said

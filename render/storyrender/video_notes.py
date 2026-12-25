"""The notes a video script is written with, read into fields and written back (v241): `[[Screen: name | 6s | fade | what to capture | stage: off]]` and
`[[Clip: name | start: 3s | end: 30s | fade | what it shows]]`. Pure functions, no Marvin, like `clip`.

Where a note stands decides whose it is: the notes in a beat's head (its text above its first speech) are the beat's, one after a speech is that
line's. The import fills only what is empty; the complete script writes the note as the writer wrote it while the fields still say what it
says, writes it again from the fields once they differ (keeping the parts typed nowhere, `stage: off`), and from the fields alone for a beat
that has no note. A beat whose record holds none of the fields is exported as before: its note is carried as written."""

import re

from . import fountain as F

KINDS = ("screen", "clip")
_SECONDS = re.compile(r"(\d+(?:\.\d+)?|\.\d+)\s*s?", re.I)
_TRANSITIONS = ("cut", "fade", "dissolve")
_START = re.compile(r"(start|end)\s*:\s*(.*)", re.I | re.S)
_EXTRA = re.compile(r"(stage)\s*:\s*(.*)", re.I | re.S)  # parts typed nowhere in step 1: carried inside the note
_NOTE = re.compile(r"(screen|clip)\s*:\s*(.*)", re.I | re.S)
_PIPE = re.compile(r"(?<!\\)\|")


def split(words: str) -> list[str]:
    """A note's words cut at each bar that has no backslash before it, each part trimmed; `\\|` is a bar in the words."""
    return [p.strip().replace("\\|", "|") for p in _PIPE.split(words)]


def _seconds(part: str) -> "float | None":
    m = _SECONDS.fullmatch(part.strip())
    return float(m.group(1)) if m else None


def _g(x: float) -> str:
    return f"{x:g}"


def _read(kind: str, body: str) -> "dict | None":
    """`Screen:` or `Clip:` words as a note: {kind, name, seconds, start, end, transition, words, extras}; None when it names nothing. Parts after the
    name may come in any order: `Ns`, `start: Ns` and `end: Ns` (a clip), `cut`, `fade` or `dissolve`, a `stage:` part (kept aside, as written)
    and the rest, which is what to capture."""
    parts = split(body)
    name = parts[0] if parts else ""
    if not name or _EXTRA.fullmatch(name) or _START.fullmatch(name):
        return None
    note: dict = {"kind": kind, "name": name, "seconds": None, "start": None, "end": None, "transition": "", "words": "", "extras": [], "bad": []}
    free: list[str] = []
    for part in parts[1:]:
        if not part:
            continue
        timed = _START.fullmatch(part) if kind == "clip" else None
        if timed:
            value = _seconds(timed.group(2))
            if value is None:
                note["bad"].append(part)
            else:
                note[timed.group(1).lower()] = value
        elif _EXTRA.fullmatch(part):
            note["extras"].append(part)
        elif part.lower() in _TRANSITIONS and not note["transition"] and not free:
            note["transition"] = part.lower()
        elif kind == "screen" and note["seconds"] is None and not free and not note["transition"] and (value := _seconds(part)) is not None:
            note["seconds"] = value
        elif kind == "screen" and note["seconds"] is None and not free and not note["transition"] and re.fullmatch(r"[\d.]+\s*[a-z]*", part, re.I):
            note["bad"].append(part)  # looks like a length (`12`, `12 sec`) and is not `12s`: said by the check, kept as words
            free.append(part)
        else:
            free.append(part)
    note["words"] = " | ".join(free)
    return note


def screen_of(words: str) -> "dict | None":
    """A `[[Screen: …]]` note's words (without the brackets) as a note, or None when it is not one that names a screenshot."""
    m = _NOTE.fullmatch(words.strip())
    return _read("screen", m.group(2)) if m and m.group(1).lower() == "screen" else None


def clip_of(words: str) -> "dict | None":
    """The same for a `[[Clip: …]]` note."""
    m = _NOTE.fullmatch(words.strip())
    return _read("clip", m.group(2)) if m and m.group(1).lower() == "clip" else None


def note_of(words: str) -> "dict | None":
    return screen_of(words) or clip_of(words)


# --- where a note stands ------------------------------------------------------------------------------------------------------------------


def head_of(text: str) -> str:
    """A beat's text above its first speech: the picture and the notes before the first speaker's cue. The whole text when nobody speaks."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    in_paragraph = False  # a text line has been seen in this paragraph: the paragraph's first one says what it is
    for n, ln in enumerate(lines):
        if not ln.strip():
            in_paragraph = False
        elif in_paragraph or F._NOTE_LINE.fullmatch(ln) or F._PIC.fullmatch(ln):
            continue
        else:
            in_paragraph = True
            following = lines[n + 1] if n + 1 < len(lines) else ""
            if F._is_character(ln.strip()) and following.strip() and not F._NOTE_LINE.fullmatch(following):
                return "\n".join(lines[:n]) + "\n"
    return "\n".join(lines)


def own(text: str) -> "tuple[dict, str] | None":
    """The beat's own note: the first Screen or Clip note on a line of its own in the beat's head, as a note and the line as written (trimmed)."""
    for ln in head_of(text).split("\n"):
        m = F._NOTE_LINE.fullmatch(ln)
        if m and (note := note_of(m["text"])):
            return note, ln.strip()
    return None


# --- fields -------------------------------------------------------------------------------------------------------------------------------


def is_captured(beat: dict) -> bool:
    """Whether a beat shows a screenshot or a clip someone captures, not a picture the film makes: nothing is drawn for it."""
    return any(str(beat.get(k) or "").strip() for k in ("screen", "clip_name"))


def fields_of(note: dict) -> dict:
    """What a note says, as the beat's fields (only what it says)."""
    out: dict = {"clip_name" if note["kind"] == "clip" else "screen": note["name"]}
    if note["words"]:
        out["capture"] = note["words"]
    if note["kind"] == "screen" and note["seconds"] is not None:
        out["hold_seconds"] = note["seconds"]
    if note["kind"] == "clip":
        for key, field in (("start", "clip_start"), ("end", "clip_end")):
            if note[key] is not None:
                out[field] = note[key]
        out.update(clip_look="full", clip_audio=False)  # played across the frame, its own sound dropped (voice-lab)
    if note["transition"]:
        out["transition"] = note["transition"]
    return out


def _empty(data: dict, key: str) -> bool:
    return data.get(key) in (None, "") or (isinstance(data.get(key), str) and not data[key].strip())


def to_fill(data: dict, text: str) -> dict:
    """What a beat's own Screen or Clip note gives that the beat does not hold yet. A value a person set is never written over; the transition is
    taken only when the beat has no transition line of its own."""
    found = own(text)
    if not found:
        return {}
    out = {k: v for k, v in fields_of(found[0]).items() if _empty(data, k)}
    if "transition" in out and not _empty(data, "transition_text"):
        del out["transition"]
    return out


def attach(imp: dict, plan: "F.Plan") -> None:
    """Fill the records an import is about to make (see `fountain.attach_source`) from each beat's own Screen or Clip note."""
    by_number = {n: b for _c, n, b in plan.rows()}
    for _slug, _title, data in imp["beats"]:
        beat = by_number.get(str(data.get("number")))
        if beat and beat.get("fountain"):
            data.update(to_fill(data, beat["fountain"]))


# --- writing it back ----------------------------------------------------------------------------------------------------------------------


def _agrees(d: dict, note: dict) -> bool:
    """Whether the beat's fields still say what the note says (a value the note does not give is not compared)."""
    want = fields_of(note)
    want.pop("clip_look", None), want.pop("clip_audio", None)  # (the note does not say these: the look is its default)
    if _empty(d, "clip_name" if note["kind"] == "screen" else "screen") is False:
        return False  # the record shows the other kind
    for key, value in want.items():
        have = d.get(key)
        if key in ("hold_seconds", "clip_start", "clip_end"):
            try:
                if abs(float(have) - float(value)) > 1e-6:
                    return False
            except (TypeError, ValueError):
                return False
        elif key == "capture":
            if " ".join(str(have or "").split()) != " ".join(str(value).split()):
                return False
        elif str(have or "").strip().lower() != str(value).strip().lower():
            return False
    if _empty(d, "transition_text") and str(d.get("transition") or "").strip().lower() != note["transition"]:
        return False  # the note is where a beat with no transition line of its own says its transition
    return True


def _from_fields(d: dict, extras: list[str]) -> str:
    clip = not _empty(d, "clip_name")
    parts = [str(d["clip_name" if clip else "screen"]).strip().replace("|", "\\|")]
    if clip:
        for key, label in (("clip_start", "start"), ("clip_end", "end")):
            if not _empty(d, key):
                parts.append(f"{label}: {_g(float(d[key]))}s")
    elif not _empty(d, "hold_seconds") and float(d["hold_seconds"]) > 0:
        parts.append(f"{_g(float(d['hold_seconds']))}s")
    if _empty(d, "transition_text") and str(d.get("transition") or "").strip().lower() in _TRANSITIONS:
        parts.append(str(d["transition"]).strip().lower())
    if str(d.get("capture") or "").strip():
        parts.append(" ".join(str(d["capture"]).split()).replace("|", "\\|"))
    parts += extras
    return f"[[{'Clip' if clip else 'Screen'}: {' | '.join(parts)}]]"


def write(d: dict, text: object) -> tuple[str, str]:
    """What the complete script does with a beat's Screen or Clip note: (the note to write, the line of the text it replaces). Nothing to write
    and nothing to replace ("", "") for a beat that holds none of the fields, and for one whose note still says what the fields say (it is carried
    as written, where it stood)."""
    if not is_captured(d):
        return "", ""
    found = own(str(text or ""))
    if found and _agrees(d, found[0]):
        return "", ""
    return _from_fields(d, found[0]["extras"] if found else []), found[1] if found else ""


# --- the check ---------------------------------------------------------------------------------------------------------------------------


def findings(text: str) -> list[tuple[int, str, str, str]]:
    """What is worth a look in the Screen and Clip notes of a Fountain text: (line, code, problem, fix). Each picture's notes are read as the
    import reads them: one standing in the picture's head is the picture's (the first of them), one after a speech is that line's note and starts
    nothing."""
    out: list[tuple[int, str, str, str]] = []
    lines = F._normal(text).split("\n")
    heads, spoken, in_paragraph = 0, False, False  # in_paragraph: a text line has been seen in this paragraph
    for n, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            in_paragraph = False
            continue
        if F._PIC.fullmatch(ln):
            heads, spoken = 0, False
            continue
        if F._NOTE_LINE.fullmatch(ln):
            m = _NOTE.fullmatch(F._NOTE_LINE.fullmatch(ln)["text"].strip())
            if m:
                out += _judge(n + 1, m.group(1).lower(), m.group(2), spoken, heads)
                heads += 0 if spoken or not _read(m.group(1).lower(), m.group(2)) else 1
            continue
        if in_paragraph:
            continue
        in_paragraph = True  # the paragraph's first line of text says what the paragraph is
        following = lines[n + 1] if n + 1 < len(lines) else ""
        if re.fullmatch(r"={3,}", s) or F._is_scene(s) or s.startswith("#") or F._is_transition(s):
            heads, spoken = 0, False
        elif F._is_character(s) and following.strip() and not F._NOTE_LINE.fullmatch(following):
            spoken = True
        elif spoken:
            heads, spoken = 0, False  # action after a speech is a picture of its own
    return out


def _judge(row: int, kind: str, body: str, spoken: bool, heads: int) -> list[tuple[int, str, str, str]]:
    name = kind.capitalize()
    note = _read(kind, body)
    if note is None:
        return [(row, f"{kind}-unread", f"this [[{name}: note names no file, so nothing is read from it", f"write it as `[[{name}: name | ...]]` with the name the file is saved as")]
    out = [(row, f"{kind}-unread", f"`{bad}` is not a length of time in this [[{name}: note, so it is read as words", "write a length as seconds: `6s` (a clip: `start: 3s | end: 30s`)") for bad in note["bad"]]
    if kind == "clip" and note["start"] is not None and note["end"] is not None and note["end"] <= note["start"]:
        out.append((row, "clip-trim", f"the clip ends at {_g(note['end'])}s, not after it starts at {_g(note['start'])}s", "write the end after the start: `start: 3s | end: 30s`"))
    if spoken:
        out.append((row, "screen-after-speech", f"this [[{name}: note follows a speech, so it is that line's note and starts no picture", "put a `[[Pic]]` note above it, or move it above the speech it belongs to"))
    elif heads:
        out.append((row, "screen-twice", f"this [[{name}: note is a second one in the same picture, so only the first is read", "keep one per picture, or start the next picture with a `[[Pic]]` note"))
    return out

"""The notes a video script is written with, read into fields and written back (v241): `[[Screen: name | 6s | fade | what to capture | stage: off]]` and
`[[Clip: name | start: 3s | end: 30s | fade | what it shows]]`. Pure functions, no Marvin, like `clip`.

Where a note stands decides whose it is: the notes in a beat's head (its text above its first speech) are the beat's, one after a speech is that
line's. The import fills only what is empty; the complete script writes the note as the writer wrote it while the fields still say what it
says, writes it again from the fields once they differ (keeping the parts typed nowhere, `stage: off`), and from the fields alone for a beat
that has no note. A beat whose record holds none of the fields is exported as before: its note is carried as written."""

import json
import re

from . import cut_ins, secret_check
from . import fountain as F
from .manifest import MAX_NUDGE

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
        elif kind == "screen" and note["seconds"] is None and not free and (value := _seconds(part)) is not None:
            note["seconds"] = value
        elif kind == "screen" and note["seconds"] is None and not free and re.fullmatch(r"[\d.]+\s*[a-z]*", part, re.I):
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


# --- Terminal notes (read from the text, in no field) -------------------------------------------------------------------------------------
# `[[Terminal: oc get pods | +4s | mutates | save: pods | expect: every pod Running]]` is a command typed on cue. The import keeps it as text in the
# `fountain` of the beat and the line it stands in, and nothing is made from it yet, so the capture list, the readiness check and a draft's card read it
# from there: what to run, the name its output is saved as, what it should show, and whether it changes anything.

_TERMINAL = re.compile(r"terminal\s*:\s*(.*)", re.I | re.S)
_OFFSET = re.compile(r"[+-]\s*\d+(?:\.\d+)?\s*s?", re.I)  # `+4s`, `-1.2s`, `+0`: when it is typed, which the capture does not need
_TERMINAL_PART = re.compile(r"(save|expect|note)\s*:\s*(.*)", re.I | re.S)
_NOTES = re.compile(r"\[\[(.*?)\]\]", re.S)


def terminal_of(words: str) -> "dict | None":
    """A `[[Terminal: …]]` note's words (without the brackets) as {command, save, expect, note, mutates, derived}; None when it is not one that names a command."""
    m = _TERMINAL.fullmatch(words.strip())
    if not m:
        return None
    parts = split(m.group(1))
    command = parts[0] if parts else ""
    if not command or _OFFSET.fullmatch(command) or _TERMINAL_PART.fullmatch(command):
        return None
    note: dict = {"command": command, "save": "", "expect": "", "note": "", "mutates": False, "derived": False}
    for part in parts[1:]:
        if keyed := _TERMINAL_PART.fullmatch(part):
            note[keyed.group(1).lower()] = keyed.group(2).strip()
        elif part.lower() in ("mutates", "derived"):
            note[part.lower()] = True
    return note


def terminals_in(text: str) -> list[dict]:
    """The Terminal notes in a piece of the Fountain, in the order written."""
    return [note for words in _NOTES.findall(str(text or "")) if (note := terminal_of(words))]


def terminals_of(beat: dict, lines: "list[dict] | tuple" = ()) -> list[dict]:
    """The Terminal notes of a beat: its `terminal_steps` when it holds any (v246: once the import has filled them they are the beat's own, and a person
    may have changed them), else those in its own text (which holds its lines' notes too) and any a line holds that the beat's text does not (a
    beat made before it kept its own text). A note is listed once. `lines` are the lines' data."""
    if typed := typed_steps(beat):
        return [note for step in typed if (note := _note_of_step(step))]
    found = terminals_in(beat.get("fountain") or "")
    for line in lines:
        for note in terminals_in(line.get("fountain") or ""):
            if note not in found:
                found.append(note)
    return found


def terminal_words(note: dict) -> str:
    """What to capture for a Terminal note, in a sentence: the command, what it should show, and a warning when it changes something."""
    out = f"Run “{note['command']}”."
    if note["expect"]:
        out += f" It should show: {note['expect'].rstrip('.')}."
    if note["mutates"]:
        out += " It changes something (mutates): run it only where that is safe."
    return out


def terminal_card(notes: list[dict], *, made: bool = False, slides: "list[str] | tuple" = ()) -> tuple[str, str, str]:
    """What a draft's card shows for a beat that waits for a console output: its name (the names to save as), the words (what each command should
    show, and each text slide to write) and the files to save them as, one text file for each name. With `made` (every output is attached and only the clip
    is missing) the card says which workflow makes the clip instead."""
    saves = list(dict.fromkeys([n["save"] for n in notes if n["save"]] + list(slides)))
    words = " ".join([*(terminal_words(n) for n in notes), *(f"Write the text slide “{name}”." for name in slides)])
    if made:
        return "terminal clip", words, "made by the workflow “Make this story's terminal clips”"
    return ", ".join(saves) or "console output", words, ", ".join(f"{name}.txt" for name in saves) or "a text file (the note gives no name)"


# --- typed steps (v246) -------------------------------------------------------------------------------------------------------------------
# A Terminal, Clear, Slide or Keys note after a line is one step of that beat's terminal clip: what is typed or pressed, and when (seconds after the line
# above starts, as voice-lab's compiler reads it). The import writes the steps to the beat's `terminal_steps` in the terminal worker's own format, each
# `at` saying which line it follows (counting from 1; 0 is the beat's head, where it counts from the picture's start), the words of that line, and the
# offset, so the make step can turn it into seconds once the lines are recorded and a line said twice cannot be mistaken for another. The notes stay in
# the text: both exports write them back as they were written, and the field is the master once the import has filled it. `[[Names: NS=demo | N= -n app]]`
# are the placeholders the commands use, kept on the story as `terminal_vars`.

_STEP = re.compile(r"(terminal|clear|slide|keys)\s*(?::\s*(.*))?", re.I | re.S)
_STEP_OFFSET = re.compile(r"([+-])\s*(\d+(?:\.\d+)?|\.\d+)\s*s?", re.I)
_NAMES = re.compile(r"names\s*:\s*(.*)", re.I | re.S)
_VAR_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SLIDE_COMMAND = re.compile(r"clear\s*;\s*cat\s+(\S+)")  # a Slide note as the terminal worker types it: the hidden step `clear; cat slides/<name>`


def _step_offset(parts: list[str]) -> float:
    """The seconds a Terminal, Clear, Slide or Keys note says (`+4s`, `-1.5s`, `+0`); 0 when it says none."""
    for part in parts:
        if m := _STEP_OFFSET.fullmatch(part):
            return round(float(m.group(2)) * (-1 if m.group(1) == "-" else 1), 4)
    return 0.0


def step_of(words: str) -> "dict | None":
    """A Terminal, Clear, Slide or Keys note's words (without the brackets) as a step of the terminal worker plus the offset the note gives:
    {cmd, save?, expect?, note?, mutates?, derived?, hide?, keys?, offset}. A Terminal note keeps what `terminal_of` reads; a Clear is the hidden `clear`; a
    Slide is the hidden `clear; cat slides/<file>`; Keys is the key. None when it is none of these or names nothing (no command, no file, no key)."""
    m = _STEP.fullmatch(words.strip())
    if not m:
        return None
    kind, body = m.group(1).lower(), m.group(2) or ""
    parts = split(body) if body.strip() else []
    offset = _step_offset(parts)
    if kind == "terminal":
        note = terminal_of(words)
        if note is None:
            return None
        step: dict = {"cmd": note["command"]}
        for key in ("save", "expect", "note"):
            if note[key]:
                step[key] = note[key]
        for key in ("mutates", "derived"):
            if note[key]:
                step[key] = True
    elif kind == "clear":
        step = {"cmd": "clear", "hide": True}
    else:
        first = parts[0] if parts else ""
        if not first or _STEP_OFFSET.fullmatch(first) or _TERMINAL_PART.fullmatch(first):
            return None
        if kind == "slide":
            step = {"cmd": f"clear; cat slides/{first.rsplit('/', 1)[-1]}", "hide": True}
            for part in parts[1:]:
                if (keyed := _TERMINAL_PART.fullmatch(part)) and keyed.group(1).lower() == "note":
                    step["note"] = keyed.group(2).strip()
        else:
            step = {"keys": first}
    return {**step, "offset": offset}


def _anchored(step: dict, line: int, sentence: str) -> dict:
    out = {k: v for k, v in step.items() if k != "offset"}
    return {"at": {"line": line, **({"sentence": sentence} if sentence else {}), "offset": step["offset"]}, **out}


def _sentence(text: str) -> str:
    return " ".join(str(text or "").split())


def steps_of(head: str, lines: "list[tuple[str, str]] | tuple" = ()) -> list[dict]:
    """The steps a beat's notes give, in the order written, each `{"at": {"line", "sentence", "offset"}, ...}`: the notes in the beat's head (`head`: its text
    above its first speech) count from the picture's start (line 0), a note after a line follows that line. `lines` are (the line's words, the line's own
    text with its notes) in order."""
    out = [_anchored(step, 0, "") for words in notes_in(head) if (step := step_of(words))]
    for number, (text, own) in enumerate(lines, 1):
        out += [_anchored(step, number, _sentence(text)) for words in notes_in(trailing(own)) if (step := step_of(words))]
    return out


def names_in(text: str) -> dict[str, str]:
    """The placeholders a script's `[[Names: APP=shop | NS=demo | N= -n app]]` notes give the commands, as {NAME: value} (a later note wins). A value that starts
    with a space keeps it (`N= -n app` is ` -n app`, so `get pods{N}` reads `get pods -n app`); a part with no `=` or a name the worker would refuse is skipped."""
    out: dict[str, str] = {}
    for words in notes_in(text):
        if m := _NAMES.fullmatch(words):
            for field in split(m.group(1)):
                key, eq, value = field.partition("=")
                if eq and _VAR_NAME.fullmatch(key.strip()):
                    out[key.strip()] = value if value.startswith(" ") else value.strip()
    return out


def typed_steps(beat: dict) -> list[dict]:
    """The beat's `terminal_steps` as a list of steps: [] when it holds none (or not a list: a hand-typed text that is not JSON)."""
    raw = beat.get("terminal_steps")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            return []
    return [s for s in raw if isinstance(s, dict)] if isinstance(raw, list) else []


def outputs_of(beat: dict) -> dict[str, str]:
    """The beat's `terminal_outputs` ({save name: the library text asset that is its console output})."""
    raw = beat.get("terminal_outputs")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}
    return {str(k): str(v) for k, v in raw.items() if v} if isinstance(raw, dict) else {}


def _note_of_step(step: dict) -> "dict | None":
    """A step that is a command with an output to capture as the note `terminal_of` reads: not a hidden step, a typed `clear`, a key or a step that carries its own output."""
    if not isinstance(step.get("cmd"), str) or step.get("hide") or step["cmd"].strip() in ("", "clear") or isinstance(step.get("output"), str):
        return None
    return {"command": step["cmd"].strip(), "save": str(step.get("save") or "").strip(), "expect": str(step.get("expect") or ""), "note": str(step.get("note") or ""),
            "mutates": bool(step.get("mutates")), "derived": bool(step.get("derived"))}


def slide_names(steps: list[dict]) -> list[str]:
    """The text slides the steps show, by name without the ending, each once, in order (`clear; cat slides/loop.txt` is `loop`)."""
    found = (SLIDE_COMMAND.fullmatch(str(s.get("cmd") or "").strip()) for s in steps if s.get("hide"))
    return list(dict.fromkeys(m.group(1).rsplit("/", 1)[-1].removesuffix(".txt") for m in found if m))


def slides_in(text: str) -> list[str]:
    """The slides a piece of the Fountain shows, by name without the ending, each once (`[[Slide: loop.txt | +1.5s]]` is `loop`)."""
    steps = [step for words in notes_in(text) if (step := step_of(words))]
    return slide_names(steps)


def slides_of(beat: dict, lines: "list[dict] | tuple" = ()) -> list[str]:
    """The text slides of a beat: from its `terminal_steps` when it holds any, else from the Slide notes in its text and its lines' text."""
    if typed := typed_steps(beat):
        return slide_names(typed)
    out = slides_in(beat.get("fountain") or "")
    for line in lines:
        out += [n for n in slides_in(trailing(line.get("fountain") or "")) if n not in out]
    return list(dict.fromkeys(out))


def is_terminal(beat: dict, lines: "list[dict] | tuple" = ()) -> bool:
    """Whether a beat's picture is a terminal clip: it has steps (typed or in its text), or Terminal or Slide notes. Such a beat is never drawn by the AI."""
    return bool(typed_steps(beat) or terminals_of(beat, lines) or slides_of(beat, lines))


def pending_outputs(beat: dict, notes: list[dict], slides: list[str]) -> list[str]:
    """What a beat's steps still need before its clip can be made: the save names (and slide names) with no text asset in `terminal_outputs`, and a
    command that names no output at all (`(a command with no save: name)`)."""
    have = outputs_of(beat)
    need = [n["save"] for n in notes if n["save"] and n["save"] not in have] + [s for s in slides if s not in have]
    return list(dict.fromkeys(need)) + (["(a command with no save: name)"] if any(not n["save"] for n in notes) else [])


def terminal_to_fill(data: dict, beat: dict, *, was: "list[dict] | None" = None) -> dict:
    """What a beat's Terminal, Clear, Slide and Keys notes give its `terminal_steps`: the steps when the field is empty, and nothing otherwise (a person's
    edit is theirs). `was` is what the beat's text gave before a revision replaced it: a field that still says exactly that has not been touched by hand,
    so it follows the new text. A beat with no such note gets nothing (the field stays absent: a beat with no steps is a beat like any other)."""
    held = _lines_of(beat)
    steps = steps_of(head_of(beat.get("fountain") or ""), [(str(ln.get("text") or ""), str(ln.get("fountain") or "")) for ln in held])
    if not steps:
        return {}
    have = typed_steps(data)
    if have and not (was is not None and have == was):
        return {}
    return {"terminal_steps": steps} if steps != have else {}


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


def _openers(plan: "F.Plan") -> set[str]:
    """The numbers of the beats of a plan with nothing before them to cut over: the first of the story and the first of each chapter."""
    out: set[str] = set()
    before = None
    for n, (chapter, number, _beat) in enumerate(plan.rows()):
        if n == 0 or (chapter is not None and chapter is not before):
            out.add(number)
        before = chapter
    return out


def attach(imp: dict, plan: "F.Plan", story: "dict | None" = None) -> None:
    """Fill the records an import is about to make (see `fountain.attach_source`) from each beat's own notes: its Screen or Clip note, its At and
    Pause notes, and the Pause, Nudge and Fit notes around its lines."""
    by_number = {n: b for _c, n, b in plan.rows()}
    opening = _openers(plan)
    for _slug, _title, data in imp["beats"]:
        beat = by_number.get(str(data.get("number")))
        if beat and beat.get("fountain"):
            data.update(to_fill(data, beat["fountain"]))
            data.update(timing_to_fill(data, beat, story or {}, fresh=True))
            data.update(terminal_to_fill(data, beat))
            found = own(beat["fountain"])
            if found and cut_ins.asks_for_it(found[0]) and str(data.get("number")) not in opening and _empty(data, "cut_in"):
                data["cut_in"] = True  # a screen or clip that gives its seconds, made now, cuts in over the narration (v245); one that exists is never changed by an import
    for slug, _title, data in imp["lines"]:
        m = re.search(r"-line-(.+)-(\d+)$", slug)
        beat = by_number.get(m.group(1)) if m else None
        if beat and 0 < int(m.group(2)) <= len(beat.get("lines") or []):
            data.update(line_to_fill(data, beat, int(m.group(2)) - 1, fresh=True))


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


# --- Pause, At and Fit (v242) ------------------------------------------------------------------------------------------------------------


_NUMBER = r"(\d+(?:\.\d+)?|\.\d+)"
_PAUSE = re.compile(rf"pause\s*:\s*{_NUMBER}\s*s?\s*\.?", re.I)
_FIT = re.compile(rf"fit\s*:\s*{_NUMBER}\s*s?\s*\.?", re.I)
_AT = re.compile(r"at\s*:\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s*(?:\|\s*(.*?))?\s*", re.I | re.S)
_STORY_TAIL = 0.35  # the renderer's own tail (manifest.TAIL), when the story sets none


def notes_in(text: str) -> list[str]:
    """The words of each note standing alone on a line of `text`, in order."""
    return [m["text"].strip() for ln in str(text or "").replace("\r\n", "\n").split("\n") if (m := F._NOTE_LINE.fullmatch(ln))]


def pause_of(words: str) -> "float | None":
    """A `Pause: 3s` note's seconds (the `s` and a full stop are optional); None for any other note."""
    m = _PAUSE.fullmatch(words.strip())
    return float(m.group(1)) if m else None


def pauses(text: str) -> float:
    """The seconds of every Pause note (and Sound note's `hold`) standing alone on a line of `text`, added up."""
    return round(sum(silence_of(w) for w in notes_in(text)), 4)


def fit_of(words: str) -> "float | None":
    """A `Fit: 5s` note's seconds, or None."""
    m = _FIT.fullmatch(words.strip())
    return float(m.group(1)) if m else None


def at_of(words: str) -> "tuple[float, str] | None":
    """An `At: 1:30 | Label` note as (seconds into the film, label); None when it does not say a time as `M:SS` (or `H:MM:SS`)."""
    m = _AT.fullmatch(words.strip())
    if not m or int(m.group(3)) > 59 or (m.group(1) and int(m.group(2)) > 59):
        return None
    return (int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)), (m.group(4) or "").strip()) if m.group(1) else (int(m.group(2)) * 60 + int(m.group(3)), (m.group(4) or "").strip())


def clock(seconds: float) -> str:
    """Seconds as `M:SS` (`H:MM:SS` from an hour)."""
    total = round(seconds)
    return f"{total // 3600}:{total // 60 % 60:02d}:{total % 60:02d}" if total >= 3600 else f"{total // 60}:{total % 60:02d}"


def trailing(line_text: str) -> str:
    """A line's own text after its first line (the speaker's cue): the words, then the notes that follow them up to the next element."""
    return "\n".join(str(line_text or "").replace("\r\n", "\n").split("\n")[1:])


def _lines_of(beat: dict) -> list[dict]:
    return [ln for ln in beat.get("lines") or [] if isinstance(ln, dict)]


def pause_before(beat: dict, index: int) -> float:
    """The Pause notes right before a beat's line (counting from 0): in the beat's head for the first line, else after the line above."""
    held = _lines_of(beat)
    return pauses(head_of(beat.get("fountain") or "")) if index == 0 else pauses(trailing(held[index - 1].get("fountain") or "")) if 0 < index <= len(held) else 0.0


def fit_after(line: dict) -> "float | None":
    """The seconds of the first Fit note after a line's words (it is that line's)."""
    return next((s for w in notes_in(trailing(line.get("fountain") or "")) if (s := fit_of(w)) is not None), None)


def planned_of(text: str) -> "tuple[float, str, str] | None":
    """The beat's own At note: the first in its head that reads, as (seconds, label, the line as written)."""
    for ln in head_of(text).split("\n"):
        m = F._NOTE_LINE.fullmatch(ln)
        if m and (found := at_of(m["text"])):
            return found[0], found[1], ln.strip()
    return None


def timing_to_fill(data: dict, beat: dict, story: dict, *, fresh: bool = False) -> dict:
    """What a beat's Pause and At notes give its fields: `planned_start` (the At note in its head), `tail_seconds` (the story's line tail, else the
    renderer's 0.35 s, and the Pause notes after its last line) and, for a beat nobody speaks in, `hold_seconds` (at least the Pause notes in it).
    Only where empty; a hold a new beat already has from a Hold note stays when it is the longer."""
    out: dict = {}
    text = beat.get("fountain") or ""
    if (at := planned_of(text)) and _empty(data, "planned_start"):
        out["planned_start"] = at[0]
    held = _lines_of(beat)
    if held:
        if (after := pauses(trailing(held[-1].get("fountain") or ""))) and _empty(data, "tail_seconds"):
            try:
                tail = float(story.get("line_tail")) if story.get("line_tail") not in (None, "") else _STORY_TAIL
            except (TypeError, ValueError):
                tail = _STORY_TAIL
            out["tail_seconds"] = round(tail + after, 4)
    elif (silent := pauses(head_of(text))) and (_empty(data, "hold_seconds") or (fresh and float(data.get("hold_seconds") or 0) < silent)):
        out["hold_seconds"] = silent
    return out


def line_to_fill(data: dict, beat: dict, index: int, *, fresh: bool = False) -> dict:
    """What the notes around a beat's line (counting from 0) give its fields: `nudge` (its Nudge note and the Pause notes before it, added up) and
    `fit_seconds` (the Fit note after it), each only where empty (a new line already holds its Nudge note's value: `fresh` adds the pauses to it)."""
    held = _lines_of(beat)
    out: dict = {}
    if (before := pause_before(beat, index)) and (fresh or _empty(data, "nudge")):
        out["nudge"] = max(-MAX_NUDGE, min(MAX_NUDGE, round(float((held[index] if index < len(held) else {}).get("nudge") or 0) + before, 4)))  # (the most a line can be moved)
    if index < len(held) and (fit := fit_after(held[index])) is not None and _empty(data, "fit_seconds"):
        out["fit_seconds"] = fit
    return out


def write_at(d: dict, text: object, title: str) -> tuple[str, str]:
    """The beat's At note for the complete script, as `write` does for a screenshot: (the note to write, the line of the text it replaces). Nothing
    when the beat has no planned start; the note as written while it says the planned start; else `[[At: M:SS | label]]` from the field, with the
    label the written note had (else the scene's title)."""
    if _empty(d, "planned_start"):
        return "", ""
    try:
        want = float(d["planned_start"])
    except (TypeError, ValueError):
        return "", ""
    found = planned_of(str(text or ""))
    if found and abs(found[0] - want) < 0.5:
        return "", ""
    label = (found[1] if found else "") or title
    return f"[[At: {clock(want)}{' | ' + label if label else ''}]]", found[2] if found else ""


def fit_notes(d: dict, notes: list[str], rest: "list[str] | None" = None) -> list[str]:
    """A line's trailing notes for the complete script with its Fit note kept as written while `fit_seconds` says the same, rewritten from the field
    once it differs, and written from the field when there is no note; untouched when the line holds no `fit_seconds`. `rest` is the beat's notes
    the script writes after its last line (a beat whose lines hold no text of their own): a Fit note there that agrees is the line's, as written."""
    if _empty(d, "fit_seconds"):
        return notes
    try:
        want = float(d["fit_seconds"])
    except (TypeError, ValueError):
        return notes

    def fits(note: str) -> "float | None":
        m = re.fullmatch(r"\[\[(.*)\]\]", note, re.S)
        return fit_of(m.group(1)) if m else None

    have = [n for n in notes if fits(n) is not None]
    if have and abs(fits(have[0]) - want) < 0.05:
        return notes
    if not have and any(fits(n) is not None and abs(fits(n) - want) < 0.05 for n in rest or []):
        return notes
    return [f"[[Fit: {_g(want)}s]]", *[n for n in notes if n not in have]]


# --- Sound options (v242) -----------------------------------------------------------------------------------------------------------------

_SOUND = re.compile(r"sound\s*:\s*(.+)", re.I | re.S)


def sound_options(parts: list[str]) -> dict:
    """The options after the words of a `[[Sound: name | wait | hold 4s | trim 5s | +1.5s | vol 0.7 | even | 3s]]` note: `start` (`+1.5s` later, `-0.5s`
    earlier than its place), `volume`, `wait`, `hold` and `trim` (seconds), and `also`: the ones kept as written (`even`, a plain `3s`). `unknown`
    is the parts that are none of these."""
    out: dict = {"start": None, "volume": None, "wait": False, "hold": None, "trim": None, "also": [], "unknown": []}
    for part in (p.strip() for p in parts):
        if not part:
            continue
        if m := re.fullmatch(r"([+-])(\d+(?:\.\d+)?)s", part, re.I):
            out["start"] = float(m.group(2)) * (-1 if m.group(1) == "-" else 1)
        elif m := re.fullmatch(r"vol(?:ume)?\s+(\d+(?:\.\d+)?)", part, re.I):
            out["volume"] = float(m.group(1))
        elif re.fullmatch(r"wait", part, re.I):
            out["wait"] = True
        elif m := re.fullmatch(r"hold\s+(\d+(?:\.\d+)?)s", part, re.I):
            out["hold"] = float(m.group(1))
        elif m := re.fullmatch(r"trim\s+(\d+(?:\.\d+)?)s", part, re.I):
            out["trim"] = float(m.group(1))
        elif re.fullmatch(r"even|\d+(?:\.\d+)?s", part, re.I):
            out["also"].append(part)
        else:
            out["unknown"].append(part)
    return out


def placement_of(opts: dict, bar: bool) -> dict:
    """What a Sound note's options say of the sound's use, as the keys of a placement (`beat.sounds`) or a cue row: `volume` (a gain in the mix,
    not the library Sound's), `ring` (a note with options that does not `wait` plays on over what follows, never lengthening its beat), `wait`
    (stored: the render honours it later), `hold` (also a pause, see `pauses`), `trim`, and `also`. A note with no options gets none."""
    out: dict = {}
    if opts["volume"] is not None:
        out["volume"] = opts["volume"]
    if bar and not opts["wait"]:
        out["ring"] = True
    for key in ("wait", "hold", "trim", "also"):
        if opts[key]:
            out[key] = opts[key]
    return out


def sound_hold(words: str) -> float:
    """The seconds a Sound note holds the film for (`hold 4s`): a pause at that place, as a Pause note is. 0 for any other note."""
    m = _SOUND.fullmatch(words.strip())
    return sound_options(m.group(1).split("|")[1:])["hold"] or 0.0 if m else 0.0


def silence_of(words: str) -> float:
    """The silence a note asks for at its place: a Pause note's seconds, or a Sound note's `hold`."""
    return pause_of(words) or sound_hold(words)


def sound_words(prompt: str, placed: dict, *, nudge: "float | None" = None) -> str:
    """A placement as the Sound note that says it: `[[Sound: name | wait | hold 4s | trim 5s | +1.5s | vol 0.7 | even | 3s]]` (the order voice-lab
    writes them in). A cue row's offset is its `nudge`. The old `[[Sound: words at 1.5s.]]` is the writer's for a placement with none of these."""
    start = placed.get("at") if nudge is None else nudge
    parts = [prompt]
    if placed.get("wait"):
        parts.append("wait")
    if placed.get("hold"):
        parts.append(f"hold {_g(float(placed['hold']))}s")
    if placed.get("trim"):
        parts.append(f"trim {_g(float(placed['trim']))}s")
    if start not in (None, "", 0):
        parts.append(f"{'+' if float(start) > 0 else '-'}{_g(abs(float(start)))}s")
    if placed.get("volume") is not None:
        parts.append(f"vol {_g(float(placed['volume']))}")
    parts += [str(x) for x in placed.get("also") or []]
    if placed.get("ring") and len(parts) == 1:
        parts.append("+0s")  # a note with a bar plays on over what follows: with nothing else to say, it says where it is
    return f"[[Sound: {' | '.join(parts)}]]"


def has_options(placed: dict, nudge: "float | None" = None) -> bool:
    """Whether a placement needs the options form of the note: it holds one of the keys only a note with options sets (a note with a bar always gets
    `ring` or `wait`, so its `vol` and its offset come with it). A placement with only the keys v240 made (`at`, a `volume`) is written as it always was."""
    return any(placed.get(k) not in (None, "", False, []) for k in ("ring", "wait", "hold", "trim", "also")) or bool(nudge)


# --- the check ---------------------------------------------------------------------------------------------------------------------------


def findings(text: str) -> list[tuple[int, str, str, str]]:
    """What is worth a look in the Screen and Clip notes of a Fountain text: (line, code, problem, fix). A Screen or Clip note starts a picture as a
    Pic note does (v242); two with nothing between them are one picture, and only the first is read."""
    out: list[tuple[int, str, str, str]] = []
    lines = F._normal(text).split("\n")
    group, spoken, in_paragraph = None, False, False  # group: the kind of break note ("pic" or "screen") with no picture content since; spoken: a speech in this picture
    for n, ln in enumerate(lines):
        s = ln.strip()
        if not s:
            in_paragraph = False
            continue
        if F._PIC.fullmatch(ln):
            group, spoken = group or "pic", False
            continue
        if F._NOTE_LINE.fullmatch(ln):
            words = F._NOTE_LINE.fullmatch(ln)["text"].strip()
            out += _timing_findings(n + 1, words, spoken)
            out += _terminal_findings(n + 1, words, spoken)
            m = _NOTE.fullmatch(words)
            if m:
                out += _judge(n + 1, m.group(1).lower(), m.group(2), group == "screen")
                if _read(m.group(1).lower(), m.group(2)):
                    group, spoken = "screen", False
            continue
        if in_paragraph:
            continue
        in_paragraph = True  # the paragraph's first line of text says what the paragraph is
        following = lines[n + 1] if n + 1 < len(lines) else ""
        if re.fullmatch(r"={3,}", s):
            group, spoken = group or "pic", False
        elif F._is_scene(s) or s.startswith("#") or F._is_transition(s):
            group, spoken = None, False
        elif F._is_character(s) and following.strip() and not F._NOTE_LINE.fullmatch(following):
            group, spoken = None, True
        else:
            group, spoken = None, False  # action: the picture's words (after a speech, a picture of its own)
    return out


def _timing_findings(row: int, words: str, spoken: bool) -> list[tuple[int, str, str, str]]:
    """What is worth a look in a Pause, At or Fit note: one that gives no time (it stays a plain note), and a Fit with no speech above it."""
    kind = re.match(r"(pause|at|fit|sound)\s*:", words, re.I)
    if not kind:
        return []
    name = kind.group(1).lower()
    if name == "sound":
        unknown = sound_options(words.split("|")[1:])["unknown"]
        return [(row, "sound-option", f"`{unknown[0]}` is not an option of a Sound note, so it is ignored (the options are `+1.5s`, `-0.5s`, `vol 0.7`, `wait`, `hold 4s`, `trim 5s`, `even` and a plain `3s`)", "remove it, or write it as one of those")] if unknown else []
    if name == "pause" and pause_of(words) is None:
        return [(row, "pause-value", f"`[[{words}]]` does not say how long, so it is only a note and adds no silence", "write the seconds: `[[Pause: 3s]]`")]
    if name == "at" and at_of(words) is None:
        return [(row, "at-value", f"`[[{words}]]` is not a time as M:SS, so it is only a note and sets no planned start", "write it as `[[At: 1:30 | Label]]`")]
    if name == "fit" and fit_of(words) is None:
        return [(row, "fit-value", f"`[[{words}]]` does not say how many seconds, so it is only a note", "write the seconds: `[[Fit: 5s]]`")]
    if name == "fit" and not spoken:
        return [(row, "fit-nowhere", "this Fit note has no speech above it in its picture, so it fits nothing", "put it right after the line it is for")]
    return []


TERMINAL_KEYS = ("Ctrl+C", "Enter", "Ctrl+L")  # the keys the terminal worker presses


def _terminal_findings(row: int, words: str, spoken: bool) -> list[tuple[int, str, str, str]]:
    """What is worth a look in a Terminal, Clear, Slide or Keys note (v246): one that names nothing, one with no speech above it in its picture (it is
    counted from the picture's start), a key the worker cannot press, and a command that holds something shaped like a secret."""
    kind = _STEP.fullmatch(words.strip())
    if not kind:
        return []
    name = kind.group(1).capitalize()
    step = step_of(words)
    what = {"Terminal": "a command", "Slide": "a file", "Keys": "a key"}.get(name)
    if step is None:
        if what is None:
            return []
        return [(row, "terminal-unread", f"this [[{name}: note names {what}, so it is only a note and nothing is typed from it", f"write it as `[[{name}: {'ls -l' if name == 'Terminal' else 'loop.txt' if name == 'Slide' else 'Ctrl+C'} | +1s]]`")]
    out: list[tuple[int, str, str, str]] = []
    if not spoken:
        out.append((row, "terminal-head", f"this [[{name}: note has no speech above it in its picture, so its time counts from the start of the picture", "put it right after the line it goes with"))
    if "keys" in step and str(step["keys"]).strip() not in TERMINAL_KEYS:
        out.append((row, "terminal-key", f"the key {step['keys']} is not one the terminal worker presses (it presses {', '.join(TERMINAL_KEYS)})", "use one of those"))
    if "cmd" in step and secret_check.scan(step["cmd"]):
        out.append((row, "terminal-secret", f"this [[{name}: note holds something shaped like a secret ({secret_check.scan(step['cmd'])[0].kind}), and it would be drawn into the film", "mask it in the command (write ****), so no secret is drawn"))
    return out


def _judge(row: int, kind: str, body: str, again: bool) -> list[tuple[int, str, str, str]]:
    name = kind.capitalize()
    note = _read(kind, body)
    if note is None:
        return [(row, f"{kind}-unread", f"this [[{name}: note names no file, so nothing is read from it", f"write it as `[[{name}: name | ...]]` with the name the file is saved as")]
    out = [(row, f"{kind}-unread", f"`{bad}` is not a length of time in this [[{name}: note, so it is read as words", "write a length as seconds: `6s` (a clip: `start: 3s | end: 30s`)") for bad in note["bad"]]
    if kind == "clip" and note["start"] is not None and note["end"] is not None and note["end"] <= note["start"]:
        out.append((row, "clip-trim", f"the clip ends at {_g(note['end'])}s, not after it starts at {_g(note['start'])}s", "write the end after the start: `start: 3s | end: 30s`"))
    if again:
        out.append((row, "screen-twice", f"this [[{name}: note follows another with nothing between them, so they are one picture and only the first is read", "keep one per picture, or put the picture's words (a line, an action) between them"))
    return out

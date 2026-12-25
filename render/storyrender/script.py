"""A story's records → a screenplay: Fountain (plain text, the standard screenplay markup), then a PDF and an HTML page.

The records are the source of truth, so the script is made from them, not written by hand:

    scene            →  a scene heading            .THE MESS #5#     (the number is its first beat's)
    scene place/look →  the first action line      The mess: twin long tables… Lantern-lit evening.
    scene ambience   →  a sound line               SFX: harbour ambience, under the scene
    beat ambience    →  a sound line               SFX: crowd cheer, over the scene's ambience
    beat picture     →  an action line             05 — Medium close-up of the captain, seated.
    beat sounds      →  a sound line               SFX 1.6s: spoon on bowl
    speech line      →  a character cue + text     CAPTAIN / (tired, a little amused) / Make do.
    narrator         →  NARRATOR (V.O.)

`direction` on a line becomes its parenthetical, so what is written for the voice is what a person reads when they record it.
`fountain()` is pure (records in, text out); `pull_records()` reads Marvin; `render()` runs `screenplain` for the PDF and HTML.
"""

import html
import re
import shutil
import subprocess
from pathlib import Path

from . import cards, delivery, video_notes
from . import fountain as fountain_mod
from . import lines as lines_of
from . import numbering

NARRATOR = "narrator"


def _data(row: dict) -> dict:
    return row.get("dataJson") or row.get("data") or {}


def _clean(text: object) -> str:
    """One line of plain text: Fountain reads leading symbols and blank lines as markup, so a stray one is made harmless."""
    return " ".join(str(text or "").split())


_EXTENSION = delivery.EXTENSION


def _speech(ld: dict) -> tuple[str, bool]:
    """The words a line is written with, and whether its tags are in them: the line's delivery text (`Fine. [sighs] Go on.`) when it is the same words
    as the text with tags added, so the Fountain made from the records reads again as the one it came from; otherwise the text alone."""
    spoken = _clean(ld.get("text"))
    tagged = _clean(ld.get("delivery_text"))
    if tagged and delivery.split_tags(tagged)[0] == spoken:
        return tagged, True
    return spoken, False


def _cue_note(cue: dict, sounds: dict, beats: dict) -> str:
    """A cue as the note the import reads back: `[[Sound: clang | Ring | Camera: punch 1.08 | Look: flash]]`, `[[Pic: a probe in dark space]]`. Empty for one
    that says nothing."""
    parts = []
    if cue.get("sound"):
        snd = sounds.get(str(cue["sound"]), {})
        said = _clean(_data(snd).get("prompt")) or _clean(snd.get("title")) or _slug_words(str(cue["sound"]))
        parts.append(f"Sound: {said.rstrip('.')}")
        if cue.get("ring") is True:
            parts.append("Ring")  # beside its Sound: it rings over the beats after it (v225)
    if isinstance(cue.get("camera"), dict) and cue["camera"].get("kind"):
        parts.append(f"Camera: {fountain_mod.camera_words(cue['camera'])}")
    if isinstance(cue.get("look"), dict) and cue["look"].get("kind"):
        parts.append(f"Look: {fountain_mod.look_words(cue['look'])}")  # v218
    if isinstance(cue.get("mix"), dict) and cue["mix"].get("kind"):
        parts.append(f"Mix: {fountain_mod.mix_words(cue['mix'])}")  # v219
    if cue.get("emphasis") is True or isinstance(cue.get("emphasis"), dict):
        scale = cue["emphasis"].get("scale") if isinstance(cue["emphasis"], dict) else None
        parts.append(f"Emphasis: {float(scale):g}" if scale not in (None, "") else "Emphasis")  # v219
    if parts and _nudge(cue.get("nudge")):  # beside its Sound, Camera, Look, Mix or Emphasis (v216)
        parts.append(f"Nudge: {_nudge(cue['nudge'])}")
    if cue.get("pic"):
        shown = _data(beats.get(str(cue["pic"]), {}))
        parts.append(f"Pic: {_clean(shown.get('direction')) or _clean(shown.get('picture'))}".rstrip(": "))
    return f"[[{' | '.join(p.replace(']]', ']').replace('|', '/') for p in parts)}]]" if parts else ""


def _with_cues(words: str, cues: list[dict], sounds: dict, beats: dict) -> str:
    """A line's words with its cue notes put back where they stood: before the word that had that many spoken words before it (a v3 tag such as
    [sighs] is not a spoken word), or after the last."""
    notes = sorted(((int(c.get("word") or 0), note) for c in cues if (note := _cue_note(c, sounds, beats))), key=lambda x: x[0])
    if not notes:
        return words
    tokens, out, spoken = words.split(" "), [], 0
    for token in tokens:
        if not (token.startswith("[") and token.endswith("]")):
            out += [note for at, note in notes if at == spoken]
            spoken += 1
        out.append(token)
    out += [note for at, note in notes if at >= spoken]
    return " ".join(out)


def _dual(ld: dict) -> str:
    """` ^` after the cue of a line spoken at the same time as the one before: Fountain's dual dialogue, on the second speaker's cue. The two speeches
    keep the blank line between them, as the format writes it (screenplain sets them side by side only then)."""
    return " ^" if ld.get("simultaneous") is True or str(ld.get("simultaneous")).lower() == "true" else ""


def _nudge(value: object) -> str:
    """A line's nudge as the Nudge note writes it (`-0.4`), or nothing when it has none."""
    try:
        seconds = float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return ""
    return f"{seconds:g}" if seconds else ""


def _nudge_after(value: object, written: list[str]) -> str:
    """The Nudge note a line needs when the notes written before it (`written`) hold Pause notes: the nudge less what the pauses add up to, so a
    pause as the writer wrote it and the nudge it became are not written twice (v242). A line with no nudge is given none; without a Pause note
    this is `_nudge`."""
    if value in (None, ""):
        return ""
    pause = sum(video_notes.silence_of(m.group(1)) for n in written if (m := re.fullmatch(r"\[\[(.*)\]\]", n.strip(), re.S)))
    if not pause:
        return _nudge(value)
    try:
        left = round(float(value) - pause, 4)
    except (TypeError, ValueError):
        return ""
    return f"{left:g}" if left else ""


def _cue(speaker: str, extension: str = "") -> str:
    name = _clean(speaker).replace("-", " ").upper() or "VOICE"  # a handle of several words (a-deep-voice) is the name they make (A DEEP VOICE)
    if extension:
        return f"{name} ({extension})"
    return f"{name} (V.O.)" if _clean(speaker).lower() == NARRATOR else name


def _deliveries(picture: str) -> list[tuple[str, list[str]]]:
    return delivery.from_note(picture)


def _slug_words(slug: str) -> str:
    return re.sub(r"[-_]+", " ", slug or "").strip()


def _seconds(value: object) -> str:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    return f"{number:g}s"


def _without_lead_heading(picture: str, name: str) -> str:
    """A scene's first picture without the scene's own heading it starts with (`INT. HOLD - NIGHT. Water…` or `Interior: Hold, night. Water…`, for the
    scene named Hold): the exported script writes the heading as a heading, so repeating it in the action would say it twice. A picture that only
    begins like a heading (`EXT. THE GALLEY, a wide shot`) is left as it is."""
    plain = lambda s: " ".join(str(s).replace("\u2019", "'").split())  # noqa: E731
    place = r"\s+".join(re.escape(w) for w in plain(name).split())
    if not place:
        return picture
    kind = rf"(?:{fountain_mod.HEADING_START}\.?\s+|(?:Interior and exterior|Interior|Exterior):\s+)"
    when = rf"(?:\s*[-\u2013\u2014,]\s*(?:{fountain_mod._TIME_WORDS.pattern})[A-Za-z' ]*?)?"  # a time of day or story time, not just any words
    m = re.match(rf"{kind}(?:THE\s+)?{place}{when}\s*\.\s*", plain(picture), re.I)
    return plain(picture)[m.end() :] if m else picture


_KIND_IN_WORDS = re.compile(r"^(?:Interior and exterior|Interior|Exterior):\s+", re.I)
_TIME_AFTER = re.compile(rf",\s*(?:{fountain_mod._TIME_WORDS.pattern})[A-Za-z' ]*$", re.I)


def _place_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower().replace("’", "'").replace("'", "")).strip("-")


def _heading_only(picture: str, scene: dict, scene_slug: str) -> bool:
    """Whether a beat's picture says nothing but its scene's heading: as written (`EXT. INTERSTELLAR SPACE - 2302`, a forced `.HEADING`) or in words
    (`Exterior: Interstellar Space - 2302`, `Interior: Hold, night`), any case, a scene number or a full stop after it. The import gives a beat with no
    action of its own (a Pic note and its lines) that picture; written back as action it would come in again as words of the picture."""
    text = fountain_mod._SCENE_NO.sub("", " ".join(picture.split())).strip().rstrip(".").strip()
    if fountain_mod._is_scene(text):
        place = fountain_mod.place_of(text)
        name = place["name"] if place else ""
    elif kind := _KIND_IN_WORDS.match(text):
        name = _TIME_AFTER.sub("", text[kind.end() :])
    else:
        return False
    key = _place_key(name)
    return bool(key) and (key == _place_key(_clean(scene.get("title"))) or str(scene_slug or "").endswith(f"-{key}") or str(scene_slug or "") == key)


def _info_card_note(d: dict) -> str:
    """A beat's info card as the note the import reads back (`fountain.info_card`): `[[Info card: 2302]]` for a title alone, else `label | title`
    and `| sentence` as far as the last one with words. Nothing for a beat with no card words, or a plain card (its words are written centred)."""
    label, title, text = (_clean(d.get(k)).replace("]]", "]") for k in fountain_mod.INFO_CARD_FIELDS)
    if cards.is_plain(d) or not (label or title or text):
        return ""
    if not label and not text:
        return f"[[Info card: {title}]]"
    slots = [label.replace("|", "/"), title.replace("|", "/"), text]
    while len(slots) > 2 and not slots[-1]:
        slots.pop()
    return f"[[Info card: {re.sub(' {2,}', ' ', ' | '.join(slots)).strip()}]]"


_EXPORTED_NOTE = re.compile(
    r"(?:pic\b|beat\s+[\w.-]+\.(?:\s|$)|scene\s.+?\.\s(?:place|light|set dressing|continuity):|info\s+card\s*:|changes\s*:|hold\s*:|sound\s*:|"
    r"shows\s*:|ambience\s*:|transition\s*:|nudge\s*:)",
    re.I,
)
"""The notes the complete script writes itself (a Pic note, the beat's and the scene's notes, the info card, the changes, holds, sounds, the
ambience): one the text holds of these is written again from the records, never twice."""
_CHARACTER_NOTE = re.compile(r"[A-Z0-9][A-Z0-9 '\u2019.\-]* is \S")  # `[[NARRATOR is Narrator. Role: …]]`, written for each character


def _carried(text: str, drop: "str | tuple[str, ...]" = ()) -> dict[str, list[str]]:
    """The writer's own notes a beat's (or the front matter's) text holds that the complete script does not write itself (`[[Sentence: …]]`,
    `[[Silent on purpose: …]]`, a comment), each alone on its line outside a speech, as written and in order, by where they stand: `before` its
    Pic note (or its picture), `after_pic` right under its Pic note, and `end` after its picture and lines. A scene heading, transition, section or
    page break is the export's own and moves nothing."""
    out: dict[str, list[str]] = {"before": [], "after_pic": [], "end": []}
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    leave = [drop] if isinstance(drop, str) and drop else list(drop)  # `drop`: the first line that is each of these notes is left out (the beat's Screen, Clip and At notes, written again from their fields)
    has_pic = any(fountain_mod._PIC.fullmatch(ln) for ln in lines)
    where, in_speech, start = "before", False, True
    for ln in lines:
        s = ln.strip()
        if not s:
            in_speech, start = False, True
            continue
        if start and fountain_mod._is_character(s):
            in_speech = True  # a speech, up to the next blank line: its notes are the line's, written again from the records
        start = False
        if fountain_mod._PIC.fullmatch(ln) and not in_speech:
            where = "after_pic"
        elif (note := fountain_mod._NOTE_LINE.fullmatch(ln)) and not in_speech:
            words = note["text"].strip()
            if s in leave:
                leave.remove(s)
            elif not (_EXPORTED_NOTE.match(words) or _CHARACTER_NOTE.match(words)):
                out[where].append(s)
        elif not (fountain_mod._is_scene(s) or fountain_mod._is_transition(s) or s.startswith(("#", "=", "==="))):
            if where == "after_pic" or not has_pic:
                where = "end"  # the picture's own words or a speech: what follows is after them
    return out


def _placed(end: list[str], text: object, lines: list[dict]) -> tuple[list[str], list[list[str]], list[str]]:
    """Where the notes `_carried` put `end` (after the beat's picture and lines) stood: those between the picture and the first line (the beat's
    head), those after each line (in that line's own text, up to the next element), and the rest. A note is given to one place only, and only
    when the beat's text still holds it, so nothing is written twice and nothing is lost. A beat whose lines hold no text of their own (made
    before they did, or in the form) gives every note back in `rest`, which is written after the last line as before (v241)."""
    pool = list(end)

    def take(notes: list[str]) -> list[str]:
        got = []
        for note in notes:
            if note in pool:
                pool.remove(note)
                got.append(note)
        return got

    texts = [str(_data(ln).get("fountain") or "") for ln in lines]
    first = next((t for t in texts if t.strip()), "")
    body = str(text or "").replace("\r\n", "\n")
    at = body.find(first.strip("\n").split("\n\n")[0]) if first else -1  # the head is the beat's text above its first line's own (its speech)
    if at < 0:
        return [], [[] for _ in lines], pool
    head = take([n for part in _carried(body[:at]).values() for n in part])
    return head, [take([n for part in _carried(t).values() for n in part]) for t in texts], pool


_OTHER_ENTRY = re.compile(r"([a-z][a-z0-9_]*): (.*)")


def _other_entries(sd: dict) -> list[str]:
    """The title page entries the import kept in `title_page_other` (`staging_rules: …`, `format: Short Screenplay`) written as title page entries
    again, a value of several lines continuing on lines indented by four spaces. A `Format:` the story's own format already says is not written twice."""
    out: list[str] = []
    written = {k for k in ("world", "format", "music", "platform") if _clean(sd.get(k))} | ({"length"} if _seconds(sd.get("target_seconds")) else set())  # the title page entries written from fields above
    skipping = False
    for ln in str(sd.get("title_page_other") or "").split("\n"):
        m = _OTHER_ENTRY.fullmatch(ln)
        if m:
            skipping = m.group(1) in written
            if not skipping:
                out.append(f"{m.group(1).replace('_', ' ').capitalize()}: {m.group(2)}")
        elif ln.strip() and not skipping and out:
            out.append(f"    {ln.strip()}")
    return out


def _heading_line(heading: str, tag: str, scene: dict, when: str = "") -> str:
    """A scene's heading line: `INT. CAPTAIN'S CABIN #2#` when the scene says whether it is inside or outside (its Inside or outside field: the
    other way from what the import reads), else a forced heading (`.CAPTAIN'S CABIN #2#`) as before."""
    prefix = fountain_mod.kind_prefix(_data(scene).get("inside_outside"))
    time = f" - {_clean(when).upper()}" if _clean(when) else ""  # the beat's time of day, as the heading had it
    return f"{prefix} {heading}{time}{tag}" if prefix else f".{heading}{time}{tag}"


def _card_words(d: dict) -> list[str]:
    """The words a beat that shows a plain card puts on it: its title, then its sentence (either may be missing; a blank hold has neither)."""
    return [x for x in (_clean(d.get("info_title")), _clean(d.get("info_text"))) if x] if cards.is_plain(d) else []


def _shown(d: dict) -> str:
    """What the production script says a beat shows: its picture, or for a plain card the words on it."""
    if not cards.is_plain(d):
        return _clean(d.get("picture"))
    words = _card_words(d)
    return "Card: " + " — ".join(words) if words else "A plain card, no words"


def _sound_line(placed: dict, sounds: dict) -> str:
    sound = sounds.get(str(placed.get("sound")), {})
    name = _clean(sound.get("title") or _slug_words(str(placed.get("sound") or ""))) or "sound"
    when = _seconds(placed.get("at"))
    return f"SFX {when}: {name.lower()}" if when else f"SFX: {name.lower()}"


def fountain_as_written(records: dict) -> "str | None":
    """The Fountain the writer wrote, made again from what the records kept of it: the story's front matter (the title page), then each beat's own
    piece in order. The same words in the same order, with one blank line between pieces. None when the story was not made from Fountain (a beat
    holds no text of its own), and then the production script below is the one to make."""
    beats = records.get("beats", [])
    pieces = [str(_data(b).get("fountain") or "") for b in beats]
    if not beats or not all(piece.strip() for piece in pieces):
        return None
    front = str(_data(records["story"]).get("fountain_front") or "")
    return "\n".join(p for p in [front, *pieces] if p.strip()).rstrip("\n") + "\n"


def fountain(records: dict) -> str:
    """The Fountain text for `records`: {"story": row, "scenes": {slug: row}, "beats": [row], "lines": {beat slug: [row]}, "sounds": {slug: row}}."""
    story = records["story"]
    scenes, sounds = records.get("scenes", {}), records.get("sounds", {})
    lines_by_beat = records.get("lines", {})
    out: list[str] = [f"Title: {_clean(story.get('title') or story.get('slug'))}", "Credit: A Storyworld film"]
    seconds = _seconds(_data(story).get("target_seconds"))
    if seconds:
        out.append(f"Notes: about {seconds} long")
    out.append("")  # screenplain starts the script on a new page after the title page by itself (a `===` here would leave a blank one)

    scene_now, bed_now, time_now = None, None, ""
    for beat in records.get("beats", []):
        d = _data(beat)
        number = str(d.get("number") or "").strip()
        scene_slug = d.get("scene")
        when = _clean(d.get("time_of_day"))
        if scene_slug and (scene_slug != scene_now or (when and when != time_now)):  # a new place, or the same place at another time of day
            scene_now, time_now = scene_slug, when
            scene = scenes.get(str(scene_slug), {})
            heading = _clean(scene.get("title") or _slug_words(str(scene_slug))).upper()
            tag = f" #{int(number)}#" if number.isdigit() else ""
            out += [_heading_line(heading, tag, scene, when), ""]
            sd = _data(scene)
            setting = " ".join(x for x in (_clean(sd.get("place")), _clean(sd.get("look"))) if x)
            if setting:
                out += [setting, ""]
            if sd.get("ambience") != bed_now:  # said when the ambience changes, not at every scene that shares it
                bed_now = sd.get("ambience")
                if bed_now:
                    bed = sounds.get(str(bed_now), {})
                    out += [f"SFX: {_clean(bed.get('title') or _slug_words(str(bed_now))).lower()}, under the scene", ""]
        picture = _shown(d)
        out += [f"{number} — {picture}" if picture else f"{number} —", ""]
        for placed in d.get("sounds") if isinstance(d.get("sounds"), list) else []:
            if isinstance(placed, dict) and placed.get("sound"):
                out += [_sound_line(placed, sounds), ""]
        own = _beat_bed(d, scenes, sounds)
        if own:
            where = "over the scene's ambience" if own[1] else "under the beat"
            out += [f"SFX: {own[0].lower()}, {where}", ""]
        for line in lines_by_beat.get(beat.get("slug", ""), []):
            ld = _data(line)
            spoken = _clean(ld.get("text"))
            if not spoken:
                continue
            out.append(_cue(ld.get("speaker") or "", _clean(ld.get("extension"))) + _dual(ld))
            if _clean(ld.get("direction")):
                out.append(f"({_clean(ld['direction']).rstrip('.').lower()})")
            out += [_speech(ld)[0], ""]
    return "\n".join(out).rstrip("\n") + "\n"


def _beat_bed(d: dict, scenes: dict, sounds: dict) -> tuple[str, bool] | None:
    """A beat's own ambience, when it names one other than its scene's: its title, and whether its scene has a bed for it to be laid over (the
    scene's runs on under it). None for a beat that only hears its scene's."""
    own = str(d.get("ambience") or "")
    scene_bed = str(_data(scenes.get(str(d.get("scene")), {})).get("ambience") or "")
    if not own or own == scene_bed:
        return None
    return _clean(sounds.get(own, {}).get("title") or _slug_words(own)), bool(scene_bed)


def _say(label: str, value: object) -> str:
    text = _clean(value)
    return f"{label}: {text.rstrip('.')}." if text else ""


_PLAIN_TRANSITION = {"cut": "CUT TO:", "fade": "FADE TO:", "dissolve": "DISSOLVE TO:"}
"""The plain line for each kind: what is written for a beat whose transition was set by hand, so no longer means what its written line says."""


def _transition_line(d: dict, first: bool) -> str:
    """The transition line written before a beat: the writer's own, as it was, while the beat still plays as it says; the plain line for the beat's
    kind once a person has changed it (or set one where the script had none). Words Fountain would not take for a transition are forced with `>`."""
    text, kind = _clean(d.get("transition_text")), _clean(d.get("transition")).lower()
    if not text and video_notes.is_captured(d):
        return ""  # a screenshot or clip says its own transition in its note (`[[Screen: name | 6s | fade]]`)
    if kind in _PLAIN_TRANSITION and fountain_mod.transition_kind(text) != kind:
        return "FADE IN:" if first and kind == "fade" else _PLAIN_TRANSITION[kind]
    return text if not text or fountain_mod._is_transition(text) else f"> {text}"


def _setting_lines(sd: dict) -> list[str]:
    """The story's own settings for cards and transitions as title page entries (`fountain.story_settings` reads them back): they are not words of
    the screenplay, so they stay out of its body."""
    out: list[str] = []
    for card, label in (("intro", "Title card"), ("outro", "End card")):
        title, subtitle, seconds = _clean(sd.get(f"{card}_title")), _clean(sd.get(f"{card}_subtitle")), _seconds(sd.get(f"{card}_seconds"))
        if title:
            out.append(f"{label}: {title}" + (f" — {subtitle}" if subtitle else "") + (f" ({seconds})" if seconds else ""))
    colours = [x for x in (_clean(sd.get("card_color")), f"text {_clean(sd.get('card_text_color'))}" if _clean(sd.get("card_text_color")) else "") if x]
    if colours:
        out.append("Card colours: " + ", ".join(colours))
    kind = _clean(sd.get("transition")).lower()
    if kind in _PLAIN_TRANSITION and kind != "cut":  # a cut is what a story with no setting does
        out.append(f"Transition: {kind}" + (f" ({_seconds(sd.get('transition_seconds'))})" if _seconds(sd.get("transition_seconds")) else ""))
    return out


def fountain_complete(records: dict) -> str:
    """Everything the records hold, as a Fountain a writer can read, edit and bring in again: the title page (credits, premise, setting, format,
    length, music), each character as a note with their role, costume, props and rules, each scene as a heading with its place, light, set dressing,
    continuity and ambience, each beat as the picture (its Shot direction a `[[Pic: …]]` note above it) with a note of its hold, focus, expression,
    camera move, cast and sounds (its info card and changes as the `[[Info card: …]]` and `[[Changes: …]]` notes the import reads), each spoken line as dialogue with its direction and voice. A page break (`===`) keeps each beat its own picture when
    the Fountain is read again, except above a picture its Pic note starts; notes (`[[ ]]`) keep what has no element of its own, and the writer's own notes
    in the story's and each beat's text are written back where they stood (`_carried`), so nothing a person put into the records is lost in the file."""
    story = records["story"]
    sd = _data(story)
    scenes, sounds, chapters = records.get("scenes", {}), records.get("sounds", {}), records.get("chapters", {})
    lines_by_beat = records.get("lines", {})
    placed = [{**ln, "dataJson": {**_data(ln), "beat": slug}} for slug, held in lines_by_beat.items() for ln in held]  # each line with the beat that holds it
    cue_rows, _unknown = lines_of.cues_by_beat(records.get("beats", []), placed)  # a cue row follows its line, wherever it was left (v221)
    out: list[str] = [f"Title: {_clean(story.get('title') or story.get('slug'))}", f"Credit: {_clean(sd.get('credit')) or 'A Storyworld film'}"]
    for key, label in (("author", "Author"), ("source", "Source"), ("draft_date", "Draft date"), ("contact", "Contact"), ("copyright", "Copyright")):
        raw = [ln.strip() for ln in str(sd.get(key) or "").splitlines() if ln.strip()]
        if len(raw) > 1:  # a value that runs over several lines continues on lines indented by four spaces (a contact's name and address)
            out += [f"{label}:"] + [f"    {ln}" for ln in raw]
        elif _clean(sd.get(key)):
            out.append(f"{label}: {_clean(sd[key])}")
    for key, label in (("premise", "Premise"), ("setting", "Setting"), ("world", "World"), ("format", "Format"), ("music", "Music"), ("platform", "Platform")):
        if _clean(sd.get(key)):
            out.append(f"{label}: {_clean(sd[key])}")
    seconds = _seconds(sd.get("target_seconds"))
    if seconds:
        out.append(f"Length: about {seconds}")
    out += _setting_lines(sd)
    out += _other_entries(sd)  # the title page's own keys the import had no field for, as they were (v241)
    out.append("")
    front = _carried(sd.get("fountain_front"))  # the writer's notes under the title page ([[Production: …]], [[Continuity: …]]), as written
    if any(front.values()):
        out += [*front["before"], *front["after_pic"], *front["end"], ""]
    for ch in records.get("characters", []):  # who is in it, and what is said of each (the cast, costume and props belong to the story, not to a scene)
        cd = _data(ch)
        bits = [x for x in (_say("Role", cd.get("role")), _say("Costume", cd.get("costume")), _say("Props", cd.get("props")), _say("Rules", cd.get("rules")), _say("Played by", cd.get("actor"))) if x]
        out += [f"[[{_clean(cd.get('speaker') or ch.get('title') or '').replace('-', ' ').upper()} is {_clean(ch.get('title'))}. " + " ".join(bits) + "]]", ""]

    scene_now, bed_now, chapter_now, first, time_now = None, None, None, True, ""
    scene_numbers: dict[str, str] = {}
    by_slug = {str(b.get("slug")): b for b in records.get("beats", [])}
    for beat in records.get("beats", []):
        d = _data(beat)
        if isinstance(d.get("starts_during"), dict) and d["starts_during"].get("line"):
            continue  # a picture that comes in at a word of a line: written as the Pic note among that line's words, never as a picture of its own
        number = str(d.get("number") or "").strip()
        chapter_slug = d.get("chapter")
        new_chapter = bool(chapter_slug) and chapter_slug != chapter_now
        scene_slug = d.get("scene")
        when = _clean(d.get("time_of_day"))
        new_scene = bool(scene_slug) and (scene_slug != scene_now or bool(when and when != time_now))  # a new place, or the same place at another time of day
        transition = _transition_line(d, first)
        words = _card_words(d)
        shot = _clean(d.get("direction")).replace("]]", "]")
        screen_note, replaced = video_notes.write(d, d.get("fountain"))  # a screenshot or clip: its note as written while the fields agree, else from the fields (v241)
        at_note, at_replaced = video_notes.write_at(d, d.get("fountain"), _clean((scenes.get(str(scene_slug)) or {}).get("title") or _slug_words(str(scene_slug or ""))))  # and its planned start (v242)
        kept = _carried(d.get("fountain"), tuple(x for x in (replaced, at_replaced) if x))  # the writer's own notes in the beat's text, put back where they stood (v204)
        if at_note:
            kept["before"].insert(0, at_note)  # right under the scene's heading, where the writer put it
        if not first:
            if not new_chapter and not (shot and not words):
                out += ["===", ""]  # each beat is its own picture (a chapter heading starts one itself, and so does a Pic note, as the import reads it)
            if transition:
                out += [transition, ""]  # the transition into this beat (CUT TO:): above a chapter heading, which a transition below it would not leave one
        if new_chapter:
            chapter_now = chapter_slug
            title = _clean((chapters.get(str(chapter_slug)) or {}).get("title") or _slug_words(str(chapter_slug)))
            out += [f"# {title}", ""]
            summary = _clean(_data(chapters.get(str(chapter_slug)) or {}).get("summary"))
            if summary:
                out += [f"= {summary}", ""]  # a section's synopsis, as the writer gave it
        if first and transition:
            out += [transition, ""]  # how the film opens (FADE IN:): below the first chapter's heading, since above it nothing would be in that chapter
        if new_scene:
            scene_now, time_now = scene_slug, when
            scene = scenes.get(str(scene_slug), {})
            heading = _clean(scene.get("title") or _slug_words(str(scene_slug))).upper()
            own = re.sub(r"[^\w.-]", "", _clean(_data(scene).get("number")))  # the scene's own number (1, 1a), else the count of places so far
            scene_numbers[str(scene_slug)] = scene_numbers.get(str(scene_slug)) or own or str(len(scene_numbers) + 1)
            out += [_heading_line(heading, f" #{scene_numbers[str(scene_slug)]}#", scene, when), ""]
            sc = _data(scene)
            said = [x for x in (_say("Place", sc.get("place")), _say("Light", sc.get("look")), _say("Set dressing", sc.get("set_dressing")), _say("Continuity", sc.get("continuity"))) if x]
            if said:
                out += [f"[[Scene {_clean(scene.get('title') or _slug_words(str(scene_slug)))}. " + " ".join(said) + "]]", ""]  # a note: a synopsis would be read as the writer's own
            if sc.get("ambience") != bed_now:
                bed_now = sc.get("ambience")
            if sc.get("ambience"):
                bed = sounds.get(str(sc["ambience"]), {})
                level = f", level {sc['ambience_volume']}" if sc.get("ambience_volume") not in (None, "") else ""
                muffled = ", muffled (indoors)" if sc.get("ambience_muffled") else ""
                out += [f"[[Ambience: {_clean(bed.get('title') or _slug_words(str(sc['ambience'])))}{level}{muffled}. {_clean(_data(bed).get('prompt'))}]]", ""]
        deliveries = _deliveries(_clean(d.get("picture")))  # how each line is said: written again as its extension and parenthetical
        picture = _clean(d.get("picture")).split(" Delivery:")[0].strip()  # and not left in the action
        if new_scene:
            picture = _without_lead_heading(picture, _clean(scene.get("title") or _slug_words(str(scene_slug)))).strip()
        heading_only = bool(picture) and _heading_only(picture, scenes.get(str(scene_slug), {}), str(scene_slug or ""))
        if heading_only:  # its heading (written above, or the scene's) is what the import made of a beat with no action: not words of the picture
            picture = ""
        if picture and (fountain_mod._is_scene(picture) or fountain_mod._is_transition(picture) or picture.isupper() or picture[0] in "@#=~>!."):
            picture = "!" + picture  # forced action: a picture that begins like a heading, a cue or a transition is still only a picture
        if kept["before"]:
            out += ["\n".join(kept["before"]), ""]
        if screen_note:
            kept["after_pic"].insert(0, screen_note)  # right under the Pic note, where the writer put it
        if shot and not words:  # the Shot direction, as the note that gives it when the Fountain is read again (it starts no second picture)
            out += ["\n".join([f"[[Pic: {shot}]]", *kept["after_pic"]]), ""]
        elif kept["after_pic"]:
            out += ["\n".join(kept["after_pic"]), ""]
        if words:  # a plain card: its words centred, which is how a screenplay writes one (and how it is read back), in place of a picture
            out += ["\n".join(f"> {w} <" for w in words), ""]
        elif picture or not (heading_only and (new_scene or shot or any(_clean(_data(ln).get("text")) for ln in lines_by_beat.get(beat.get("slug", ""), [])))):
            out += [picture or f"Beat {number}.", ""]  # (a heading-only beat is started by its heading, its Pic note or its first line: no words needed)
        blank = _say("Shows", cards.PLAIN_CARD) if cards.is_plain(d) and not words else ""  # a card with no words has nothing to centre: the note says it
        own = _beat_bed(d, scenes, sounds)
        level = f", level {d['ambience_volume']}" if own and d.get("ambience_volume") not in (None, "") else ""
        heard = f", {_clean(d.get('ambience_heard')).lower()}" if own and _clean(d.get("ambience_heard")) else ""
        bed = _say("Ambience", f"{own[0]}{level}{heard}, " + ("over the scene's" if own[1] else "under the beat")) if own else ""
        facts = [x for x in (blank, _say("Hold", f"{_seconds(d.get('hold_seconds'))}" if _seconds(d.get("hold_seconds")) else ""), _say("Focus", d.get("focus")), _say("Expression", d.get("expression")), _say("Camera", d.get("move")), _say("Cast", d.get("cast")), _say("Transition", _seconds(d.get("transition_seconds"))), bed, _say("Note", d.get("notes"))) if x]
        out += [f"[[Beat {number}. " + " ".join(facts) + "]]" if facts else f"[[Beat {number}.]]", ""]
        changes = _clean(d.get("changes")).replace("]]", "]")
        out += [x for note in (_info_card_note(d), f"[[Changes: {changes}]]" if changes else "") if note for x in (note, "")]  # notes the import reads back
        written_sounds: list[str] = []  # the Sound notes written with options: one that holds is a pause before the next line (v242)
        for placed in d.get("sounds") if isinstance(d.get("sounds"), list) else []:
            if isinstance(placed, dict) and placed.get("sound"):
                snd = sounds.get(str(placed["sound"]), {})
                sung = re.search(r"Sung, as written:\s*(.+)$", str(_data(snd).get("prompt") or ""), re.S)
                if sung:  # the words that were sung go back as lyrics (a line that starts with ~), not as a sound note
                    out += [f"~ {_clean(sung.group(1)).rstrip(' ~').strip()}", ""]
                    continue
                name, prompt = _clean(snd.get("title") or _slug_words(str(placed["sound"]))), _clean(_data(snd).get("prompt"))
                if video_notes.has_options(placed):  # a sound with options is written with them, as a video script writes it (v242)
                    written_sounds.append(video_notes.sound_words((prompt or name).rstrip("."), placed))
                    out += [written_sounds[-1], ""]
                    continue
                at = f" at {_seconds(placed.get('at'))}" if _seconds(placed.get("at")) else ""
                words = prompt if prompt and prompt.lower().startswith(name.lower().rstrip(".")[:40]) else f"{name}. {prompt}".rstrip(". ") + "."
                out += [f"[[Sound: {words.rstrip('.')}{at}.]]", ""]
        beat_lines = lines_by_beat.get(beat.get("slug", ""), [])
        head_notes, line_notes, kept["end"] = _placed(kept["end"], d.get("fountain"), beat_lines)  # the writer's notes among the lines, back where they stood (v241)
        if head_notes:
            out += ["\n".join(head_notes), ""]
        pre = [*kept["before"], *kept["after_pic"], *written_sounds, *head_notes]  # the notes written since the last line: a Pause among them is part of the next line's nudge (v242)
        for line, notes in zip(beat_lines, line_notes, strict=True):
            ld = _data(line)
            spoken = _clean(ld.get("text"))
            if not spoken:
                if notes:  # a line left out gives its notes to the line before
                    out += ["\n".join(notes), ""]
                    pre += notes
                continue
            notes = video_notes.fit_notes(ld, notes, kept["end"])  # the Fit note after the line: as written while its field agrees (v242)
            who = _clean(ld.get("speaker")).lower()
            said = next((tokens for name, tokens in deliveries if name == who), [])
            if said:
                deliveries.remove(next(x for x in deliveries if x[0] == who))
            ext, noted = delivery.split_tokens(said)  # a line made before it had these fields: read from the note its beat's picture carries
            ext = _clean(ld.get("extension")) or ext
            direction = _clean(ld.get("direction")) or noted
            if nudge := _nudge_after(ld.get("nudge"), pre):
                out += [f"[[Nudge: {nudge}]]", ""]  # a paragraph of its own right before the speaker, which the import reads back as the line's
            out.append(_cue(ld.get("speaker") or "", ext) + _dual(ld))  # `NAME ^`: spoken at the same time as the line before (dual dialogue)
            if direction:
                out.append(f"({direction.rstrip('.').lower()})" if _clean(ld.get("direction")) else f"({direction})")  # a typed direction is lower-cased; the writer's own is as they had it
            words, inline = _speech(ld)
            here = [c for c in cue_rows.get(beat.get("slug", ""), []) if isinstance(c, dict) and c.get("line") == line.get("slug")]
            out.append(_with_cues(words, [c for c in here if not c.get("after")], sounds, by_slug))
            extra = [x for x in (None if inline else _say("Delivery", ld.get("delivery_text")), _say("Voice", ld.get("voice"))) if x]  # (the line's take notes are about the take, not the script: they stay on the record)
            out += ([f"[[{' '.join(extra)}]]"] if extra else []) + [""]
            notes = [*(video_notes.sound_words(_clean(_data(sounds.get(str(c.get("sound")), {})).get("prompt")) or _clean(sounds.get(str(c.get("sound")), {}).get("title")) or str(c.get("sound")), c, nudge=float(c.get("nudge") or 0)) for c in here if c.get("after") and c.get("sound")), *notes]  # a Sound note after its line (v242)
            if notes:
                out += ["\n".join(notes), ""]
            pre = list(notes)
        if kept["end"]:
            out += ["\n".join(kept["end"]), ""]
        first = False
    if _clean(sd.get("end_transition")).lower() == "fade":
        out += ["FADE OUT.", ""]  # after the last beat: how the film ends
    return "\n".join(out).rstrip("\n") + "\n"


_SCENE_ONLY = ("place", "set_dressing", "inside_outside", "continuity", "ambience_muffled", "story_ambience_muffled")


def _is_scene(row: dict, story: str) -> bool:
    """Whether an entry of the story is one of its scenes: it carries a field only a scene has, or an ambience, and it is not a beat or a chapter (by
    their slugs: a beat also has an ambience) nor a line or a take (they name their beat). A scene has a number too (v210), so that tells nothing.
    A scene with no ambience of its own is still a scene (it was left out, and then written as a bare `.HEADING` under its slug)."""
    d = _data(row)
    slug = str(row.get("slug") or "")
    if d.get("story") != story or slug.startswith((f"{story}-beat-", f"{story}-chapter-")) or "beat" in d:
        return False
    return "ambience" in d or any(k in d for k in _SCENE_ONLY)


def pull_records(story: str, creds: tuple[str, str]) -> dict:
    """The story's records from Marvin, in the shape `fountain()` reads."""
    from marvin_worker import marvin_api

    rows = marvin_api.entries(creds)
    story_row = next((e for e in rows if e.get("slug") == story), None)
    if story_row is None:
        raise LookupError(f"no story “{story}” in this workspace")
    beats = sorted((e for e in rows if e.get("slug", "").startswith(f"{story}-beat-") and _data(e).get("story") == story), key=lambda e: numbering.order_key(_data(e).get("number")))
    lines: dict[str, list[dict]] = {}
    for line in lines_of.of_story(rows, story):
        lines.setdefault(str(_data(line).get("beat")), []).append(line)
    return {
        "story": story_row,
        "beats": beats,
        "lines": lines,
        "scenes": {e["slug"]: e for e in rows if _is_scene(e, story)},
        "sounds": {e["slug"]: e for e in rows if e.get("slug", "").find("-sound-") >= 0 or (_data(e).get("story") == story and "kind" in _data(e) and "source" in _data(e))},
        "chapters": {e["slug"]: e for e in rows if e.get("slug", "").startswith(f"{story}-chapter-") and _data(e).get("story") == story},
        "revisions": sorted((e for e in rows if _data(e).get("story") == story and _data(e).get("status") == "applied" and _data(e).get("applied_at")), key=lambda e: float(_data(e).get("number") or 0)),
        "characters": [e for e in rows if _data(e).get("story") == story and "profile" in _data(e) and _data(e).get("cast_id")],  # a character has a profile; a casting (also story + cast_id) does not
        "recordings": recordings_named([ln for group in lines.values() for ln in group], creds),  # the Recordings its lines name (Media package): the breakdown reads a line's length from them
    }


RECORDING_TYPE = "recording"  # the Media package's entry type: one per audio or video file, holding what is known of it
RECORDING_FIELD = "recording"  # a line's field naming the Recording of the file in its `audio` (kept by Media's media-link)
QUERY_MAX = 500  # the most entries Marvin answers one query with


def recordings_named(rows: list[dict], creds: tuple[str, str]) -> dict[str, dict]:
    """The Recordings (Media package) these records name, by slug and by id, in one query (or one per 500). None is asked for when no record
    names one, and a workspace without the Recording type, or a Marvin that does not answer, gives none: each record then keeps its own facts."""
    from marvin_worker import marvin_api

    named = sorted({str(_data(r).get(RECORDING_FIELD) or "").strip() for r in rows} - {""})
    found: dict[str, dict] = {}
    for start in range(0, len(named), QUERY_MAX):
        try:
            got = marvin_api.query(creds, {"entry_type": RECORDING_TYPE, "entries": named[start : start + QUERY_MAX]}, limit=QUERY_MAX)
        except marvin_api.MarvinError:
            break
        found.update({str(key): rec for rec in got for key in (rec.get("slug"), rec.get("id")) if key})
    return found


def _file_id(value: object) -> str:
    """An asset field's value as the id it holds (a field may hold `{"id": ...}`), compared without case or spaces."""
    if isinstance(value, dict):
        value = value.get("id")
    return str(value or "").strip().lower()


def _number(value: object) -> float | None:
    try:
        return None if value in (None, "") else float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def line_seconds(ld: dict, recordings: dict[str, dict]) -> float:
    """How long a line is: its Recording's length when the line names a Recording of the very file in its `audio` (the trust rule, as Media's
    mirror keeps it: a pointer left on another file's Recording is ignored), else the line's own `duration_seconds`, else 0. A Recording that
    does not know its length leaves the line's own."""
    rd = _data(recordings.get(str(ld.get(RECORDING_FIELD) or "").strip()) or {})
    held = _file_id(ld.get("audio"))
    if held and _file_id(rd.get("asset")) == held and (seconds := _number(rd.get("duration_seconds"))) is not None:
        return seconds
    return _number(ld.get("duration_seconds")) or 0.0


def _ids(value: object) -> list[str]:
    """The ids in a beat's `cast` text ("pirate-captain, old-ship-cook")."""
    return [part for part in re.split(r"[,;\s]+", str(value or "")) if part]


def breakdown(records: dict) -> dict:
    """What the script needs, read from the records (the "script breakdown" film crews make): who appears and speaks, where, which sounds.

    {"story", "beats", "seconds_spoken", "target_seconds", "characters": [{"id", "role", "actor", "speaks", "words", "seconds", "beats"}], "locations": [...], "sounds": [...]}
    A character is anyone named as a speaker or on screen (a beat's `cast`); beat numbers are the story's own, so they stay stable when beats are added.
    """
    scenes, sounds = records.get("scenes", {}), records.get("sounds", {})
    lines_by_beat, recordings = records.get("lines", {}), records.get("recordings", {})
    people: dict[str, dict] = {}
    places: dict[str, dict] = {}
    heard: dict[str, dict] = {}
    # One person is one row, however a record names them: a character is named by its id on a beat (`cast`) and by its `speaker` on a speech line.
    named: dict[str, dict] = {}
    for character in records.get("characters", []):
        cd = _data(character)
        cast_id = str(cd.get("cast_id") or character.get("slug") or "").strip()
        if not cast_id:
            continue
        for alias in (cast_id, str(cd.get("speaker") or "").strip().lower()):
            if alias:
                named[alias] = {"id": cast_id, "role": _clean(cd.get("role")), "actor": _clean(cd.get("actor"))}

    def person(name: str) -> dict:
        who = named.get(name) or named.get(name.lower()) or {"id": name, "role": "", "actor": ""}
        return people.setdefault(who["id"], {**who, "speaks": 0, "words": 0, "seconds": 0.0, "beats": []})

    for who in {w["id"]: w for w in named.values()}.values():  # everyone cast in the story is listed, spoken or not
        person(who["id"])

    def mark(item: dict, number: str) -> None:
        if number and number not in item["beats"]:
            item["beats"].append(number)

    total = 0.0
    for beat in records.get("beats", []):
        d = _data(beat)
        number = str(d.get("number") or "").strip()
        for who in _ids(d.get("cast")):
            mark(person(who), number)
        scene_slug = str(d.get("scene") or "")
        if scene_slug:
            scene = scenes.get(scene_slug, {})
            sd = _data(scene)
            where = places.setdefault(scene_slug, {"id": scene_slug, "title": _clean(scene.get("title") or _slug_words(scene_slug)), "place": _clean(sd.get("place")), "look": _clean(sd.get("look")), "ambience": str(sd.get("ambience") or ""), "beats": []})
            mark(where, number)
        for placed in d.get("sounds") if isinstance(d.get("sounds"), list) else []:
            if isinstance(placed, dict) and placed.get("sound"):
                key = str(placed["sound"])
                heard.setdefault(key, {"id": key, "title": _clean(sounds.get(key, {}).get("title") or _slug_words(key)), "beats": []})
                mark(heard[key], number)
        for line in lines_by_beat.get(beat.get("slug", ""), []):
            ld = _data(line)
            if not _clean(ld.get("text")):
                continue
            who = person(str(ld.get("speaker") or "voice").strip().lower())
            who["speaks"] += 1
            who["words"] += len(_clean(ld.get("text")).split())
            seconds = line_seconds(ld, recordings)
            who["seconds"] = round(who["seconds"] + seconds, 2)
            total += seconds
            mark(who, number)
    for place in places.values():
        bed = place["ambience"]
        place["ambience"] = _clean(sounds.get(bed, {}).get("title") or _slug_words(bed)) if bed else ""
    story = records["story"]
    return {
        "story": _clean(story.get("title") or story.get("slug")),
        "beats": len(records.get("beats", [])),
        "seconds_spoken": round(total, 2),
        "target_seconds": _data(story).get("target_seconds"),
        "characters": sorted(people.values(), key=lambda p: (-p["speaks"], p["id"])),
        "locations": list(places.values()),
        "sounds": list(heard.values()),
        "revision": _data(story).get("revision"),
        "revision_date": _data(story).get("revision_date"),
        "revisions": [{"number": _data(r).get("number"), "date": _data(r).get("applied_at"), "note": _clean(_data(r).get("note") or r.get("title")), "same": _data(r).get("same"), "reworded": _data(r).get("reworded"), "new": _data(r).get("new_beats"), "removed": _data(r).get("removed")} for r in records.get("revisions", [])],
    }


def _range(beats: list[str]) -> str:
    return ", ".join(beats) if len(beats) <= 6 else f"{beats[0]}–{beats[-1]} ({len(beats)} beats)"


def breakdown_html(info: dict) -> str:
    """The breakdown as one self-contained page (it previews on the asset's page and prints)."""
    e = html.escape

    def table(heads: list[str], rows: list[list[str]]) -> str:
        if not rows:
            return "<p class='none'>None.</p>"
        head = "".join(f"<th>{e(h)}</th>" for h in heads)
        body = "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in rows)
        return f"<table><tr>{head}</tr>{body}</table>"

    target = _seconds(info.get("target_seconds"))
    summary = f"{info['beats']} beats · {info['seconds_spoken']:g}s of recorded speech" + (f" · aimed at {target}" if target else "") + (f" · {revision_text(info.get('revision'), info.get('revision_date'))}" if info.get("revision") else "")
    characters = table(["Character", "Role", "Actor", "Lines", "Words", "Spoken", "Beats"], [[c["id"], c["role"], c["actor"], c["speaks"], c["words"], f"{c['seconds']:g}s", _range(c["beats"])] for c in info["characters"]])
    locations = table(["Scene", "Place and look", "Ambience", "Beats"], [[p["title"], " ".join(x for x in (p["place"], p["look"]) if x), p["ambience"], _range(p["beats"])] for p in info["locations"]])
    sound_rows = table(["Sound", "Beats"], [[x["title"], _range(x["beats"])] for x in info["sounds"]])
    style = "body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;padding:0 1rem;color:#222}h1{margin-bottom:0}.sub{color:#666;margin-top:.25rem}table{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}th,td{text-align:left;border-bottom:1px solid #ddd;padding:.4rem .6rem;vertical-align:top}th{background:#f4f4f4}@media print{body{margin:0}}"
    title = e(info["story"])
    revisions = ""
    if info.get("revisions"):
        revisions = "<h2>Revisions</h2>" + table(["Revision", "Date", "What changed", "Beats unchanged", "Reworded", "New", "Gone"], [[r["number"], r["date"], r["note"], r["same"], r["reworded"], r["new"] or "", r["removed"]] for r in info["revisions"]])
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title}: script breakdown</title><style>{style}</style></head><body>"
        f"<h1>{title}: script breakdown</h1><p class='sub'>{e(summary)}</p>"
        f"<h2>Characters</h2>{characters}<h2>Locations</h2>{locations}<h2>Sounds</h2>{sound_rows}{revisions}</body></html>\n"
    )


def title_page(text: str) -> dict[str, str]:
    """The title page at the top of Fountain `text` (`Title:`, `Credit:`, `Author:`, `Draft date:`, `Notes:` and any other key), by lower-cased key; a key's
    value may continue on indented lines. It ends at the first blank line."""
    found: dict[str, str] = {}
    key = ""
    for line in text.split("\n"):
        if not line.strip():
            break
        if line[:1] in (" ", "\t") and key:
            found[key] = (found[key] + " " + line.strip()).strip()
            continue
        name, colon, value = line.partition(":")
        if not colon:
            break
        key = name.strip().lower()
        found[key] = value.strip()
    return found


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def revision_text(number: object, date: object) -> str:
    """`Revision 3, 11 November 2026` (the date as the record keeps it: 2026-11-11)."""
    when = ""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:\b.*)?", str(date or "").strip())
    if m:
        when = f"{int(m.group(3))} {_MONTHS[int(m.group(2)) - 1]} {m.group(1)}"
    try:
        n = int(float(str(number)))
    except (TypeError, ValueError):
        return ""
    return f"Revision {n}" + (f", {when}" if when else "")


def stamp_revision(text: str, story: dict) -> str:
    """The Fountain with the story's revision on its title page, where screenplain prints the draft date (and the HTML cover does too): `Draft date: Revision 3,
    11 November 2026`, keeping an earlier draft date beside it. Nothing changes for a story with no revision."""
    d = _data(story)
    stamp = revision_text(d.get("revision"), d.get("revision_date"))
    if not stamp:
        return text
    lines = text.split("\n")
    end = next((i for i, ln in enumerate(lines) if not ln.strip()), len(lines))
    for i in range(end):
        name, colon, value = lines[i].partition(":")
        if colon and name.strip().lower() == "draft date":
            before = value.strip()
            lines[i] = f"Draft date: {stamp}" + (f" (first draft: {before})" if before and "revision" not in before.lower() else "")
            return "\n".join(lines)
    if not lines or not _TITLE_KEY_LINE.match(lines[0]):
        return text  # no title page to put it on
    lines.insert(end, f"Draft date: {stamp}")
    return "\n".join(lines)


_TITLE_KEY_LINE = re.compile(r"^[A-Za-z][A-Za-z ]*:")


def with_title_page(page: str, text: str) -> str:
    """screenplain's HTML leaves out the title page (the PDF has one) and calls the tab "Screenplay": name the page after the
    story and put the title page first, then the script on its own page when printed."""
    info = title_page(text)
    title = info.get("title")
    if not title:
        return page
    safe = html.escape(title)
    extra = "".join(f'<p class="{k.replace(" ", "-")}">{html.escape(info[k])}</p>' for k in ("credit", "author", "source", "draft date", "notes") if info.get(k))
    cover = (
        '<style>.titlepage{text-align:center;margin:0 auto;padding:180pt 0 120pt;font-family:\'Courier Final Draft\',\'Courier Screenplay\',Courier;font-size:12pt}'
        ".titlepage .title{text-transform:uppercase;text-decoration:underline;margin-bottom:24pt}"
        ".titlepage p{margin:0 0 12pt}@media print{.titlepage{page-break-after:always}}</style>"
        f'<div class="titlepage"><p class="title">{safe}</p>{extra}</div>'
    )
    page = page.replace("<title>Screenplay</title>", f"<title>{safe}: script</title>", 1)
    return page.replace("<body>", f"<body>{cover}", 1)


def render(text: str, out: Path, stem: str) -> dict[str, Path]:
    """Write `<stem>.fountain`, and a PDF and an HTML page made from it with screenplain (Courier 12, the standard screenplay layout)."""
    out.mkdir(parents=True, exist_ok=True)
    source = out / f"{stem}.fountain"
    source.write_text(text, encoding="utf-8")
    exe = shutil.which("screenplain")
    if exe is None:
        raise RuntimeError("screenplain is not installed (pip install screenplain)")
    made = {"fountain": source}
    for fmt, extension in (("pdf", "pdf"), ("html", "html")):
        target = out / f"{stem}.{extension}"
        done = subprocess.run([exe, "-f", fmt, str(source), str(target)], capture_output=True, text=True, timeout=120)  # noqa: S603
        if done.returncode != 0:
            raise RuntimeError(f"screenplain {fmt} failed: {(done.stderr or done.stdout).strip()[:300]}")
        if fmt == "html":
            target.write_text(with_title_page(target.read_text(encoding="utf-8"), text), encoding="utf-8")
        made[fmt] = target
    return made

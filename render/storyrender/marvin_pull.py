"""Pull a story's recorded lines out of Marvin and lay them out the way `listen` and `render` read them.

Marvin keeps the story (its beats, its speech lines, the audio of each take). This reads those records with the signed-in
CLI's token (`~/.marvin/credentials.json`, from `marvin auth login`), downloads each recorded take, and writes
`manifest.json` + `audio/<line>.<ext>` (and `stills/<beat>.<ext>` for any beat that has a still). Nothing is written back.
The Marvin calls are `marvin_worker.marvin_api`'s (it names itself to Marvin's edge, which refuses Python's default user agent).
"""

import json
import re
from pathlib import Path

from marvin_worker import marvin_api

from . import camera, captions, cards, cut_ins, ffmpeg, formats, manifest, numbering, video_notes
from . import clip as clips
from . import lines as lines_of

CREDENTIALS = Path.home() / ".marvin" / "credentials.json"


class PullError(RuntimeError):
    pass

DEFAULT_HOLD = 4.0  # seconds a beat with a picture and no words or sound plays, the default the Timeline draws it at


def credentials(path: Path = CREDENTIALS) -> tuple[str, str]:
    try:
        raw = json.loads(path.read_text())
        return str(raw["apiUrl"]).rstrip("/"), str(raw["userToken"])
    except (OSError, KeyError, json.JSONDecodeError) as e:
        raise PullError(f"can't read Marvin credentials from {path} ({e}); run `marvin auth login`") from e


def _extension(mime: str | None, fallback: str) -> str:
    return {
        "audio/mpeg": "mp3", "audio/wav": "wav", "audio/ogg": "ogg", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
        "video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov", "image/gif": "gif", "image/apng": "apng", "image/vnd.mozilla.apng": "apng",
    }.get(
        (mime or "").split(";")[0].lower(), fallback
    )


def _fetch_asset(creds: tuple[str, str], asset_id: str, dest_stem: Path, fallback_ext: str) -> Path:
    return _fetch_asset_with_record(creds, asset_id, dest_stem, fallback_ext)[0]


def _fetch_asset_with_record(creds: tuple[str, str], asset_id: str, dest_stem: Path, fallback_ext: str) -> tuple[Path, dict]:
    """The asset's file, and its record (its metadata holds what the recording knows about itself)."""
    record = marvin_api.asset(creds, asset_id)
    dest = dest_stem.with_suffix("." + _extension(record.get("mimeType"), fallback_ext))
    marvin_api.download_asset(creds, asset_id, dest)
    return dest, record


def chapter_rows(rows: list[dict], story: str, data) -> list[dict]:
    """The story's chapters, in order: `{"id": slug, "title"}` for each `chapter` entry that names this story (chapter 2 before chapter 10)."""
    own = [e for e in rows if data(e).get("story") == story and e.get("slug", "").startswith(f"{story}-chapter-")]
    own.sort(key=lambda e: (float(data(e).get("number")) if str(data(e).get("number") or "").replace(".", "", 1).isdigit() else float("inf"), e["slug"]))
    return [{"id": e["slug"], "title": e.get("title") or e["slug"]} for e in own]


_BEAT_NUMBER = re.compile(r"^0*(\d+)([a-z]*)$")
_BEAT_RANGE = re.compile(r"^0*(\d+)\s*-\s*0*(\d+)$")


def beat_chooser(spec: str | None):
    """Which beats a draft is for, from a person's words: `3`, `2-4`, `1,3,5` or `4a` (an inserted beat). A number with no letter takes the
    beat and the ones inserted after it (`4` is 04 and 04a); a range is by number. Returns a test on a beat's number, or None for every beat."""
    tokens = [t for t in re.split(r"[,\s]+", (spec or "").strip().lower()) if t]
    if not tokens:
        return None
    singles: set[tuple[int, str]] = set()
    whole: set[int] = set()
    spans: list[tuple[int, int]] = []
    for token in tokens:
        if m := _BEAT_RANGE.match(token):
            spans.append((int(m.group(1)), int(m.group(2))))
        elif m := _BEAT_NUMBER.match(token):
            (singles.add((int(m.group(1)), m.group(2))) if m.group(2) else whole.add(int(m.group(1))))
        else:
            raise PullError(f"“{token}” is not a beat: use a number (3), a range (2-4), a list (1,3,5) or an inserted beat (4a)")

    def wants(number: object) -> bool:
        m = _BEAT_NUMBER.match(str(number or "").strip().lower())
        if not m:
            return False
        n, suffix = int(m.group(1)), m.group(2)
        return n in whole or (n, suffix) in singles or any(low <= n <= high for low, high in spans)

    return wants


PLACEHOLDER_SIZE = (1080, 1920)


def _placeholder(path: Path, number: str, size: tuple[int, int] = PLACEHOLDER_SIZE) -> Path:
    """A plain card standing in for a beat that has no still yet, so a draft can still be watched for timing, sound and overlays."""
    label = f"Beat {number}".replace("'", "").replace(":", "").replace("\\", "")
    path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x2b2b2b:s={size[0]}x{size[1]}",
            "-vf", f"drawtext=text='{label}':fontcolor=white@0.85:fontsize=110:x=(w-text_w)/2:y=(h-text_h)/2-60,"
            "drawtext=text='no still yet':fontcolor=white@0.55:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2+90",
            "-frames:v", "1", str(path),
        ]
    )  # fmt: skip
    return path


def pull(story: str, out: Path, *, creds: tuple[str, str] | None = None, beats: str | None = None, placeholders: bool = False) -> dict:
    """Write `out/manifest.json` for the story's recorded lines. Returns what was found: the shots, and the lines still to record. `beats`
    limits it to some beats (a quick look at one beat without the rest of the film): see beat_chooser. `placeholders` gives a beat with no
    still a plain card (a draft): the beats that got one are named in `placeholders` of the result."""
    creds = creds or credentials()
    try:
        return _pull(story, out, creds, beat_chooser(beats), placeholders)
    except marvin_api.MarvinError as e:
        raise PullError(str(e)) from e


def _pull(story: str, out: Path, creds: tuple[str, str], chosen=None, placeholders: bool = False) -> dict:
    rows = marvin_api.entries(creds)
    data = lambda e: e.get("dataJson") or e.get("data") or {}  # noqa: E731
    story_row = next((e for e in rows if e.get("slug") == story), None)
    if story_row is None:
        raise PullError(f"no story “{story}” in the workspace the CLI is signed in to")
    beats = sorted((e for e in rows if e.get("slug", "").startswith(f"{story}-beat-") and data(e).get("story") == story), key=lambda e: numbering.order_key(data(e).get("number")))
    # A cue row follows its line (v221): one left on the beat its line was moved away from is given to the beat that holds the line now.
    cue_rows, unplaced = lines_of.cues_by_beat(beats, lines_of.of_story(rows, story, include_left_out=True))
    data_of = {b["slug"]: data(b) for b in beats}
    with_cues = lambda b: {**data(b), "cues": cue_rows.get(b["slug"], [])}  # noqa: E731  # a beat's data with the cue rows of its lines
    if chosen is not None:
        beats = [b for b in beats if chosen(data(b).get("number"))]
        if not beats:
            raise PullError("none of the beats you chose exist in this story")
    lines = lines_of.of_story(rows, story)  # a line is found by what it is (a beat and a speaker), in the order it plays, those set aside left out
    by_beat: dict[str, list[dict]] = {}
    for line in lines:
        by_beat.setdefault(str(data(line).get("beat")), []).append(line)

    chapters = chapter_rows(rows, story, data)
    scenes = {e["slug"]: e for e in rows if data(e).get("story") == story and ("ambience" in data(e) or "ambience_muffled" in data(e) or "overlay" in data(e) or "story_ambience_volume" in data(e) or "story_ambience_muffled" in data(e) or "music_volume" in data(e) or "camera" in data(e))}  # scenes that name an ambience or an overlay, or say how a bed is heard in them (a beat's own follows its scene's muffling)
    # Sounds belong to the library, not to a story: each is found by the slug a beat or scene names, whichever story made it.
    wanted = {str(item.get("sound")) for b in beats for item in (data(b).get("sounds") if isinstance(data(b).get("sounds"), list) else []) if isinstance(item, dict)}
    wanted |= {str(c["sound"]) for b in beats for c in _cues(with_cues(b)) if c.get("sound")}  # a sound on a word of a line (v211)
    wanted |= {str(data(sc).get("ambience")) for sc in scenes.values() if data(sc).get("ambience")}
    wanted |= {str(data(b).get("ambience")) for b in beats if data(b).get("ambience")}  # a beat's own bed, and the story's default
    if data(story_row).get("ambience"):
        wanted.add(str(data(story_row)["ambience"]))
    sounds = {e["slug"]: e for e in marvin_api.query(creds, {"entries": sorted(wanted)}, limit=max(len(wanted), 1))} if wanted else {}
    taken: dict[str, Path] = {}  # an ambience's take is downloaded once, however many beats use it
    videos: dict[str, Path] = {}  # …and so is an overlay video
    size = formats.size_of(data(story_row)) or PLACEHOLDER_SIZE  # the picture shape the story asked for: the cards and placeholder cards are made to fit it
    shots, missing, carded, skipped, estimated = [], [], [], [], []
    notes: list[str] = []  # what was left out and why (a clip that could not be fetched)
    heard: dict[str, dict] = {}  # each line in the film by its slug, with its words and their timings: a cue on one of its words is placed from it
    opening: dict = {}  # the beat the first shot is made from
    scenes_of: list[str] = []  # the scene of each shot made, for the pause where a scene ends
    for beat in beats:
        number = str(data(beat).get("number"))
        spoken = []
        for line in by_beat.get(beat["slug"], []):
            d = data(line)
            if not d.get("audio"):
                missing.append(line["slug"])
                continue
            file, record = _fetch_asset_with_record(creds, str(d["audio"]), out / "audio" / line["slug"], "mp3")
            entry = {"id": line["slug"], "audio": str(file.relative_to(out)), "text": d.get("caption") or d.get("text") or "", "speaker": d.get("speaker")}
            if d.get("volume") not in (None, ""):  # the line's own level and muffle: whichever take plays, the line is mixed this way
                entry["volume"] = d["volume"]
            if d.get("muffled"):
                entry["muffled"] = True
            if d.get("simultaneous") is True:
                entry["simultaneous"] = True  # dual dialogue: spoken at the same time as the line before
            if nudge := _seconds(d.get("nudge"), -10.0, 10.0):  # later (+) or earlier (-) than where it would start: two voices may overlap
                entry["nudge"] = nudge
            if words := spoken_words(d, record.get("metadataJson")):
                entry["words"] = words
            spoken.append(entry)
            heard[line["slug"]] = {"text": str(d.get("text") or ""), "words": spoken_words({}, record.get("metadataJson"))}
        effects = _sound_effects(creds, out, data(beat).get("sounds"), sounds, data, missing)
        cued = with_cues(beat)  # the cue rows of this beat's lines, wherever they are kept (v221)
        effects += _cue_sounds(creds, out, cued, sounds, data, missing, heard, estimated)
        moves = _camera_cues(cued, heard, estimated)
        looks = _look_cues(cued, heard, estimated)
        mixes = _mix_cues(cued, heard, estimated)
        stressed = _emphasis_cues(cued, heard, estimated)
        is_card = cards.is_plain(data(beat))  # it shows a plain card: that is its picture, so it always plays and is never waiting for a still
        beat_lines = [data(ln) for ln in by_beat.get(beat["slug"], [])]
        commands = video_notes.terminals_of(data(beat), beat_lines)  # the commands its Terminal notes run (its terminal_steps, else its text)
        waiting_card = placeholders and not data(beat).get("still") and (video_notes.is_captured(data(beat)) or video_notes.is_terminal(data(beat), beat_lines))  # a screenshot, clip or console output not captured yet (or a terminal clip not made yet): a draft shows a labelled card for it
        has_still = bool(data(beat).get("still")) or is_card or bool(waiting_card)
        clip = clips.from_beat(data(beat), lambda asset: _fetch_asset(creds, asset, out / "video" / "clips" / f"b{number}", "webm"), out, f"beat {number}", notes)  # noqa: B023
        if not spoken and not effects and not data(beat).get("hold_seconds") and not has_still and not clip:
            skipped.append(number)
            continue  # nothing to hear, no time asked for and no picture: there is nothing to show. A beat with a picture always plays (below), a held one too
        shot: dict = {"id": f"b{number}", "lines": spoken}
        shot.update(timing_of(data(beat), data(story_row)))
        shot.update(transition_of(data(beat), data(story_row)))
        if effects:
            shot["sfx"] = effects
        if moves:
            shot["camera_cues"] = moves  # a punch, shake or nudge on a word (v212); a whip-pan or a sway (v218)
        if looks:
            shot["look_cues"] = looks  # a flash, a dip, a tint… on a word (v218)
        if mixes:
            shot["mix_cues"] = mixes  # dead air or a duck from a word (v219)
        if stressed:
            shot["emphasis_cues"] = stressed  # a word the captions show bigger (v219)
        under, over = _ambience(creds, out, data(beat), scenes, sounds, data, taken, missing, data(story_row))
        if under:
            shot["ambience"] = under
        if over:
            shot["beat_ambience"] = over  # laid over the scene's bed, which runs on under it
        shot.update(story_bed_in(data(beat), scenes.get(str(data(beat).get("scene")))))
        cover = _info_overlay(creds, out, data(beat), number, size, data(story_row))
        if not cover and not is_card and not (clip and not data(beat).get("still")):  # only its own words lie over a plain card (a clip's too): rain or grain from its scene or the story has no picture to fall on
            cover = _overlay(creds, out, data(beat), scenes, data(story_row), data, videos)
        if cover:
            shot["overlay"] = cover
        scene_row = scenes.get(str(data(beat).get("scene")))
        shot.update(music_in(data(beat), data(scene_row) if scene_row else {}))
        own_hold = _positive(data(beat).get("hold_seconds"))
        if (during := _starts_during(data(beat), heard, estimated)) is not None:
            shot["starts_during"] = during  # it comes in at a word of the line before: no time of its own, and a dissolve unless it says otherwise
            if "transition" not in shot:
                shot.update({"transition": "dissolve", "transition_seconds": OVERLAY_DISSOLVE})
            if own_hold is not None:
                shot["hold"] = own_hold
        elif own_hold is not None:
            shot["hold"] = own_hold  # the least this beat lasts: a silent one holds that long, a spoken one at least that long (the picture stays up after the last line)
        elif not spoken and has_still and not clip:  # (a clip gives the beat its length)
            shot["hold"] = DEFAULT_HOLD  # a silent beat with a picture and no time set lasts the default the Timeline also draws it at
        if (asked := cut_in_of(data(beat), data(story_row))) is not None:
            shot["cut_in"] = asked  # its picture is laid over the film for its own seconds; whether it can (nothing before it, a card, a chapter) is the plan's to say
        if data(beat).get("chapter"):
            shot["chapter"] = str(data(beat)["chapter"])  # the chapter's slug, as the chapter list below names it
        if move := _move(data(beat), data(scene_row) if scene_row else None, data(story_row)):
            shot["move"] = move
        if is_card:
            shot["still"] = str(cards.make_plain(data(story_row).get("card_color"), out / "stills" / f"b{number}-card.png", size).relative_to(out))
        elif data(beat).get("still"):
            still = _fetch_asset(creds, str(data(beat)["still"]), out / "stills" / f"b{number}", "png")
            shot["still"] = str(still.relative_to(out))
        elif clip:  # the clip on a plain card in the story's card colour: it needs no still
            shot["still"] = str(cards.make_plain(data(story_row).get("card_color"), out / "stills" / f"b{number}-card.png", size).relative_to(out))
        elif waiting_card:
            saved = ""
            if video_notes.is_captured(data(beat)):
                name, kind = (data(beat).get("clip_name"), "clip") if str(data(beat).get("clip_name") or "").strip() else (data(beat).get("screen"), "screen")
                words = str(data(beat).get("capture") or "")
            else:  # a terminal beat: the outputs it still needs, else (they are all attached) the clip that is not made yet
                shown = video_notes.slides_of(data(beat), beat_lines)
                outstanding = video_notes.pending_outputs(data(beat), commands, shown)
                (name, words, saved), kind = video_notes.terminal_card(commands, made=not outstanding, slides=shown)[:3], "terminal" if outstanding else "terminal-clip"
            shot["still"] = str(cards.make_capture_card(str(name).strip(), kind, words, out / "stills" / f"b{number}-capture.png", size, **({"saved": saved} if saved else {})).relative_to(out))
            carded.append(number)
        elif placeholders:
            shot["still"] = str(_placeholder(out / "stills" / f"b{number}-placeholder.png", number, size).relative_to(out))
            carded.append(number)
        if clip:
            shot["clip"] = clip
        if not shots:
            opening = data(beat)
        shots.append(shot)
        scenes_of.append(str(data(beat).get("scene") or "").strip())
    for shot, pause in zip(shots, scene_breaks(scenes_of, data(story_row).get("scene_break_seconds")), strict=True):
        if pause:
            shot["after"] = pause
    if not shots:
        raise PullError(f"“{story}” has no recorded lines yet: record some with the screenplay-record-lines workflow")
    out.mkdir(parents=True, exist_ok=True)
    intro, outro = cards.shots(data(story_row), out, size) if chosen is None else (None, None)  # a title card before the beats and an end card after them: real shots, so everything after them starts when the render starts it
    if intro is None:  # nothing plays before the first beat, so the story's transition between beats is not for it: only its own (FADE IN:) opens the film, and a draft of some beats opens on a cut
        own = transition_of(opening, {"transition_seconds": data(story_row).get("transition_seconds")}) if chosen is None else {}
        shots[0] = {k: v for k, v in shots[0].items() if k not in ("transition", "transition_seconds")} | own
    shots = [s for s in (intro, *shots, outro) if s is not None]
    ending = end_transition_of(data(story_row)) if chosen is None else {}  # a draft of some beats does not end where the film does
    music = music_of(creds, out, data(story_row), data)
    story_bed = story_ambience(creds, out, data(story_row), sounds, data, taken, missing)
    start_fade = _positive(data(story_row).get("start_fade_seconds"))  # every bed that starts the film fades in over this long
    end_fade = _positive(data(story_row).get("end_fade_seconds"))  # every bed fades out over this long at the end of the film
    (out / "manifest.json").write_text(
        json.dumps({"title": story_row.get("title") or story, "shots": shots, **({"chapters": chapters} if chapters else {}), **({"size": list(size)} if formats.size_of(data(story_row)) else {}), **({"loudness": level} if (level := formats.loudness_of(data(story_row))) else {}), **({"caption": caption} if (caption := caption_of(data(story_row), speaker_colours(rows, story, data))) else {}), **({"music": music} if music else {}), **({"ambience": story_bed} if story_bed else {}), **({"start_fade": start_fade} if start_fade else {}), **({"end_fade": end_fade} if end_fade else {}), **ending, **({"ambience_duck": duck} if (duck := str(data(story_row).get("ambience_ducking") or "").strip()) in ("light", "strong") else {})}, indent=2, ensure_ascii=False)
    )
    pulled = {str(data(b).get("number")) for b in beats}
    left_out = [f"beat {data_of[slug].get('number')}: a cue on {row.get('line')} word {row.get('word')}, a line no beat holds" for slug, row in unplaced if str(data_of[slug].get("number")) in pulled]
    return {"manifest": str(out / "manifest.json"), "shots": len(shots), "lines": sum(len(s["lines"]) for s in shots), "not_recorded": missing, "placeholders": carded, "skipped": skipped, "estimated": estimated, **({"cues_left_out": left_out} if left_out else {}), **({"notes": notes} if notes else {})}


OVERLAY_DISSOLVE = 0.6  # seconds a picture that comes in at a word dissolves over the one before, when its beat and the story set no transition


def _cues(beat: dict) -> list[dict]:
    """A beat's `cues` (v211): [{line, word, sound?, volume?, ring?, camera?, pic?}], only the well-formed ones."""
    raw = beat.get("cues")
    return [c for c in raw if isinstance(c, dict) and c.get("line") and isinstance(c.get("word", 0), (int, float))] if isinstance(raw, list) else []


def word_place(line: dict, word: int, *, after: bool) -> tuple[str, float]:
    """Where a cue on a word falls in its line: ("at", seconds into the line) from the take's word timings, else ("share", 0–1 of the line) from where
    the word stands in the text. `after` is the end of the word before the cue (a sound: "strikes", then the clang); else the start of the word after
    it (a picture comes in on the next word). A cue before the first word is the line's start; one after the last, its end."""
    words, text = line.get("words") or [], line.get("text") or ""
    word = max(0, int(word))
    if words:
        if after:
            return "at", float(words[min(word, len(words)) - 1]["end"]) if word else 0.0
        return "at", float(words[word]["start"]) if word < len(words) else float(words[-1]["end"])
    spans = [m.span() for m in re.finditer(r"\S+", text)]
    if not spans:
        return "share", 0.0
    if after:
        chars = spans[min(word, len(spans)) - 1][1] if word else 0
    else:
        chars = spans[word][0] if word < len(spans) else len(text)
    return "share", round(chars / max(len(text), 1), 4)


def _cue_sounds(creds, out: Path, beat: dict, sounds: dict, data, missing: list, heard: dict, estimated: list) -> list[dict]:
    """The sounds placed on words of a beat's lines, as manifest `sfx` on that word: each at the end of the word spoken before its note. One whose
    Sound has no take is named in `not_recorded`; one on a line with no take is left out (the line is named there already)."""
    effects = []
    for cue in _cues(beat):
        if not cue.get("sound") or str(cue["line"]) not in heard:
            continue
        found = _sound_effects(creds, out, [{"sound": cue["sound"], "volume": cue.get("volume"), "ring": cue.get("ring"), "trim": cue.get("trim")}], sounds, data, missing)
        if not found:
            continue
        kind, value = word_place(heard[str(cue["line"])], int(cue.get("word") or 0), after=True)
        if kind == "share":
            estimated.append(f"{cue['line']} word {cue.get('word')}")
        effects.append({**found[0], "line": str(cue["line"]), f"line_{kind}": value, **_cue_nudge(cue)})
    return effects


def _cue_nudge(cue: dict) -> dict:
    """A cue row's `nudge` (v216: dragged on the Timeline, or `Nudge:` in its note): seconds later, or earlier when negative, for its sound, its
    camera move, its look (v218), its mix and its emphasis (v219). Nothing when it has none (an overlay's picture is placed by its own beat, never by this)."""
    seconds = _seconds(cue.get("nudge"), -10.0, 10.0)
    return {"nudge": seconds} if seconds else {}


def _camera_cues(beat: dict, heard: dict, estimated: list) -> list[dict]:
    """The camera moves on words of a beat's lines (v212), each at the end of the word spoken before its note, as the sound beside it is. One of a
    kind the render does not know, or on a line with no take, is left out."""
    return _word_cues(beat, heard, estimated, "camera", camera.cue_of)


def _look_cues(beat: dict, heard: dict, estimated: list) -> list[dict]:
    """The looks on words of a beat's lines (v218: a flash, a dip, a tint…), placed as its camera moves are."""
    return _word_cues(beat, heard, estimated, "look", camera.look_of)


def _mix_cues(beat: dict, heard: dict, estimated: list) -> list[dict]:
    """The mix changed at words of a beat's lines (v219: dead air, a duck), placed as its camera moves are."""
    return _word_cues(beat, heard, estimated, "mix", camera.mix_of)


def _emphasis_cues(beat: dict, heard: dict, estimated: list) -> list[dict]:
    """The words a beat's captions emphasise (v219): the word after the cue's gap, so at its start."""
    return _word_cues(beat, heard, estimated, "emphasis", camera.emphasis_of, after=False)


def _word_cues(beat: dict, heard: dict, estimated: list, key: str, check, *, after: bool = True) -> list[dict]:
    """The cue rows' `key` (camera, look…) checked by `check` and placed on their word: at the end of the word spoken before the note (`after`),
    else at the start of the word after it. One the render does not know (an unknown kind, a bad number), or on a line with no take, is left out."""
    out = []
    for cue in _cues(beat):
        found = check(cue.get(key))
        if found is None or str(cue["line"]) not in heard:
            continue
        kind, value = word_place(heard[str(cue["line"])], int(cue.get("word") or 0), after=after)
        if kind == "share" and f"{cue['line']} word {cue.get('word')}" not in estimated:
            estimated.append(f"{cue['line']} word {cue.get('word')}")
        out.append({**found, "line": str(cue["line"]), f"line_{kind}": value, **_cue_nudge(cue)})
    return out


def _starts_during(beat: dict, heard: dict, estimated: list) -> dict | None:
    """For a beat that comes in at a word of a line (`starts_during`, from a Pic note among the words): that line and where in it, at the start of the
    word after the note. None for any other beat, and for one whose line has no take (it plays as a beat of its own, held as any silent picture)."""
    during = beat.get("starts_during")
    if not (isinstance(during, dict) and str(during.get("line") or "") in heard):
        return None
    kind, value = word_place(heard[str(during["line"])], int(during.get("word") or 0), after=False)
    if kind == "share":
        estimated.append(f"{during['line']} word {during.get('word')}")
    return {"line": str(during["line"]), kind: value}


def spoken_words(d: dict, metadata: dict | None) -> list[dict]:
    """The word timings for captions: [{text, start, end}] in seconds, from the *recording's own* metadata (the voice service's answer
    is kept on the asset), so a line that keeps several takes gets the timings of the one it uses, whichever that is.

    Left out when the caption is not the spoken text (a caption override cannot be aligned to the words), and a v3 delivery tag such as
    "[sighs]" is dropped, since it is direction and not something said or shown.
    """
    if d.get("caption") and d.get("caption") != d.get("text"):
        return []
    raw = (metadata or {}).get("words")
    words = [w for w in raw if isinstance(w, dict) and w.get("text") is not None] if isinstance(raw, list) else []
    return [w for w in words if not (str(w["text"]).startswith("[") and str(w["text"]).endswith("]"))]


def cascaded_fades(sound: dict, *levels: dict) -> dict:
    """An ambience bed's fades, each setting overriding the one before: the sound's own, then the story's `ambience_fade_in` / `_out`, then the
    beat's. Those that came from the story or the beat are flagged (`fade_in_set`, `fade_out_set`), so the film's start and end fades, which only
    cover what nothing more specific set, leave them alone."""
    fades = fades_of(sound)
    for source in levels:
        for key in ("fade_in", "fade_out"):
            if (value := _positive(source.get(f"ambience_{key}"))) is not None:
                fades[key] = value
                fades[f"{key}_set"] = True
    return fades


def fades_of(d: dict) -> dict:
    """A sound record's `fade_in` / `fade_out` (seconds), as manifest keys, only for the ones that are set."""
    return {k: float(d[k]) for k in ("fade_in", "fade_out") if d.get(k) not in (None, "", 0)}


def music_of(creds, out: Path, story_data: dict, data) -> dict | None:
    """The story's music bed: the sound its `music` field names (a record of kind music), played under the whole film at that sound's volume
    (0.12 if it has none), faded out at the end (and in, if the sound says so). None when the story names none, or its take is not made."""
    name = str(story_data.get("music") or "").strip()
    if not name:
        return None
    row = next(iter(marvin_api.query(creds, {"entries": name}, limit=1)), None)
    if row is None or not data(row).get("audio"):
        return None
    file = _fetch_asset(creds, str(data(row)["audio"]), out / "audio" / "sounds" / name, "mp3")
    volume = _unit(story_data.get("music_volume"))  # the story's own level, else the sound's, else 0.12
    if volume is None:
        volume = data(row).get("volume")
    duck = str(story_data.get("music_ducking") or "").strip()  # lower the bed while someone speaks: light or strong
    return {
        "audio": str(file.relative_to(out)),
        "volume": float(volume if volume not in (None, "") else 0.12),
        "id": name,
        **fades_of(data(row)),
        **{f"story_{k}": v for k, v in fades_of({"fade_in": story_data.get("music_fade_in"), "fade_out": story_data.get("music_fade_out")}).items()},
        **({"duck": duck} if duck in ("light", "strong") else {}),
    }


def _sound_effects(creds, out: Path, placed, sounds: dict, data, missing: list) -> list[dict]:
    """A beat's `sounds` ([{sound, at, volume, ring}]) as manifest `sfx`: each sound's take downloaded. A sound with no take yet is
    named in `not_recorded`, like a line with none, and left out. `ring: true` (v225) goes with it: it rings over, never lengthening its beat; so does `trim` (v242): the seconds of the take that play."""
    effects = []
    for item in placed if isinstance(placed, list) else []:
        row = sounds.get(str(item.get("sound"))) if isinstance(item, dict) else None
        if row is None:
            missing.append(str(item.get("sound") if isinstance(item, dict) else item))
            continue
        d = data(row)
        if not d.get("audio"):
            missing.append(row["slug"])
            continue
        file = _fetch_asset(creds, str(d["audio"]), out / "audio" / "sounds" / row["slug"], "mp3")
        volume = item.get("volume") if item.get("volume") is not None else d.get("volume")
        effects.append({"id": row["slug"], "audio": str(file.relative_to(out)), "at": float(item.get("at") or 0), "volume": float(volume if volume is not None else 0.6), **fades_of(d), **({"ring": True} if item.get("ring") is True else {}), **({"trim": float(item["trim"])} if item.get("trim") else {})})
    return effects


def scene_breaks(scenes: list[str], seconds: object) -> list[float]:
    """The quiet to add after each shot where its scene ends: the story's `scene_break_seconds` (when that is above 0) after a shot whose next shot
    is in a different scene. A shot or its neighbour with no scene has none, and neither has the last. Must match the timeline view's
    `spine.scene_break` (Marvin: timeline.ts)."""
    pause = _positive(seconds)
    if pause is None:
        return [0.0] * len(scenes)
    following = [*scenes[1:], ""] if scenes else []
    return [pause if (here and there and here != there) else 0.0 for here, there in zip(scenes, following, strict=True)]


def caption_of(story: dict, speakers: dict[str, str]) -> dict:
    """The caption look the story asks for, as the manifest's `caption` (only what is set and valid): `caption_style`, `caption_position`,
    `caption_size`, `caption_color`, `caption_highlight_color`, and a colour for each speaker whose cast member has a `caption_color`."""
    out: dict = {}
    for key, options in (("style", captions.STYLES), ("position", captions.POSITIONS), ("size", captions.SIZES)):
        value = str(story.get(f"caption_{key}") or "").strip().lower()
        if value in options:
            out[key] = value
    for key, field in (("color", "caption_color"), ("highlight", "caption_highlight_color")):
        value = str(story.get(field) or "").strip()
        if captions._HEX.match(value):
            out[key] = "#" + value.lstrip("#").lower()
    if speakers:
        out["speakers"] = speakers
    return out


def speaker_colours(rows: list[dict], story: str, data) -> dict[str, str]:
    """{speaker: #RRGGBB} from the story's cast members that have a `caption_color`: the word a line's speaker is written as, lower case."""
    out: dict[str, str] = {}
    for row in rows:
        d = data(row)
        value = str(d.get("caption_color") or "").strip()
        if d.get("story") == story and str(d.get("speaker") or "").strip() and captions._HEX.match(value):
            out[str(d["speaker"]).strip().lower()] = "#" + value.lstrip("#").lower()
    return out


TRANSITION_KINDS = ("cut", "fade", "dissolve")


def transition_of(beat: dict, story: dict) -> dict:
    """How the film gets into a beat from the one before: the beat's own `transition` / `transition_seconds`, else the story's, else a cut. Only a
    real transition is returned (a cut is the default and needs no key); an unknown name is a cut."""
    kind = str(beat.get("transition") or story.get("transition") or "cut").strip().lower()
    if kind not in TRANSITION_KINDS or kind == "cut":
        return {}
    seconds = _positive(beat.get("transition_seconds")) or _positive(story.get("transition_seconds"))
    return {"transition": kind, **({"transition_seconds": seconds} if seconds else {})}


def cut_in_of(beat: dict, story: dict | None = None) -> dict | None:
    """What a beat asks for when it is a cut-in (v245): its picture laid over the film for its own seconds, instead of a turn of its own. None for any
    other beat. `seconds` is the beat's own `hold_seconds` (empty or 0: as long as its clip, else until its own sound ends, else the default hold);
    `fade` is the cross-fade each way, as the Timeline reads it (Marvin: timelineCutIn.ts `fadeOf`): the beat's own `transition` and `transition_seconds`,
    never the story's (it is how the film gets into a beat, not how a picture comes over it), 0.4 s when it names none; a cut has none. `color` is
    what shows around a picture that does not fill the frame: the story's card colour."""
    if not cut_ins.is_on(beat.get("cut_in")):  # as the Timeline reads a checkbox
        return None
    seconds = _positive(beat.get("hold_seconds"))
    kind = str(beat.get("transition") or "").strip().lower()
    return {
        **({"seconds": seconds} if seconds else {}),
        **({"fade": _positive(beat.get("transition_seconds")) or manifest.CUT_IN_FADE} if kind in ("fade", "dissolve") else {}),
        "color": cards.colour((story or {}).get("card_color"), cards.DEFAULT_COLOUR),
    }


def _move(beat: dict, scene: dict | None, story: dict) -> dict | None:
    """A beat's camera move: the numbers written on it (a preset's, then changed: {"from": {x, y, zoom}, "to": {...}, "rock": {...}}), ahead of any
    Camera choice; else the Camera it chose by name; else the preset of its scene, else the story's. None when nothing says, and for a beat that
    shows a plain card: a plain colour has nothing for a camera to move across."""
    if cards.is_plain(beat):
        return None
    if isinstance(beat.get("move"), dict) and beat["move"]:
        return beat["move"]
    return camera.move_of(camera.pick(beat, None, {})) or camera.move_of(camera.pick({}, scene, story))


def end_transition_of(story: dict) -> dict:
    """How the picture leaves the film: the story's `end_transition` (FADE OUT.), a fade down to black inside the last shot. It lasts as long as the
    beds fade out (`end_fade_seconds`), so picture and sound go together; else the story's transition length; else the renderer's default."""
    if str(story.get("end_transition") or "").strip().lower() != "fade":
        return {}
    seconds = _positive(story.get("end_fade_seconds")) or _positive(story.get("transition_seconds"))
    return {"end_transition": "fade", **({"end_transition_seconds": seconds} if seconds else {})}


def music_in(beat: dict, scene: dict) -> dict:
    """How the music is heard in this beat: its level (the beat's own, else its scene's; the story's level and the sound's are the bed's, see `music_of`)
    and how long it takes to ease to and from that level. Nothing when none is set, so the bed stays where the story put it."""
    out: dict = {}
    level = _unit(beat.get("music_volume"))
    if level is None:
        level = _unit(scene.get("music_volume"))
    if level is not None:
        out["music_volume"] = level  # 0 is silence
    for key in ("music_fade_in", "music_fade_out"):
        if (seconds := _positive(beat.get(key))) is not None:
            out[key] = seconds
    return out


def story_bed_in(beat: dict, scene: dict | None) -> dict:
    """How the story's own ambience bed is heard in this beat: its level (the beat's own, else its scene's) and whether it is heard from inside (the
    scene's). It is the same bed, running on without a seam: only its level and its muffling change, eased at the cut. Nothing when neither is set."""
    here = (scene or {}).get("dataJson") or (scene or {}).get("data") or {}
    level = _unit(beat.get("story_ambience_volume"))
    if level is None:
        level = _unit(here.get("story_ambience_volume"))
    out: dict = {}
    if level is not None:
        out["bed_volume"] = level
    if here.get("story_ambience_muffled"):
        out["bed_muffled"] = True
    return out


def story_ambience(creds, out: Path, story_data: dict, sounds: dict, data, taken: dict, missing: list) -> dict | None:
    """The story's own ambience: one bed under the whole film at the story's level, else the sound's own, else 0.5. It layers with the beds of
    beats and scenes instead of giving way to them. None when the story names none or its sound has no take yet (named in `not_recorded`)."""
    name = str(story_data.get("ambience") or "").strip()
    if not name:
        return None
    sound = sounds.get(name)
    if sound is None or not data(sound).get("audio"):
        if name not in missing:
            missing.append(name)
        return None
    if name not in taken:
        taken[name] = _fetch_asset(creds, str(data(sound)["audio"]), out / "audio" / "sounds" / name, "mp3")
    level = next((v for v in (story_data.get("ambience_volume"), data(sound).get("volume")) if v not in (None, "")), 0.5)
    return {"id": name, "audio": str(taken[name].relative_to(out)), "volume": float(level), **cascaded_fades(data(sound), story_data)}


TIMING = (("lead", "lead_seconds", "line_lead"), ("gap", "gap_seconds", "line_gap"), ("tail", "tail_seconds", "line_tail"))


def timing_of(beat: dict, story: dict) -> dict:
    """A beat's silences around its lines and when its picture comes, as manifest keys: the beat's own `lead_seconds` / `gap_seconds` /
    `tail_seconds`, else the story's `line_lead` / `line_gap` / `line_tail`, else nothing (the renderer's 0.3 / 0.25 / 0.35); and `picture_lead`,
    the beat's own, else the story's, else nothing (the picture comes where the beat's sound starts). 0 is a value; empty is not set."""
    out: dict = {}
    for key, own, story_key in TIMING:
        for value in (beat.get(own), story.get(story_key)):
            if (seconds := _seconds(value, 0.0, 30.0)) is not None:
                out[key] = seconds
                break
    for value in (beat.get("picture_lead"), story.get("picture_lead")):
        if (seconds := _seconds(value, 0.0, 5.0)) is not None:
            out["picture_lead"] = seconds
            break
    return out


def _seconds(value, low: float, high: float) -> float | None:
    """A number of seconds from a form field, held to low–high: None when it is empty or not a number (0 is a value)."""
    try:
        seconds = float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return None if seconds is None else min(max(seconds, low), high)


def _positive(value) -> float | None:
    """A length of time from a form field: a number above 0, or None when it is empty, not a number or not above 0."""
    try:
        seconds = float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return seconds if seconds is not None and seconds > 0 else None


def _unit(value) -> float | None:
    """A level from a form field: a number from 0 to 1, or None when it is empty, not a number or out of range."""
    try:
        level = float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None
    return level if level is not None and 0 <= level <= 1 else None


def _info_overlay(creds, out: Path, beat: dict, number, size: tuple[int, int], story: dict | None = None) -> dict | None:
    """The beat's info card (see cards.info_of), drawn as a picture and handed on as the beat's overlay: it replaces any overlay the beat, its scene
    or the story has for this beat. It starts after `overlay_delay` (default 0.6 s) and fades with `overlay_fade` (default 0.35 s). On a beat that
    shows a plain card the same fields are the card's words, in the `story`'s card text colour with nothing dimmed (cards.plain_words)."""
    card = cards.plain_words(beat, story or {}) if cards.is_plain(beat) else cards.info_of(beat)
    if card is None:
        return None
    icon = _fetch_asset(creds, card["icon"], out / "video" / "info" / f"b{number}-icon", "png") if card["icon"] else None
    picture = cards.make_info(card, out / "video" / "info" / f"b{number}.png", size, icon)
    fade, delay = _positive(beat.get("overlay_fade")), _positive(beat.get("overlay_delay"))
    return {"video": str(picture.relative_to(out)), "blend": "normal", "opacity": 1.0, "id": f"info-b{number}", "fade": min(fade or cards.INFO_FADE, 10.0), "delay": min(delay if delay is not None else cards.INFO_DELAY, 60.0)}


def _overlay(creds, out: Path, beat: dict, scenes: dict, story_data: dict, data, taken: dict) -> dict | None:
    """The video or picture over a beat's still (a video, an animated GIF or a PNG with transparency): the beat's own, else its scene's, else the story's. A level that sets its blend to "none" says no overlay
    here, and the levels above it are not consulted (a quiet beat in a rainy scene)."""
    scene = scenes.get(str(beat.get("scene")))
    for owner in (beat, data(scene) if scene else {}, story_data):
        blend = str(owner.get("overlay_blend") or "")
        if blend == "none":
            return None
        asset = owner.get("overlay")
        if not asset:
            continue
        key = str(asset)
        if key not in taken:
            taken[key] = _fetch_asset(creds, key, out / "video" / "overlays" / key[:12], "mp4")
        opacity = _unit(owner.get("overlay_opacity"))
        play = str(owner.get("overlay_play") or "").strip().lower()
        fade, delay = _positive(owner.get("overlay_fade")), _positive(owner.get("overlay_delay"))  # from the same level that named the picture
        return {
            "video": str(taken[key].relative_to(out)), "blend": blend or "normal", "opacity": 1.0 if opacity is None else opacity, "id": key,
            **({"play": play} if play in ("loop", "once") else {}), **({"fade": min(fade, 10.0)} if fade else {}), **({"delay": min(delay, 60.0)} if delay else {}),
        }  # fmt: skip
    return None


HEARD = {"muffled": True, "clear": False}  # a beat's `ambience_heard`: its own bed through a wall or as it is; empty follows its scene's bed


def _ambience(creds, out: Path, beat: dict, scenes: dict, sounds: dict, data, taken: dict, missing: list, story_data: dict | None = None) -> tuple[dict | None, dict | None]:
    """The beds under a beat: its scene's, and the beat's own laid over it. Both play together with the story's own bed (see story_ambience).

    The scene's bed runs on under every beat of the scene at the scene's level (else the sound's own), muffled when the scene is heard from inside;
    a beat that names no other sound sets its level and fades for that beat (the cabin goes quiet for the letters). A beat's own sound is a second
    bed over it, at the beat's level (else the sound's own) with the beat's fades, muffled as the scene's bed is unless the beat's `ambience_heard`
    says muffled or clear. Naming its scene's own sound is the scene's bed, never the same sound twice. A sound with no take gives no bed (it is
    named in `not_recorded`)."""
    scene = data(scenes[str(beat.get("scene"))]) if str(beat.get("scene")) in scenes else {}
    from_scene = str(scene.get("ambience") or "")
    own = str(beat.get("ambience") or "")
    own = "" if own == from_scene else own
    muffled = bool(scene.get("ambience_muffled"))
    story = story_data or {}
    under = _bed(creds, out, from_scene, sounds, data, taken, missing, (None if own else beat.get("ambience_volume"), scene.get("ambience_volume")), muffled, (story,) if own else (story, beat))
    heard = HEARD.get(str(beat.get("ambience_heard") or "").strip().lower(), muffled)
    over = _bed(creds, out, own, sounds, data, taken, missing, (beat.get("ambience_volume"),), heard, (story, beat))
    return under, over


def _bed(creds, out: Path, name: str, sounds: dict, data, taken: dict, missing: list, levels: tuple, muffled: bool, fades: tuple[dict, ...]) -> dict | None:
    """One ambience bed as a manifest entry: at the first of `levels` that is set, else the sound's own, else 0.5; its fades cascaded over `fades`.
    None when nothing is named, or the sound has no take yet (then it is named in `missing`, once)."""
    if not name:
        return None
    sound = sounds.get(name)
    if sound is None or not data(sound).get("audio"):
        if name not in missing:
            missing.append(name)
        return None
    if name not in taken:
        taken[name] = _fetch_asset(creds, str(data(sound)["audio"]), out / "audio" / "sounds" / name, "mp3")
    level = next((v for v in (*levels, data(sound).get("volume")) if v not in (None, "")), 0.5)
    return {"id": name, "audio": str(taken[name].relative_to(out)), "volume": float(level), "muffled": muffled, **cascaded_fades(data(sound), *fades)}

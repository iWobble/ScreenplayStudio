"""Is a story ready to have pictures and voices made? Read from the records only (no AI, no spend, nothing changed), so a person learns what is
missing before an approval costs anything, not after a picture comes out wrong or ElevenLabs refuses a voice.

`check` takes the story's records as plain dicts (`dataJson` of each) and returns findings: `fix` is what stops a picture or a recording from being
made (or makes it plainly wrong), `look` is worth a glance. `report` writes them in words a person can act on."""

from collections import Counter, defaultdict

from . import cards, numbering, video_notes
from .manifest import DEFAULT_TRANSITION_SECONDS, LEAD, TAIL
from .marvin_pull import end_transition_of, timing_of, transition_of

SHOWN = 6  # names listed before "and N more"


def _number(row: dict, key: str) -> float:
    """A row's number field, 0 when it is empty or not a number."""
    try:
        return float((row or {}).get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def _text(row: dict, key: str) -> str:
    return str((row or {}).get(key) or "").strip()


EFFECT_SECONDS = (0.5, 30.0)  # the lengths ElevenLabs makes a sound effect or ambience in (its own check refuses others, before any credit is spent)


def _seconds(row: dict) -> float | None:
    """A row's length in seconds when one is set, else None."""
    try:
        value = row.get("duration_seconds")
        return None if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return None


def _placed(beat: dict) -> bool:
    """A beat with its picture already there and nothing asked of the AI for it (no cast, expression, focus or shot direction)."""
    return bool(_text(beat, "still")) and not any(_text(beat, key) for key in ("cast", "expression", "focus", "direction"))


def is_drawn(beat: dict, lines: "list[dict] | tuple" = ()) -> bool:
    """Whether the AI will draw the beat's picture: not a plain card, a screenshot or clip, a terminal beat (its Terminal, Clear, Slide or Keys notes, typed or
    in its text or its lines') or a beat whose picture is already put there. The one rule for what needs a world, a setting and a premise (they exist to
    feed the AI's picture prompts) and a Character's actor and master picture: a film with no such beat asks for none of them."""
    return not (cards.is_plain(beat) or video_notes.is_captured(beat) or video_notes.is_terminal(beat, lines) or _placed(beat))


def _names(items: list[str]) -> str:
    items = list(dict.fromkeys(items))
    return ", ".join(items[:SHOWN]) + (f" and {len(items) - SHOWN} more" if len(items) > SHOWN else "")


def _slugs(value) -> list[str]:
    return [s.strip() for s in str(value or "").split(",") if s.strip()]


def check(
    story: dict,
    *,
    worlds: set[str],
    characters: list[dict],
    actors: dict[str, dict],
    voices: dict[str, dict],
    beats: list[dict],
    lines: list[dict],
    scenes: list[dict],
    sounds: list[dict],
    plan: dict | None = None,
) -> list[tuple[str, str, str]]:
    """Findings as (level, area, sentence). Each record is its dataJson plus `slug` (so a name can be given)."""
    lines = [ln for ln in lines if str(ln.get("leave_out") or "").lower() not in ("true", "yes") and ln.get("leave_out") is not True]  # a line set aside is not needed
    out: list[tuple[str, str, str]] = []
    fix = lambda area, text: out.append(("fix", area, text))  # noqa: E731
    look = lambda area, text: out.append(("look", area, text))  # noqa: E731

    # What the AI will draw. A world, a setting and a premise, and a Character's actor and master picture, are for its picture prompts only: a film of
    # screenshots, clips, terminal clips, cards and recorded voices is asked for none of them.
    by_beat: dict[str, list[dict]] = defaultdict(list)
    for ln in lines:
        by_beat[_text(ln, "beat")].append(ln)
    commands = {id(b): video_notes.terminals_of(b, by_beat.get(_text(b, "slug"), [])) for b in beats}
    terminal = {id(b): video_notes.is_terminal(b, by_beat.get(_text(b, "slug"), [])) for b in beats}  # (a beat of only a slide or a key press is one too)
    drawn = lambda b: is_drawn(b, by_beat.get(_text(b, "slug"), []))  # noqa: E731
    pictures = [b for b in beats if drawn(b)]

    world = _text(story, "world")
    if pictures:
        if not world:
            fix("Story", "no World: choose one, its rules and style decide how every picture looks")
        elif world not in worlds:
            fix("Story", f"the World “{world}” is not in this workspace")
        for key, label, why in (("setting", "Setting", "where and when it happens"), ("premise", "Premise", "what the story is about")):
            if not _text(story, key):
                fix("Story", f"no {label}: say {why} (a `{label}:` line on the title page, or the {label} field); the pictures read it")
    if not beats:
        fix("Story", "no beats yet: bring the Fountain in first")

    speakers = Counter(_text(ln, "speaker").lower() for ln in lines if _text(ln, "speaker"))
    by_speaker = {_text(c, "speaker").lower(): c for c in characters if _text(c, "speaker")}
    by_slug = {_text(c, "slug"): c for c in characters}

    def voice_problem(name: str, who: str) -> None:
        if name not in voices:
            fix("Voices", f"{who}: the voice “{name}” is not in this workspace (import the voices, or choose another)")
        elif _text(voices[name], "provider").lower() == "local":  # a local voice is never sent to ElevenLabs: it has no id there, and is ready when its clone is
            if _text(voices[name], "clone_status").lower() != "ready":
                fix("Voices", f"{who}: the local voice “{name}” is not ready yet (its clone status is {_text(voices[name], 'clone_status') or 'not set'}, and it needs ready): make it first, or no take of it can be made")
        elif not _text(voices[name], "voice_id"):  # the id its engine knows it by (the job puts it, and `category`, on the row from the voice's metadata)
            fix("Voices", f"{who}: the voice “{name}” has no ElevenLabs id, so it is never sent to ElevenLabs")

    # Characters: who can have a master picture (only when the AI draws something: a film of screenshots and voices needs no actor), who can be recorded
    on_screen = [c for c in characters if _text(c, "presence") != "voice only"]
    for c in characters:
        who = _text(c, "title") or _text(c, "cast_id") or _text(c, "slug")
        spoken = speakers.get(_text(c, "speaker").lower(), 0)
        screen = c in on_screen and bool(pictures)
        if screen:
            if not _text(c, "actor"):
                fix("Characters", f"{who} has no actor: no master picture can be made")
            elif _text(c, "actor") not in actors:
                fix("Characters", f"{who}: the actor “{_text(c, 'actor')}” is not in this workspace")
            if not _text(c, "role"):
                look("Characters", f"{who} has no description (Role): the picture only has the actor to go by")
            if not _text(c, "costume"):
                look("Characters", f"{who} has no costume: the pictures use the actor's own clothes")
            if not _text(c, "master"):
                look("Characters", f"{who} has no master picture yet (make it before any still)")
        if spoken:
            if not _text(c, "voice"):
                fix("Voices", f"{who} speaks {spoken} line{'s' if spoken != 1 else ''} but has no voice: nothing can be recorded")
            else:
                voice_problem(_text(c, "voice"), who)
    # a speaker with no Character: each line needs a voice of its own
    for speaker, n in sorted(speakers.items()):
        if speaker in by_speaker:
            continue
        own = [ln for ln in lines if _text(ln, "speaker").lower() == speaker]
        if any(not _text(ln, "voice") for ln in own):
            fix("Voices", f"{speaker} speaks {n} line{'s' if n != 1 else ''} and has no Character and no voice on the lines")
    for ln in lines:
        if _text(ln, "voice") and _text(ln, "voice") not in voices:
            voice_problem(_text(ln, "voice"), f"a line by {_text(ln, 'speaker') or 'someone'}")
            break

    longer = [ln for ln in lines if (fit := _number(ln, "fit_seconds")) and (took := _number(ln, "duration_seconds")) and took > fit + 0.05]
    if longer:  # a take longer than its Fit note asks for: the render does not shorten it yet (v242)
        shown = ", ".join(f"{_text(ln, 'speaker') or 'a line'} {_number(ln, 'duration_seconds'):g} s, fit {_number(ln, 'fit_seconds'):g} s" for ln in longer[:3]) + ("…" if len(longer) > 3 else "")
        look("Voices", f"{len(longer)} line{'s' if len(longer) != 1 else ''} take longer than their Fit note asks for ({shown}): the render does not speed up or pad a take to it yet")
    # Beats: the cast of each picture. Only a beat the AI will draw is asked who is in it and what it shows: a plain card, a screenshot or clip, a
    # terminal beat (its Terminal notes name a command to capture) and a beat whose picture is already put there have no picture to describe.
    nobody = sorted((_text(b, "number") for b in pictures if not _slugs(b.get("cast"))), key=numbering.order_key)
    if nobody:
        look("Beats", f"{len(nobody)} beat{'s' if len(nobody) != 1 else ''} with nobody in the cast (the picture shows no one): {_names(nobody)}")
    captured = sorted((_text(b, "number") for b in beats if (_text(b, "screen") and not _text(b, "still")) or (_text(b, "clip_name") and not _text(b, "clip"))), key=numbering.order_key)
    if captured:  # a screenshot or clip someone captures: a draft shows a labelled card until it is there, a full render needs it
        look("Beats", f"{len(captured)} beat{'s' if len(captured) != 1 else ''} wait for a screenshot or clip to be captured (the capture list names each): a draft shows a labelled card, a full render needs the file: {_names(captured)}")
    waiting = [b for b in beats if terminal[id(b)] and not _text(b, "still") and not _text(b, "clip") and not video_notes.is_captured(b)]  # (a made terminal clip is its picture)
    outputs = {id(b): video_notes.pending_outputs(b, commands[id(b)], video_notes.slides_of(b, by_beat.get(_text(b, "slug"), []))) for b in waiting}
    typed = sorted((_text(b, "number") for b in waiting if outputs[id(b)]), key=numbering.order_key)
    if typed:  # a console output someone captures: the same as a screenshot, and the capture list names each command
        look("Beats", f"{len(typed)} beat{'s' if len(typed) != 1 else ''} wait{'s' if len(typed) == 1 else ''} for a console output to be captured (the capture list names each command): a draft shows a labelled card, a full render needs a picture: {_names(typed)}")
    unmade = sorted((_text(b, "number") for b in waiting if not outputs[id(b)]), key=numbering.order_key)
    if unmade:  # every output is attached: the clip is the next step (the terminal package's workflow), and a full render needs it
        look("Beats", f"{len(unmade)} beat{'s' if len(unmade) != 1 else ''} ha{'s' if len(unmade) == 1 else 've'} every console output and wait{'s' if len(unmade) == 1 else ''} for the terminal clip to be made (the workflow Make this story's terminal clips, from the Screenplay Studio: terminal clips package): a draft shows a labelled card, a full render needs the clip: {_names(unmade)}")
    unknown = sorted({s for b in beats for s in _slugs(b.get("cast")) if s not in by_slug})
    if unknown:
        fix("Beats", f"the cast names {_names(unknown)}, who {'is' if len(unknown) == 1 else 'are'} not a Character of this story")
    for key, label in (("expression", "what the people are doing (expression)"), ("focus", "the one thing the picture is about (focus)")):
        n = sum(1 for b in pictures if not _text(b, key))
        if n and n == len(pictures):
            look("Beats", f"no beat says {label}: the picture is made from the beat's words alone")
        elif n:
            look("Beats", f"{n} of {len(pictures)} beats do not say {label}")
    scene_slugs = {_text(s, "slug") for s in scenes}
    lost = sorted((_text(b, "number") for b in beats if _text(b, "scene") and _text(b, "scene") not in scene_slugs), key=numbering.order_key)
    if lost:
        look("Beats", f"{len(lost)} beat{'s' if len(lost) != 1 else ''} name a scene that is not there: {_names(lost)}")

    covered = _fades_over_speech(story, beats, lines)
    if covered:
        one = len(covered) == 1
        look("Beats", f"{len(covered)} fade{' is' if one else 's are'} longer than the quiet at {'its' if one else 'their'} cut, so someone speaks over black: {_names(covered)}. "
             "Shorten the fade, or give the beat before it more tail and the beat after it more lead-in")  # fmt: skip

    # Scenes: one that only beats nobody draws are in (screens, terminals, cards) is never seen, so what is in it is not asked
    in_scene: dict[str, list[dict]] = defaultdict(list)
    for b in beats:
        in_scene[_text(b, "scene")].append(b)
    seen = [s for s in scenes if not in_scene.get(_text(s, "slug")) or any(drawn(b) for b in in_scene[_text(s, "slug")])]
    bare = [_text(s, "place") or _text(s, "slug") for s in seen if not _text(s, "set_dressing")]
    if bare:
        look("Scenes", f"{len(bare)} of {len(seen)} scenes have no set dressing (what is in the place): {_names(bare)}")

    # Sounds
    empty = [_text(s, "title") or _text(s, "slug") for s in sounds if _text(s, "source") in ("", "generated") and not _text(s, "prompt")]
    if empty:
        fix("Sounds", f"{len(empty)} sound{'s' if len(empty) != 1 else ''} to generate with no prompt: {_names(empty)}")
    score = f"{_text(story, 'slug')}-score" if not pictures else ""  # the import's placeholder for the music under the film: a film with nothing drawn (screens, terminals) is not waiting for it, so its length is not asked
    unsized = [_text(s, "title") or _text(s, "slug") for s in sounds if _text(s, "source") in ("", "generated") and not s.get("duration_seconds") and _text(s, "prompt") and _text(s, "slug") != score]
    if unsized:
        look("Sounds", f"{len(unsized)} sound{'s' if len(unsized) != 1 else ''} with no length (the generator then guesses): {_names(unsized)}")
    # A Sound's length holds any real length (your own 72 s music bed), but ElevenLabs makes an effect or ambience of 0.5 to 30 s and refuses
    # anything else: one queued with a length outside that would ask for the credit and then fail.
    too_long = [f"{_text(s, 'title') or _text(s, 'slug')} ({_seconds(s):g} s)" for s in sounds if _text(s, "source") in ("", "generated") and _text(s, "kind") != "music"
                and _seconds(s) is not None and not EFFECT_SECONDS[0] <= _seconds(s) <= EFFECT_SECONDS[1]]  # fmt: skip
    if too_long:
        fix("Sounds", f"ElevenLabs makes a sound {EFFECT_SECONDS[0]:g} to {EFFECT_SECONDS[1]:g} s long, and {len(too_long)} to generate ask{'s' if len(too_long) == 1 else ''} for another length: {_names(too_long)}. "
            "Change the length, empty it to let ElevenLabs pick, or use your own file")  # fmt: skip
    same: dict[str, list[str]] = defaultdict(list)
    for s in sounds:
        if _text(s, "prompt"):
            same[" ".join(_text(s, "prompt").lower().split())].append(_text(s, "title") or _text(s, "slug"))
    again = [f"“{names[0]}” ×{len(names)}" for names in same.values() if len(names) > 1]
    if again:
        look("Sounds", f"the same sound is described more than once ({_names(again)}): one sound can be used in several beats")
    if plan:
        _voice_plan(plan, characters, lines, voices, fix, look)
    return out


def _fades_over_speech(story: dict, beats: list[dict], lines: list[dict]) -> list[str]:
    """The fades that reach into speech, each named by its beat. A fade goes to black inside the two beats around a cut, half in each, so each half
    must fit in the quiet there: the tail of the beat it leaves and the lead-in of the beat it enters. The film's own two ends are not shared: the
    first beat's fade up (FADE IN:) and the fade out after the last beat take their whole length from that one beat, unless a card stands there.
    The same rules as the pull's (`transition_of`, `end_transition_of`), so what is said here is what the render does."""
    ordered = sorted(beats, key=lambda b: numbering.order_key(_text(b, "number")))
    spoken = {_text(ln, "beat") for ln in lines}

    def quiet(beat: dict, field: str, default: float) -> float:
        if _text(beat, "slug") not in spoken:
            return float("inf")  # nobody speaks in it: all of it is quiet
        return timing_of(beat, story).get({"lead_seconds": "lead", "tail_seconds": "tail"}[field], default)  # the beat's own, else the story's

    def around(k: int, beat: dict) -> tuple[float, float]:
        """The quiet before and after the cut into this beat. A picture lead moves the cut to that long before the first word: the quiet after it is
        the lead, the quiet before it what is left of the tail before and the lead-in (less than nothing: the cut falls inside the line before)."""
        lead, tail = quiet(beat, "lead_seconds", LEAD), (quiet(ordered[k - 1], "tail_seconds", TAIL) if k else float("inf"))
        picture = timing_of(beat, story).get("picture_lead")
        if picture is None:
            return tail, lead
        if lead == float("inf"):  # a silent beat's picture comes its lead before the beat starts
            return tail - picture, lead
        return tail + lead - picture, picture

    found: list[str] = []
    for k, beat in enumerate(ordered):
        opens = k == 0 and cards.card_of(story, "intro") is None
        way_in = transition_of(beat, {"transition_seconds": story.get("transition_seconds")} if opens else story)
        if way_in.get("transition") != "fade" and not (opens and way_in):  # (the first beat's dissolve has nothing to melt from: it is a fade up too)
            continue
        seconds = way_in.get("transition_seconds") or DEFAULT_TRANSITION_SECONDS
        share = seconds if opens else seconds / 2
        before, after = around(k, beat)
        if share > after or (k and share > before):
            found.append(f"into beat {_text(beat, 'number')}")
    ending = end_transition_of(story)
    if ordered and ending and cards.card_of(story, "outro") is None:
        if (ending.get("end_transition_seconds") or DEFAULT_TRANSITION_SECONDS) > quiet(ordered[-1], "tail_seconds", TAIL):
            found.append(f"out of beat {_text(ordered[-1], 'number')} (the end of the film)")
    return found


def _voice_plan(plan: dict, characters: list[dict], lines: list[dict], voices: dict[str, dict], fix, look) -> None:
    """What the ElevenLabs plan allows, from what its usage lookup said (`tier`, `characters_left`, `resets_at`): whether the lines still to record fit
    in what is left, and whether a library voice is used on a free plan, which refuses it only when a recording is asked for."""
    tier = str(plan.get("tier") or "").strip().lower()
    try:
        left = int(plan.get("characters_left"))
    except (TypeError, ValueError):
        left = None
    to_record = [ln for ln in lines if str(ln.get("source") or "generated") == "generated" and not str(ln.get("audio") or "").strip() and str(ln.get("text") or "").strip()]
    needed = sum(len(str(ln.get("text"))) for ln in to_record)
    resets = f", until it resets on {str(plan['resets_at'])[:10]}" if plan.get("resets_at") else ""
    if left is not None and needed:
        if needed > left:
            fix("Voices", f"the {len(to_record)} lines still to record need about {needed:,} characters and the {tier or 'ElevenLabs'} plan has {left:,} left{resets}: a recording would stop partway")
        else:
            look("Voices", f"the {len(to_record)} lines still to record need about {needed:,} of the {left:,} characters the {tier or 'ElevenLabs'} plan has left{resets}")
    if tier == "free":
        used = {str(c.get("voice")) for c in characters if str(c.get("voice") or "").strip()} | {str(ln.get("voice")) for ln in lines if str(ln.get("voice") or "").strip()}
        library = sorted(v for v in used if str((voices.get(v) or {}).get("category") or "").lower() == "professional")
        if library:
            fix("Voices", f"the free ElevenLabs plan refuses library voices when a recording is asked for: {', '.join(library[:SHOWN])}")


AREAS = ("Story", "Characters", "Voices", "Beats", "Scenes", "Sounds", "Timing")


def report(findings: list[tuple[str, str, str]], counts: dict[str, int], when: str) -> tuple[str, int, int]:
    """The findings in words, and how many must be fixed and how many are worth a look."""
    fixes = [f for f in findings if f[0] == "fix"]
    looks = [f for f in findings if f[0] == "look"]
    head = ", ".join(f"{n} {name}" for name, n in counts.items() if n)
    lines = [f"Checked {when}: {head}."]
    if not fixes:
        lines.append("Nothing stops a picture or a recording from being made.")
    for title, group in (("Fix before making anything", fixes), ("Worth a look", looks)):
        if not group:
            continue
        lines += ["", f"{title} ({len(group)}):"]
        for area in AREAS:
            lines += [f"  {area}: {text}" for level, a, text in group if a == area]
    return "\n".join(lines), len(fixes), len(looks)

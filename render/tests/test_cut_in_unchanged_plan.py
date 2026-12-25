"""Cut-ins (v245) change nothing for a story that has none: the plan is exactly the plan it was.

`old_plan` below is the plan function as it stood before cut-ins (v244, copied whole, with `_pictures`); thousands of made-up stories are laid out by it
and by the plan that is shipped now, and every number of every shot (where its picture and its sound start, how long, where each line, sound, camera
cue and look falls, the mix cues and the emphasised words) must be the same to the last digit. A story whose cut-ins can not cut in (the first shot,
the one after the title card, the first of a chapter) is laid out as a story with none. Also: a cut-in on any other shot never moves a line."""

import random
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from storyrender import clip as clips
from storyrender import manifest
from storyrender.manifest import CutIn, Line, Manifest, Sfx, Shot

# ---- the plan as it stood before cut-ins (v244) ---------------------------------------------------------------------------------------------------

def old_plan(story: Manifest) -> manifest.Timeline:
    """Lay the shots end to end: each lasts as long as its lines need (with the silences around them), or its hold when that is longer: a beat that is
    too quick to take in is given its hold, the picture staying up after the last line. That is the sound's layout; the pictures are cut from it
    (see `_pictures`), on the same clock, so the film is as long either way."""
    shots: list[manifest.PlannedShot] = []
    clock = 0.0
    said: dict[str, manifest.PlannedLine] = {}  # every line laid so far, by its id: a cue on one of its words is placed from it
    moves: list[tuple[float, dict]] = []  # the camera cues, where on the film each falls
    rung = 0.0  # where the latest sound that rings over ends, on the film
    for index, shot in enumerate(story.shots):
        cursor = shot.lead
        lines: list[manifest.PlannedLine] = []
        last_end = 0.0  # where the latest line ends, in the shot's own seconds: with nudges an earlier line may end after the last
        for line in shot.lines:
            together = line.simultaneous and bool(lines)  # dual dialogue: it starts when the line before starts, and the next follows the later of the two
            if together:
                cursor = lines[-1].start - clock
            if line.nudge:
                cursor = max(cursor + line.nudge, -clock)  # never before the film starts; the next line follows this one where it now ends
            lines.append(manifest.PlannedLine(line, clock + cursor))
            if together:
                cursor = max(lines[-2].start - clock + lines[-2].line.duration, cursor + line.duration) + shot.gap
                last_end = max(last_end, cursor - shot.gap)
                continue
            last_end = max(last_end, cursor + line.duration)
            cursor += line.duration + shot.gap
        moved = any(line.nudge or line.simultaneous for line in shot.lines)
        spoken = (max(cursor - shot.gap, last_end) if moved else cursor - shot.gap) + shot.tail if shot.lines else 0.0
        said.update((p.line.ref, p) for p in lines if p.line.ref)
        # On a word: nudged. Placed in the beat (`at`, v222): a negative one starts before the beat. Either way, never before the film starts.
        sfx_at = [(max(manifest._on_word(said, fx.line, fx.line_at, fx.line_share) + fx.line_nudge, 0.0) - clock) if fx.line in said else max(fx.at, -clock) for fx in shot.sfx]
        sfx_end = max((at + fx.duration for at, fx in zip(sfx_at, shot.sfx, strict=True) if not fx.ring), default=0.0)
        # A sound that rings over (v225) never lengthens its beat: it sounds on over the pictures after it. The film still never ends before it does,
        # so the last beat waits for every one still ringing, as it waits for a sound of its own.
        rung = max([rung, *(clock + at + fx.duration for at, fx in zip(sfx_at, shot.sfx, strict=True) if fx.ring)])
        if index == len(story.shots) - 1 and rung > 0:
            sfx_end = max(sfx_end, rung - clock)
        hold, anchor = shot.hold, None
        if shot.starts_during and shot.starts_during["line"] in said:  # it comes in at a word already spoken: its hold counts from there
            anchor = manifest._on_word(said, shot.starts_during["line"], shot.starts_during.get("at"), shot.starts_during.get("share"))
            hold = max(0.0, anchor + shot.hold - clock) if shot.hold else 0.0
        duration = max(hold, spoken, sfx_end, shot.clip.duration if shot.clip else 0.0) + shot.after  # a clip plays to its end
        if index == len(story.shots) - 1:
            duration += story.end_hold
        shots.append(manifest.PlannedShot(shot, clock, duration, lines, sfx_at=sfx_at, anchor=anchor))  # (a sound may start before its beat's sound: into the beat before)
        for bucket, cues in (("camera", shot.camera_cues), ("looks", shot.look_cues), ("mix", shot.mix_cues), ("emphasis", shot.emphasis_cues)):
            for cue in cues:
                when = manifest._on_word(said, cue["line"], cue.get("at"), cue.get("share")) if cue.get("line") in said else clock + cue.get("at", 0.0) if not cue.get("line") else None
                if when is not None:
                    moves.append((when + cue.get("nudge", 0.0), len(shots) - 1, bucket, {k: v for k, v in cue.items() if k not in ("line", "at", "share", "nudge")}))
        clock += duration
    old_pictures(shots, clock)
    timeline = manifest.Timeline(shots)
    for when, own, bucket, cue in moves:  # a camera cue or a look changes the picture that is up when it falls (one that came in at an earlier word, perhaps)
        if bucket in ("mix", "emphasis"):
            getattr(timeline, bucket).append((max(when, 0.0), cue))  # the sound and the captions run on the film's clock: never before it starts
            continue
        when = max(when, shots[own].start)  # a nudge never brings it before its own beat's picture is up
        planned = next((p for p in reversed(shots) if p.start <= when + 1e-9), shots[0]) if shots else None
        if planned is not None:
            getattr(planned, bucket).append((when - planned.start, cue))
    return timeline


def old_pictures(shots: list[manifest.PlannedShot], total: float) -> None:
    """Where each shot's picture starts and how long it is up. A shot with no picture lead starts its picture where its sound starts (or at its first
    word, when that comes earlier): as it always did. A line's own nudge never moves its picture (v217). One with a lead starts it that long before its first word (a silent one, before its own
    start). A picture brought forward never comes before 0, never leaves the one before it less than manifest.MIN_PICTURE, and never comes later than its sound
    starts unless its lead asks for that (a lead shorter than the lead-in). Nothing changes when no shot asks for a lead or a nudge."""
    starts: list[float] = []
    for k, planned in enumerate(shots):
        here = planned.audio_start
        # Where the first word would fall with no nudge of its own: a nudge moves the voice, never the picture cut from it.
        first_word = planned.lines[0].start - planned.lines[0].line.nudge if planned.lines else here
        lead = planned.shot.picture_lead
        wanted = first_word - lead if lead is not None else min(here, first_word)
        if planned.anchor is not None:
            wanted = planned.anchor  # a picture that comes in at a word of a line before it
        if k == 0:
            starts.append(0.0)
        elif wanted == here:
            starts.append(here)
        else:
            starts.append(max(starts[-1], min(max(wanted, starts[-1] + manifest.MIN_PICTURE), max(wanted, here), total)))
    if all(at == planned.audio_start for at, planned in zip(starts, shots, strict=True)):
        return  # the pictures are the sound's windows, to the last digit
    for k, planned in enumerate(shots):
        planned.start = starts[k]
        planned.duration = (starts[k + 1] if k + 1 < len(shots) else total) - starts[k]


# ---- made-up stories ------------------------------------------------------------------------------------------------------------------------------


def _numbers(timeline: manifest.Timeline) -> list:
    """Everything the plan says, as plain numbers and names (floats exactly as they are): what a render and a timeline are made from."""
    return [
        [
            (p.shot.id, p.start, p.duration, p.audio_start, p.audio_duration, p.anchor, p.sfx_at, p.camera, p.looks, [(ln.line.ref, ln.start) for ln in p.lines])
            for p in timeline.shots
        ],
        timeline.mix,
        timeline.emphasis,
        timeline.duration,
    ]


def _story(rng: random.Random) -> Manifest:
    """A made-up story: spoken and silent shots, holds, clips, pauses, nudges, dual dialogue, picture leads, pictures that come in at a word, sounds on
    words and ringing ones, every sort of cue, chapters, title and end cards, an end hold."""
    shots: list[Shot] = []
    heard: list[str] = []  # the lines laid so far
    chapter = None
    for n in range(rng.randint(1, 9)):
        if rng.random() < 0.3:
            chapter = f"c{rng.randint(1, 3)}"
        lines = []
        for j in range(rng.choice([0, 0, 1, 1, 2, 3])):
            ref = f"l{n}-{j}"
            lines.append(
                Line(
                    "words here", duration=round(rng.uniform(0.2, 6.0), 3), ref=ref, nudge=rng.choice([0.0] * 5 + [-0.4, 0.3, 1.0]), simultaneous=rng.random() < 0.1
                )
            )
        sfx = []
        for j in range(rng.choice([0, 0, 0, 1, 2])):
            on_word = lines and rng.random() < 0.5
            sfx.append(
                Sfx(
                    Path("x.wav"), at=round(rng.uniform(-0.5, 2.0), 3), duration=round(rng.uniform(0.2, 9.0), 3), ring=rng.random() < 0.3,
                    line=rng.choice(lines).ref if on_word else None, line_at=round(rng.uniform(0, 1.5), 3) if on_word else None, line_nudge=rng.choice([0.0, 0.2]),
                )
            )
        during = {"line": rng.choice(heard), "at": round(rng.uniform(0, 1.5), 3)} if heard and rng.random() < 0.2 else None
        shot = Shot(
            f"b{n}", Path(), hold=rng.choice([0.0, 0.0, 1.5, 4.0, 10.0]), lines=lines, sfx=sfx,
            lead=rng.choice([manifest.LEAD, 0.0, 0.5]), gap=rng.choice([manifest.GAP, 0.0]), tail=rng.choice([manifest.TAIL, 0.0, 1.0]),
            after=rng.choice([0.0] * 4 + [1.0, 2.5]), picture_lead=rng.choice([None] * 4 + [0.0, 0.8, 3.0]), chapter=chapter, starts_during=during,
            clip=clips.Clip(Path("c.mp4"), duration=round(rng.uniform(1.0, 8.0), 3)) if rng.random() < 0.15 else None,
        )
        for bucket in ("camera_cues", "look_cues", "mix_cues", "emphasis_cues"):
            if lines and rng.random() < 0.25:
                getattr(shot, bucket).append({"kind": "punch" if bucket == "camera_cues" else "flash", "line": rng.choice(lines).ref, "at": 0.5})
        heard += [ln.ref for ln in lines]
        shots.append(shot)
    if rng.random() < 0.2:
        shots.insert(0, Shot("intro", Path(), hold=2.0))
    if rng.random() < 0.2:
        shots.append(Shot("outro", Path(), hold=3.0))
    return Manifest("t", (360, 640), 24, shots, end_hold=rng.choice([0.0, 0.0, 1.0]))


STORIES = 4000


def test_a_story_with_no_cut_ins_is_planned_exactly_as_it_was():
    rng = random.Random(245)
    for n in range(STORIES):
        story = _story(rng)
        assert _numbers(manifest.plan(story)) == _numbers(old_plan(story)), f"story {n}"
        assert manifest.plan(story).cut_ins == [] and manifest.plan(story).pictures == manifest.plan(story).shots


def test_cut_ins_that_cannot_cut_in_leave_the_plan_as_it_was():
    """Asked for on the first shot of the film, the shot after the title card and the first shot of a chapter, nothing is laid over: the plan is the one
    the story had without them."""
    rng = random.Random(7)
    seen = 0
    for n in range(STORIES):
        story = _story(rng)
        flagged = Manifest(**{**story.__dict__, "shots": [replace(s, cut_in=CutIn(seconds=5.0, fade=0.4)) if manifest.cut_in_blocker([replace(x, cut_in=CutIn()) for x in story.shots], k) else s for k, s in enumerate(story.shots)]})
        seen += sum(s.cut_in is not None for s in flagged.shots)
        assert _numbers(manifest.plan(flagged)) == _numbers(old_plan(story)), f"story {n}"
    assert seen > 500  # the stories had plenty of such shots


def test_a_cut_in_never_moves_a_line_or_a_sound_it_only_takes_its_hold_away():
    """A cut-in lasts as long as its words and sounds, so with its hold and its clip taken from the shot (a serial shot with neither) every line, sound and
    cue of the film is where it is when the shot is a cut-in: the sound is laid the same either way."""
    rng = random.Random(11)
    seen = 0
    for n in range(STORIES):
        story = _story(rng)
        cut = Manifest(**{**story.__dict__, "shots": [replace(s, cut_in=CutIn(seconds=rng.choice([None, 3.0, 12.0]), fade=rng.choice([0.0, 0.4]))) if rng.random() < 0.4 else s for s in story.shots]})
        flags = manifest.cutting(cut.shots)
        seen += sum(flags)
        serial = Manifest(**{**cut.__dict__, "shots": [replace(s, cut_in=None, hold=0.0, clip=None) if on else replace(s, cut_in=None) for s, on in zip(cut.shots, flags, strict=True)]})
        a, b = manifest.plan(cut), manifest.plan(serial)
        # (the film may end later than its sound: it waits for a cut-in that is still up)
        assert [[(ln.line.ref, ln.start) for ln in p.lines] for p in a.shots] == [[(ln.line.ref, ln.start) for ln in p.lines] for p in b.shots], f"story {n}"
        assert [(p.audio_start, p.audio_duration, p.sfx_at) for p in a.shots] == [(p.audio_start, p.audio_duration, p.sfx_at) for p in b.shots], f"story {n}"
        assert sum(p.duration for p in a.pictures) == a.duration and all(p.duration == 0 for p in a.shots if p.cut_in)
    assert seen > 2000


# ---- the fade out of a cut-in at the end of the film (after v245) ----------------------------------------------------------------------------


def v245_cut_in_windows(shots: list[manifest.PlannedShot], sound_ends: dict[int, float | None], total: float) -> list[manifest.CutInWindow]:
    """`_cut_in_windows` as v245 shipped it (copied whole): every cut-in that is not handed over fades out at its end, the last one of the film too."""
    starts = manifest._picture_starts(shots, total)
    asked = []
    for k, planned in enumerate(shots):
        if not planned.cut_in:
            continue
        ask = planned.shot.cut_in
        start = starts[k]
        end = sound_ends.get(k)
        seconds = ask.seconds if ask.seconds else (planned.shot.clip.duration if planned.shot.clip else None)
        if seconds is None:
            seconds = end - start if end is not None and end > start else manifest.CUT_IN_HOLD
        asked.append((start, k, seconds, min(ask.fade, seconds / 2) if ask.fade > 0 else 0.0))
    asked.sort(key=lambda a: (a[0], a[1]))
    windows = []
    for n, (start, k, seconds, fade) in enumerate(asked):
        following = asked[n + 1] if n + 1 < len(asked) else None
        joined = following is not None and following[0] <= start + seconds + manifest.CUT_IN_JOIN
        end = following[0] + following[3] if joined else start + seconds
        windows.append(manifest.CutInWindow(shots[k], start, end, fade, 0.0 if joined else fade))
    return windows


@contextmanager
def _v245_windows():
    keep = manifest._cut_in_windows
    manifest._cut_in_windows = v245_cut_in_windows
    try:
        yield
    finally:
        manifest._cut_in_windows = keep


def _windows(timeline: manifest.Timeline) -> list:
    return [(w.shot.id, w.start, w.end, w.fade_in, w.fade_out) for w in timeline.cut_ins]


def test_only_the_fade_out_of_a_cut_in_that_reaches_the_films_end_changes_never_a_length_or_a_start():
    """Stories with cut-ins of every sort (some the last thing in the film, some gone well before it) are planned by v245's windows and by today's: the
    film's length and every number of every shot, line, sound and cue are the same to the last digit, and every window is too (where it comes in, where it
    goes, its fade in), except that the fade out is 0 for one that is still up when the film ends. Everything before it keeps its fade out."""
    rng = random.Random(246)
    reaching = earlier = faded = 0
    for n in range(STORIES):
        story = _story(rng)
        story = Manifest(**{**story.__dict__, "shots": [replace(s, cut_in=CutIn(seconds=rng.choice([None, 1.0, 3.0, 12.0]), fade=rng.choice([0.0, 0.4, 1.5]))) if rng.random() < 0.4 else s for s in story.shots]})
        new = manifest.plan(story)
        with _v245_windows():
            old = manifest.plan(story)
        assert _numbers(new) == _numbers(old), f"story {n}"
        assert len(new.cut_ins) == len(old.cut_ins), f"story {n}"
        for a, b in zip(new.cut_ins, old.cut_ins, strict=True):
            assert (a.shot.id, a.start, a.end, a.fade_in) == (b.shot.id, b.start, b.end, b.fade_in), f"story {n}"
            if a.end >= new.duration - 1e-3:  # up to the film's end
                reaching += 1
                faded += b.fade_out > 0
                assert a.fade_out == 0.0, f"story {n}"
            else:
                earlier += 1
                assert a.fade_out == b.fade_out, f"story {n}"
    assert reaching > 300 and earlier > 1000 and faded > 100  # the stories had plenty of both, and the old fade out at the end was often there to lose

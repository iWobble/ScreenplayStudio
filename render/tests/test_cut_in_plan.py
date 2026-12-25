"""Cut-ins (v245): a Screen or a Clip that cuts in OVER the running narration for N seconds, and then the picture before it returns, instead of being a
beat of its own. The rules are the Marvin Timeline's (`spine.cut_in`: frontend/src/lib/timelineCutIn.ts and its tests), which draws the film from the
same numbers, so each test below has its twin there: a cut-in lasts only as long as its words and sounds, its picture is laid over the film from where
its sound starts for its own seconds, the picture before it takes in its words, the film waits for one still up at its end, two that follow closely hand
over, the first shot of the film, of a chapter and the one after the title card stay ordinary shots."""

import json
from pathlib import Path

import pytest

from storyrender import clip as clips
from storyrender import manifest
from storyrender.manifest import CutIn, Line, Manifest, Sfx, Shot

_n = 0


def _spoken(sid: str, *seconds: float, silences: tuple[float, float, float] = (0.0, 0.0, 0.0), **kw) -> Shot:
    """A shot with no silences around its lines (unless asked), so the numbers are the lines'."""
    global _n
    lines = []
    for s in seconds:
        _n += 1
        lines.append(Line("words", duration=s, ref=f"{sid}-{_n}"))
    lead, gap, tail = silences
    return Shot(sid, Path(), lines=lines, lead=lead, gap=gap, tail=tail, **kw)


def _screen(sid: str, *seconds: float, up: float | None = None, fade: float = 0.0, **kw) -> Shot:
    """A cut-in: its picture is up for `up` seconds (its hold), cross-fading `fade` each way."""
    return _spoken(sid, *seconds, cut_in=CutIn(seconds=up, fade=fade), hold=up or 0.0, **kw)  # (the pull hands its seconds on as the hold too, for when it cannot cut in)


def _plan(*shots: Shot, **kw) -> manifest.Timeline:
    return manifest.plan(Manifest("t", (360, 640), 24, list(shots), **kw))


def _serial(timeline_shots: list[Shot], up: dict[str, float]) -> list[Shot]:
    """The same story with its screens as beats of their own, holding their seconds."""
    from dataclasses import replace

    return [replace(s, cut_in=None, hold=up[s.id]) if s.id in up else s for s in timeline_shots]


def _win(t: manifest.Timeline, i: int) -> tuple[float, float]:
    return (t.shots[i].start, t.shots[i].duration)


def _cut(t: manifest.Timeline, sid: str) -> tuple[float, float, float, float]:
    w = next(w for w in t.cut_ins if w.shot.id == sid)
    return (round(w.start, 6), round(w.end - w.start, 6), w.fade_in, w.fade_out)


def test_in_the_middle_the_beat_lasts_as_long_as_its_words_and_the_one_before_runs_on_underneath():
    shots = [_spoken("a", 5), _screen("b", 3, up=10), _spoken("c", 12)]
    t = _plan(*shots)
    a, b, c = t.shots
    assert [p.lines[0].start for p in t.shots] == [0, 5, 8]
    assert (b.duration, b.cut_in, b.audio_start, b.audio_duration) == (0.0, True, 5, 3)  # its sound is laid as a beat's, its picture has no turn
    assert _cut(t, "b") == (5, 10, 0.0, 0.0)  # up from where its sound starts, for its own seconds
    assert _win(t, 0) == (0, 8) and _win(t, 2) == (8, 12)  # the picture before it takes in its words
    assert b.start == 8  # its own picture is empty, where its words end
    assert t.duration == 20  # 5 + 3 + 12: the 10 s window ends inside the film, so nothing waits
    assert [p.shot.id for p in t.pictures] == ["a", "c"] and t.comes_in(b) == 5 and t.comes_in(a) == 0
    assert _plan(*_serial(shots, {"b": 10})).duration == 5 + 10 + 12  # flag off: the screen is a beat and holds 10 s


def test_a_silent_screen_takes_no_time_at_all():
    shots = [_spoken("a", 5), _screen("b", up=10), _spoken("c", 12)]
    t = _plan(*shots)
    assert (t.shots[1].duration, _cut(t, "b")) == (0.0, (5, 10, 0.0, 0.0))
    assert [_win(t, 0), _win(t, 2), t.duration] == [(0, 5), (5, 12), 17]
    assert _plan(*_serial(shots, {"b": 10})).duration - t.duration == 10  # shorter by the hold of the serial screen it replaces


def test_its_length_is_its_words_the_end_of_its_last_sound_and_the_quiet_after_it_the_hold_and_a_clip_add_nothing():
    rumble = Sfx(Path("x.wav"), at=1.0, duration=9.0)
    t = _plan(_spoken("a", 5), _screen("b", 3, up=10, sfx=[rumble]), _spoken("c", 12))
    assert (t.shots[1].audio_duration, t.shots[2].lines[0].start) == (10, 15)  # the rumble placed at 1 s ends at 10: max(words, sounds)
    t = _plan(_spoken("a", 5), _screen("b", 3, up=9, after=2.0), _spoken("c", 12))
    assert (t.shots[1].audio_duration, t.duration, _cut(t, "b")) == (5, 5 + 3 + 2 + 12, (5, 9, 0.0, 0.0))  # its words and the quiet where its scene ends
    clip = clips.Clip(Path("v.mp4"), duration=8.0)
    assert _plan(_spoken("a", 5), _screen("b", 3, clip=clip), _spoken("c", 12)).duration == 20  # a clip plays as long as it plays and adds no time


def test_several_in_a_row_run_on_over_the_same_picture_before_them():
    t = _plan(_spoken("a", 5), _screen("b", 2, up=1), _screen("c", 3, up=1), _spoken("d", 6))
    assert [_win(t, i) for i in range(4)] == [(0, 10), (7, 0), (10, 0), (10, 6)]
    assert t.duration == 16


def test_two_less_than_06_s_apart_hand_over_the_first_goes_where_the_second_is_fully_in_with_no_fade_out():
    def two(first_words: float, **kw) -> manifest.Timeline:
        return _plan(_spoken("a", 5), _screen("b", first_words, up=1), _screen("c", 2, up=3, **kw), _spoken("d", 10))

    assert (_cut(two(1.5), "b"), _cut(two(1.5), "c")) == ((5, 1.5, 0.0, 0.0), (6.5, 3, 0.0, 0.0))  # it stays up until the next one cuts in
    assert (_cut(two(1.7), "b"), _cut(two(1.7), "c")) == ((5, 1, 0.0, 0.0), (6.7, 3, 0.0, 0.0))  # 0.7 s apart: each is up for its own seconds
    over = _plan(_spoken("a", 5), _screen("b", 1.5, up=4), _screen("c", 2, up=3), _spoken("d", 10))
    assert _cut(over, "b") == (5, 1.5, 0.0, 0.0)  # the second starts while the first is still up: the first is cut short where it comes in
    three = _plan(_spoken("a", 5), _screen("b", 1.5, up=1), _screen("c", 1.5, up=1), _screen("d", 1.5, up=1), _spoken("e", 8))
    assert [(w.shot.id, w.end - w.start, w.fade_out) for w in three.cut_ins] == [("b", 1.5, 0.0), ("c", 1.5, 0.0), ("d", 1.0, 0.0)]  # the last is not handed over


def test_a_cut_in_handed_over_to_a_cross_fade_stays_until_that_one_is_fully_in_and_fades_in_but_not_out():
    t = _plan(_spoken("a", 5), _screen("b", 1.5, up=1, fade=0.4), _screen("c", 2, up=3, fade=0.4), _spoken("d", 10))
    assert _cut(t, "b") == (5, pytest.approx(1.9), 0.4, 0.0)  # goes at 6.5 + 0.4: where the second has faded in
    assert _cut(t, "c") == (6.5, 3, 0.4, 0.4)
    to_cut = _plan(_spoken("a", 5), _screen("b", 1.5, up=1, fade=0.4), _screen("c", 2, up=3), _spoken("d", 10))
    assert _cut(to_cut, "b") == (5, 1.5, 0.4, 0.0)  # the next one cuts in: it goes at once


def test_the_cross_fade_is_never_more_than_half_the_pictures_time():
    def fade_of(up: float, fade: float) -> float:
        return _cut(_plan(_spoken("a", 5), _screen("b", up=up, fade=fade), _spoken("c", 12)), "b")[2]

    assert (fade_of(6, 0.0), fade_of(6, 0.4), fade_of(6, 1.2), fade_of(6, 9), fade_of(0.5, 0.4)) == (0.0, 0.4, 1.2, 3.0, 0.25)


def test_a_cut_in_at_the_end_holds_the_film_until_its_picture_goes_as_a_ringing_sound_does():
    t = _plan(_spoken("a", 5), _screen("b", 2, up=10))
    assert _cut(t, "b") == (5, 10, 0.0, 0.0)
    assert t.duration == 15  # 5 + 10: the film ends where the picture does, not where the words do (7)
    assert _win(t, 0) == (0, 15)  # the picture before it runs on to the end
    # the end card is held that long, as for a ringing sound
    card = _plan(_spoken("a", 5), _screen("b", 2, up=10), Shot("outro", Path(), hold=3.0))
    assert (card.shots[-1].duration, card.duration) == (8, 15)  # 8 s, not its 3
    # a cut-in that is gone before the last word waits for nothing
    assert _plan(_spoken("a", 5), _screen("b", 7, up=2)).duration == 12
    # and one in the middle that outlasts the film's end at the last beat: the last beat waits
    mid = _plan(_spoken("a", 5), _screen("b", 1, up=20), _spoken("c", 4))
    assert (mid.duration, mid.shots[2].duration) == (25, 4 + 15)


def test_a_cut_in_still_up_when_the_film_ends_stays_to_the_end_with_no_fade_out_one_that_ends_sooner_keeps_its_fade_out():
    """A film ends on its last screen: a cross-fade out at the end would dissolve it into the picture before it in the film's last half second. Only the
    fade OUT goes (the fade in stays), and only for a cut-in whose window reaches the film's end; no length or start changes."""
    outlasts = _plan(_spoken("a", 5), _screen("b", 2, up=10, fade=0.4))  # up to 15: the film waits for it (7 by its words)
    assert _cut(outlasts, "b") == (5, 10, 0.4, 0.0) and outlasts.duration == 15 == outlasts.cut_ins[-1].end
    exact = _plan(_spoken("a", 5), _screen("b", 3, up=3, fade=0.4))  # its own seconds end exactly where its words, and so the film, do
    assert _cut(exact, "b") == (5, 3, 0.4, 0.0) and exact.duration == 8
    ahead = _plan(_spoken("a", 5), _screen("b", 1, up=20, fade=0.4), _spoken("c", 4))  # up past the last beat's words: that beat waits for it
    assert _cut(ahead, "b") == (5, 20, 0.4, 0.0) and ahead.duration == 25
    sooner = _plan(_spoken("a", 5), _screen("b", 2, up=3, fade=0.4), _spoken("c", 10))  # gone at 8, the film runs to 17
    assert _cut(sooner, "b") == (5, 3, 0.4, 0.4) and sooner.duration == 17
    held = _plan(_spoken("a", 5), _screen("b", 3, up=3, fade=0.4), end_hold=1.0)  # gone where its words end, the end hold shows the picture before it
    assert _cut(held, "b") == (5, 3, 0.4, 0.4) and held.duration == 9
    cut = _plan(_spoken("a", 5), _screen("b", 2, up=10))  # a cut has no fades either way: as it was
    assert _cut(cut, "b") == (5, 10, 0.0, 0.0)


def test_a_cut_in_followed_by_another_within_06_s_still_hands_over_and_only_the_one_at_the_end_loses_its_fade_out():
    t = _plan(_spoken("a", 5), _screen("b", 1.5, up=1, fade=0.4), _screen("c", 2, up=6, fade=0.4))  # c: up from 6.5 to 12.5, the film's end
    assert _cut(t, "b") == (5, pytest.approx(1.9), 0.4, 0.0)  # b goes where c has faded in, as before
    assert _cut(t, "c") == (6.5, 6, 0.4, 0.0) and t.duration == 12.5
    apart = _plan(_spoken("a", 5), _screen("b", 1.5, up=1, fade=0.4), _screen("c", 2, up=6, fade=0.4), _spoken("d", 20))
    assert _cut(apart, "b")[3] == 0.0 and _cut(apart, "c")[3] == 0.4  # the same two, with the film running on past them: c fades out at its end
    mid = _plan(_spoken("a", 5), _screen("b", 1, up=1.5, fade=0.4), _screen("c", 1, up=1, fade=0.4), _spoken("d", 10))
    assert _cut(mid, "b")[3] == 0.0 and _cut(mid, "c")[3] == 0.4  # a screen well before the end fades out as ever


def test_with_nothing_before_it_it_is_an_ordinary_shot_the_first_of_the_film_the_one_after_the_title_card_the_first_of_a_chapter():
    opens = _plan(_screen("a", 2, up=6), _spoken("b", 3))
    assert (opens.cut_ins, opens.shots[0].duration, opens.duration) == ([], 6, 9)  # nothing to cut over: it holds, as a beat does
    carded = _plan(Shot("intro", Path(), hold=2.0), _screen("a", 2, up=6), _spoken("b", 3))
    assert (carded.cut_ins, carded.shots[1].duration, carded.duration) == ([], 6, 2 + 6 + 3)
    chapters = _plan(_spoken("a", 2, chapter="c1"), _screen("b", 1, up=6, chapter="c2"), _screen("c", 1, up=1, chapter="c2"))
    assert [w.shot.id for w in chapters.cut_ins] == ["c"]  # the second of the chapter has one to cut over
    assert _win(chapters, 1) == (2, 7) and _win(chapters, 2) == (9, 0)  # its own picture holds for 6 s, with the cut-in's words after it


def test_the_render_says_why_a_shot_that_asked_to_cut_in_plays_as_a_shot_of_its_own(tmp_path):
    shots = [{"id": "intro", "hold": 1}, {"id": "b1", "hold": 3, "cut_in": True}, {"id": "b2", "lines": [{"duration": 2}], "chapter": "c1"}, {"id": "b3", "hold": 3, "cut_in": {"seconds": 5, "fade": 0.4}, "chapter": "c2"}]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"title": "t", "shots": [{**s, "still": "x.png"} for s in shots], "chapters": [{"id": "c1"}, {"id": "c2"}]}))
    (tmp_path / "x.png").write_bytes(b"x")
    story = manifest.load(path, probe=lambda f: 1.0)
    assert [n.split(", but ")[1].split(", so")[0] for n in story.notes] == ["it comes right after the title card", "it is the first shot of its chapter"]
    assert story.shots[3].cut_in == CutIn(seconds=5.0, fade=0.4)
    assert [s.cut_in for s in story.shots[:3]] == [None, CutIn(), None]


def test_a_bad_cut_in_is_refused_by_name(tmp_path):
    for bad in ("yes", {"seconds": -1}, {"fade": -1}, {"seconds": "soon"}):
        path = tmp_path / "manifest.json"
        path.write_text(json.dumps({"title": "t", "shots": [{"id": "b1", "hold": 1}, {"id": "b2", "hold": 1, "cut_in": bad}]}))
        with pytest.raises(manifest.ManifestError, match="shot b2: cut_in"):
            manifest.load(path, probe=lambda f: 1.0, need_stills=False)


def test_with_no_seconds_it_is_up_while_its_words_and_sounds_are_a_silent_one_four_seconds():
    assert _cut(_plan(_spoken("a", 5), _screen("b", 3), _spoken("c", 12)), "b") == (5, 3, 0.0, 0.0)
    assert _cut(_plan(_spoken("a", 5), _screen("b"), _spoken("c", 12)), "b") == (5, 4, 0.0, 0.0)  # as a beat with nothing in it holds
    sounded = _plan(_spoken("a", 5), _screen("b", sfx=[Sfx(Path("x.wav"), at=0.0, duration=9.0)]), _spoken("c", 12))
    assert _cut(sounded, "b") == (5, 9, 0.0, 0.0)  # up while its own sound plays
    quiet = _plan(_spoken("a", 5, silences=(0.3, 0.25, 0.35)), _screen("b", 3, silences=(0.3, 0.25, 0.35)), _spoken("c", 12))
    assert _cut(quiet, "b") == (pytest.approx(5.65), pytest.approx(3.65), 0.0, 0.0)  # the lead before the words and the tail after them are the beat's
    clip = clips.Clip(Path("v.mp4"), duration=7.0)
    assert _cut(_plan(_spoken("a", 5), _screen("b", clip=clip), _spoken("c", 12)), "b") == (5, 7, 0.0, 0.0)  # no seconds: as long as its clip
    assert _cut(_plan(_spoken("a", 5), _screen("b", up=3, clip=clip), _spoken("c", 12)), "b") == (5, 3, 0.0, 0.0)  # its hold is how long the picture is up


def test_its_picture_comes_in_where_its_sound_starts_a_picture_lead_brings_it_earlier_and_a_word_of_the_beat_before_puts_it_on_that_word():
    led = _plan(_spoken("a", 5), _screen("b", 3, up=4, picture_lead=0.8), _spoken("c", 12))
    assert (_cut(led, "b"), led.duration, _win(led, 0)) == ((pytest.approx(4.2), 4, 0.0, 0.0), 20, (0, 8))  # the sound does not move
    during = _plan(
        Shot("a", Path(), lines=[Line("one two three four", duration=5, ref="l-a")], lead=0, gap=0, tail=0), _screen("b", 3, up=4, starts_during={"line": "l-a", "at": 2.222}), _spoken("c", 12)
    )
    assert (_cut(during, "b")[:2], during.shots[1].duration, during.duration) == ((2.222, 4), 0.0, 20)  # it adds no time


def test_the_cues_of_a_cut_in_beat_fall_on_the_picture_under_it():
    line = Line("words", duration=3, ref="b-l")
    cut = Shot("b", Path(), lines=[line], lead=0, gap=0, tail=0, cut_in=CutIn(seconds=6), camera_cues=[{"kind": "punch", "line": "b-l", "at": 1.0}])
    t = _plan(_spoken("a", 5), cut, _spoken("c", 12))
    assert [(p.shot.id, p.camera) for p in t.shots if p.camera] == [("a", [(6.0, {"kind": "punch"})])]


def test_the_frozen_film_the_render_clock_of_a_film_made_with_two_screens_laid_over_it():
    """Numbers only (a film that was made by hand, 10 lines of narration after a 6 s opening hold, then two screens of 10 s and 8 s with a cross-fade):
    every line starts where the hand-made film's clock had it, to a millisecond; the first screen is up from 33.745 to 36.750 (handed over), the second from
    36.350 to 44.350, and the film is 44.35 s with them cut in and 51.745 s as beats of their own."""
    speech = [3.645, 2.657, 5.811, 3.030, 4.133, 2.031, 3.711, 2.727]  # 6.000 to 33.745
    starts = [6.0, 9.645, 12.302, 18.113, 21.143, 25.276, 27.307, 31.018, 33.745, 36.35]
    story = [Shot("a", Path(), hold=6.0, lead=0, gap=0, tail=0), _spoken("b", *speech[:3]), _spoken("c", *speech[3:]), _screen("d", 2.605, up=10, fade=0.4), _screen("e", 5.582, up=8, fade=0.4)]
    t = _plan(*story)
    assert [round(p.start * 1000) for s in t.shots for p in s.lines] == [round(x * 1000) for x in starts]
    assert [(round(w.start, 3), round(w.end, 3)) for w in t.cut_ins] == [(33.745, 36.75), (36.35, 44.35)]
    assert round(t.duration, 3) == 44.35
    assert [(p.duration, p.cut_in) for p in t.shots[3:]] == [(0.0, True), (0.0, True)]  # their own pictures are empty
    serial = _plan(*_serial(story, {"d": 10, "e": 8}))
    assert [round(p.start * 1000) for s in serial.shots for p in s.lines][:9] == [round(x * 1000) for x in starts][:9]  # the speech up to the screens is where it was
    assert round(serial.duration, 3) == 51.745  # the first screen holds 10 s and the second, which starts only then, 8 s: 33.745 + 10 + 8

"""Where a beat's lines fall inside the beat's own picture, so the terminal worker can type on cue (v246).

The terminal package (a separate repository, which cannot import the renderer) makes a beat's clip from the records alone: it lays the lines out as
`manifest.plan` does and needs the same answer. These scenarios, and the numbers `manifest.plan` gives for them, are copied into that package's tests
(`worker/tests/test_studio_beat.py`): a change to the plan that moves a line breaks one of the two files, which is the point."""

from pathlib import Path

import pytest
from storyrender import clip, manifest, marvin_pull

# Each scenario: the beat's fields, its lines' fields (as the records hold them) and the story's, the scene break seconds after it (0 for none).
SCENARIOS = {
    "plain": {"beat": {}, "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0}, {"duration_seconds": 4.0}], "story": {}, "after": 0},
    "beat_timing_beats_the_story": {
        "beat": {"lead_seconds": 1.0, "gap_seconds": 0.5, "tail_seconds": 2.0},
        "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0}],
        "story": {"line_lead": 0.8, "line_gap": 0.1, "line_tail": 0.9},
        "after": 0,
    },
    "story_timing": {"beat": {}, "lines": [{"duration_seconds": 2.5}, {"duration_seconds": 1.5}], "story": {"line_lead": 0.0, "line_gap": 0.1, "line_tail": 1.0}, "after": 0},
    "nudges": {"beat": {}, "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0, "nudge": 1.0}, {"duration_seconds": 4.0, "nudge": -0.5}], "story": {}, "after": 0},
    "dual_dialogue": {"beat": {}, "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0, "simultaneous": True}, {"duration_seconds": 4.0}], "story": {}, "after": 0},
    "a_hold_longer_than_the_words": {"beat": {"hold_seconds": 30}, "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0}], "story": {}, "after": 0},
    "a_hold_shorter_than_the_words": {"beat": {"hold_seconds": 2}, "lines": [{"duration_seconds": 3.0}, {"duration_seconds": 2.0}], "story": {}, "after": 0},
    "a_silent_beat": {"beat": {"hold_seconds": 5}, "lines": [], "story": {}, "after": 0},
    "a_scene_break_after_it": {"beat": {}, "lines": [{"duration_seconds": 3.0}], "story": {"scene_break_seconds": 1.5}, "after": 1.5},
}

# What `manifest.plan` gives for each: where each line starts in seconds from the start of the beat's picture, and how long the beat lasts.
GOLDEN: dict[str, tuple[list[float], float]] = {
    "plain": ([0.3, 3.55, 5.8], 10.15),
    "beat_timing_beats_the_story": ([1.0, 4.5], 8.5),
    "story_timing": ([0.0, 2.6], 5.1),
    "nudges": ([0.3, 4.55, 6.3], 10.65),
    "dual_dialogue": ([0.3, 0.3, 3.55], 7.9),
    "a_hold_longer_than_the_words": ([0.3, 3.55], 30.0),
    "a_hold_shorter_than_the_words": ([0.3, 3.55], 5.9),
    "a_silent_beat": ([], 5.0),
    "a_scene_break_after_it": ([0.3], 5.15),
}


def laid(name: str) -> tuple[list[float], float]:
    s = SCENARIOS[name]
    timing = marvin_pull.timing_of(s["beat"], s["story"])
    shot = manifest.Shot(
        id="a", still=Path(), hold=float(s["beat"].get("hold_seconds") or 0), after=float(s["after"]),
        lines=[manifest.Line("words", duration=ln["duration_seconds"], nudge=float(ln.get("nudge") or 0), simultaneous=bool(ln.get("simultaneous"))) for ln in s["lines"]],
        lead=timing.get("lead", manifest.LEAD), gap=timing.get("gap", manifest.GAP), tail=timing.get("tail", manifest.TAIL),
    )  # fmt: skip
    # a second shot after it, so it is not the film's first or last in a way that changes it, and a first shot before it for the same reason
    before = manifest.Shot(id="z", still=Path(), lines=[manifest.Line("words", duration=1.0)])
    after = manifest.Shot(id="b", still=Path(), lines=[manifest.Line("words", duration=1.0)])
    timeline = manifest.plan(manifest.Manifest("", (1080, 1920), 30, [before, shot, after]))
    planned = timeline.shots[1]
    return [round(p.start - planned.start, 3) for p in planned.lines], round(planned.duration, 3)


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_the_plan_lays_each_scenario_out_as_the_terminal_package_expects(name):
    assert laid(name) == GOLDEN[name]


def test_a_clip_as_long_as_the_words_leaves_the_beat_as_long_as_it_was_and_one_that_also_covers_the_scene_break_makes_it_longer():
    """What the terminal package relies on: the quiet a scene break adds is the beat's own, on top of the longer of its words, hold and clip."""
    s = SCENARIOS["a_scene_break_after_it"]
    timing = marvin_pull.timing_of(s["beat"], s["story"])

    def duration(clip_seconds: float) -> float:
        shot = manifest.Shot(
            id="a", still=Path(), after=float(s["after"]), lines=[manifest.Line("words", duration=3.0)],
            lead=timing.get("lead", manifest.LEAD), gap=timing.get("gap", manifest.GAP), tail=timing.get("tail", manifest.TAIL),
            clip=clip.Clip(video=Path("clip.mp4"), duration=clip_seconds, look="full"),
        )  # fmt: skip
        others = [manifest.Shot(id=i, still=Path(), lines=[manifest.Line("words", duration=1.0)]) for i in ("z", "b")]
        return round(manifest.plan(manifest.Manifest("", (1080, 1920), 30, [others[0], shot, others[1]])).shots[1].duration, 3)

    assert duration(3.65) == 5.15  # the clip covers the words and tail: the beat is as long as without a clip
    assert duration(5.15) == 6.65  # a clip that also covered the break would be counted twice

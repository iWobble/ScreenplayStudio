"""What the pull hands the renderer for a cut-in (v245): `cut_in: {seconds?, fade?, color}` on the shot, from the beat's flag, its own hold, its own
transition (never the story's) and the story's card colour; the render's plan reads it; the capture list's "falls at" counts the beats after it as the
render does. A beat that is not flagged is pulled exactly as it was."""

import json

from storyrender import capture, manifest, marvin_pull
from tests.test_capture import SCREEN, _beat, _line
from tests.test_listen_pull import marvin  # noqa: F401  (the fake Marvin the pull reads)
from tests.test_transitions import _pulled


def _asked(marvin, tmp_path, story=None, **beat) -> dict | None:
    return next(s for s in _pulled(marvin, tmp_path, story or {}, **beat)["shots"] if s["id"] == "b01").get("cut_in")


def test_a_flagged_beat_asks_for_its_seconds_its_own_cross_fade_and_the_storys_card_colour(marvin, tmp_path):  # noqa: F811
    assert _asked(marvin, tmp_path / "a", cut_in=True, hold_seconds=10, transition="fade") == {"seconds": 10, "fade": manifest.CUT_IN_FADE, "color": "0x111111"}
    assert _asked(marvin, tmp_path / "b", cut_in="yes", hold_seconds=8, transition="Dissolve", transition_seconds=1.2) == {"seconds": 8, "fade": 1.2, "color": "0x111111"}
    assert _asked(marvin, tmp_path / "c", {"card_color": "#2B2B2B"}, cut_in="true", transition="cut") == {"color": "0x2b2b2b"}  # no seconds: its clip, else its sound
    assert _asked(marvin, tmp_path / "d", cut_in=True, hold_seconds=0, transition_seconds=2) == {"color": "0x111111"}  # 0 is empty; a length alone is not a transition


def test_the_storys_transition_is_not_how_a_picture_comes_over_the_film(marvin, tmp_path):  # noqa: F811
    story = {"transition": "fade", "transition_seconds": 0.9}
    assert _asked(marvin, tmp_path, story, cut_in=True, hold_seconds=5) == {"seconds": 5, "color": "0x111111"}


def test_a_beat_that_is_not_flagged_is_pulled_as_it_was(marvin, tmp_path):  # noqa: F811
    for n, flag in enumerate((None, False, "false", "", "no", 0, 1, "on", "True")):
        pulled = _pulled(marvin, tmp_path / str(n), {}, cut_in=flag, hold_seconds=10)
        assert all("cut_in" not in s for s in pulled["shots"]), flag  # the Timeline reads true, "true" and "yes" only: so does the render


def test_the_pulled_manifest_is_read_and_planned_with_the_cut_in_over_the_beat_before(marvin, tmp_path):  # noqa: F811
    pulled = _pulled(marvin, tmp_path, {}, **{})
    path = tmp_path / "manifest.json"
    shots = pulled["shots"]
    shots[1]["cut_in"] = {"seconds": 10, "fade": 0.4, "color": "0x111111"}  # (the second beat of the fake story)
    path.write_text(json.dumps(pulled))
    loaded = manifest.load(path, probe=lambda f: 2.0, need_stills=False)
    assert loaded.shots[1].cut_in == manifest.CutIn(10.0, 0.4, "0x111111")
    t = manifest.plan(loaded)
    assert [w.shot.id for w in t.cut_ins] == [shots[1]["id"]] and t.shots[1].duration == 0


def test_the_capture_lists_falls_at_counts_a_cut_in_as_lasting_only_its_words():
    beats = [_beat("01", picture="x")["dataJson"], {**_beat("02", **SCREEN)["dataJson"], "cut_in": True}, _beat("03", picture="y")["dataJson"]]
    for b in beats:
        b["slug"] = f"s-beat-{b['number']}"
    lines = {"s-beat-01": [_line("01", 1, 4.0)["dataJson"]], "s-beat-02": [], "s-beat-03": [_line("03", 1, 2.0)["dataJson"]]}
    cut = capture.positions(beats, lines, {})
    serial = capture.positions([{**b, "cut_in": False} for b in beats], lines, {})
    assert round(cut["02"], 2) == round(0.3 + 4.0 + 0.35, 2)  # it comes in where its sound would start
    assert round(cut["03"], 2) == round(0.3 + 4.0 + 0.35, 2) and round(serial["03"] - cut["03"], 2) == float(SCREEN["hold_seconds"])  # the beat after it is as early as its hold

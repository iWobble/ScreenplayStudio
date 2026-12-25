"""The notes a video script is written with, read into fields and written back (v241): Screen and Clip. Synthetic text only."""

import json
from pathlib import Path

from storyrender import fountain, jobs, script, validate, video_notes
from tests.test_beat_notes import _made
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_fountain_transitions import _patched, _settle

PACKAGE = Path(__file__).parents[2] / "docs" / "screenplay-studio.marvin-package.json"

SCREENS = """Title: Screens Test
Credit: Written by
Author: A Writer

INT. LAB - DAY

[[Pic: A terminal full of text.]]
[[Screen: login-page | 6s | fade | The sign-in page with the logo. | stage: off]]

NARRATOR
First line.

[[Pic: A second view.]]
[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]

NARRATOR
Second line.
"""


def _beats(fake) -> list[dict]:
    return [b["dataJson"] for b in _made(fake)["beats"]]


def _notes(text: str, kind: str) -> list[str]:
    return [ln.strip() for ln in text.split("\n") if ln.strip().startswith(f"[[{kind}:")]


def test_a_screen_note_reads_name_seconds_transition_words_and_keeps_its_other_parts():
    note = video_notes.screen_of("Screen: login-page | 6s | fade | The sign-in page, with the logo. | stage: off")
    assert (note["name"], note["seconds"], note["transition"], note["words"], note["extras"]) == ("login-page", 6.0, "fade", "The sign-in page, with the logo.", ["stage: off"])
    bare = video_notes.screen_of("Screen: title-card | 3s")
    assert (bare["name"], bare["seconds"], bare["transition"], bare["words"], bare["extras"]) == ("title-card", 3.0, "", "", [])
    assert video_notes.fields_of(note) == {"screen": "login-page", "capture": "The sign-in page, with the logo.", "hold_seconds": 6.0, "transition": "fade"}
    assert video_notes.screen_of("Screen: | 6s") is None and video_notes.screen_of("Pause: 3s") is None  # no name, or not a Screen
    assert video_notes.screen_of("Screen: a | dissolve | 2s | w")["transition"] == "dissolve"  # (dissolve is Studio's own word for the look)


def test_a_bar_written_with_a_backslash_stays_in_the_words():
    note = video_notes.screen_of(r"Screen: shell | 4s | cut | oc get pods \| grep Running | stage: left")
    assert note["words"] == "oc get pods | grep Running" and note["extras"] == ["stage: left"]
    d = {"screen": "shell", "capture": "oc get pods | grep Running", "hold_seconds": 4, "transition": "cut"}
    assert video_notes.write(d, "")[0] == r"[[Screen: shell | 4s | cut | oc get pods \| grep Running]]"  # written with the backslash again


def test_a_clip_note_reads_its_trim_and_asks_for_the_full_look_without_sound():
    note = video_notes.clip_of("Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up. | stage: off")
    assert (note["name"], note["start"], note["end"], note["transition"], note["words"], note["extras"]) == ("demo-run", 3.0, 30.0, "cut", "The pods coming up.", ["stage: off"])
    assert video_notes.fields_of(note) == {"clip_name": "demo-run", "capture": "The pods coming up.", "clip_start": 3.0, "clip_end": 30.0, "clip_look": "full", "clip_audio": False, "transition": "cut"}
    assert "hold_seconds" not in video_notes.fields_of(note)  # the clip gives the length


def test_the_import_fills_the_capture_fields_only_where_empty(casting):
    fake, ctx = casting(SCREENS)
    run(ctx)
    one, two = _beats(fake)
    assert (one["screen"], one["capture"], one["hold_seconds"], one["transition"]) == ("login-page", "The sign-in page with the logo.", 6.0, "fade")
    assert (two["clip_name"], two["clip_start"], two["clip_end"], two["clip_look"], two["clip_audio"], two["transition"]) == ("demo-run", 3.0, 30.0, "full", False, "cut")
    assert "screen" not in two and "clip_name" not in one and "hold_seconds" not in two
    assert video_notes.to_fill({"capture": "my words", "hold_seconds": 9}, "[[Screen: a | 6s | fade | theirs]]\n\nNARRATOR\nHi.\n") == {"screen": "a", "transition": "fade"}  # what a person set is theirs
    assert video_notes.to_fill({"transition_text": "FADE TO:"}, "[[Screen: a | 6s | fade]]\n") == {"screen": "a", "hold_seconds": 6.0}  # a transition line of its own is kept


def test_a_second_import_fills_a_beat_that_is_there_without_changing_what_it_holds(casting):
    fake, ctx = casting(SCREENS)
    run(ctx)
    _settle(fake)
    for slug, rec in fake.records.items():
        if slug == "s-beat-01":
            for key in ("screen", "capture", "hold_seconds", "transition"):
                rec["dataJson"].pop(key, None)
            rec["dataJson"]["capture"] = "set by a person"
    run(ctx)
    patched = _patched(fake)
    assert patched["01"]["screen"] == "login-page" and patched["01"]["capture"] == "set by a person"
    assert "02" not in patched  # the other already has its fields: nothing to add


def test_only_the_first_screen_of_a_head_is_read_and_the_check_names_the_second():
    text = SCREENS.replace("[[Screen: login-page", "[[Screen: first | 2s]]\n[[Screen: login-page")
    found = [(f.code, f.level) for f in validate.check(text)]
    assert ("screen-twice", "look") in found
    assert video_notes.own(text.split("\n\n", 2)[2])[0]["name"] == "first"
    assert not [f for f in validate.check(SCREENS) if f.code.startswith(("screen-", "clip-"))]


def test_a_screen_after_a_speech_is_only_a_note_and_the_check_says_so(casting):
    text = SCREENS.replace("NARRATOR\nFirst line.\n", "NARRATOR\nFirst line.\n\n[[Screen: late | 3s]]\n")
    fake, ctx = casting(text)
    run(ctx)
    assert "screen" in _beats(fake)[0] and _beats(fake)[0]["screen"] == "login-page"
    assert [f.code for f in validate.check(text) if f.code.startswith("screen-")] == ["screen-after-speech"]
    assert all(f.level == "look" for f in validate.check(text))
    bad = SCREENS.replace("start: 3s | end: 30s", "start: 30s | end: 3s")
    assert [(f.code, f.level) for f in validate.check(bad) if f.code.startswith("clip-")] == [("clip-trim", "look")]
    unread = SCREENS.replace("[[Screen: login-page |", "[[Screen: |")
    assert [f.code for f in validate.check(unread) if f.code.endswith("-unread") and f.code.startswith("screen")] == ["screen-unread"]


def test_a_screen_note_right_above_a_speaker_with_no_blank_line_is_the_beats(casting):
    text = SCREENS.replace("\n\nNARRATOR\nFirst line.", "\nNARRATOR\nFirst line.", 1)
    fake, ctx = casting(text)
    run(ctx)
    assert _beats(fake)[0]["screen"] == "login-page" and [ln["dataJson"]["text"] for ln in _made(fake)["lines"]["s-beat-01"]] == ["First line."]


def _exported(casting, text=SCREENS):
    fake, ctx = casting(text)
    run(ctx)
    records = _made(fake)
    return records, script.fountain_complete(records)


def test_the_complete_script_writes_the_screen_note_as_written_while_the_fields_agree(casting):
    records, text = _exported(casting)
    assert _notes(text, "Screen") == ["[[Screen: login-page | 6s | fade | The sign-in page with the logo. | stage: off]]"]
    assert _notes(text, "Clip") == ["[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]"]
    assert text.count("FADE TO:") == 0 and text.count("CUT TO:") == 0  # the note says the transition: no line for it
    assert text.index("[[Pic: A terminal full of text.]]") < text.index("[[Screen: login-page") < text.index("First line.")  # under its Pic note


def test_a_changed_hold_rewrites_the_note_and_keeps_stage(casting):
    records, _text = _exported(casting)
    records["beats"][0]["dataJson"]["hold_seconds"] = 9
    text = script.fountain_complete(records)
    assert _notes(text, "Screen") == ["[[Screen: login-page | 9s | fade | The sign-in page with the logo. | stage: off]]"]  # once, not twice
    again, ctx = casting(text)
    run(ctx)
    assert _beats(again)[0]["hold_seconds"] == 9 and _beats(again)[0]["screen"] == "login-page"


def test_a_beat_made_in_the_form_writes_its_screen_note(casting):
    records, _text = _exported(casting)
    for b in records["beats"]:
        b["dataJson"].pop("fountain", None)  # made in the form: no text of its own
    records["beats"][0]["dataJson"].update(screen="settings", capture="The settings page.", hold_seconds=4, transition="dissolve")
    text = script.fountain_complete(records)
    assert "[[Screen: settings | 4s | dissolve | The settings page.]]" in text
    assert "[[Pic: A terminal full of text.]]" in text and text.index("[[Pic:") < text.index("[[Screen: settings")


def test_a_story_brought_in_before_this_release_exports_its_screen_notes_as_written(casting):
    records, _text = _exported(casting)
    for b in records["beats"]:
        for key in ("screen", "clip_name", "capture", "clip_start", "clip_end", "clip_look", "clip_audio", "hold_seconds", "transition"):
            b["dataJson"].pop(key, None)  # a record made before the fields were there
    text = script.fountain_complete(records)
    assert _notes(text, "Screen") == ["[[Screen: login-page | 6s | fade | The sign-in page with the logo. | stage: off]]"]
    assert _notes(text, "Clip") == ["[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]"]
    assert video_notes.write(records["beats"][0]["dataJson"], records["beats"][0]["dataJson"]["fountain"]) == ("", "")


def test_a_complete_script_with_screens_comes_back_as_the_same_fields(casting):
    records, text = _exported(casting)
    again, ctx = casting(text)
    run(ctx)
    keys = ("screen", "clip_name", "capture", "hold_seconds", "clip_start", "clip_end", "clip_look", "clip_audio", "transition")
    pick = lambda beats: [{k: b["dataJson"].get(k) for k in keys} for b in beats]  # noqa: E731
    assert pick(_made(again)["beats"]) == pick(records["beats"])


def test_a_capture_beat_is_never_picked_for_a_still():
    assert video_notes.is_captured({"screen": "a"}) and video_notes.is_captured({"clip_name": "b"}) and not video_notes.is_captured({"picture": "x", "screen": " "})
    flows = {b["slug"]: b["payload"]["definition"] for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"] if b["kind"] == "workflow"}
    for slug in ("screenplay-make-stills", "screenplay-write-beat-details"):
        queries = [a["query"]["where"] for a in flows[slug]["actions"] if "query" in a and any(w.get("field") == "shows" for w in a["query"]["where"])]
        assert queries and all({"field": "screen", "op": "missing"} in w and {"field": "clip_name", "op": "missing"} in w for w in queries), slug
    for slug in ("screenplay-make-still", "screenplay-take-still", "screenplay-make-beat-video"):
        flow = flows[slug]
        tests = [*flow.get("conditions", []), *[c for a in flow["actions"] for c in ([a["when"]] if isinstance(a.get("when"), dict) else a.get("when") or [])]]
        for field in ("screen", "clip_name"):
            assert {"field": f"entry.data.{field}", "op": "shorter_than", "value": 1} in tests, (slug, field)  # nothing there: length 0

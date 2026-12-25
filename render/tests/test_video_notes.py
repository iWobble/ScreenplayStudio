"""The notes a video script is written with, read into fields and written back (v241): Screen and Clip. Synthetic text only."""

import json
from pathlib import Path

from storyrender import fountain, jobs, manifest, script, validate, video_notes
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


def test_the_parts_after_the_name_may_come_in_any_order_until_the_words_begin():
    for body in ("Screen: a | 6s | fade | the page", "Screen: a | fade | 6s | the page", "Screen: a | the page | 6s | fade"):
        note = video_notes.screen_of(body)
        assert (note["seconds"], note["transition"]) == ((6.0, "fade") if "the page |" not in body else (None, "")), body  # what follows the words is words
        assert "the page" in note["words"]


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


def test_a_screen_after_a_speech_starts_its_own_picture_and_the_check_has_nothing_to_say(casting):
    text = SCREENS.replace("NARRATOR\nFirst line.\n", "NARRATOR\nFirst line.\n\n[[Screen: late | 3s]]\n\nNARRATOR\nBetween.\n")
    fake, ctx = casting(text)
    run(ctx)
    beats = _beats(fake)
    assert [b.get("screen") or b.get("clip_name") for b in beats] == ["login-page", "late", "demo-run"]  # v241 left it a note of the line above; it is a picture of its own now
    assert not [f for f in validate.check(text) if f.code == "screen-after-speech"]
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


# --- Pause, At and Fit (v242) ------------------------------------------------------------------------------------------------------------------

TIMED = """Title: Timing Test
Credit: Written by
Author: A Writer

INT. LAB - DAY

[[At: 1:30 | Cold open]]
[[Pic: A desk.]]

[[Pause: 2s]]

NARRATOR
First line.

[[Pause: 1s]]
[[Nudge: 0.5]]

NARRATOR
Second line.

[[Fit: 4s]]
[[Pause: 3s]]

[[Pic: A silent view.]]
The room is empty.

[[Pause: 5s]]
"""


def _lines(fake) -> dict[str, dict]:
    return {ln["slug"].replace("s-line-", ""): ln["dataJson"] for held in _made(fake)["lines"].values() for ln in held}


def test_a_pause_before_a_speech_is_that_lines_nudge_and_the_lines_after_follow(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    lines = _lines(fake)
    assert lines["01-1"]["nudge"] == 2.0  # the Pause above the first speech of the beat
    assert lines["01-2"]["nudge"] == 1.5  # a Pause of 1 s and a Nudge note of 0.5: they add up
    assert video_notes.pauses("[[Pause: 2s]]\n[[Pause: 0.5]]\n[[Sentence: x]]\n") == 2.5  # `s` is optional, other notes are not pauses


def test_a_pause_and_a_nudge_note_on_one_line_add_up(casting):
    text = TIMED.replace("[[Pause: 2s]]", "[[Pause: 2s]]\n[[Nudge: -0.25]]", 1)
    fake, ctx = casting(text)
    run(ctx)
    assert _lines(fake)["01-1"]["nudge"] == 1.75
    fake2, ctx2 = casting(TIMED.replace("[[Pause: 2s]]\n\n", ""))
    run(ctx2)
    assert "nudge" not in _lines(fake2)["01-1"]  # no pause, no nudge: nothing is written


def test_a_pause_after_the_last_line_lengthens_the_tail(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    one = _beats(fake)[0]
    assert one["tail_seconds"] == 3.35  # the renderer's 0.35 s and the 3 s of the Pause
    fake2, ctx2 = casting(TIMED)
    fake2.story["dataJson"]["line_tail"] = 0.6
    run(ctx2)
    assert _beats(fake2)[0]["tail_seconds"] == 3.6  # the story's own tail


def test_a_pause_in_a_silent_beat_is_its_hold(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    silent = _beats(fake)[1]
    assert silent["hold_seconds"] == 5.0
    again = TIMED.replace("The room is empty.\n\n[[Pause: 5s]]", "The room is empty.\n\n[[Hold: 8s.]]\n[[Pause: 5s]]")
    fake2, ctx2 = casting(again)
    run(ctx2)
    assert _beats(fake2)[1]["hold_seconds"] == 8.0  # a hold that is longer stays: the pause is at least that long, not on top


def test_pauses_are_written_back_as_written_while_the_nudge_agrees_and_as_a_nudge_once_changed(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    records = _made(fake)
    text = script.fountain_complete(records)
    assert text.count("[[Pause: 2s]]") == 1 and text.count("[[Pause: 1s]]") == 1 and "[[Nudge: 2]]" not in text  # the pause is the nudge: no Nudge note for that part
    assert text.count("[[Nudge: 0.5]]") == 1 and text.index("[[Pause: 1s]]") < text.index("[[Nudge: 0.5]]") < text.index("Second line.")
    again, ctx2 = casting(text)
    run(ctx2)
    assert {k: v["nudge"] for k, v in _lines(again).items() if v.get("nudge")} == {"01-1": 2.0, "01-2": 1.5}  # the same nudges
    records["lines"]["s-beat-01"][0]["dataJson"]["nudge"] = 3  # changed in the form
    changed = script.fountain_complete(records)
    assert "[[Nudge: 1]]" in changed  # what the pause no longer covers is a Nudge note
    third, ctx3 = casting(changed)
    run(ctx3)
    assert _lines(third)["01-1"]["nudge"] == 3.0
    records["lines"]["s-beat-01"][0]["dataJson"]["nudge"] = 0  # a nudge of none, set under a Pause of 2 s: it cancels it
    assert "[[Nudge: -2]]" in script.fountain_complete(records)
    records["lines"]["s-beat-01"][0]["dataJson"].pop("nudge")  # no nudge at all (a story from before): the pause stands as written, nothing is added
    assert "[[Nudge: -2]]" not in script.fountain_complete(records) and script.fountain_complete(records).count("[[Pause: 2s]]") == 1


def test_an_at_note_sets_the_planned_start_of_the_beat_under_the_heading(casting):
    assert video_notes.at_of("At: 1:30 | Cold open") == (90.0, "Cold open") and video_notes.at_of("At: 0:07") == (7.0, "") and video_notes.at_of("At: 1:02:03")[0] == 3723.0
    assert video_notes.at_of("At: the docks") is None and video_notes.at_of("At: 1:75") is None
    fake, ctx = casting(TIMED)
    run(ctx)
    assert _beats(fake)[0]["planned_start"] == 90.0 and "planned_start" not in _beats(fake)[1]
    text = script.fountain_complete(_made(fake))
    assert "[[At: 1:30 | Cold open]]" in text and text.index("INT. LAB") < text.index("[[At: 1:30") < text.index("[[Pic: A desk.]]")  # as written, under the heading
    records = _made(fake)
    records["beats"][0]["dataJson"]["planned_start"] = 125
    assert "[[At: 2:05 | Cold open]]" in script.fountain_complete(records)  # changed: written again from the field, the label kept
    for b in records["beats"]:
        b["dataJson"].pop("fountain", None)
    assert "[[At: 2:05 | Lab]]" in script.fountain_complete(records)  # made in the form: the scene's title is the label


def test_the_report_says_how_late_a_beat_is_against_its_planned_start():
    from storyrender import capture

    beats = [{"slug": "s-beat-01", "number": "01", "planned_start": 0}, {"slug": "s-beat-02", "number": "02", "planned_start": 5}, {"slug": "s-beat-03", "number": "03", "planned_start": 10}]
    lines = {"s-beat-01": [{"dataJson": {"duration_seconds": 4.0}}], "s-beat-02": [{"dataJson": {"duration_seconds": 6.0}}], "s-beat-03": [{"dataJson": {"duration_seconds": 1.0}}]}
    assert capture.planned_report(beats, lines, {}) == [
        "beat 01 is planned at 0:00 and falls at 0:00: on time",
        "beat 02 is planned at 0:05 and falls at 0:05: on time",
        "beat 03 is planned at 0:10 and falls at 0:11: 1 s late",
    ]
    lines["s-beat-02"] = [{"dataJson": {"duration_seconds": None}}]  # not recorded: nothing after it can be placed
    assert capture.planned_report(beats, lines, {}) == ["beat 01 is planned at 0:00 and falls at 0:00: on time", "beat 02 is planned at 0:05 and falls at 0:05: on time"]


def test_a_fit_note_is_the_line_above_its(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    lines = _lines(fake)
    assert lines["01-2"]["fit_seconds"] == 4.0 and "fit_seconds" not in lines["01-1"]
    text = script.fountain_complete(_made(fake))
    assert text.index("Second line.") < text.index("[[Fit: 4s]]") < text.index("[[Pause: 3s]]")  # after its line, in its place
    records = _made(fake)
    records["lines"]["s-beat-01"][1]["dataJson"]["fit_seconds"] = 6
    assert "[[Fit: 6s]]" in script.fountain_complete(records) and "[[Fit: 4s]]" not in script.fountain_complete(records)
    records["lines"]["s-beat-01"][1]["dataJson"].pop("fit_seconds")
    assert "[[Fit: 4s]]" in script.fountain_complete(records)  # no field: left as written
    assert video_notes.fit_of("Fit: 5s") == 5.0 and video_notes.fit_of("Fit: soon") is None


def test_a_note_that_does_not_read_is_only_a_note_and_stops_no_import(casting):
    text = TIMED.replace("[[Pause: 2s]]", "[[Pause: a while]]").replace("[[At: 1:30 | Cold open]]", "[[At: the docks]]").replace("[[Fit: 4s]]", "[[Fit: soon]]")
    fake, ctx = casting(text)
    run(ctx)
    assert "nudge" not in _lines(fake)["01-1"] and "planned_start" not in _beats(fake)[0] and "fit_seconds" not in _lines(fake)["01-2"]
    found = {f.code: f.level for f in validate.check(text)}
    assert (found["pause-value"], found["at-value"], found["fit-value"]) == ("look", "look", "look")
    assert not validate.blocking(validate.check(text))
    assert "[[Pause: a while]]" in script.fountain_complete(_made(fake)) and "[[At: the docks]]" in script.fountain_complete(_made(fake))  # carried as written
    nowhere = TIMED.replace("[[Pic: A desk.]]\n", "[[Pic: A desk.]]\n[[Fit: 2s]]\n", 1)
    assert [f.code for f in validate.check(nowhere) if f.code.startswith("fit")] == ["fit-nowhere"]


def test_a_story_brought_in_before_this_release_exports_its_pause_at_and_fit_notes_as_written(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    records = _made(fake)
    for b in records["beats"]:
        for key in ("planned_start", "tail_seconds", "hold_seconds"):
            b["dataJson"].pop(key, None)
    for held in records["lines"].values():
        for ln in held:
            for key in ("nudge", "fit_seconds"):
                ln["dataJson"].pop(key, None)
    text = script.fountain_complete(records)
    for kept in ("[[At: 1:30 | Cold open]]", "[[Pause: 2s]]", "[[Pause: 1s]]", "[[Fit: 4s]]", "[[Pause: 3s]]", "[[Pause: 5s]]"):
        assert text.count(kept) == 1, kept  # each once, as written
    assert "[[Nudge" not in text  # no nudge in the records: no Nudge note, and no Nudge note made up from a pause
    order = [text.index(x) for x in ("First line.", "[[Pause: 1s]]", "Second line.", "[[Fit: 4s]]", "[[Pause: 3s]]")]
    assert order == sorted(order)


def test_a_second_import_fills_the_pause_fit_and_at_fields_of_beats_and_lines_that_are_there_and_empty(casting):
    fake, ctx = casting(TIMED)
    run(ctx)
    _settle(fake)
    for rec in fake.records.values():
        for key in ("nudge", "fit_seconds", "planned_start", "tail_seconds", "hold_seconds"):
            if "-line-01-2" in rec["slug"] and key == "nudge":
                rec["dataJson"]["nudge"] = 9  # a person's own value stays
            else:
                rec["dataJson"].pop(key, None)
    fake.patched.clear()
    run(ctx)
    patched = {slug: body["dataJson"] for slug, body in fake.patched}
    assert patched["id-s-line-01-1"]["nudge"] == 2.0 and patched["id-s-line-01-2"]["nudge"] == 9
    assert patched["id-s-line-01-2"]["fit_seconds"] == 4.0
    assert patched["id-s-beat-01"]["planned_start"] == 90.0 and patched["id-s-beat-01"]["tail_seconds"] == 3.35 and patched["id-s-beat-02"]["hold_seconds"] == 5.0


# --- Sound options (v242) ----------------------------------------------------------------------------------------------------------------------

SOUNDS = """Title: Sounds Test
Credit: Written by
Author: A Writer

INT. LAB - DAY

[[Pic: A desk.]]
[[Sound: keyboard-fumble | wait | trim 5s | +1.5s | vol 2]]
[[Sound: hallway-footsteps | hold 4s | -0.5s | even | 3s]]
[[Sound: a pot lid clanks at 1.5s.]]

NARRATOR
First line.

[[Sound: denied-tone | vol 0.7]]
[[Sound: door-slam | hold 2s]]

NARRATOR
Second line.

[[Sound: chime | trim 2s]]
"""


def _sound_records(fake) -> dict:
    return {m["slug"]: m["dataJson"] for m in fake.made if m["entryTypeId"] == "T-sound"}


def test_a_negative_offset_starts_the_sound_before_its_place(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    placed = {p["sound"]: p for p in _beats(fake)[0]["sounds"]}
    assert placed["s-sound-01-2"]["at"] == -0.5 and placed["s-sound-01-1"]["at"] == 1.5  # v240 read only `+`: the `-0.5s` was dropped
    opts = video_notes.sound_options(["wait", "+1.5s", "-0.5s", "vol 0.7", "hold 4s", "trim 5s", "even", "3s", "loudly"])
    assert (opts["start"], opts["volume"], opts["wait"], opts["hold"], opts["trim"], opts["also"], opts["unknown"]) == (-0.5, 0.7, True, 4.0, 5.0, ["even", "3s"], ["loudly"])


def test_vol_is_the_placements_volume_and_the_library_sound_keeps_its_own(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    assert {p["sound"]: p.get("volume") for p in _beats(fake)[0]["sounds"]}["s-sound-01-1"] == 2.0  # a plain gain in the mix
    assert all("volume" not in d for d in _sound_records(fake).values())  # the Sound itself is left as it is: a use is not the sound


def test_a_sound_with_no_wait_rings_over(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    placed = {p["sound"]: p for p in _beats(fake)[0]["sounds"]}
    assert "ring" not in placed["s-sound-01-1"] and placed["s-sound-01-1"]["wait"] is True  # waits: it lengthens its beat, and the film waits for it (stored; the render honours it later)
    assert placed["s-sound-01-2"]["ring"] is True  # no wait: it rings on over what comes after
    assert "ring" not in placed["s-sound-01-3"] and "wait" not in placed["s-sound-01-3"]  # a plain note, no options: as before


def test_hold_is_a_pause_of_that_long_and_the_sound_plays_on(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    lines = _lines(fake)
    assert _beats(fake)[0]["sounds"][1]["ring"] is True and _beats(fake)[0]["sounds"][1]["hold"] == 4.0  # it plays on
    assert lines["01-1"]["nudge"] == 4.0  # a hold of 4 s in the head, before the first line
    assert lines["01-2"]["nudge"] == 2.0  # a hold of 2 s after the first line, before the second


def test_trim_plays_that_much_and_fades_out(tmp_path):
    from storyrender import build

    (tmp_path / "fx.mp3").write_bytes(b"x")
    (tmp_path / "m.json").write_text(json.dumps({"shots": [{"id": "b01", "hold": 3.0, "lines": [], "sfx": [{"audio": "fx.mp3", "at": 0, "volume": 1.0, "trim": 4.0}, {"audio": "fx.mp3", "at": 0, "volume": 1.0}]}]}))
    m = manifest.load(tmp_path / "m.json", probe=lambda _p: 8.0, need_stills=False)
    cut, plain = m.shots[0].sfx
    assert (cut.trim, cut.duration, plain.trim, plain.duration) == (4.0, 4.0, None, 8.0)  # the smaller of the file and the trim
    planned = manifest.plan(m).shots[0]
    pieces = build._pieces(planned)
    assert pieces[0][3] == "atrim=end=4.0000,asetpts=PTS-STARTPTS," and "afade=t=out:st=2.800:d=1.200," in pieces[0][4] and pieces[0][5] == 4.0
    assert pieces[1][3] == "" and "afade" not in pieces[1][4]  # a sound with no trim is cut and faded as before


def test_trim_is_handed_to_the_render_by_the_pull(tmp_path, monkeypatch):
    from storyrender import marvin_pull

    def fetch(_creds, _asset, base, ext):
        base.parent.mkdir(parents=True, exist_ok=True)
        file = base.with_suffix("." + ext)
        file.write_bytes(b"x")
        return file

    monkeypatch.setattr(marvin_pull, "_fetch_asset", fetch)
    sounds = {"s-sound-01-1": {"slug": "s-sound-01-1", "dataJson": {"audio": "a1", "volume": 0.6}}}
    placed = [{"sound": "s-sound-01-1", "at": 0.5, "volume": 2.0, "ring": True, "trim": 5.0}, {"sound": "s-sound-01-1", "at": 0}]
    got = marvin_pull._sound_effects(("http://m", "t"), tmp_path, placed, sounds, lambda e: e["dataJson"], [])
    assert (got[0]["trim"], got[0]["volume"], got[0]["ring"], got[0]["at"]) == (5.0, 2.0, True, 0.5)  # the use's volume, not the Sound's 0.6
    assert "trim" not in got[1] and got[1]["volume"] == 0.6  # a use with none is as before


def test_a_sound_after_a_line_is_a_cue_at_the_end_of_that_line(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    beat = _beats(fake)[0]
    assert [p["sound"] for p in beat["sounds"]] == ["s-sound-01-1", "s-sound-01-2", "s-sound-01-3"]  # the three in the head: not the ones after the lines
    after_first = [c for c in beat["cues"] if c["line"] == "s-line-01-1"]
    assert [c["sound"] for c in after_first] == ["s-sound-01-4", "s-sound-01-5"] and all(c["word"] == 2 and c["after"] is True for c in after_first)  # "First line.": 2 words
    assert after_first[0]["volume"] == 0.7 and after_first[0]["ring"] is True and after_first[1]["hold"] == 2.0
    last = [c for c in beat["cues"] if c["line"] == "s-line-01-2"]
    assert [c["sound"] for c in last] == ["s-sound-01-6"] and last[0]["trim"] == 2.0 and "tail_seconds" not in beat
    assert {d["prompt"] for d in _sound_records(fake).values()} >= {"denied-tone", "door-slam", "chime"}


def test_a_sound_note_with_options_is_written_back_with_them(casting):
    fake, ctx = casting(SOUNDS)
    run(ctx)
    records = _made(fake)
    records["sounds"] = {s: {"slug": s, "title": d["prompt"], "dataJson": d} for s, d in _sound_records(fake).items()}
    text = script.fountain_complete(records)
    for kept in ("[[Sound: keyboard-fumble | wait | trim 5s | +1.5s | vol 2]]", "[[Sound: hallway-footsteps | hold 4s | -0.5s | even | 3s]]", "[[Sound: denied-tone | vol 0.7]]", "[[Sound: door-slam | hold 2s]]", "[[Sound: chime | trim 2s]]"):
        assert text.count(kept) == 1, kept
    assert text.index("First line.") < text.index("[[Sound: denied-tone") < text.index("Second line.") < text.index("[[Sound: chime")  # each after its line
    assert "[[Nudge" not in text  # the holds are the nudges: written once, as holds
    again, ctx2 = casting(text)
    run(ctx2)
    assert _beats(again)[0]["sounds"] == _beats(fake)[0]["sounds"] and _beats(again)[0]["cues"] == _beats(fake)[0]["cues"]
    assert {k: v.get("nudge") for k, v in _lines(again).items()} == {k: v.get("nudge") for k, v in _lines(fake).items()}  # the holds come back as the same nudges


def test_a_plain_sound_note_exports_as_before(casting):
    fake, ctx = casting(SOUNDS.replace("[[Sound: keyboard-fumble | wait | trim 5s | +1.5s | vol 2]]\n[[Sound: hallway-footsteps | hold 4s | -0.5s | even | 3s]]\n", ""))
    run(ctx)
    records = _made(fake)
    records["sounds"] = {s: {"slug": s, "title": d["prompt"], "dataJson": d} for s, d in _sound_records(fake).items()}
    text = script.fountain_complete(records)
    assert "[[Sound: a pot lid clanks at 1.5s.]]" in text  # a note with no options is written as it always was


def test_an_unknown_option_is_said_by_the_check():
    found = [(f.code, f.level) for f in validate.check(SOUNDS.replace("| even | 3s", "| loudly"))]
    assert ("sound-option", "look") in found
    assert not [f for f in validate.check(SOUNDS) if f.code == "sound-option"]


def test_a_sound_placed_before_this_release_is_written_as_it_always_was_even_with_a_volume_or_an_early_start(casting):
    fake, ctx = casting(SOUNDS.replace("[[Sound: keyboard-fumble | wait | trim 5s | +1.5s | vol 2]]\n[[Sound: hallway-footsteps | hold 4s | -0.5s | even | 3s]]\n", ""))
    run(ctx)
    records = _made(fake)
    records["sounds"] = {s: {"slug": s, "title": d["prompt"], "dataJson": d} for s, d in _sound_records(fake).items()}
    for kind in ({"at": 1.5, "volume": 0.5}, {"at": -0.5}, {"at": 0}):
        records["beats"][0]["dataJson"]["sounds"] = [{"sound": "s-sound-01-1", **kind}]
        text = script.fountain_complete(records)
        assert "[[Sound: a pot lid clanks" in text and "|" not in "".join(ln for ln in text.split("\n") if ln.startswith("[[Sound: a pot")), kind


# --- Terminal notes: read from the text, in no field ----------------------------------------------------------------------------------------


def test_a_terminal_note_reads_its_command_name_expectation_and_whether_it_changes_anything():
    note = video_notes.terminal_of("Terminal: pump status | +1s | mutates | save: pump-status | expect: the word READY on the first line | note: for the cold open")
    assert note == {"command": "pump status", "save": "pump-status", "expect": "the word READY on the first line", "note": "for the cold open", "mutates": True, "derived": False}
    assert video_notes.terminal_of(r"Terminal: ls \| wc -l | -1.5s")["command"] == "ls | wc -l"  # a bar in a command is written with a backslash; the time is not kept
    bare = video_notes.terminal_of("Terminal: pump status")
    assert (bare["save"], bare["expect"], bare["mutates"]) == ("", "", False)
    assert video_notes.terminal_of("Terminal: | +1s") is None and video_notes.terminal_of("Terminal: +2s") is None and video_notes.terminal_of("Terminal: save: x") is None  # no command
    assert video_notes.terminal_of("Screen: login-page") is None and video_notes.terminal_of("Slide: loop.txt | +1s") is None  # other notes are not commands


def test_the_terminal_notes_of_a_beat_come_from_its_text_and_its_lines_in_the_order_written_each_once():
    text = "NARRATOR\nOne.\n\n[[Terminal: a | save: x]]\n\nNARRATOR\nTwo.\n\n[[Clear: +0s]]\n[[Terminal: b | save: y | mutates]]\n"
    assert [n["command"] for n in video_notes.terminals_in(text)] == ["a", "b"]
    beat = {"fountain": text}
    assert [n["save"] for n in video_notes.terminals_of(beat, [{"fountain": "NARRATOR\nOne.\n\n[[Terminal: a | save: x]]\n"}])] == ["x", "y"]  # the line's note is the beat's too
    assert [n["save"] for n in video_notes.terminals_of({}, [{"fountain": "[[Terminal: a | save: x]]"}, {"fountain": "[[Terminal: a | save: x]]"}])] == ["x"]  # a beat made before beats kept their text
    assert video_notes.terminals_of({"fountain": "INT. LAB - DAY\n\nNARRATOR\nNothing typed.\n"}) == []


def test_the_words_for_a_terminal_note_say_what_to_run_what_it_should_show_and_a_warning_when_it_changes_something():
    note = video_notes.terminal_of("Terminal: gauge read | mutates | save: gauge-read | expect: a number from 1 to 5.")
    assert video_notes.terminal_words(note) == "Run “gauge read”. It should show: a number from 1 to 5. It changes something (mutates): run it only where that is safe."
    assert video_notes.terminal_words(video_notes.terminal_of("Terminal: ls")) == "Run “ls”."
    two = [video_notes.terminal_of("Terminal: a | save: x"), video_notes.terminal_of("Terminal: b | save: y")]
    assert video_notes.terminal_card(two) == ("x, y", "Run “a”. Run “b”.", "x.txt, y.txt")  # one name, one text file, for each
    assert video_notes.terminal_card([video_notes.terminal_of("Terminal: a")]) == ("console output", "Run “a”.", "a text file (the note gives no name)")

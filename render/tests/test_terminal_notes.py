"""Terminal, Clear, Slide, Keys and Names notes as typed data (v246): the import reads them into the beat's `terminal_steps` and the story's `terminal_vars`, the
written and complete exports give the notes back as they were, and Pause, At and Fit go on working beside them. Synthetic, generic commands only."""

import json
from pathlib import Path

from storyrender import jobs, script, validate, video_notes
from tests.test_beat_notes import _made
from tests.test_complete_keeps import _order, _records
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_fountain_transitions import _patched, _settle

PACKAGE = Path(__file__).parents[2] / "docs" / "screenplay-studio.marvin-package.json"

PUMP = """Title: Pump Check
Credit: Written by
Author: A Writer
Format: wide-16x9

[[Names: NS=demo | APP=pump | N= -n demo]]

INT. LAB - DAY

[[Pic: A terminal full of text.]]

NARRATOR
Check the pump status.

[[Terminal: pump status{N} | +1s | save: pump-status | expect: the word READY]]

NARRATOR
Now the gauge.

[[Pause: 1s]]
[[Terminal: gauge read \\| head -1 | +2s | mutates | save: gauge-read]]

[[Pic: The overview.]]
[[At: 0:30 | Overview]]

NARRATOR
Here is the overview.

[[Clear: +0s]]
[[Slide: overview.txt | +0.5s | note: the parts]]
[[Keys: Ctrl+C | +4s]]

[[Pic: A plain page.]]

NARRATOR
Nothing is typed here.

[[Fit: 3s]]
"""


def _beats(fake) -> list[dict]:
    return [b["dataJson"] for b in _made(fake)["beats"]]


# --- reading the notes -------------------------------------------------------------------------------------------------------------------


def test_each_note_is_a_step_of_the_terminal_workers_own_format_with_the_offset_it_gives():
    assert video_notes.step_of("Terminal: pump status | +4s | save: pods | expect: every pod ready | mutates | derived | note: for the intro") == {
        "cmd": "pump status", "save": "pods", "expect": "every pod ready", "note": "for the intro", "mutates": True, "derived": True, "offset": 4.0,
    }  # fmt: skip
    assert video_notes.step_of(r"Terminal: ls \| wc -l | -1.5s") == {"cmd": "ls | wc -l", "offset": -1.5}
    assert video_notes.step_of("Terminal: ls") == {"cmd": "ls", "offset": 0.0}
    assert video_notes.step_of("Clear: +1.5s") == {"cmd": "clear", "hide": True, "offset": 1.5}
    assert video_notes.step_of("Clear") == {"cmd": "clear", "hide": True, "offset": 0.0}  # a Clear needs no time
    assert video_notes.step_of("Slide: loop.txt | +1.5s | note: the loop") == {"cmd": "clear; cat slides/loop.txt", "hide": True, "note": "the loop", "offset": 1.5}
    assert video_notes.step_of("Keys: Ctrl+C | +0s") == {"keys": "Ctrl+C", "offset": 0.0}
    for nothing in ("Terminal: +1s", "Terminal: | +1s", "Slide: +1s", "Keys:", "Slide", "Screen: login", "Pause: 3s", "Names: A=b"):
        assert video_notes.step_of(nothing) is None, nothing


def test_names_are_read_as_voice_lab_reads_them_a_leading_space_is_kept_and_a_later_note_wins():
    text = "[[Names: NS=demo | N= -n demo | bad name=x | NOEQUALS]]\n\nNARRATOR\nHi.\n\n[[Names: NS=other]]\n[[Names: 9X=1 | APP=pump | L = spaced ]]\n"
    assert video_notes.names_in(text) == {"NS": "other", "N": " -n demo", "APP": "pump", "L": " spaced"}
    assert video_notes.names_in("NARRATOR\nA [[Names: NS=x]] note inside the words is not one.\n") == {}  # only a note on a line of its own
    assert video_notes.names_in("") == {}


def test_a_step_follows_the_line_above_it_and_a_note_in_the_head_counts_from_the_picture():
    head = "[[Pic: A shell.]]\n[[Terminal: first | +2s | save: a]]\n\n"
    lines = [("Check the pump  status.", "NARRATOR\nCheck the pump  status.\n\n[[Terminal: second | +1s | save: b]]\n[[Clear: -0.5s]]\n"), ("The end.", "NARRATOR\nThe end.\n")]
    steps = video_notes.steps_of(head, lines)
    assert steps == [
        {"at": {"line": 0, "offset": 2.0}, "cmd": "first", "save": "a"},
        {"at": {"line": 1, "sentence": "Check the pump status.", "offset": 1.0}, "cmd": "second", "save": "b"},
        {"at": {"line": 1, "sentence": "Check the pump status.", "offset": -0.5}, "cmd": "clear", "hide": True},
    ]  # fmt: skip
    assert video_notes.steps_of("[[Pic: Nothing typed.]]\n", [("Words.", "NARRATOR\nWords.\n")]) == []


# --- the import ------------------------------------------------------------------------------------------------------------------------


def test_the_import_gives_a_beat_its_steps_and_the_story_its_names_and_a_beat_with_no_notes_no_key_at_all(casting):
    fake, ctx = casting(PUMP)
    run(ctx)
    one, two, three = _beats(fake)
    assert one["terminal_steps"] == [
        {"at": {"line": 1, "sentence": "Check the pump status.", "offset": 1.0}, "cmd": "pump status{N}", "save": "pump-status", "expect": "the word READY"},
        {"at": {"line": 2, "sentence": "Now the gauge.", "offset": 2.0}, "cmd": "gauge read | head -1", "save": "gauge-read", "mutates": True},
    ]  # fmt: skip
    assert two["terminal_steps"] == [
        {"at": {"line": 1, "sentence": "Here is the overview.", "offset": 0.0}, "cmd": "clear", "hide": True},
        {"at": {"line": 1, "sentence": "Here is the overview.", "offset": 0.5}, "cmd": "clear; cat slides/overview.txt", "hide": True, "note": "the parts"},
        {"at": {"line": 1, "sentence": "Here is the overview.", "offset": 4.0}, "keys": "Ctrl+C"},
    ]  # fmt: skip
    assert "terminal_steps" not in three and "terminal_outputs" not in one  # a beat with no such note gets no key (an empty list would stop a workflow's `missing`)
    story = next(body["dataJson"] for slug, body in fake.patched if slug == "e0")
    assert story["terminal_vars"] == {"NS": "demo", "APP": "pump", "N": " -n demo"}


def test_a_story_with_no_names_note_gets_no_terminal_vars_and_one_that_has_names_keeps_them(casting):
    fake, ctx = casting(PUMP.replace("[[Names: NS=demo | APP=pump | N= -n demo]]\n", ""))
    run(ctx)
    assert "terminal_vars" not in next(body["dataJson"] for slug, body in fake.patched if slug == "e0")
    fake, ctx = casting(PUMP)
    fake.story["dataJson"]["terminal_vars"] = {"NS": "mine"}  # a person's own
    run(ctx)
    assert next(body["dataJson"] for slug, body in fake.patched if slug == "e0")["terminal_vars"] == {"NS": "mine"}


def test_pause_at_and_fit_still_read_beside_the_terminal_notes(casting):
    fake, ctx = casting(PUMP)
    run(ctx)
    one, two, three = _beats(fake)
    assert one["tail_seconds"] == 1.35  # the Pause after the last line: the story's 0.35 s tail and 1 s
    assert two["planned_start"] == 30.0
    lines = {m["slug"]: m["dataJson"] for m in fake.made if m["entryTypeId"] == "T-line"}
    assert lines[next(s for s in lines if s.endswith("-03-1"))]["fit_seconds"] == 3.0


def test_a_second_import_gives_a_beat_made_before_this_release_its_steps_and_changes_nothing_a_person_set(casting):
    fake, ctx = casting(PUMP)
    run(ctx)
    _settle(fake)
    for slug, rec in fake.records.items():
        if slug == "s-beat-01":
            rec["dataJson"].pop("terminal_steps")  # a story brought in before v246
        if slug == "s-beat-02":
            rec["dataJson"]["terminal_steps"] = [{"at": {"line": 1, "offset": 9.0}, "cmd": "my own"}]  # edited by hand
    run(ctx)
    patched = _patched(fake)
    assert [s["cmd"] for s in patched["01"]["terminal_steps"]] == ["pump status{N}", "gauge read | head -1"]
    assert "02" not in patched and "03" not in patched  # the edited one is theirs, the one with no notes has nothing to add
    assert next(body["dataJson"] for slug, body in fake.patched if slug == "e0")["terminal_vars"]["NS"] == "demo"  # the story too, being empty


def test_a_revision_of_the_script_moves_steps_nobody_changed_and_leaves_the_ones_somebody_did(casting):
    revised = PUMP.replace("Check the pump status.", "Check the pump status first.").replace("pump status{N} | +1s", "pump status{N} | +3s").replace("Here is the overview.", "Here is the whole overview.").replace("Clear: +0s", "Clear: +1s")
    fake, ctx = casting(PUMP)
    run(ctx)
    _settle(fake)
    fake.records["s-beat-02"]["dataJson"]["terminal_steps"][0]["cmd"] = "clear; echo mine"  # edited by hand
    fake.story["dataJson"]["fountain"] = revised
    run(ctx)
    patched = _patched(fake)
    assert patched["01"]["terminal_steps"][0]["at"] == {"line": 1, "sentence": "Check the pump status first.", "offset": 3.0}  # the field still said what the old text said: it follows the new
    assert patched["02"]["terminal_steps"][0] == {"at": {"line": 1, "sentence": "Here is the overview.", "offset": 0.0}, "cmd": "clear; echo mine", "hide": True}  # one a person changed is theirs: sent back as it was


# --- the exports -----------------------------------------------------------------------------------------------------------------------


def test_the_written_and_complete_exports_are_the_same_with_the_fields_as_without_and_the_complete_one_keeps_every_note_in_order(casting):
    fake, ctx = casting(PUMP)
    run(ctx)
    records = _records(fake)
    written, complete = script.fountain_as_written(records), script.fountain_complete(records)
    assert [w for w in written.split()] == PUMP.split()  # the script as it was written
    for beat in records["beats"]:
        beat["dataJson"].pop("terminal_steps", None)
    records["story"]["dataJson"].pop("terminal_vars", None)
    assert script.fountain_as_written(records) == written and script.fountain_complete(records) == complete  # byte for byte: the export reads text, not the new fields
    wanted = [n for n in _order(PUMP) if not n.startswith("[[Names")]
    assert [n for n in _order(complete) if n.startswith(("[[Terminal", "[[Clear", "[[Slide", "[[Keys", "[[Pause", "[[Fit", "[[At"))] == [n for n in wanted if n.startswith(("[[Terminal", "[[Clear", "[[Slide", "[[Keys", "[[Pause", "[[Fit", "[[At"))]
    assert complete.index("[[Terminal: pump status{N} | +1s") < complete.index("Now the gauge.") < complete.index("[[Terminal: gauge read") < complete.index("Here is the overview.") < complete.index("[[Clear: +0s]]")


def test_a_complete_script_comes_back_with_the_same_steps_and_names(casting):
    fake, ctx = casting(PUMP)
    run(ctx)
    records = _records(fake)
    again, ctx = casting(script.fountain_complete(records))
    run(ctx)
    pick = lambda beats: [b["dataJson"].get("terminal_steps") for b in beats]  # noqa: E731
    assert pick(_made(again)["beats"]) == pick(records["beats"]) and pick(records["beats"])[0]
    assert next(body["dataJson"] for slug, body in again.patched if slug == "e0")["terminal_vars"] == records["story"]["dataJson"]["terminal_vars"]


# --- the check -------------------------------------------------------------------------------------------------------------------------


def J(*parts: str) -> str:
    """The parts joined: a secret-shaped text is written in pieces, so no whole credential-shaped literal sits in this source."""
    return "".join(parts)


def _findings(text: str) -> list[tuple[int, str]]:
    return [(row, code) for row, code, _problem, _fix in video_notes.findings(text)]


def test_the_check_says_what_a_terminal_note_leaves_unread_a_note_with_no_speech_a_key_it_cannot_press_and_a_command_with_a_secret():
    text = "[[Pic: A shell.]]\n[[Terminal: ls | +1s]]\n\nNARRATOR\nOne.\n\n[[Terminal: +2s]]\n[[Slide: ]]\n[[Keys: Ctrl+Z]]\n" + J("[[Terminal: curl -H 'Authorization: ", "Bearer ", "abcdef1234567890' x.test]]") + "\n[[Clear]]\n"
    assert _findings(text) == [(2, "terminal-head"), (7, "terminal-unread"), (8, "terminal-unread"), (9, "terminal-key"), (10, "terminal-secret")]
    shown = " ".join(f"{p} {f}" for _r, _c, p, f in video_notes.findings(text))
    assert "abcdef1234567890" not in shown  # the finding never repeats the value
    assert {f.level for f in validate.check(text) if f.code.startswith("terminal")} == {"look"}  # never an error: a script another tool reads must not stop


def test_a_script_with_good_terminal_notes_has_nothing_to_say(casting):
    assert not [c for _r, c in _findings(PUMP) if c.startswith("terminal")]


# --- the package -----------------------------------------------------------------------------------------------------------------------


def _blueprints() -> dict:
    return {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}


def test_the_terminal_fields_are_in_the_beat_and_story_types_and_in_the_blueprints_that_add_them_to_older_workspaces():
    blueprints = _blueprints()
    keys = lambda entry_type: {f["key"]: f for f in blueprints[entry_type]["payload"]["schema_json"]["fields"]}  # noqa: E731
    beat, story = keys("beat"), keys("story")
    for key in ("terminal_steps", "terminal_outputs", "terminal_clips"):
        assert beat[key]["type"] == "json" and beat[key]["group"] == "Terminal"
    assert story["terminal_vars"]["type"] == "json" and story["mask_words"]["type"] == "textarea" and story["mask_words"]["group"] == "Terminal"
    for slug, entry_type, fields in (("beat-terminal-fields", "beat", beat), ("story-terminal-fields", "story", story)):
        added = blueprints[slug]["payload"]
        assert blueprints[slug]["kind"] == "entry_fields" and added["entry_type"] == entry_type
        assert {f["key"] for f in added["fields"]} == {k for k in fields if k.startswith("terminal_") or k == "mask_words"}
        for field in added["fields"]:
            assert {k: v for k, v in field.items() if k not in ("helpText",)} == {k: v for k, v in fields[field["key"]].items() if k not in ("helpText",)}
    assert len(beat) == len({f["key"] for f in blueprints["beat"]["payload"]["schema_json"]["fields"]})  # no key twice


def test_a_beat_with_steps_is_never_sent_to_be_drawn():
    for slug in ("screenplay-make-stills", "screenplay-write-beat-details"):
        where = next(a["query"]["where"] for a in _blueprints()[slug]["payload"]["definition"]["actions"] if a.get("kind") == "collect")
        assert {"field": "terminal_steps", "op": "missing"} in where and {"field": "screen", "op": "missing"} in where, slug


def test_the_package_is_v248_and_the_capture_list_says_what_it_does_now():
    from marvin_worker.jobs import META

    assert int(json.loads(PACKAGE.read_text(encoding="utf-8"))["version"]) >= 248
    assert "Console outputs" in _blueprints()["screenplay-capture-list"]["description"] and "secret-shaped text" in META["capture-list"]["description"]


# --- which beats are terminal beats ---------------------------------------------------------------------------------------------------


def test_a_beat_of_only_a_slide_or_a_key_press_is_a_terminal_beat_and_a_typed_clear_or_a_step_with_its_own_output_is_no_command():
    slide_only = {"terminal_steps": [{"at": {"line": 1, "offset": 0}, "cmd": "clear; cat slides/overview.txt", "hide": True}]}
    assert video_notes.is_terminal(slide_only) and video_notes.slides_of(slide_only) == ["overview"] and video_notes.terminals_of(slide_only) == []
    assert video_notes.is_terminal({"terminal_steps": [{"at": {"line": 1, "offset": 0}, "keys": "Ctrl+C"}]})
    assert not video_notes.is_terminal({"fountain": "INT. LAB - DAY\n\nNARRATOR\nNothing typed.\n"}) and not video_notes.is_terminal({"terminal_steps": []})
    steps = [{"at": {"line": 1}, "cmd": "clear"}, {"at": {"line": 1}, "cmd": "make", "output": "ok\n"}, {"at": {"line": 1}, "cmd": "ls", "save": "files"}]
    assert [n["command"] for n in video_notes.terminals_of({"terminal_steps": steps})] == ["ls"]  # only a command with an output to capture is a console output
    assert video_notes.is_terminal({"fountain": "[[Slide: loop.txt | +1s]]\n"}) and video_notes.slides_of({"fountain": "[[Slide: loop.txt | +1s]]\n"}) == ["loop"]  # from the text of a beat made before v246
    assert video_notes.terminal_card([], slides=["loop"]) == ("loop", "Write the text slide “loop”.", "loop.txt")

"""Small gaps a replay of a training film showed (synthetic text only): a script with one section makes its chapter, every beat of a place is in words,
the story takes its title from the title page, and the complete script leaves a take's note out of the script."""

import json

import pytest

from storyrender import beat_import, fountain, script
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_script_roundtrip import _records_from

FILM = """Title: Pump Check Walkthrough
Credit: Written by
Author: A Writer
Setting: A small workshop with one bench and a pump.
Premise: A narrator shows how to check a pump before it is switched on.

# Checking the pump

INT. WORKSHOP - DAY

[[At: 10:00 | Sample]]
[[Pic: The bench, with the pump on it.]]

NARRATOR (V.O.)
First we look at the pump's status.

[[Terminal: pump status | +1s | save: pump-status | expect: the word READY on the first line]]

NARRATOR (V.O.)
Then we read the gauge.

[[Clear: +0s]]
[[Terminal: gauge read | +2s | mutates | save: gauge-read | expect: a number from 1 to 5]]

[[Pic: The valve diagram.]]

NARRATOR (V.O.)
Now the diagram shows where the shut-off valve sits.

[[Screen: valve-diagram | 8s | fade | The valve diagram, with the shut-off valve circled.]]

NARRATOR (V.O.)
That is all.
"""
NO_SECTION = FILM.replace("# Checking the pump\n\n", "")


def _made_of(fake, type_id):
    return [m for m in fake.made if m["entryTypeId"] == type_id]


# --- one section is one chapter ---------------------------------------------------------------------------------------------------------------


def test_a_script_with_one_section_makes_its_chapter_named_by_it_and_the_beats_keep_their_plain_numbers(casting):
    fake, ctx = casting(FILM)
    done = run(ctx)
    (chapter,) = _made_of(fake, "T-chapter")
    assert (chapter["slug"], chapter["title"]) == ("s-chapter-01", "Checking the pump") and done["result"]["chapters_made"] == ["s-chapter-01"]
    assert chapter["dataJson"]["fountain"].startswith("# Checking the pump")  # it holds its own part of the text, as a chapter of several does
    beats = [m["dataJson"] for m in _made_of(fake, "T-beat")]
    assert [b["number"] for b in beats] == ["01", "02", "03"] and {b["chapter"] for b in beats} == {"s-chapter-01"}


def test_a_script_with_no_section_still_makes_no_chapter_and_the_count_of_records_follows():
    plan, bare = fountain.cut(fountain.parse(FILM)), fountain.cut(fountain.parse(NO_SECTION))
    assert plan.single and plan.sectioned and plan.has_chapters and not bare.sectioned and not bare.has_chapters
    assert [c.title for c in plan.chapters] == ["Checking the pump"] and [n for _c, n, _b in plan.rows()] == ["01", "02", "03"]
    assert fountain.records_to_make(plan) == fountain.records_to_make(bare) + 1  # the chapter
    _, rows = beat_import.parse_any(bare.sheet())
    assert all(r["chapter"] is None for r in rows)


def test_two_sections_are_two_chapters_as_before_and_a_numbered_section_keeps_its_number():
    plan = fountain.cut(fountain.parse("## 02 The pump\n\nINT. LAB - DAY\n\nANN\nOne.\n"))
    assert plan.single and plan.sectioned and [(c.number, c.title) for c in plan.chapters] == [(2, "The pump")]
    _, rows = beat_import.parse_any(plan.sheet())
    assert [(r["beat"], r["chapter"]["number"]) for r in rows] == [("01", "02")]


def test_a_script_of_one_section_comes_back_out_as_itself_and_is_brought_in_again_as_the_same(casting):
    fake, ctx = casting(FILM)
    run(ctx)
    fake.story["dataJson"].update(next(body["dataJson"] for slug, body in fake.patched if slug == "e0"))  # what the import wrote on the story (the title page as written)
    records = _records_from(fake)
    assert script.fountain_as_written(records) == FILM  # byte for byte, as before
    complete = script.fountain_complete(records)
    assert [ln for ln in complete.split("\n") if ln.startswith("# ")] == ["# Checking the pump"]  # one section line, not two
    again, ctx2 = casting(complete)
    run(ctx2)
    assert [(c["slug"], c["title"]) for c in _made_of(again, "T-chapter")] == [("s-chapter-01", "Checking the pump")]
    assert [m["dataJson"]["number"] for m in _made_of(again, "T-beat")] == ["01", "02", "03"]


def test_an_import_of_a_story_made_before_gives_its_beats_the_chapter_and_a_refresh_changes_nothing_else(casting):
    fake, ctx = casting(FILM)
    run(ctx)
    old = {m["slug"]: {"id": m["slug"], "slug": m["slug"], "title": m["title"], "dataJson": {k: v for k, v in m["dataJson"].items() if k != "chapter"}} for m in _made_of(fake, "T-beat")}
    again, ctx2 = casting(FILM)
    again.records.update(old)
    run(ctx2)
    assert [c["slug"] for c in _made_of(again, "T-chapter")] == ["s-chapter-01"]  # the chapter is made
    assert {slug: body["dataJson"].get("chapter") for slug, body in again.patched if slug.startswith("s-beat-")} == {"s-beat-01": "s-chapter-01", "s-beat-02": "s-chapter-01", "s-beat-03": "s-chapter-01"}


# --- the heading in words, for every beat of a place --------------------------------------------------------------------------------------------


def test_a_beat_that_begins_with_speech_after_a_note_has_the_place_in_words_like_the_first_beat():
    plan = fountain.cut(fountain.parse(FILM))
    pictures = [b["picture"] for _c, _n, b in plan.rows()]
    assert [p.split(" Delivery:")[0] for p in pictures] == ["Interior: Workshop, day"] * 3  # not "INT. WORKSHOP - DAY" from the second beat on
    lyrics = fountain.cut(fountain.parse("INT. LAB - DAY\n\n[[Pic: A bench.]]\n\n~ La la la\n"))
    assert lyrics.chapters[0].beats[0]["picture"] == "Interior: Lab, day"


def test_a_refresh_does_not_call_the_place_in_words_a_change_from_the_heading_as_written():
    same = beat_import._same_picture
    assert same("INT. WORKSHOP - DAY", "Interior: Workshop, day") and same("(continued) INT. WORKSHOP - DAY", "(continued) Interior: Workshop, day")
    assert same("Interior: Workshop, day", "Interior: Workshop, day") and same(None, "") and not same("INT. WORKSHOP - DAY", "Exterior: Yard, day")
    assert not same("A cook enters.", "A cook leaves.")
    current = {"id": "r1", "slug": "s-beat-02", "title": "Beat 02: x", "dataJson": {"story": "s", "number": "02", "picture": "INT. WORKSHOP - DAY Delivery: Narrator (V.O.).", "status": "approved", "still": "asset-1"}}
    _, rows = beat_import.parse_any("| 02 | — | Narrator: Hello. | Interior: Workshop, day |\n")
    plan = beat_import.import_plan("s", rows, {"s-beat-02": current}, refresh=True)
    assert not plan["kept"] and not plan["updates"] and plan["same"] == 1  # a beat with a still is not listed as differing from the script on every refresh


# --- the title page names the story ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("current", [None, "", "Untitled", "new story", "s", "S"])
def test_the_title_page_names_a_story_with_no_title_of_its_own(current):
    assert fountain.title_from_page(current, "s", {"title": "Pump Check\nWalkthrough"}) == "Pump Check Walkthrough"


@pytest.mark.parametrize("current", ["Pump Check Walkthrough", "My own name"])
def test_a_title_a_person_chose_is_kept(current):
    assert fountain.title_from_page(current, "s", {"title": "Pump Check Walkthrough"}) == ""
    assert fountain.title_from_page("", "s", {}) == ""  # a title page with no title says nothing


def test_the_slug_of_a_story_in_words_is_not_a_name_either():
    assert fountain.title_from_page("pump-check", "pump-check", {"title": "Pump Check Walkthrough"}) == "Pump Check Walkthrough"
    assert fountain.title_from_page("Pump check", "pump-check", {"title": "Pump Check Walkthrough"}) == "Pump Check Walkthrough"


def test_the_import_gives_a_story_with_no_title_its_title_pages_and_a_preview_or_a_chosen_title_does_not(casting):
    fake, ctx = casting(FILM)
    done = run(ctx)
    body = next(b for slug, b in fake.patched if slug == "e0")
    assert body["title"] == "Pump Check Walkthrough" and body["slug"] == "s" and "Title taken from the title page: “Pump Check Walkthrough”." in done["log"]
    assert any(m["title"] == "Pump Check Walkthrough score" for m in _made_of(fake, "T-sound"))  # what it makes is named by it
    chosen, ctx2 = casting(FILM)
    chosen.story["title"] = "Our own name"
    run(ctx2)
    assert next(b for slug, b in chosen.patched if slug == "e0")["title"] == "Our own name"
    preview, ctx3 = casting(FILM)
    run(ctx3, dry_run="yes")
    assert next(b for slug, b in preview.patched if slug == "e0")["title"] is None  # nothing is renamed by a preview


# --- the complete script leaves a take's note out --------------------------------------------------------------------------------------------------


def test_the_complete_script_writes_a_lines_voice_alone_never_the_note_on_its_take(casting):
    fake, ctx = casting(FILM)
    run(ctx)
    fake.story["dataJson"].update(next(body["dataJson"] for slug, body in fake.patched if slug == "e0"))
    records = _records_from(fake)
    for held in records["lines"].values():
        for line in held:
            line["dataJson"].update(voice="jared", take_notes="Using the take “Line 1 take”. Change which take is In use on the take records.", delivery_text="quietly")
    complete = script.fountain_complete(records)
    assert "Using the take" not in complete and "Note:" not in complete and "take records" not in complete
    voices = [ln for ln in complete.split("\n") if "Voice:" in ln]
    assert len(voices) == 4 and set(voices) == {"[[Delivery: quietly. Voice: jared.]]"}
    assert {fountain.voice_of_line(v) for v in voices} == {"jared"}  # and the import reads the same voice back
    again, ctx2 = casting(complete)
    run(ctx2)
    assert {m["dataJson"].get("voice") for m in _made_of(again, "T-line")} == {"jared"}
    assert not any("take" in json.dumps(m["dataJson"]).lower() for m in _made_of(again, "T-line"))


def test_a_voice_alone_is_the_whole_note(casting):
    fake, ctx = casting(FILM)
    run(ctx)
    fake.story["dataJson"].update(next(body["dataJson"] for slug, body in fake.patched if slug == "e0"))
    records = _records_from(fake)
    for held in records["lines"].values():
        for line in held:
            line["dataJson"].update(voice="jared", take_notes="A take was made from this line and is waiting for your approval.")
    assert [ln for ln in script.fountain_complete(records).split("\n") if "Voice:" in ln] == ["[[Voice: jared.]]"] * 4

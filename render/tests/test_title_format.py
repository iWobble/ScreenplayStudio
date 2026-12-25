"""A title page's `Format:` (v241): the first import takes a picture shape into the story's own `format` where none was chosen, and the
complete script writes the title page's other entries back (it lost them)."""

from storyrender import script
from tests.test_complete_keeps import _records
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_fountain_transitions import _settle

TEXT = """Title: Wide Test
Credit: Written by
Author: A Writer
Format: {fmt}
Staging rules: keep the narrator at the left.

INT. LAB - DAY

[[Pic: A desk.]]

NARRATOR
First line.
"""


def _story_after(fake) -> dict:
    data = dict(fake.story["dataJson"])
    for slug, body in fake.patched:
        if slug == "e0":
            data.update(body["dataJson"])
    return data


def test_a_title_page_format_is_the_stories_when_none_was_chosen_and_the_story_is_new(casting):
    fake, ctx = casting(TEXT.format(fmt="wide-16x9"))
    done = run(ctx)
    story = _story_after(fake)
    assert story["format"] == "wide-16x9" and "format" not in story["title_page_other"].lower()
    assert "staging_rules: keep the narrator at the left." in story["title_page_other"]
    assert "wide-16x9" in done["log"] and "Format" in done["log"]  # said in the log


def test_the_default_the_form_put_there_counts_as_not_chosen(casting):
    fake, ctx = casting(TEXT.format(fmt="Wide-16x9"))
    fake.story["dataJson"]["format"] = "short-9x16"
    run(ctx)
    assert _story_after(fake)["format"] == "wide-16x9"


def test_a_shape_the_person_chose_is_kept_and_the_title_pages_stays_a_title_page_entry(casting):
    fake, ctx = casting(TEXT.format(fmt="wide-16x9"))
    fake.story["dataJson"]["format"] = "square-1x1"
    run(ctx)
    story = _story_after(fake)
    assert story["format"] == "square-1x1" and "format: wide-16x9" in story["title_page_other"]


def test_a_second_import_never_changes_the_shape(casting):
    fake, ctx = casting(TEXT.format(fmt="wide-16x9"))
    run(ctx)
    _settle(fake)
    fake.patched.clear()
    fake.story["dataJson"].pop("format", None)
    fake.story["dataJson"].pop("title_page_other", None)
    run(ctx)
    assert "format" not in _story_after(fake) or _story_after(fake).get("format") in (None, "")


def test_a_format_that_is_not_a_shape_stays_in_the_title_pages_other_entries(casting):
    fake, ctx = casting(TEXT.format(fmt="Short Screenplay"))
    run(ctx)
    story = _story_after(fake)
    assert not story.get("format") and "format: Short Screenplay" in story["title_page_other"]


def test_the_complete_script_writes_the_title_pages_other_entries_back_once(casting):
    fake, ctx = casting(TEXT.format(fmt="wide-16x9"))
    run(ctx)
    text = script.fountain_complete(_records(fake))
    page = text.split("\n\n", 1)[0].split("\n")
    assert page.count("Format: wide-16x9") == 1 and "Staging rules: keep the narrator at the left." in page
    other, ctx = casting(TEXT.format(fmt="Short Screenplay"))
    run(ctx)
    again = script.fountain_complete(_records(other)).split("\n\n", 1)[0].split("\n")
    assert "Format: Short Screenplay" in again and sum(1 for ln in again if ln.lower().startswith("format:")) == 1


def test_an_entry_the_script_writes_from_a_field_is_not_written_twice(casting):
    text = TEXT.format(fmt="wide-16x9").replace("Staging rules:", "Music: a slow tune\nPlatform: youtube\nStaging rules:")
    fake, ctx = casting(text)
    run(ctx)
    records = _records(fake)
    records["story"]["dataJson"]["music"] = "s-score"
    records["story"]["dataJson"]["platform"] = "youtube"
    page = script.fountain_complete(records).split("\n\n", 1)[0].split("\n")
    assert sum(1 for ln in page if ln.lower().startswith("music:")) == 1 and sum(1 for ln in page if ln.lower().startswith("platform:")) == 1

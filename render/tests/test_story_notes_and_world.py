"""v244, two small gaps of the KT replay.

Gap 17: a story had no place for a note (the replay kept one in a `page` entry). It has a plain `notes` field, for a fresh install in the Story
type and for an older workspace through an `entry_fields` blueprint (an update never changes a type the workspace has; it appends missing fields).

Gap 11: a world made through the API without a `slug` field was refused (400), because the field repeated the entry's own slug and was required.
Nothing reads it, so it is no longer required; a fresh install's World type takes a world with a title alone."""

import json
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json"
BLUEPRINTS = {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}


def _fields(slug: str) -> list[dict]:
    return BLUEPRINTS[slug]["payload"]["schema_json"]["fields"]


# ── gap 17: a story note ─────────────────────────────────────────────────────
def test_a_story_has_a_plain_notes_field_next_to_its_premise_and_setting():
    keys = [f["key"] for f in _fields("story")]
    assert keys.count("notes") == 1  # a key a type already holds is left alone by an update, so it must be new
    own = next(f for f in _fields("story") if f["key"] == "notes")
    assert own["type"] == "textarea" and own["label"] == "Notes"
    assert "group" not in own and "readOnly" not in own and "required" not in own  # as the descriptive fields premise and setting (no group), and the person's to write
    assert keys[:3] == ["premise", "setting", "notes"]  # with the story's other descriptive fields
    assert "Nothing reads it" in own["helpText"]  # it is not a brief or a direction: the pictures, the voices and the renders never see it


def test_an_older_workspaces_story_is_given_the_same_field_by_an_update():
    own = next(f for f in _fields("story") if f["key"] == "notes")
    added = BLUEPRINTS["story-notes-field"]
    assert added["kind"] == "entry_fields" and added["payload"]["entry_type"] == "story" and added["payload"]["fields"] == [own]
    assert list(BLUEPRINTS).index("story-notes-field") > list(BLUEPRINTS).index("story")  # the type first, so a fresh install has the field once


def test_no_other_story_field_or_added_field_is_called_notes():
    for slug, b in BLUEPRINTS.items():
        if b["kind"] == "entry_fields" and b["payload"]["entry_type"] == "story":
            assert [f["key"] for f in b["payload"]["fields"]].count("notes") == (1 if slug == "story-notes-field" else 0), slug


def test_a_title_page_notes_entry_is_not_read_into_the_story_notes():
    """The import fills story fields from an explicit list of title-page keys; a `Notes:` entry of the Fountain stays with the other keys it keeps."""
    from storyrender import fountain

    meta = fountain.title_page("Title: Verify\nNotes: for the editor\nCredit: Written by\n\nINT. VERIFY - DAY\n\nHello.\n")
    assert meta.get("notes") == "for the editor"
    assert "notes" not in fountain.story_settings(meta)


# ── gap 11: a world needs only its title ─────────────────────────────────────
def test_a_world_has_no_required_field_so_the_api_takes_it_with_a_title_alone():
    assert [f["key"] for f in _fields("world") if f.get("required")] == []
    slug = next(f for f in _fields("world") if f["key"] == "slug")  # kept: worlds made before v244 hold it
    assert "required" not in slug and slug["type"] == "text"
    assert "Not needed" in slug["helpText"] and "slug" in slug["helpText"]


def test_nothing_in_the_package_reads_a_worlds_own_slug_field():
    """The wizards fill a required `slug` field from the name (the front end's withAutoSlug); with it optional they no longer do, which is only
    safe because no template, workflow or setup reads it: a world is named by its entry slug (`${world}`)."""
    text = json.dumps({slug: b["payload"] for slug, b in BLUEPRINTS.items()})
    assert not re.search(r"\$\{[^}]*world[^}]*slug", text)
    assert not re.search(r"world\.data\.slug|world\.slug", text)
    for slug, b in BLUEPRINTS.items():
        if b["kind"] == "wizard":
            for step in b["payload"]["steps"]:
                if step.get("entry_type") == "world":
                    assert "slug" not in json.dumps(step.get("create") or {}), (slug, step["id"])


# ── the capture list also lists console output (the renderer lists a beat's Terminal notes) ──────────────────────────────────────────────────
def test_the_capture_list_is_described_as_listing_console_output_as_well_as_screenshots_and_clips():
    own = next(f for f in _fields("story") if f["key"] == "capture_list")
    assert BLUEPRINTS["story-capture-list-field"]["payload"]["fields"] == [own]  # the field an older workspace is given is the one a fresh install gets
    for text in (BLUEPRINTS["screenplay-capture-list"]["description"], own["helpText"]):
        assert "console output" in text and "Terminal" in text and "screenshot" in text and "clip" in text, text
    assert "screenshots and clips" not in BLUEPRINTS["screenplay-capture-list"]["description"].replace("screenshots, clips and", "")
    skill = (Path(__file__).resolve().parents[2] / "skills" / "screenplay-studio" / "references" / "fountain.md").read_text(encoding="utf-8")
    assert "CONSOLE OUTPUT NEEDED" in skill and "`Exit`, `Terminal`" not in skill  # a Terminal note is no longer one of the notes nothing reads

"""Render one chapter: a quick look at a chapter's beats, asked for by the chapter's number, title or slug instead of a beats range."""

import json
from pathlib import Path

import pytest
from marvin_worker.jobs import JobError, describe_kinds

from storyrender import chapters, jobs

CHAPTERS = [
    {"slug": "film-chapter-01", "title": "The Voyage", "dataJson": {"number": "01"}},
    {"slug": "film-chapter-02", "title": "The Feast", "dataJson": {"number": "02"}},
    {"slug": "film-chapter-10", "title": "The End", "dataJson": {"number": "10"}},
]


@pytest.mark.parametrize("ref", ["2", "02", "film-chapter-02", "the feast", " The Feast "])
def test_a_chapter_is_found_by_its_number_its_slug_or_its_title(ref):
    assert chapters.find_chapter(CHAPTERS, ref)["slug"] == "film-chapter-02"


def test_a_number_is_a_number_not_a_prefix():
    assert chapters.find_chapter(CHAPTERS, "1")["slug"] == "film-chapter-01"
    assert chapters.find_chapter(CHAPTERS, "10")["slug"] == "film-chapter-10"


@pytest.mark.parametrize("ref", ["3", "", "voyage 2"])
def test_a_chapter_the_story_does_not_have_says_which_it_has(ref):
    with pytest.raises(chapters.ChapterError) as error:
        chapters.find_chapter(CHAPTERS, ref)
    said = str(error.value)
    assert "no chapter" in said and "1 The Voyage" in said and "2 The Feast" in said and "number, title or slug" in said


def test_two_chapters_with_one_title_are_not_guessed():
    twins = [*CHAPTERS, {"slug": "film-chapter-03", "title": "The Feast", "dataJson": {"number": "03"}}]
    with pytest.raises(chapters.ChapterError, match="more than one chapter"):
        chapters.find_chapter(twins, "the feast")


def test_the_beats_of_a_chapter_are_the_range_a_quick_look_takes():
    assert chapters.beats_of(["01", "02", "03"]) == "1,2,3"
    assert chapters.beats_of(["04", "04a", "05"]) == "4,4a,5"  # an inserted beat is its own token (the plain 4 also takes it, as typed by hand)
    assert chapters.beats_of(["02", "02", None, "", "x"]) == "2"  # no repeats, nothing that is not a beat number
    assert chapters.beats_of([]) == ""


def _ctx(monkeypatch, chapter_rows, beat_rows):
    asked = []

    def fake_all(creds, spec, page=200):
        asked.append(spec)
        return chapter_rows if spec["entry_type"] == "chapter" else beat_rows

    monkeypatch.setattr(jobs, "_all", fake_all)
    return type("C", (), {"creds": ("http://m", "t")})(), asked


def test_the_job_turns_a_chapter_into_its_beats(monkeypatch):
    ctx, asked = _ctx(monkeypatch, CHAPTERS, [{"dataJson": {"number": "04"}}, {"dataJson": {"number": "03"}}, {"dataJson": {"number": "05"}}])
    assert jobs._chapter_beats(ctx, "film", "2") == "3,4,5"
    assert asked[1] == {"entry_type": "beat", "data": {"story": "film", "chapter": "film-chapter-02"}}  # the beats that name this chapter, in this story


def test_a_chapter_with_no_beats_or_that_does_not_exist_fails_the_job_in_words(monkeypatch):
    ctx, _ = _ctx(monkeypatch, CHAPTERS, [])
    with pytest.raises(JobError, match="has no beats yet"):
        jobs._chapter_beats(ctx, "film", "The Voyage")
    with pytest.raises(JobError, match="no chapter “9”"):
        jobs._chapter_beats(ctx, "film", "9")


def test_the_render_job_advertises_the_chapter_as_optional():
    (contract,) = describe_kinds(["render"])
    assert contract["inputs"]["chapter"]["required"] is False


def test_the_render_workflow_takes_a_chapter_and_hands_it_on():
    package = json.loads((Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json").read_text(encoding="utf-8"))
    flow = next(b for b in package["blueprints"] if b["slug"] == "screenplay-render")["payload"]["definition"]
    names = [i["name"] for i in flow["trigger"]["inputs"]]
    assert names == ["story", "quality", "beats", "chapter"] and [i["type"] for i in flow["trigger"]["inputs"]].count("entry") == 1  # a run acts on one entry
    assert flow["actions"][0]["data"]["args"]["chapter"] == "${input.chapter}"

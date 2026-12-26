"""A film made of screenshots, clips, terminal clips and recorded voices needs no world (v247).

A world (its premise and rules) and a story's setting and premise exist to feed the AI's picture prompts. So nothing a film with no AI picture runs
(import, a take, use-take, the capture list, cut-ins, terminal clips, a draft or full render, the readiness check) may ask for one, fail or report a
blocker because it is empty; the AI-picture workflows keep reading the world, and say so when it is missing. A story that has a world and drawn
beats is asked exactly what it was asked before."""

import json
import re
from pathlib import Path

import pytest
from marvin_worker.jobs import Context

from storyrender import cards, jobs, ready
from tests.test_beat_notes import _made
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_ready import GOOD, Marvin

PACKAGE = Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json"
BLUEPRINTS = {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}

# The workflows that make a picture or an actor's sheet with AI: the only ones that read a world.
AI_PICTURE_WORKFLOWS = {
    "screenplay-take-still",
    "screenplay-make-stills",
    "screenplay-make-master",
    "screenplay-make-actor-sheet",
    "screenplay-make-cover",
    "screenplay-write-cover-subject",
    "screenplay-write-master-prompt",
}


def _fields(slug: str) -> dict[str, dict]:
    return {f["key"]: f for f in BLUEPRINTS[slug]["payload"]["schema_json"]["fields"]}


def _steps(slug: str) -> dict[str, dict]:
    return {s["id"]: s for s in BLUEPRINTS[slug]["payload"]["steps"]}


def _actions(slug: str) -> dict[str, dict]:
    out: dict[str, dict] = {}

    def walk(items):
        for a in items:
            if a.get("id"):
                out[a["id"]] = a
            for branch in a.get("branches", []):
                walk(branch["steps"])
            walk(a.get("steps", []))

    walk(BLUEPRINTS[slug]["payload"]["definition"]["actions"])
    return out


# ── the types: no field that names a world is required ──────────────────────────────────────────────────────────────────────────────────────
def test_an_actor_needs_no_world_and_nothing_that_names_a_world_is_required():
    assert "required" not in _fields("actor")["world"]
    for type_slug in ("actor", "story", "series"):
        assert not _fields(type_slug)["world"].get("required"), type_slug
    assert [k for k, f in _fields("world").items() if f.get("required")] == []  # (as v244: a world needs only its title)
    assert not [k for k in ("premise", "setting") if _fields("story")[k].get("required")]  # a story's own premise and setting


def test_the_fields_that_a_world_feeds_say_it_is_for_the_ai_pictures_and_optional():
    for text in (_fields("story")["world"]["helpText"], _fields("actor")["world"]["helpText"], BLUEPRINTS["world"]["payload"]["description"]):
        assert re.search(r"AI|optional", text), text
    readiness = _fields("story")["readiness"]["helpText"]
    assert "(no World, no actor, no voice)" not in readiness and "asked for no World" in readiness  # a film with no AI picture is not told it lacks one


def test_the_package_says_a_world_is_optional():
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    assert int(package["version"]) >= 248
    assert "optional" in package["description"] or "no world" in package["description"].lower()


# ── the guided setups: Narrate a story can be done with no world ─────────────────────────────────────────────────────────────────────────────
def test_narrate_a_story_lets_the_world_be_skipped_and_nothing_after_it_waits_for_one():
    steps = list(BLUEPRINTS["narrate-a-story"]["payload"]["steps"])
    world = steps[0]
    assert world["id"] == "world" and world["optional"] is True  # the frontend's `blocker` holds back only a choice that is not optional
    for step in steps[1:]:
        assert step.get("entry") != "world" and step.get("parent") != "world", step["id"]  # a step on the world's entry is hidden while none is chosen
        assert (step.get("when") or {}).get("ctx") != "world", step["id"]
    assert "AI" in world["help"] and "skip" in world["help"].lower()


def test_the_steps_after_the_world_cope_with_an_empty_one_as_the_optional_series_step_does():
    """An empty `${world}` in a scope narrows nothing and in `create.data` is left empty: the same as the series of a standalone story."""
    story = _steps("narrate-a-story")["story"]
    assert story["scope"] == {"world": "${world}", "series": "${series}"} and story["create"]["data"] == {"world": "${world}", "series": "${series}"}
    assert _steps("narrate-a-story")["series"]["optional"] is True
    ready_checks = _steps("narrate-a-story")["ready"]["checks"]
    assert not [c for c in ready_checks if "world" in json.dumps(c)]  # the setup is done when the lines, characters and scenes are there


def test_the_casting_and_troupe_setups_stay_the_setups_of_a_world_and_say_so():
    """Casting an actor and making a sheet are for AI pictures: they work inside a world, and the story setup no longer sends a film with no AI picture to them."""
    for setup in ("open-call", "casting-call"):
        first = BLUEPRINTS[setup]["payload"]["steps"][0]
        assert first["id"] == "world" and not first.get("optional")
        assert "AI" in BLUEPRINTS[setup]["payload"]["description"], setup
    next_lines = " ".join(line["text"] for line in BLUEPRINTS["narrate-a-story"]["payload"]["next"])
    assert "AI" in next_lines and "voice" in next_lines.lower()
    label = next(c["label"] for c in _steps("narrate-a-story")["ready"]["checks"] if "characters" in c["label"].lower())
    assert "Casting call" not in label  # a screenshot film's characters are not cast


# ── the workflows ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_only_the_ai_picture_workflows_read_a_world():
    reads = {slug for slug, b in BLUEPRINTS.items() if b["kind"] == "workflow" and re.search(r"\bworld\b", json.dumps(b["payload"]), re.I)}
    assert reads == AI_PICTURE_WORKFLOWS, reads ^ AI_PICTURE_WORKFLOWS
    for slug in ("screenplay-make-take", "screenplay-remake-take", "screenplay-clear-story"):  # (these say "setting", and only of a voice or a take)
        assert not re.search(r"\bworld\b", json.dumps(BLUEPRINTS[slug]["payload"]), re.I), slug


def test_a_collect_of_a_world_that_may_be_empty_is_skipped_rather_than_failing_when_there_is_none():
    """Marvin's collect fails on `entries` with no value ("entries has no value"), so each place that looks a world up from a field that can now
    be empty says when to."""
    for slug, step_id, field in (
        ("screenplay-make-master", "world", "steps.actor.output.rows.0.data.world"),
        ("screenplay-write-master-prompt", "world", "steps.actor.output.rows.0.data.world"),
        ("screenplay-make-actor-sheet", "world", "entry.data.world"),
    ):
        step = _actions(slug)[step_id]
        assert {"field": field, "op": "longer_than", "value": 0} in (step["when"] if isinstance(step["when"], list) else [step["when"]]), slug


def test_the_actor_sheet_of_an_actor_with_no_world_stops_at_the_missing_base_sheet_and_says_why():
    """The base sheet is `<world>-base-<base>`: with no world none is found, so the approval that spends nothing is the one that comes up (and the workflow
    keeps to Marvin's ten steps, so it has no notice of its own)."""
    sheet = _actions("screenplay-make-actor-sheet")
    assert len(BLUEPRINTS["screenplay-make-actor-sheet"]["payload"]["definition"]["actions"]) <= 10
    assert "no World" in sheet["missing"]["message"] and "choose its World" in sheet["missing"]["message"] and "no credit was spent" in sheet["missing"]["message"]
    assert sheet["missing"]["message"].index("choose its World") < 300  # an approval card shows only the start of a long message: this is in what is read


def test_make_the_stills_complains_of_a_missing_world_only_when_a_picture_is_waiting_to_be_made():
    stills = _actions("screenplay-make-stills")
    order = list(stills)
    assert order.index("items") < order.index("noworld")  # what is waiting is known first
    when = stills["noworld"]["when"]
    assert {"field": "entry.data.world", "op": "shorter_than", "value": 1} in when
    assert {"field": "steps.items.output.count", "op": "gte", "value": 1} in when
    assert "AI" in stills["noworld"]["message"] or "pictures" in stills["noworld"]["message"]


# ── the readiness check ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
NOTHING = {"world": "", "setting": "", "premise": ""}
SCREENSHOTS = [
    {"slug": "b1", "number": "01", "screen": "login-page"},
    {"slug": "b2", "number": "02", "clip_name": "demo-run"},
    {"slug": "b3", "number": "03", "terminal_steps": [{"after": "x", "cmd": "ls"}]},
    {"slug": "b4", "number": "04", "shows": "Plain card"},
    {"slug": "b5", "number": "05", "still": "a-picture-put-there"},
]


def _run(**changes):
    return ready.check(**{**GOOD, **changes})


def _world_findings(found):
    return [f for f in found if re.search(r"World|Setting|Premise", f[2])]


def test_a_film_of_screenshots_clips_terminals_and_cards_is_not_asked_for_a_world_setting_or_premise():
    found = _run(story=NOTHING, beats=SCREENSHOTS, characters=[], lines=[])
    assert _world_findings(found) == [] and [f for f in found if f[0] == "fix"] == []
    assert {f[1] for f in found} == {"Beats"}  # what is left is the captures still to make, as before


def test_a_screenshot_film_is_not_told_its_speaker_has_no_actor_or_master_picture():
    jared = {"slug": "s-jared", "title": "Jared", "speaker": "jared", "presence": "on screen", "voice": "v1"}  # what the import makes of a speaker
    found = _run(story=NOTHING, beats=SCREENSHOTS, characters=[jared], lines=[{"speaker": "jared", "voice": "v1"}])
    assert [f for f in found if f[1] != "Beats"] == []  # (the screenshots and clips still to capture are named, as before)
    assert [f for f in _run(story=NOTHING, beats=SCREENSHOTS, characters=[{**jared, "voice": ""}], lines=[{"speaker": "jared", "voice": ""}]) if f[0] == "fix"] == [
        ("fix", "Voices", "Jared speaks 1 line but has no voice: nothing can be recorded")
    ]  # what a recording needs is still asked


def test_a_beat_the_ai_will_draw_brings_the_questions_back():
    drawn = {"slug": "b6", "number": "06", "picture": "A reef at night"}
    found = _run(story=NOTHING, beats=[*SCREENSHOTS, drawn])
    said = [t for _, _, t in found[:3]]
    assert "no World" in said[0] and "no Setting" in said[1] and "no Premise" in said[2]  # first, in the order they always came
    assert len(_world_findings(found)) == 3


def test_a_story_with_no_beats_is_asked_for_them_and_nothing_about_pictures():
    found = _run(story=NOTHING, beats=[], characters=[], lines=[])
    assert [t for _, _, t in found] == ["no beats yet: bring the Fountain in first"]


def test_a_named_world_that_is_not_there_matters_only_to_a_story_with_a_drawn_beat():
    gone = {**GOOD["story"], "world": "gone"}
    assert "not in this workspace" in _run(story=gone)[0][2]
    assert [f for f in _run(story=gone, beats=SCREENSHOTS, characters=[], lines=[]) if f[1] == "Story"] == []


def test_the_question_of_what_is_drawn_is_the_one_the_rest_of_the_check_asks():
    """`ready.is_drawn` is the single rule: the picture-only findings (the cast of a beat, the scenes' set dressing) and the import's gaps use it."""
    assert [b["number"] for b in SCREENSHOTS if ready.is_drawn(b)] == []
    assert ready.is_drawn({"number": "09", "picture": "A reef"})
    assert ready.is_drawn({"number": "09"})  # no words at all: the AI is left to draw it from the lines
    assert not ready.is_drawn({"number": "09", "fountain": "[[Terminal: ls | +1s]]"})  # a Terminal note in the beat's own text
    assert cards.is_plain(SCREENSHOTS[3])


# ── the import ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
SHOTS = """Title: Screens Only
Credit: Written by
Author: A Writer

# 01 Opening

INT. LAB - DAY

[[Pic: The lab.]]
[[Screen: login-page | 6s | cut | The sign-in page.]]

NARRATOR
First line.

[[Pic: A video.]]
[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]

NARRATOR
Second line.

[[Pic: A terminal full of text.]]

NARRATOR
Third line.

[[Terminal: pump status | +1s | save: pump-status]]
"""

MIXED = SHOTS + """
[[Pic: A reef at night, a ship breaking up.]]

NARRATOR
Fourth line, with nothing but a picture to draw.
"""


def test_an_import_of_a_film_with_nothing_to_draw_does_not_say_the_story_lacks_a_world_or_premise(casting):  # noqa: F811
    fake, ctx = casting(SHOTS)
    done = run(ctx)
    assert done["result"]["story_gaps"] == []
    assert "The story still lacks" not in done["log"] and "World" not in done["log"]
    assert len(_made(fake)["beats"]) == 3


def test_an_import_of_a_film_with_a_beat_to_draw_still_names_what_the_pictures_read(casting):  # noqa: F811
    fake, ctx = casting(MIXED)
    done = run(ctx)
    gaps = done["result"]["story_gaps"]
    assert any(g.startswith("no World") for g in gaps) and any(g.startswith("no Premise") for g in gaps)
    assert "The story still lacks:" in done["log"]


def test_a_preview_of_one_chapter_judges_the_whole_script_as_a_full_import_does():
    """The gaps are about what the pictures of the story need, so a piece of the script cannot hide a beat the AI will draw."""
    from storyrender import fountain

    plan = fountain.cut(fountain.parse(MIXED, lines=True), text=MIXED)
    assert jobs._story_drawn(plan) is True
    only_screens = fountain.cut(fountain.parse(SHOTS, lines=True), text=SHOTS)
    assert jobs._story_drawn(only_screens) is False
    assert jobs._story_gaps({}, drawn=False) == []
    assert [g.split(":")[0] for g in jobs._story_gaps({}, drawn=True)] == ["no World", "no Setting", "no Premise"]
    assert jobs._story_gaps({"world": "w", "setting": "s", "premise": "p"}, drawn=True) == []


def test_the_readiness_job_of_a_story_with_no_world_and_only_screens_has_nothing_to_fix(monkeypatch, tmp_path):
    fake = Marvin()
    fake.records["story"][0]["dataJson"] = {}  # no world, no setting, no premise
    fake.records["beat"] = [{"id": "b1", "slug": "s-beat-01", "title": "B", "dataJson": {"story": "s", "number": "01", "screen": "login-page"}}]
    fake.records["voice"] = [{"id": "v1", "slug": "narrator", "title": "N", "dataJson": {"elevenlabs_voice_id": "abc"}}]
    fake.records["cast-member"][0]["dataJson"].update(presence="on screen", voice="narrator")
    monkeypatch.setattr(jobs.marvin_api, "query", fake.query)
    monkeypatch.setattr(jobs.marvin_api, "request", fake.request)
    done = jobs.check_ready({"job": "j", "args": {"story": "s"}}, Context(creds=("http://m", "tok"), work=tmp_path, name="check-ready-1"))
    note = fake.patched[0][1]["dataJson"]["readiness"]
    assert done["result"]["fix"] == 0, note
    assert not re.search(r"World|Setting|Premise|has no actor", note)


@pytest.mark.parametrize(
    "voice, blocked",
    [
        ({"dataJson": {}, "metadataJson": {"elevenlabs": {"voice_id": "abc"}}}, False),  # the id its engine keeps, in the metadata
        ({"dataJson": {"elevenlabs_voice_id": "abc"}}, False),  # a voice not moved yet
        ({"dataJson": {}, "metadataJson": {}}, True),  # no id anywhere
    ],
    ids=["id in metadata", "id still a field", "no id"],
)
def test_the_readiness_job_finds_a_voice_id_in_the_metadata(monkeypatch, tmp_path, voice, blocked):
    fake = Marvin()
    fake.records["beat"] = [{"id": "b1", "slug": "s-beat-01", "title": "B", "dataJson": {"story": "s", "number": "01", "screen": "login-page"}}]
    fake.records["voice"] = [{"id": "v1", "slug": "narrator", "title": "N", **voice}]
    fake.records["cast-member"][0]["dataJson"].update(presence="on screen", voice="narrator")
    monkeypatch.setattr(jobs.marvin_api, "query", fake.query)
    monkeypatch.setattr(jobs.marvin_api, "request", fake.request)
    jobs.check_ready({"job": "j", "args": {"story": "s"}}, Context(creds=("http://m", "tok"), work=tmp_path, name="check-ready-1"))
    note = fake.patched[0][1]["dataJson"]["readiness"]
    assert ("has no ElevenLabs id" in note) is blocked, note


def test_nothing_that_renders_or_captures_reads_a_world():
    """Only the readiness check, the import's gaps and the script's title page name a story's `world`: the pull, the build, the capture list, the clips and
    the render never do, so an empty one cannot stop a draft or a full render."""
    folder = Path(__file__).resolve().parents[1] / "storyrender"
    named = {p.name for p in folder.glob("*.py") if re.search(r"""["']world["']""", p.read_text(encoding="utf-8"))}
    assert named == {"jobs.py", "ready.py", "script.py"}

"""v248: a render is an entry. Each render the worker finishes is kept as a `render` entry beside the story's `video` (the story keeps the field, as
before): the file, how long, what quality, which version made it and which settings. A whole-story render makes the earlier render's entry
`superseded`; a look at some beats is its own entry (quality look) and never replaces the story's video; an entry that cannot be made never fails a
render that was made; a story with no render entries is unaffected.

The job files the entry itself (not a workflow: a workflow arrives switched off, and only the job has the settings, versions and subtitle file in hand).
The two manual workflows (use a render as the story's video, approve a render) and the type are checked against Marvin's own checkers when they can
be imported (run where Marvin is); CI has no Marvin and skips those."""

import json
import pytest

from marvin_worker.jobs import Context
from storyrender import jobs, renders
from tests.test_render_job import Marvin, _ctx, needs_ffmpeg
from tests.test_world_context import BLUEPRINTS, PACKAGE

OLD = ("s-old-render", {"story": "s", "video": "asset-old", "quality": "preview", "status": "approved"})


def _run(tmp_path, monkeypatch, args=None, **marvin_args):
    marvin = Marvin(tmp_path, monkeypatch, **marvin_args)
    (tmp_path / "work").mkdir()
    ctx = _ctx(tmp_path)
    done = jobs.render_video({"job": "render-1", "args": {"story": "s", **(args or {})}}, ctx)
    return marvin, ctx, done


# ── the job files the render ──────────────────────────────────────────────────
@needs_ffmpeg
def test_a_whole_story_render_is_kept_as_an_entry_with_what_made_it(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_VERSION", "v248")
    monkeypatch.setenv("WORKER_VERSION", "v248")
    marvin, ctx, done = _run(tmp_path, monkeypatch, old_video="asset-old")
    (made,) = marvin.created
    assert made["entryTypeId"] == "t-render" and made["slug"] == "render-1-render" and made["title"].endswith(": preview render")
    data = made["dataJson"]
    assert data["story"] == "s" and data["video"] == "asset-new" and data["subtitles"] == "asset-srt" and data["job"] == "render-1"
    assert data["quality"] == "preview" and data["status"] == "made" and data["shots"] == done["result"]["shots"] == 3
    assert data["seconds"] == done["result"]["seconds"] > 3 and data["made_at"].endswith("Z")
    assert data["package_version"] == "v248" and data["worker_version"] == "v248"
    assert data["settings"] == {"captions": True, "format": "short-9x16", "size": "360x640"}  # the demo project's own size
    assert done["result"]["render"] == "render-1-render" and any("kept this render as the entry render-1-render" in n for n in ctx.notes)
    assert ("s", {"video": "asset-new"}) in marvin.updated and ("/api/platform/assets/asset-old", "DELETE") in marvin.deleted  # the story is as it was


@needs_ffmpeg
def test_the_versions_are_left_out_when_the_worker_does_not_know_them(tmp_path, monkeypatch):
    monkeypatch.delenv("STUDIO_VERSION", raising=False)
    monkeypatch.setenv("WORKER_VERSION", "  ")
    marvin, _ctx_, _done = _run(tmp_path, monkeypatch)
    assert "package_version" not in marvin.created[0]["dataJson"] and "worker_version" not in marvin.created[0]["dataJson"]


@needs_ffmpeg
@pytest.mark.parametrize(("asked", "kept"), [({}, "preview"), ({"quality": "full"}, "full"), ({"quality": "draft"}, "draft")])
def test_the_entry_says_the_quality_it_was_made_at(tmp_path, monkeypatch, asked, kept):
    marvin, _ctx_, done = _run(tmp_path, monkeypatch, asked)
    assert marvin.created[0]["dataJson"]["quality"] == kept == done["result"]["quality"]


@needs_ffmpeg
def test_a_look_at_some_beats_is_its_own_entry_and_never_replaces_the_stories_video(tmp_path, monkeypatch):
    marvin, _ctx_, done = _run(tmp_path, monkeypatch, {"beats": "3", "quality": "full"}, old_video="asset-old", renders=[OLD])
    (made,) = marvin.created
    assert made["dataJson"]["quality"] == "look" and made["dataJson"]["settings"]["beats"] == "3" and made["title"].endswith(": look at beat 3")
    assert made["dataJson"]["video"] == "asset-new" and "subtitles" not in made["dataJson"]  # a look makes no subtitle file
    assert not any(slug == "s" for slug, _ in marvin.updated) and marvin.deleted == []  # the story's video is untouched
    assert marvin.renders["s-old-render"]["dataJson"]["status"] == "approved"  # and the render that is the story's video stays what it was
    assert done["result"]["render"] == "render-1-render" and done["result"]["quality"] == "draft"  # the job's own answer is as it was


@needs_ffmpeg
def test_a_whole_story_render_supersedes_the_render_it_replaced_and_nothing_else(tmp_path, monkeypatch):
    others = [
        ("s-a-look", {"story": "s", "video": "asset-look", "quality": "look", "status": "made"}),
        ("t-old-render", {"story": "t", "video": "asset-old", "quality": "preview", "status": "made"}),  # another story's, whatever its file
        ("s-earlier-render", {"story": "s", "video": "asset-earlier", "quality": "preview", "status": "superseded"}),
    ]
    marvin, ctx, _done = _run(tmp_path, monkeypatch, old_video="asset-old", renders=[OLD, *others])
    assert marvin.renders["s-old-render"]["dataJson"]["status"] == "superseded"  # it held the video this one replaced, approved or not
    assert [marvin.renders[s]["dataJson"]["status"] for s in ("s-a-look", "t-old-render", "s-earlier-render")] == ["made", "made", "superseded"]
    assert marvin.renders["render-1-render"]["dataJson"]["status"] == "made"
    assert any("marked the earlier render s-old-render superseded" in n for n in ctx.notes)


@needs_ffmpeg
def test_a_story_with_no_render_entries_is_unaffected_by_the_tidying(tmp_path, monkeypatch):
    marvin, _ctx_, done = _run(tmp_path, monkeypatch, old_video="asset-old")
    assert [slug for slug, _ in marvin.updated] == ["s", "s"]  # the story's video, then its subtitles: no entry was changed
    assert list(marvin.renders) == ["render-1-render"] and done["result"]["video"] == "asset-new"
    marvin2, _c, _d = _run(tmp_path / "again", monkeypatch)  # a story with no video yet has nothing to replace
    assert list(marvin2.renders) == ["render-1-render"]


# ── an entry that cannot be made never fails a render that was made ───────────
@needs_ffmpeg
@pytest.mark.parametrize("failure", [None, "marvin", "odd"])
def test_an_entry_that_cannot_be_made_does_not_fail_the_render(tmp_path, monkeypatch, failure):
    refuse = {"marvin": jobs.marvin_api.MarvinError("500 internal error\nwith a long page of detail"), "odd": KeyError("slug")}.get(failure)
    marvin, ctx, done = _run(tmp_path, monkeypatch, old_video="asset-old", refuse_entry=refuse, no_render_type=failure is None, renders=[OLD])
    assert done["result"]["video"] == "asset-new" and "render" not in done["result"]  # the render is made and the story has it
    assert ("s", {"video": "asset-new"}) in marvin.updated and marvin.created == []
    note = next(n for n in ctx.notes if "not kept as an entry" in n or "could not keep this render as an entry" in n)
    assert "Traceback" not in note and "\n" not in note and ("apply Screenplay Studio v248" in note if failure is None else "the video is on the story all the same" in note)
    assert marvin.renders["s-old-render"]["dataJson"]["status"] == "superseded"  # the story's video did change, so the earlier one is no longer it


@needs_ffmpeg
def test_a_supersede_that_fails_does_not_fail_the_render(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch, old_video="asset-old", renders=[OLD])
    real = marvin.update

    def refuse(creds, slug, changes):
        if slug == "s-old-render":
            raise jobs.marvin_api.MarvinError("503 busy")
        return real(creds, slug, changes)

    monkeypatch.setattr(jobs.marvin_api, "update_entry", refuse)
    (tmp_path / "work").mkdir()
    ctx = _ctx(tmp_path)
    done = jobs.render_video({"job": "render-1", "args": {"story": "s"}}, ctx)
    assert done["result"]["render"] == "render-1-render" and any("could not mark the earlier render superseded (503 busy)" in n for n in ctx.notes)


# ── the pieces, without a render ──────────────────────────────────────────────
@pytest.mark.parametrize(
    ("quality", "draft", "only", "kept"),
    [("preview", False, "", "preview"), ("full", False, "", "full"), ("draft", True, "", "draft"), ("full", True, "2-4", "look"), ("draft", True, "4a", "look")],
)
def test_quality_of(quality, draft, only, kept):
    assert renders.quality_of(quality, draft, only) == kept


def test_a_look_supersedes_nothing_even_when_it_is_given_a_replaced_video(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch, renders=[OLD])
    ctx = Context(creds=("http://m", "tok"), work=tmp_path, name="render-1")
    slug = renders.file_render(ctx, story="s", job="render-1", title="A story", asset="asset-new", subtitles=None, seconds=4.0, shots=2, quality="look", beats="3", settings={"beats": "3"}, replaced="asset-old")
    assert slug == "render-1-render" and marvin.renders["s-old-render"]["dataJson"]["status"] == "approved"


@pytest.mark.parametrize("quality", ["draft", "preview", "full", "look"])
def test_what_the_job_writes_passes_the_types_own_rules(tmp_path, monkeypatch, quality):
    """Through Marvin's own content check, run where Marvin is (CI skips it): an entry the type would refuse would never be kept."""
    schema = pytest.importorskip("marvin.schemas.platform.entry_type_schema")
    validator = pytest.importorskip("marvin.services.content_validator")
    monkeypatch.setenv("STUDIO_VERSION", "v248")
    monkeypatch.setenv("WORKER_VERSION", "v248")
    marvin = Marvin(tmp_path, monkeypatch)
    ctx = Context(creds=("http://m", "tok"), work=tmp_path, name="render-1")
    look = quality == "look"
    settings = {"captions": True, "format": "short-9x16", "size": "1080x1920", **({"beats": "3"} if look else {})}
    renders.file_render(ctx, story="s", job="render-1", title="A story", asset="0c11b0a1-0000-4000-8000-000000000001", subtitles=None if look else "0c11b0a1-0000-4000-8000-000000000002", seconds=12.4, shots=3, quality=quality, beats="3" if look else "", settings=settings, replaced=None)
    (made,) = marvin.created
    validator.validate_entry_content(schema.EntryTypeSchemaDefinition.model_validate(BLUEPRINTS["render"]["payload"]["schema_json"]), made["dataJson"])


# ── the package ───────────────────────────────────────────────────────────────
def _fields(slug="render") -> dict:
    return {f["key"]: f for f in BLUEPRINTS[slug]["payload"]["schema_json"]["fields"]}


def _flow(slug: str) -> dict:
    return BLUEPRINTS[slug]["payload"]["definition"]


def test_the_package_is_v248():
    assert int(json.loads(PACKAGE.read_text(encoding="utf-8"))["version"]) >= 248


def test_the_render_type_holds_what_a_render_is():
    b = BLUEPRINTS["render"]
    assert b["kind"] == "entry_type" and b["name"] == "Render" and b["requires"] == []
    assert b["payload"]["capabilities_json"] == {"offer_in_new": False}  # made by the worker, not by hand
    fields = _fields()
    assert list(fields) == ["story", "status", "quality", "notes", "video", "subtitles", "seconds", "shots", "made_at", "job", "package_version", "worker_version", "settings"]
    assert fields["story"]["ref"] == "story" and fields["story"]["required"] is True
    assert fields["job"]["ref"] == "job" and "required" not in fields["job"]
    assert fields["status"]["options"] == ["made", "approved", "superseded"] and fields["status"]["defaultValue"] == "made"
    assert fields["quality"]["options"] == ["draft", "preview", "full", "look"]
    assert fields["video"]["type"] == "asset" and fields["video"]["accept"] == "video/*" and fields["subtitles"]["type"] == "asset"
    assert fields["seconds"]["type"] == "number" and fields["shots"]["type"] == "number" and fields["made_at"]["type"] == "datetime"
    assert fields["settings"]["type"] == "json" and fields["notes"]["type"] == "textarea"
    for key in ("quality", "video", "subtitles", "seconds", "shots", "made_at", "job", "package_version", "worker_version", "settings"):
        assert fields[key].get("readOnly") is True, key  # what the worker wrote is not edited; the status and the notes are the person's
    assert "readOnly" not in fields["status"] and "readOnly" not in fields["notes"] and "readOnly" not in fields["story"]


def test_the_story_lists_its_renders_newest_first_and_the_history_has_a_collection_that_is_not_in_the_sidebar():
    (child,) = [c for c in BLUEPRINTS["story"]["payload"]["schema_json"]["children"] if c["entry_type"] == "render"]
    assert child == {"title": "Renders", "entry_type": "render", "field": "story", "sort": {"by": "created_at", "direction": "desc"}}
    c = BLUEPRINTS["screenplay-render-history"]
    assert c["kind"] == "collection" and c["requires"] == ["entry_type:render"] and c["payload"]["in_sidebar"] is False
    assert c["payload"]["smart_rules"] == {"entry_types": ["render"], "match": "all"}
    assert BLUEPRINTS["screenplay-renders"]["payload"]["smart_rules"]["entry_types"] == ["render-job"]  # the older one stays as it was


USE, APPROVE = "screenplay-use-render", "screenplay-approve-render"


def test_the_two_render_workflows_are_manual_need_the_type_and_arrive_switched_off():
    for slug in (USE, APPROVE):
        b = BLUEPRINTS[slug]
        assert b["kind"] == "workflow" and b["requires"] == ["entry_type:render"] and "enabled" not in json.dumps(b)
        assert "Arrives switched off" in b["description"], slug
        assert _flow(slug)["trigger"] == {"type": "manual", "inputs": [{"name": "render", "label": "Render", "type": "entry", "required": True}]}
    assert not [s for s in BLUEPRINTS if s.startswith("screenplay-file-render")]  # the job files the render: no workflow does it a second time


def _steps(slug):
    return {a.get("id") or a["op"] + str(i): a for i, a in enumerate(_flow(slug)["actions"])}


def test_use_this_render_refuses_a_look_and_a_missing_file_then_swaps_the_stories_video_and_supersedes_the_one_it_replaces():
    steps = _steps(USE)
    for id_, test in (("look", {"field": "entry.data.quality", "op": "eq", "value": "look"}), ("no_video", {"field": "entry.data.video", "op": "shorter_than", "value": 1})):
        assert steps[id_]["kind"] == "approval" and steps[id_]["when"] == [test] and "Approve to close this" in steps[id_]["message"]
    fine = [{"field": "entry.data.quality", "op": "neq", "value": "look"}, {"field": "entry.data.video", "op": "longer_than", "value": 0}]
    story = steps["story"]
    assert story["kind"] == "collect" and story["query"] == {"entries": "${entry.data.story}"} and story["fields"] == ["data.video"] and story["when"] == fine
    previous = steps["previous"]
    assert previous["kind"] == "collect" and previous["query"] == {"entry_type": "render", "data": {"story": "${entry.data.story}", "video": "${steps.story.output.rows.0.data.video}"}}
    demote = steps["demote"]
    assert demote["kind"] == "repeat" and demote["for_each"] == "${steps.previous.output.rows}" and demote["steps"][0]["data"] == {"status": "superseded"}
    assert demote["steps"][0]["when"] == {"field": "other.slug", "op": "neq", "value": "${entry.slug}"}
    swap = steps["swap"]
    assert swap["op"] == "set_data" and swap["entity_slug"] == "${entry.data.story}" and swap["data"] == {"video": "${entry.data.video}"} and swap["when"] == fine
    subtitles = steps["subtitles"]
    assert subtitles["entity_slug"] == "${entry.data.story}" and subtitles["data"] == {"subtitles": "${entry.data.subtitles}"}
    assert subtitles["when"] == [*fine, {"field": "entry.data.subtitles", "op": "longer_than", "value": 0}]  # a render with no subtitle file leaves the story's alone
    current = steps["current"]
    assert "entity_slug" not in current  # the render the run is on
    assert current["data"] == {"status": "made"} and current["when"] == [*fine, {"field": "entry.data.status", "op": "eq", "value": "superseded"}]
    order = list(steps)
    assert order.index("previous") < order.index("demote") < order.index("swap")  # it reads which render is current before it changes the story


def test_approve_this_render_sets_its_status_and_spends_nothing():
    steps = _steps(APPROVE)
    kinds = {a["kind"] for a in steps.values()}
    assert kinds <= {"approval", "entry"}  # no integration, agent or media step: no spend
    done = steps["approve"]
    assert done["op"] == "set_data" and done["data"] == {"status": "approved"} and done["when"] == [{"field": "entry.data.status", "op": "neq", "value": "superseded"}]
    assert steps["superseded"]["when"] == [{"field": "entry.data.status", "op": "eq", "value": "superseded"}] and "Approve to close this" in steps["superseded"]["message"]


def test_the_package_description_and_the_skill_say_renders_are_entries():
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    assert "renders" in package["description"]
    playbook = BLUEPRINTS["screenplay-studio"]["payload"]
    assert playbook["files"]["references/renders.md"].startswith("# Renders are entries (v248)") and "renders.md" in playbook["files"]["references/marvin.md"]
    assert "Renders are entries (v248" in playbook["files"]["references/recent.md"] and "references/renders.md" in playbook["skill_md"]


def test_the_render_type_and_workflows_pass_marvins_own_checks():
    schema = pytest.importorskip("marvin.schemas.platform.entry_type_schema")
    definition = pytest.importorskip("marvin.schemas.group.automation_definition")
    validation = pytest.importorskip("marvin.services.automation.validation")
    schema.EntryTypeSchemaDefinition.model_validate(BLUEPRINTS["render"]["payload"]["schema_json"])
    schema.EntryTypeSchemaDefinition.model_validate(BLUEPRINTS["story"]["payload"]["schema_json"])
    for slug in (USE, APPROVE):
        definition.AutomationDefinition.model_validate(_flow(slug))
        assert validation.structural_issues(_flow(slug)) == [], slug
        assert validation.validate_definition(_flow(slug)) == [], slug


def test_the_whole_package_is_one_manifest_marvin_accepts():
    packages = pytest.importorskip("marvin.services.blueprints.packages")
    manifest = packages.parse_manifest(PACKAGE.read_bytes())
    assert int(manifest.version) >= 248 and {b.slug for b in manifest.blueprints} >= {"render", USE, APPROVE, "screenplay-render-history"}


def _holds(when, context: dict) -> bool:
    matcher = pytest.importorskip("marvin.services.automation.matcher")
    return matcher.matches(when if isinstance(when, list) else [when], context)


def _render(quality="preview", status="made", video="asset-b", subtitles=""):
    return {"entry": {"slug": "r2", "title": "A story: preview render", "data": {"story": "s", "quality": quality, "status": status, "video": video, "subtitles": subtitles}}}


def test_through_marvins_matcher_a_look_is_refused_and_a_whole_render_is_swapped_in():
    steps = _steps(USE)
    assert _holds(steps["look"]["when"], _render("look")) and not _holds(steps["look"]["when"], _render("full"))
    assert _holds(steps["no_video"]["when"], _render(video="")) and not _holds(steps["no_video"]["when"], _render())
    for step in ("story", "previous", "demote", "swap"):
        assert _holds(steps[step]["when"], _render("draft")) and _holds(steps[step]["when"], _render("full"))
        assert not _holds(steps[step]["when"], _render("look")) and not _holds(steps[step]["when"], _render(video=""))
    assert _holds(steps["subtitles"]["when"], _render(subtitles="asset-s")) and not _holds(steps["subtitles"]["when"], _render())
    assert _holds(steps["current"]["when"], _render(status="superseded")) and not _holds(steps["current"]["when"], _render(status="approved"))


def test_through_marvins_matcher_it_finds_the_render_that_holds_the_current_video_and_supersedes_it_but_never_itself():
    matcher = pytest.importorskip("marvin.services.automation.matcher")
    steps = _steps(USE)
    context = {**_render(), "steps": {"story": {"output": {"rows": [{"slug": "s", "data": {"video": "asset-a"}}]}}}}
    assert matcher.interpolate(steps["previous"]["query"], context) == {"entry_type": "render", "data": {"story": "s", "video": "asset-a"}}
    assert matcher.interpolate(steps["story"]["query"], context) == {"entries": "s"}
    swap = matcher.interpolate(steps["swap"]["entity_slug"], context), matcher.interpolate(steps["swap"]["data"], context)
    assert swap == ("s", {"video": "asset-b"})
    demote = steps["demote"]["steps"][0]["when"]
    assert _holds(demote, {**context, "other": {"slug": "r1"}}) and not _holds(demote, {**context, "other": {"slug": "r2"}})
    nothing = {**_render(), "steps": {"story": {"output": {"rows": [{"slug": "s", "data": {"video": None}}]}}}}
    assert matcher.interpolate(steps["previous"]["query"], nothing)["data"]["video"] in (None, "")  # Marvin's query: an empty value matches nothing


def test_through_marvins_matcher_approving_leaves_a_superseded_render_alone():
    steps = _steps(APPROVE)
    assert _holds(steps["approve"]["when"], _render(status="made")) and _holds(steps["approve"]["when"], _render(status="approved"))
    assert not _holds(steps["approve"]["when"], _render(status="superseded")) and _holds(steps["superseded"]["when"], _render(status="superseded"))

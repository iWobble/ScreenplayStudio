"""The `render` kind: a story's approved stills and recorded lines made into a video, kept on the story as `video` (real ffmpeg, a placeholder project)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from marvin_worker.jobs import Context, JobError
from storyrender import demo, jobs

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")


class Marvin:
    """Stands in for Marvin: pull makes the demo project, uploads and writes are recorded."""

    def __init__(self, tmp_path, monkeypatch, beats=(), old_video=None, refuse_upload=False, renders=(), no_render_type=False, refuse_entry=None):
        self.beats = {slug: {"id": f"id-{slug}", "slug": slug, "dataJson": {"story": "s", "status": status}} for slug, status in beats}
        self.story = {"id": "e0", "slug": "s", "dataJson": {"video": old_video}}
        self.uploads, self.updated, self.deleted = [], [], []
        self.refuse = refuse_upload
        self.renders = {slug: {"id": f"id-{slug}", "slug": slug, "dataJson": dict(data)} for slug, data in renders}  # the story's render entries
        self.created = []  # render entries the job made, as Marvin took them
        self.no_render_type, self.refuse_entry = no_render_type, refuse_entry  # a workspace without the type; an exception the create raises
        self.assets, self.refuse_trash = [], set()  # the library newest first, and asset ids whose DELETE fails
        project = demo.make(tmp_path / "demo", size=(360, 640))

        self.pulled_with = []

        self.placeholders_asked = []

        def pull(story, out, creds=None, beats=None, placeholders=False):
            self.pulled_with.append(beats)
            self.placeholders_asked.append(placeholders)
            return {"manifest": str(project), "shots": 3, "lines": 3, "not_recorded": [], "placeholders": ["02"] if placeholders else []}

        monkeypatch.setattr(jobs.marvin_pull, "pull", pull)
        monkeypatch.setattr(jobs.marvin_api, "query", self.query)
        monkeypatch.setattr(jobs.marvin_api, "upload_asset", self.upload)
        monkeypatch.setattr(jobs.marvin_api, "update_entry", self.update)
        monkeypatch.setattr(jobs.marvin_api, "request", self.request)

    def query(self, creds, spec, limit=100):
        if spec.get("entry_type") == "render":  # the story's render entries, as Marvin's data filter finds them
            return [r for r in self.renders.values() if all(r["dataJson"].get(k) == v for k, v in (spec.get("data") or {}).items())]
        if "entries" in spec:
            return [self.story]
        return list(self.beats.values())

    def upload(self, creds, file, **kw):
        if self.refuse:
            raise jobs.marvin_api.MarvinError("413 too large")
        self.uploads.append((Path(file).name, Path(file).stat().st_size, kw))
        return {"id": "asset-srt" if kw["mime"] == "application/x-subrip" else "asset-new", "publicUrl": "https://assets.example/v.mp4"}

    def update(self, creds, slug, changes):
        self.updated.append((slug, changes))
        for held in (self.beats, self.renders):
            if slug in held:
                held[slug]["dataJson"].update(changes)
        return {}

    def request(self, creds, path, **kw):
        if path == "/api/platform/entry-types":
            return json.dumps([{"slug": "job", "id": "t-job"}, *([] if self.no_render_type else [{"slug": "render", "id": "t-render"}])]).encode()
        if path == "/api/platform/entries" and kw.get("method") == "POST":
            if self.refuse_entry:
                raise self.refuse_entry
            body = json.loads(kw["data"])
            row = {"id": f"id-{body['slug']}", "slug": body["slug"], "title": body["title"], "entryTypeId": body["entryTypeId"], "dataJson": body["dataJson"]}
            self.created.append(row)
            self.renders[row["slug"]] = row
            return json.dumps(row).encode()
        if kw.get("method") != "DELETE":  # a listing of the library (the looks at some beats)
            return json.dumps(self.assets).encode()
        if path.rsplit("/", 1)[-1] in self.refuse_trash:
            raise jobs.marvin_api.MarvinError("503 busy")
        self.deleted.append((path, kw.get("method")))
        return b"{}"


def _ctx(tmp_path):
    return Context(creds=("http://m", "tok"), work=tmp_path / "work", name="render-1")


@needs_ffmpeg
def test_it_renders_uploads_a_preview_copy_and_puts_it_on_the_story(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch, old_video="asset-old")
    (tmp_path / "work").mkdir()
    done = jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    (name, size, meta), = [u for u in marvin.uploads if u[2]["mime"] == "video/mp4"]  # the video (the captions go up as a file of their own)
    assert name == "render-1-preview.mp4" and meta["mime"] == "video/mp4" and meta["slug"] == "render-1-video" and meta["metadata"]["quality"] == "preview"
    assert ("s", {"video": "asset-new"}) in marvin.updated and ("/api/platform/assets/asset-old", "DELETE") in marvin.deleted  # the old copy goes to the Trash
    assert done["result"]["video"] == "asset-new" and done["result"]["quality"] == "preview" and done["result"]["seconds"] > 3


@needs_ffmpeg
def test_the_full_quality_file_is_kept_in_the_output_folder_when_one_is_set(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("STUDIO_OUT_DIR", str(out))
    Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    done = jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    kept = Path(done["result"]["kept"])
    assert kept == out / "s-render-1.mp4" and kept.is_file() and kept.stat().st_size > 0
    assert "Full-quality file" in done["log"]


@needs_ffmpeg
def test_a_full_quality_copy_that_cannot_be_kept_does_not_fail_the_render(tmp_path, monkeypatch):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the output folder should be")
    monkeypatch.setenv("STUDIO_OUT_DIR", str(blocker / "out"))
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    ctx = _ctx(tmp_path)
    done = jobs.render_video({"job": "render-1", "args": {"story": "s"}}, ctx)
    assert done["result"]["video"] == "asset-new" and done["result"]["kept"] == "" and marvin.uploads
    assert any("could not keep the full-quality file" in n for n in ctx.notes)


@needs_ffmpeg
def test_quality_full_uploads_the_full_file_and_says_so(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    done = jobs.render_video({"job": "render-1", "args": {"story": "s", "quality": "full"}}, _ctx(tmp_path))
    assert marvin.uploads[0][0] == "render-1.mp4" and done["result"]["quality"] == "full"


@needs_ffmpeg
def test_approve_beats_marks_every_unapproved_beat_first(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch, beats=[("s-beat-01", "made"), ("s-beat-02", "approved"), ("s-beat-03", "draft")])
    (tmp_path / "work").mkdir()
    ctx = _ctx(tmp_path)
    jobs.render_video({"job": "render-1", "args": {"story": "s", "approve_beats": "yes"}}, ctx)
    assert {s for s, c in marvin.updated if c == {"status": "approved"}} == {"s-beat-01", "s-beat-03"}  # the approved one is left alone
    assert all(b["dataJson"]["status"] == "approved" for b in marvin.beats.values()) and any("marked 2 beats approved" in n for n in ctx.notes)


@needs_ffmpeg
def test_beats_are_left_as_they_are_unless_asked(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch, beats=[("s-beat-01", "made")])
    (tmp_path / "work").mkdir()
    jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    assert marvin.beats["s-beat-01"]["dataJson"]["status"] == "made"


@needs_ffmpeg
def test_an_upload_marvin_refuses_says_where_the_full_file_is(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_OUT_DIR", str(tmp_path / "out"))
    Marvin(tmp_path, monkeypatch, refuse_upload=True)
    (tmp_path / "work").mkdir()
    with pytest.raises(JobError, match=r"would not take the upload.*s-render-1\.mp4"):
        jobs.render_video({"job": "render-1", "args": {"story": "s", "quality": "full"}}, _ctx(tmp_path))


def test_it_declares_its_contract():
    from marvin_worker.jobs import META

    meta = META["render"]
    assert meta["inputs"]["story"]["required"] and not meta["inputs"]["quality"]["required"] and "video/mp4" in meta["produces"] and "ffmpeg" in meta["needs"]


@needs_ffmpeg
def test_quality_draft_is_a_quick_look_a_labelled_copy_with_no_full_file_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_OUT_DIR", str(tmp_path / "out"))
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    done = jobs.render_video({"job": "render-1", "args": {"story": "s", "quality": "draft"}}, _ctx(tmp_path))
    (name, _size, meta), = [u for u in marvin.uploads if u[2]["mime"] == "video/mp4"]
    assert name == "render-1-preview.mp4" and meta["name"].endswith("(draft)") and meta["metadata"]["quality"] == "draft"
    assert done["result"]["quality"] == "draft" and done["result"]["kept"] == "" and not (tmp_path / "out").exists()
    assert ("s", {"video": "asset-new"}) in marvin.updated


@needs_ffmpeg
def test_a_look_at_some_beats_asks_the_pull_for_them_is_a_draft_and_leaves_the_stories_video_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_OUT_DIR", str(tmp_path / "out"))
    marvin = Marvin(tmp_path, monkeypatch, old_video="asset-old", beats=[("b1", "draft")])
    (tmp_path / "work").mkdir()
    done = jobs.render_video({"job": "render-1", "args": {"story": "s", "beats": "3", "quality": "full", "approve_beats": "yes"}}, _ctx(tmp_path))
    assert marvin.pulled_with == ["3"]
    (name, _size, meta), = [u for u in marvin.uploads if u[2]["mime"] == "video/mp4"]
    assert meta["name"].endswith("(draft of beat 3)") and meta["metadata"]["quality"] == "draft" and meta["metadata"]["beats"] == "3"
    assert not any(slug == "s" for slug, _ in marvin.updated)  # the story's video is not replaced
    assert marvin.deleted == [] and not (tmp_path / "out").exists()  # the old video stays, no full-quality file kept
    assert marvin.beats["b1"]["dataJson"]["status"] == "draft"  # and nothing was approved on the way
    assert done["result"]["beats"] == "3" and done["result"]["url"] and done["result"]["quality"] == "draft"


@needs_ffmpeg
def test_a_whole_story_render_keeps_its_captions_as_a_subtitle_file_and_a_beats_draft_does_not(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    kept = [kw for _name, _size, kw in marvin.uploads if kw["mime"] == "application/x-subrip"]
    assert len(kept) == 1 and kept[0]["metadata"] == {"kind": "subtitles", "story": "s"} and kept[0]["slug"] == "render-1-subtitles"
    assert any(slug == "s" and "subtitles" in changes for slug, changes in marvin.updated)
    marvin.uploads.clear()
    marvin.updated.clear()
    jobs.render_video({"job": "render-2", "args": {"story": "s", "beats": "1"}}, _ctx(tmp_path))
    assert not [u for u in marvin.uploads if u[2]["mime"] == "application/x-subrip"] and not any("subtitles" in c for _s, c in marvin.updated)


@needs_ffmpeg
def test_a_story_render_asks_for_every_beat(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    assert marvin.pulled_with == [None]


@needs_ffmpeg
def test_a_draft_gets_placeholder_cards_for_beats_with_no_still_and_says_so_but_a_full_render_does_not(tmp_path, monkeypatch):
    marvin = Marvin(tmp_path, monkeypatch)
    (tmp_path / "work").mkdir()
    ctx = _ctx(tmp_path)
    jobs.render_video({"job": "render-1", "args": {"story": "s", "quality": "draft"}}, ctx)
    assert marvin.placeholders_asked == [True] and any("no still yet for beat 02" in n for n in ctx.notes)
    jobs.render_video({"job": "render-2", "args": {"story": "s"}}, _ctx(tmp_path))
    assert marvin.placeholders_asked == [True, False]  # a real render still insists on its pictures


@pytest.mark.parametrize("size,expected", [("1920x1080", "1280,720"), ("1080x1920", "720,1280"), ("1080x1080", "720,720"), ("1080x1350", "720,900")])
def test_the_copy_for_marvin_keeps_the_films_own_shape(tmp_path, size, expected):
    """It was a fixed 720:1280, which squashed a wide film into a vertical frame."""
    out = tmp_path / "p.png"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:d=0.2", "-vf", jobs.PREVIEW_SCALE, "-frames:v", "1", str(out)], check=True)
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == expected


@needs_ffmpeg
def test_a_full_render_with_several_beats_that_have_no_still_names_them_all_in_plain_words_and_shows_no_traceback(tmp_path, monkeypatch):
    Marvin(tmp_path, monkeypatch)
    (tmp_path / "gaps.json").write_text(json.dumps({"shots": [{"id": f"b0{n}", "hold": 4} for n in range(1, 6)] + [{"id": "b06a", "hold": 4}]}))
    monkeypatch.setattr(jobs.marvin_pull, "pull", lambda *a, **k: {"manifest": str(tmp_path / "gaps.json"), "shots": 6, "lines": 0, "not_recorded": [], "placeholders": []})
    with pytest.raises(JobError) as raised:
        jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    said = str(raised.value)
    assert said.startswith("A full render needs a picture on every beat, and 6 beats have none yet: 01, 02, 03, 04, 05, 06a.")
    assert "render a draft" in said and "capture list" in said and "Traceback" not in said and "ManifestError" not in said and "b01" not in said
    (tmp_path / "gaps.json").write_text(json.dumps({"shots": [{"id": f"b{n:02d}", "hold": 4} for n in range(1, 10)]}))
    with pytest.raises(JobError) as many:
        jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    assert "9 beats have none yet: 01, 02, 03, 04, 05, 06 and 3 more." in str(many.value)
    (tmp_path / "gaps.json").write_text(json.dumps({"shots": [{"id": "b04", "hold": 4}]}))
    with pytest.raises(JobError, match="1 beat has none yet: 04. Make it "):
        jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))


@needs_ffmpeg
def test_a_problem_a_person_can_fix_in_the_pull_or_the_manifest_is_the_jobs_message_not_a_traceback(tmp_path, monkeypatch):
    Marvin(tmp_path, monkeypatch)

    def refuse(*a, **k):
        raise jobs.marvin_pull.PullError("“s” has no recorded lines yet: record some with the screenplay-record-lines workflow")

    monkeypatch.setattr(jobs.marvin_pull, "pull", refuse)
    with pytest.raises(JobError, match="has no recorded lines yet"):
        jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))
    (tmp_path / "bad.json").write_text(json.dumps({"shots": [{"id": "b01", "still": "missing.png", "hold": 4}]}))
    monkeypatch.setattr(jobs.marvin_pull, "pull", lambda *a, **k: {"manifest": str(tmp_path / "bad.json"), "shots": 1, "lines": 0, "not_recorded": [], "placeholders": []})
    with pytest.raises(JobError, match="no such file missing.png"):  # any other manifest mistake is said the same way
        jobs.render_video({"job": "render-1", "args": {"story": "s"}}, _ctx(tmp_path))

"""Cut-ins (v245) and the records: an import ticks Cut in only on the beats it makes from a Screen note with seconds or a Clip note with `end:` (never the
first beat of the film or of a chapter, which have nothing to cut over); a beat that exists is never changed by an import or a refresh; the exported script
is the same with the box ticked or not; and one job moves a story brought in before over, or back."""

import json
from pathlib import Path

from marvin_worker.jobs import Context
from storyrender import cut_ins, jobs, script, video_notes
from tests.test_beat_notes import _made
from tests.test_fountain import casting, run  # noqa: F401  (the fake workspace and the import runner)
from tests.test_fountain_transitions import _patched, _settle

PACKAGE = Path(__file__).parents[2] / "docs" / "screenplay-studio.marvin-package.json"

TEXT = """Title: Cut-ins Test
Credit: Written by
Author: A Writer

# 01 Opening

INT. LAB - DAY

[[Pic: The lab.]]
[[Screen: opening-screen | 6s | cut | The first screen of the film.]]

NARRATOR
First line.

[[Pic: A terminal.]]
[[Screen: login-page | 12s | fade | The sign-in page.]]

NARRATOR
Second line.

[[Pic: A table.]]
[[Screen: no-seconds | fade | A screen that says no seconds.]]

NARRATOR
Third line.

[[Pic: A video.]]
[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]

NARRATOR
Fourth line.

[[Pic: A video of unknown length.]]
[[Clip: untrimmed | cut | The whole recording.]]

NARRATOR
Fifth line.

# 02 Second chapter

INT. LAB - NIGHT

[[Pic: The lab again.]]
[[Screen: first-of-chapter | 8s | cut | The first beat of a chapter.]]

NARRATOR
Sixth line.

[[Pic: Another.]]
[[Screen: later | 5s | cut | Later in the chapter.]]

NARRATOR
Seventh line.
"""


def _beats(fake) -> dict[str, dict]:
    return {b["dataJson"]["number"]: b["dataJson"] for b in _made(fake)["beats"]}


def test_an_import_ticks_cut_in_on_the_screens_and_clips_it_makes_that_give_their_seconds_and_have_something_before_them(casting):  # noqa: F811
    fake, ctx = casting(TEXT)
    run(ctx)
    made = {(b.get("screen") or b.get("clip_name")): b.get("cut_in") for b in _beats(fake).values() if b.get("screen") or b.get("clip_name")}
    assert made == {
        "opening-screen": None,  # the first beat of the film: nothing to cut over
        "login-page": True,
        "no-seconds": None,  # says no seconds
        "demo-run": True,  # a clip that gives its part of the video
        "untrimmed": None,  # a clip that gives none: a beat that lasts as long as the clip, as before
        "first-of-chapter": None,  # the first beat of a chapter
        "later": True,
    }


def test_an_import_or_a_refresh_never_changes_a_beat_that_exists(casting):  # noqa: F811
    fake, ctx = casting(TEXT)
    run(ctx)
    _settle(fake)
    for slug, rec in fake.records.items():  # a story brought in before v245: no beat holds the box
        rec["dataJson"].pop("cut_in", None)
        if rec["dataJson"].get("screen") == "login-page":
            rec["dataJson"].pop("hold_seconds")  # and one that has something for the import to fill in again
    for args in ({}, {"mode": "refresh"}):
        run(ctx, **args)
        patched = _patched(fake)
        assert any(body.get("hold_seconds") == 12.0 for body in patched.values()), args  # the import did work on the beat that is there
        assert all("cut_in" not in body for body in patched.values()), args
        assert not any("cut_in" in m["dataJson"] for m in fake.made)
        fake.patched.clear()


def test_the_exported_script_is_the_same_with_the_box_ticked_or_not(casting):  # noqa: F811
    fake, ctx = casting(TEXT)
    run(ctx)
    ticked = script.fountain_complete(_made(fake))
    assert sum(1 for rec in fake.made if rec["dataJson"].get("cut_in")) == 3
    for rec in fake.made:
        rec["dataJson"].pop("cut_in", None)
    assert script.fountain_complete(_made(fake)) == ticked
    assert "[[Screen: login-page | 12s | fade | The sign-in page.]]" in ticked and "[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]" in ticked


def test_what_makes_a_note_ask_to_cut_in():
    asks = lambda body: cut_ins.asks_for_it(video_notes.note_of(body))  # noqa: E731
    assert asks("Screen: a | 12s") and asks("Screen: a | 0.5s | fade") and asks("Clip: v | end: 9s") and asks("Clip: v | start: 2s | end: 9s")
    assert not asks("Screen: a") and not asks("Screen: a | fade | words") and not asks("Clip: v") and not asks("Clip: v | start: 3s")


def _beat(n: str, **more) -> dict:
    return {"slug": f"s-beat-{n}", "title": f"Beat {n}", "number": n, "story": "s", **more}


def test_the_move_ticks_screens_and_clips_that_say_their_seconds_and_nothing_else():
    beats = [
        _beat("01", chapter="c1", screen="first", hold_seconds=6),  # first of the film
        _beat("02", chapter="c1", picture="a tree"),  # not a screen
        _beat("03", chapter="c1", screen="login", hold_seconds=12, transition="fade"),
        _beat("04", chapter="c1", screen="no-seconds"),
        _beat("05", chapter="c1", clip_name="demo", clip_end=30),
        _beat("06", chapter="c1", clip_name="whole", clip_seconds=14.5),  # its length, once the file is attached
        _beat("07", chapter="c1", clip_name="untrimmed"),
        _beat("08", chapter="c1", screen="said-no", hold_seconds=5, cut_in=False),
        _beat("09", chapter="c1", screen="already", hold_seconds=5, cut_in=True),
        _beat("10", chapter="c2", screen="chapter-two", hold_seconds=5),
        _beat("11", chapter="c2", screen="later", hold_seconds=5),
    ]
    changes, said = cut_ins.moves(beats)
    assert [b["number"] for b, _ in changes] == ["03", "05", "06", "11"]
    assert all(data["cut_in"] is True for _, data in changes)
    assert all("slug" not in data and "title" not in data for _, data in changes)  # (what is written is the record's data)
    text = "\n".join(said)
    for expected in ("beat 01 (first): left as a beat of its own (nothing comes before it", "beat 04 (no-seconds): left as a beat of its own (it says no seconds", "beat 07 (untrimmed)", "beat 08 (said-no): left as it is (Cut in is switched off", "beat 09 (already): already cuts in", "beat 10 (chapter-two): left as a beat of its own (nothing comes", "beat 11 (later): now cuts in, up for 5 s"):
        assert expected in text, expected
    assert "beat 02" not in text  # a beat that is not a screen is not mentioned


def test_the_undo_takes_the_tick_off_every_beat_that_has_it_and_the_move_can_be_made_again():
    beats = [_beat("01", picture="first"), _beat("02", screen="b", hold_seconds=4, cut_in=True), _beat("03", picture="x", cut_in="yes"), _beat("04", screen="c", hold_seconds=5, cut_in=False)]
    changes, said = cut_ins.moves(beats, undo=True)
    assert [b["number"] for b, _ in changes] == ["02", "03"] and all("cut_in" not in data for _, data in changes)
    assert len(said) == 2 and all("a beat of its own again" in line for line in said)
    undone = [{**beats[0]}, {k: v for k, v in beats[1].items() if k != "cut_in"}]
    again, _ = cut_ins.moves(undone)
    assert [b["number"] for b, _ in again] == ["02"]  # a beat whose box was cleared is ticked again by the next make


class _Workspace:
    """The beats of a story and what the job patches."""

    def __init__(self, beats):
        self.rows = [{"id": f"id-{b['slug']}", "slug": b["slug"], "title": b["title"], "dataJson": {k: v for k, v in b.items() if k not in ("slug", "title")}} for b in beats]
        self.patched: list[tuple[str, dict]] = []

    def query(self, creds, spec, limit=100):
        return [{"id": "e0", "slug": "s", "title": "Story", "dataJson": {}}] if "entries" in spec else []

    def request(self, creds, path, **kw):
        if path.endswith("/api/platform/entries/query"):
            body = json.loads(kw["data"])
            return json.dumps({"entries": self.rows if body["spec"]["entry_type"] == "beat" and body.get("offset", 0) == 0 else []}).encode()
        self.patched.append((path, json.loads(kw["data"])))
        return b"{}"


def _run(monkeypatch, tmp_path, beats, **args):
    from marvin_worker import marvin_api

    ws = _Workspace(beats)
    monkeypatch.setattr(marvin_api, "query", ws.query)
    monkeypatch.setattr(marvin_api, "request", ws.request)
    done = jobs.cut_in_screens({"job": "j", "args": {"story": "s", **args}}, Context(creds=("http://m", "tok"), work=tmp_path, name="cut-in-screens-1"))
    return ws, done


def test_the_job_ticks_what_it_can_says_what_it_did_and_writes_nothing_on_a_dry_run(monkeypatch, tmp_path):
    beats = [_beat("01", picture="x"), _beat("02", screen="login", hold_seconds=12), _beat("03", screen="again", hold_seconds=4, cut_in=False)]
    ws, done = _run(monkeypatch, tmp_path, beats, dry_run="yes")
    assert ws.patched == [] and done["result"] == {"story": "s", "changed": ["02"], "undo": False, "dry_run": True}
    ws, done = _run(monkeypatch, tmp_path, beats)
    assert [(path, body["dataJson"].get("cut_in"), body["dataJson"]["screen"]) for path, body in ws.patched] == [("/api/platform/entries/id-s-beat-02", True, "login")]
    assert ws.patched[0][1]["dataJson"]["hold_seconds"] == 12 and ws.patched[0][1]["slug"] == "s-beat-02"  # nothing else of the beat is touched
    assert done["log"].startswith("Made 1 beat cut in over the narration: 02.") and "beat 03 (again): left as it is" in done["log"]
    back, done = _run(monkeypatch, tmp_path, [_beat("01", picture="x"), _beat("02", screen="login", hold_seconds=12, cut_in=True)], undo="yes")
    assert [("cut_in" in body["dataJson"], body["dataJson"]["screen"]) for _, body in back.patched] == [(False, "login")]
    assert done["log"].startswith("Put 1 cut-in back as beats of their own: 02.")


def test_the_job_is_a_workflow_that_arrives_off_and_the_field_and_the_view_say_the_same_thing():
    blueprints = {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}
    own = next(f for f in blueprints["beat"]["payload"]["schema_json"]["fields"] if f["key"] == "cut_in")
    assert (own["type"], own["group"], own["label"]) == ("boolean", "Timing", "Cut in over the narration") and "defaultValue" not in own  # empty is off
    added = blueprints["beat-cut-in-field"]
    assert added["kind"] == "entry_fields" and added["payload"] == {"entry_type": "beat", "fields": [own]}
    assert list(blueprints).index("beat-cut-in-field") > list(blueprints).index("beat")
    spine = blueprints["story-timeline"]["payload"]["spine"]
    assert spine["cut_in"] == {"field": "cut_in", "transition": "transition", "transition_seconds": "transition_seconds"}  # the object form Marvin's Timeline reads
    keys = {f["key"] for f in blueprints["beat"]["payload"]["schema_json"]["fields"]}
    assert {spine["cut_in"][k] for k in ("field", "transition", "transition_seconds")} <= keys and spine["seconds"]["hold"] == "hold_seconds"  # the picture's seconds are the hold
    from marvin_worker.jobs import check_args

    for slug, args in (("screenplay-cut-in-screens", {"story": "${entry.slug}"}), ("screenplay-cut-in-screens-undo", {"story": "${entry.slug}", "undo": "yes"})):
        flow = blueprints[slug]["payload"]["definition"]
        made = flow["actions"][0]
        assert flow["trigger"]["type"] == "manual" and [i["name"] for i in flow["trigger"]["inputs"]] == ["story"]
        assert made["entry_type"] == "job" and made["data"] == {"kind": "cut-in-screens", "args": args, "status": "queued"}
        assert "switched off" in blueprints[slug]["description"]
        check_args("cut-in-screens", {k: "x" for k in args})  # the arguments the workflow sends are the job kind's
    assert blueprints["screenplay-cut-in-screens"]["name"] == "Screenplay: make this story's screens cut-ins"
    compose = (Path(__file__).parents[2] / "docker" / "compose.yml").read_text()
    assert "cut-in-screens" in compose.split("WORKER_KINDS:")[1].split("\n")[0]  # the runner offers it
    assert int(json.loads(PACKAGE.read_text(encoding="utf-8"))["version"]) >= 248

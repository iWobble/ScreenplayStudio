"""The capture list (v241): every screenshot and clip a story needs, written to the story, and the files that are there linked to their beats."""

import json
import urllib.parse

from marvin_worker.jobs import Context
from storyrender import capture, jobs

STORY = {"id": "e0", "slug": "s", "title": "Typed Notes", "dataJson": {}}


def _beat(n: str, **more) -> dict:
    return {"id": f"b{n}", "slug": f"s-beat-{n}", "title": f"Beat {n}", "dataJson": {"story": "s", "number": n, **more}}


def _line(n: str, i: int, seconds: float | None) -> dict:
    return {"id": f"l{n}{i}", "slug": f"s-line-{n}-{i}", "title": "L", "dataJson": {"story": "s", "beat": f"s-beat-{n}", "speaker": "narrator", "text": "Words.", "order": i, **({"duration_seconds": seconds} if seconds else {})}}


class Marvin:
    """The workspace of the job: entries by type, and an asset library searched by name."""

    def __init__(self, beats, lines=(), assets=()):
        self.records = {"story": [STORY], "beat": list(beats), "speech-line": list(lines)}
        self.assets = list(assets)
        self.patched: list[tuple[str, dict]] = []

    def query(self, creds, spec, limit=100):
        return self.records["story"] if "entries" in spec else []

    def request(self, creds, path, **kw):
        if path.endswith("/api/platform/entries/query"):
            body = json.loads(kw["data"])
            rows = self.records.get(body["spec"]["entry_type"], [])
            return json.dumps({"entries": rows if body.get("offset", 0) == 0 else []}).encode()
        if "/api/platform/assets?q=" in path:
            ref = urllib.parse.unquote(path.split("q=", 1)[1])
            return json.dumps([a for a in self.assets if ref in (a["slug"], a["name"]) or ref in a["name"]]).encode()
        self.patched.append((path, json.loads(kw["data"])))
        return b"{}"


def _run(monkeypatch, tmp_path, fake, **args):
    monkeypatch.setattr(jobs.marvin_api, "query", fake.query)
    monkeypatch.setattr(jobs.marvin_api, "request", fake.request)
    return jobs.capture_list({"job": "j", "args": {"story": "s", **args}}, Context(creds=("http://m", "tok"), work=tmp_path, name="capture-list-1"))


def _note(fake) -> str:
    return next(body["dataJson"]["capture_list"] for path, body in fake.patched if path.endswith("/e0"))


SCREEN = dict(screen="login-page", capture="The sign-in page, with the logo.", hold_seconds=6, transition="fade")
CLIP = dict(clip_name="demo-run", capture="The pods coming up.", clip_start=3, clip_end=30, transition="cut")


def test_the_list_names_every_screen_and_clip_with_its_name_words_and_whether_it_is_there(monkeypatch, tmp_path):
    fake = Marvin([_beat("01", **SCREEN), _beat("02", picture="Drawn."), _beat("03", **CLIP, clip="asset-9"), _beat("04", screen="settings", capture="Settings.", still="asset-8")])
    done = _run(monkeypatch, tmp_path, fake, link="no")
    note = _note(fake)
    assert done["result"] == {"story": "s", "needed": 1, "have": 2, "linked": 0, "ambiguous": []}
    assert "| 01 | `login-page.png` | screenshot |" in note and "The sign-in page, with the logo." in note and "| 6 | fade |" in note and "needed" in note
    assert "| 03 | `demo-run.webm` | clip |" in note and "27" in note  # a clip's length is its trim
    assert "settings.png" in note and "02" not in [ln.split("|")[1].strip() for ln in note.split("\n") if ln.startswith("| 0")]  # a drawn beat is not listed
    assert note.count("have it") == 2 and note.count("needed") >= 1


def test_a_story_with_nothing_to_capture_says_so(monkeypatch, tmp_path):
    fake = Marvin([_beat("01", picture="Drawn.")])
    done = _run(monkeypatch, tmp_path, fake)
    assert done["result"]["needed"] == 0 and "Nothing to capture" in _note(fake)


def test_a_name_used_by_two_beats_is_listed_once_with_both_beats(monkeypatch, tmp_path):
    fake = Marvin([_beat("01", **SCREEN), _beat("05", **{**SCREEN, "capture": "The same page, again."})])
    done = _run(monkeypatch, tmp_path, fake, link="no")
    note = _note(fake)
    assert note.count("login-page.png") == 1 and "| 01, 05 |" in note and done["result"]["needed"] == 1


def test_where_a_screen_falls_on_the_film_is_known_when_the_lines_are_recorded_and_blank_when_not():
    beats = [_beat("01", picture="x")["dataJson"], _beat("02", **SCREEN)["dataJson"], _beat("03", **CLIP)["dataJson"]]
    for b in beats:
        b["slug"] = f"s-beat-{b['number']}"
    lines = {"s-beat-01": [_line("01", 1, 4.0)["dataJson"]], "s-beat-02": [], "s-beat-03": [_line("03", 1, None)["dataJson"]]}
    at = capture.positions(beats, lines, {})
    assert round(at["02"], 2) == round(0.3 + 4.0 + 0.35, 2) and "03" in at  # beat 3 starts where beat 2's hold ends: 6 s after beat 2 starts
    assert round(at["03"] - at["02"], 2) == 6.0
    lines["s-beat-01"] = [_line("01", 1, None)["dataJson"]]  # not recorded: nobody knows where anything falls
    assert capture.positions(beats, lines, {}) == {"01": 0.0}  # beat 1 starts at 0 and nothing after it can be placed
    assert capture.seconds_text(None) == "" and capture.seconds_text(75.4) == "1:15"


def test_a_beat_takes_the_one_asset_of_its_name_and_two_of_that_name_are_reported(monkeypatch, tmp_path):
    assets = [
        {"id": "a1", "slug": "s-login-page", "name": "s-login-page", "mimeType": "image/png"},
        {"id": "a2", "slug": "demo-run", "name": "demo-run", "mimeType": "video/webm"},
        {"id": "a3", "slug": "demo-run-2", "name": "demo-run", "mimeType": "video/webm"},  # two of that name: never guessed
        {"id": "a4", "slug": "settings", "name": "settings", "mimeType": "image/png"},
        {"id": "a5", "slug": "s-settings", "name": "s-settings", "mimeType": "image/png"},
    ]
    fake = Marvin([_beat("01", **SCREEN), _beat("02", **CLIP), _beat("03", screen="settings", capture="x")], assets=assets)
    done = _run(monkeypatch, tmp_path, fake)
    beats = {path.rsplit("/", 1)[1]: body["dataJson"] for path, body in fake.patched if "/b" in path}
    assert beats["b01"]["still"] == "a1"  # <story>-<name>
    assert beats["b03"]["still"] == "a5" and beats["b03"]["screen"] == "settings"  # <story>-<name> wins over the bare name
    assert "b02" not in beats  # two assets called demo-run
    assert done["result"]["linked"] == 2 and done["result"]["ambiguous"] == ["demo-run"]
    assert "have it" in _note(fake) and "more than one asset is called demo-run" in done["log"]
    dry = Marvin([_beat("01", **SCREEN)], assets=assets)
    _run(monkeypatch, tmp_path, dry, dry_run="yes")
    assert not [p for p, _ in dry.patched if "/b" in p]  # a dry run links nothing


def test_the_list_says_how_far_each_beat_falls_from_its_planned_start(monkeypatch, tmp_path):
    fake = Marvin([_beat("01", planned_start=0), _beat("02", **SCREEN, planned_start=3)], [_line("01", 1, 4.0), _line("02", 1, 2.0)])
    _run(monkeypatch, tmp_path, fake, link="no")
    note = _note(fake)
    assert "beat 01 is planned at 0:00 and falls at 0:00: on time" in note and "beat 02 is planned at 0:03 and falls at 0:05: 2 s late" in note
    assert "| 02 | `login-page.png` | screenshot | 0:05 |" in note  # and where its screen falls


# --- Terminal notes, and a planned start the film never reaches (the replay of a training film) -----------------------------------------------

PUMP = "INT. LAB - DAY\n\nNARRATOR\nCheck the pump.\n\n[[Terminal: pump status | +1s | save: pump-status | expect: the word READY on the first line]]\n"
GAUGE = "NARRATOR\nNow the gauge.\n\n[[Clear: +0s]]\n[[Terminal: gauge read \\| head -1 | +2s | mutates | save: gauge-read | expect: a number from 1 to 5]]\n\n[[Terminal: valve list | save: valve-list]]\n"


def test_a_terminal_note_is_a_row_with_its_command_what_it_should_show_the_name_to_save_as_and_whether_it_changes_anything(monkeypatch, tmp_path):
    assets = [{"id": "a9", "slug": "pump-status", "name": "pump-status", "mimeType": "image/png"}]  # (nothing is linked to a console output by name)
    fake = Marvin([_beat("01", fountain=PUMP), _beat("02", fountain=GAUGE), _beat("03", **SCREEN)], assets=assets)
    done = _run(monkeypatch, tmp_path, fake)
    note = _note(fake)
    assert "| 01 | `pump-status.txt` | console output |" in note and "Run “pump status”. It should show: the word READY on the first line." in note
    assert "| 02 | `gauge-read.txt` | console output |" in note and "Run “gauge read | head -1”." in note.replace("\\|", "|")  # a bar in the command is escaped in the table
    assert "It changes something (mutates)" in note and note.count("mutates") == 2  # the one that changes something says so, and the others do not
    assert "| 02 | `valve-list.txt` | console output |" in note and "login-page.png" in note  # the screen is still listed
    assert "4 to capture, 0 already there (1 screenshot, 0 clips, 3 console outputs in all)." in note
    assert done["result"] == {"story": "s", "needed": 4, "have": 0, "linked": 0, "ambiguous": []}  # the image called pump-status was not put into the terminal beat
    assert not [p for p, body in fake.patched if p.endswith("/b01")]


def test_a_terminal_row_is_there_when_its_beat_has_a_picture_and_a_name_used_twice_is_one_row():
    beats = [{**_beat("01", fountain=PUMP, still="asset-1")["dataJson"], "slug": "s-beat-01"}, {**_beat("02", fountain=PUMP)["dataJson"], "slug": "s-beat-02"}]
    (row,) = capture.rows(beats, {}, {})
    assert row["kind"] == "terminal" and row["name"] == "pump-status" and row["beats"] == ["01", "02"] and row["have"] is False  # one of the two has no picture yet
    (row,) = capture.rows(beats[:1], {}, {})
    assert row["have"] is True


def test_a_terminal_note_held_only_by_a_line_is_found_and_none_is_listed_twice(monkeypatch, tmp_path):
    line = _line("01", 1, 3.0)
    line["dataJson"]["fountain"] = "NARRATOR\nCheck the pump.\n\n[[Terminal: pump status | save: pump-status]]\n"  # a beat made before beats kept their own text
    fake = Marvin([_beat("01")], [line])
    _run(monkeypatch, tmp_path, fake, link="no")
    assert _note(fake).count("`pump-status.txt`") == 1
    both = Marvin([_beat("01", fountain=line["dataJson"]["fountain"])], [line])
    _run(monkeypatch, tmp_path, both, link="no")
    assert _note(both).count("Run “pump status”") == 1  # the beat's text holds the line's, and the note is there once


def test_a_terminal_note_with_no_save_name_is_listed_without_one():
    (row,) = capture.rows([{**_beat("01", fountain="[[Terminal: pump status]]\n")["dataJson"], "slug": "s-beat-01"}], {}, {})
    assert row["name"] == "" and "(no name given)" in capture.markdown([row], "T")


def test_a_planned_start_past_the_end_of_the_film_is_said_to_be_out_of_reach_not_counted_in_seconds():
    beats = [{**_beat("01", planned_start=600)["dataJson"], "slug": "s-beat-01"}, {**_beat("02", planned_start=0)["dataJson"], "slug": "s-beat-02"}]
    lines = {"s-beat-01": [_line("01", 1, 4.0)["dataJson"]], "s-beat-02": [_line("02", 1, 2.0)["dataJson"]]}
    said = capture.planned_report(beats, lines, {})
    assert said[0].startswith("beat 01 is planned at 10:00, but the film ends at 0:") and said[0].endswith("so that start cannot be reached") and "early" not in said[0]
    assert said[1].startswith("beat 02 is planned at 0:00 and falls at 0:0") and "late" in said[1]  # the others are measured as before
    lines["s-beat-02"] = [_line("02", 1, None)["dataJson"]]  # a line not recorded: the film's end is not known, so nothing is said to be out of reach
    assert capture.planned_report(beats, lines, {})[0] == "beat 01 is planned at 10:00 and falls at 0:00: 600 s early"


def test_the_list_carries_the_out_of_reach_start(monkeypatch, tmp_path):
    fake = Marvin([_beat("01", planned_start=600, **SCREEN)], [_line("01", 1, 4.0)])
    _run(monkeypatch, tmp_path, fake, link="no")
    assert "beat 01 is planned at 10:00, but the film ends at" in _note(fake) and "600 s" not in _note(fake)

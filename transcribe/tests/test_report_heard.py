"""`report-heard` (v244, KT replay gap 19): what the Media package heard in a take, written onto the take.

Media makes a Recording for a take's file and, when it has heard it, a Transcript (and the Recording's own `text` and `words`: [{text, start, end}]).
Nothing carried that to the take, so a take's `heard`, `match` (how much of the line it says, %) and `words_per_minute` stayed empty for a take
made by a local voice (`time-words`, which fills them, only listens to a take someone uploaded or recorded). This job copies the words, and works
out the match and the pace from the Recording's words with the same functions `time-words` uses, so no second listening is done."""

import json
import re
from pathlib import Path

import pytest

from marvin_worker.jobs import META, Context, JobError, check_args
from storytranscribe import jobs

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINTS = {b["slug"]: b for b in json.loads((ROOT / "docs" / "screenplay-studio.marvin-package.json").read_text(encoding="utf-8"))["blueprints"]}

WORDS = [("Then", 0.2, 0.5), ("run", 0.6, 0.9), ("the", 0.9, 1.0), ("check", 1.1, 1.6), ("again", 1.7, 2.2)]


def _rec(status="transcribed", asset="asset-1", words=WORDS, text="", language="en") -> dict:
    data = {"asset": asset, "status": status, "language": language, "words": [{"text": t, "start": s, "end": e} for t, s, e in words], "text": text or " ".join(w[0] for w in words)}
    return {"slug": "rec-1", "dataJson": data}


def _take(slug="take-1", audio="asset-1", spoken="Then run the check again.", source="generated", **more) -> dict:
    return {"slug": slug, "dataJson": {"audio": audio, "spoken": spoken, "source": source, "recording": "rec-1", "line": "line-1", **more}}


class Fake:
    """Marvin as the job sees it: entries by slug, the takes that name a Recording, and the writes."""

    def __init__(self, monkeypatch, rec, takes, line_text="Then run the check again."):
        self.rec, self.takes, self.line = rec, {t["slug"]: t for t in takes}, {"slug": "line-1", "dataJson": {"text": line_text}}
        self.written: list[tuple[str, dict]] = []
        monkeypatch.setattr(jobs.marvin_api, "query", self.query)
        monkeypatch.setattr(jobs.marvin_api, "update_entry", lambda creds, slug, data: self.written.append((slug, data)))

    def query(self, creds, spec, limit=100):
        if "entries" in spec:
            slug = spec["entries"]
            return [r for r in (self.rec, self.line, *self.takes.values()) if r and r["slug"] == slug]
        assert spec["entry_type"] == "take"
        return [t for t in self.takes.values() if all(t["dataJson"].get(k) == v for k, v in spec["data"].items())]


def _run(tmp_path, **args) -> dict:
    return jobs.report_heard({"job": "report-heard-1", "args": args}, Context(creds=("http://m", "tok"), work=tmp_path, name="report-heard-1"))


def test_the_heard_words_the_match_and_the_pace_are_written_onto_the_take(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(), [_take()])
    done = _run(tmp_path, recording="rec-1")
    ((slug, report),) = fake.written
    assert slug == "take-1" and report == {"heard": "Then run the check again", "language": "en", "words_per_minute": 150, "match": 100}  # 5 words in 2.0 s: 150 a minute
    assert done["result"]["takes"] == ["take-1"] and "150 words a minute" in done["log"] and "100%" in done["log"]


def test_the_match_is_against_the_words_the_voice_was_asked_to_say_without_its_tags(tmp_path, monkeypatch):
    spoken = "[sighs] Then run the {hal} check again."  # a tag and a speaker mark are never spoken
    fake = Fake(monkeypatch, _rec(), [_take(spoken=spoken)])
    _run(tmp_path, recording="rec-1")
    assert fake.written[0][1]["match"] == 100


def test_a_take_with_no_words_of_its_own_is_matched_against_its_lines_text(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(), [_take(spoken="")], line_text="Then run the whole check again.")
    _run(tmp_path, recording="rec-1")
    assert fake.written[0][1]["match"] == 83  # the line's six words, five of them said, in order


def test_a_take_that_says_something_else_or_stops_short_matches_low(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(words=[("Then", 0.2, 0.5), ("run", 0.6, 0.9)]), [_take()])
    _run(tmp_path, recording="rec-1")
    assert fake.written[0][1]["match"] == 40 and fake.written[0][1]["heard"] == "Then run"


def test_a_take_with_no_written_text_is_given_what_was_heard_and_the_pace_only(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(), [_take(spoken="")], line_text="")
    _run(tmp_path, recording="rec-1")
    assert "match" not in fake.written[0][1] and fake.written[0][1]["words_per_minute"] == 150


def test_a_recording_with_no_speech_says_so_on_the_take(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(status="no-speech", words=[], text=""), [_take()])
    done = _run(tmp_path, recording="rec-1")
    assert fake.written == [("take-1", {"heard": "", "match": 0})] and "nothing was heard" in done["log"]


def test_words_that_were_too_many_to_keep_on_the_recording_still_give_the_text_and_the_match_but_no_pace(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(words=[], text="Then run the check again"), [_take()])
    _run(tmp_path, recording="rec-1")
    assert fake.written[0][1] == {"heard": "Then run the check again", "language": "en", "match": 100}


def test_every_take_of_the_recording_is_written_and_a_take_of_another_file_or_its_own_file_is_not(tmp_path, monkeypatch):
    own = _take("own", source="uploaded")  # a person's own take: time-words reads it as the person said it
    newer = _take("newer", audio="asset-2")  # the take's file has changed since: the Recording is of the old one
    other = {**_take("other"), "dataJson": {**_take("other")["dataJson"], "recording": "rec-9"}}
    fake = Fake(monkeypatch, _rec(), [_take("a"), _take("b"), own, newer, other])
    done = _run(tmp_path, recording="rec-1")
    assert [slug for slug, _ in fake.written] == ["a", "b"]
    assert sorted(s["take"] for s in done["result"]["left_out"]) == ["newer", "own"] and "other" not in json.dumps(done["result"])


def test_a_take_that_already_holds_the_same_is_not_written_again(tmp_path, monkeypatch):
    held = {"heard": "Then run the check again", "language": "en", "words_per_minute": 150, "match": 100}
    fake = Fake(monkeypatch, _rec(), [_take(**held)])
    done = _run(tmp_path, recording="rec-1")
    assert fake.written == [] and done["result"]["takes"] == []  # an unchanged write would still be an update for every workflow to weigh


def test_a_recording_not_heard_yet_writes_nothing_and_says_why(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(status="described"), [_take()])
    done = _run(tmp_path, recording="rec-1")
    assert fake.written == [] and done["result"]["skipped"] is True and "not heard yet" in done["log"]


def test_a_take_can_be_named_instead_and_its_recording_is_found_from_it(tmp_path, monkeypatch):
    fake = Fake(monkeypatch, _rec(), [_take(), _take("b")])
    _run(tmp_path, entry="take-1")
    assert [slug for slug, _ in fake.written] == ["take-1"]  # only that take, though b names the same Recording


def test_it_says_what_is_missing_in_plain_words(tmp_path, monkeypatch):
    Fake(monkeypatch, _rec(), [{"slug": "bare", "dataJson": {"audio": "asset-1"}}])
    with pytest.raises(JobError, match="needs args.recording or args.entry"):
        _run(tmp_path)
    with pytest.raises(JobError, match="names no Recording"):
        _run(tmp_path, entry="bare")
    with pytest.raises(JobError, match="no take “nothing”"):
        _run(tmp_path, entry="nothing")
    with pytest.raises(JobError, match="no Recording “rec-9”"):
        _run(tmp_path, recording="rec-9")


# ── the kind and the workflows that send it ──────────────────────────────────
def test_it_declares_what_it_takes_and_needs_no_model():
    meta = META["report-heard"]
    assert set(meta["inputs"]) == {"recording", "entry"} and all(i["required"] is False and i["type"] == "string" for i in meta["inputs"].values())
    assert meta["needs"] == []  # the words are the Recording's: nothing is listened to, so any container may offer it


def test_the_light_runner_in_the_compose_file_offers_it_and_the_readme_lists_it():
    compose = (ROOT / "docker" / "compose.yml").read_text(encoding="utf-8")
    runner = re.search(r"desktop-runner.*?WORKER_KINDS:\s*(\S+)", compose, re.S).group(1).split(",")
    transcriber = re.search(r"desktop-transcriber.*?WORKER_KINDS:\s*(\S+)", compose, re.S).group(1).split(",")
    assert "report-heard" in runner and "report-heard" not in transcriber  # not behind a long transcription
    assert "| `report-heard` |" in (ROOT / "docker" / "README.md").read_text(encoding="utf-8")


def test_the_workflows_send_arguments_the_kind_takes():
    for slug, args in (("screenplay-report-heard", {"recording": "rec-1"}), ("screenplay-report-heard-take", {"entry": "take-1"})):
        (act,) = BLUEPRINTS[slug]["payload"]["definition"]["actions"]
        assert act["entry_type"] == "job" and act["data"]["kind"] == "report-heard" and act["data"]["status"] == "queued"
        assert set(act["data"]["args"]) == set(args)
        check_args("report-heard", args)


def test_the_recording_being_heard_starts_the_first_and_a_person_can_start_the_second_on_a_take():
    heard = BLUEPRINTS["screenplay-report-heard"]
    flow = heard["payload"]["definition"]
    assert heard["requires"] == ["entry_type:recording"]  # the Recording type is the Media package's: blocked, not broken, without it
    assert flow["trigger"] == {"type": "event", "event": "entry_updated"}
    assert flow["conditions"][0] == {"field": "entry.entry_type", "op": "eq", "value": "recording"}
    assert flow["conditions"][1] == {"any": [{"field": "entry.data.status", "op": "changed_to", "value": s} for s in ("transcribed", "no-speech")]}
    assert flow["actions"][0]["data"]["args"] == {"recording": "${entry.slug}"}
    by_hand = BLUEPRINTS["screenplay-report-heard-take"]["payload"]["definition"]
    assert by_hand["trigger"]["type"] == "manual" and [(i["name"], i["type"], i["required"]) for i in by_hand["trigger"]["inputs"]] == [("take", "entry", True)]
    assert by_hand["actions"][0]["data"]["args"] == {"entry": "${entry.slug}"}


def test_marvins_matcher_starts_it_when_a_recording_becomes_heard_and_never_on_a_takes_own_writes():
    """Through Marvin's own matcher and diff (run where Marvin is importable; skipped in CI, which has no Marvin)."""
    from types import SimpleNamespace

    matcher = pytest.importorskip("marvin.services.automation.matcher")
    entry_service = pytest.importorskip("marvin.services.entries.entry_service")
    flow = BLUEPRINTS["screenplay-report-heard"]["payload"]["definition"]

    def updated(entry_type, old, new):
        before, after = (SimpleNamespace(status="draft", title="t", slug="e1", data_json=d) for d in (old, new))
        changed, was, now = entry_service._diff(before, after)
        return {"event": {"event_type": "entry_updated", "changed_fields": changed, "before": was, "after": now}, "entry": {"entry_type": entry_type, "slug": "e1", "data": new}}

    heard = {"status": "transcribed", "text": "x", "words": [{"text": "x", "start": 0, "end": 1}]}
    assert matcher.matches(flow["conditions"], updated("recording", {"status": "described"}, heard))
    assert matcher.matches(flow["conditions"], updated("recording", {"status": "described"}, {"status": "no-speech", "text": "", "words": []}))
    assert not matcher.matches(flow["conditions"], updated("recording", {"status": "new"}, {"status": "described"}))
    assert not matcher.matches(flow["conditions"], updated("recording", heard, {**heard, "notes": "check the second line"}))  # an edit of a heard Recording
    assert not matcher.matches(flow["conditions"], updated("take", {"status": "queued"}, {"status": "transcribed"}))  # only a Recording
    # what the job writes onto the take starts no workflow: the take's own new fields are no one's trigger
    take_old = {"audio": "a", "status": "in_use", "engine": "local", "source": "generated"}
    write = updated("take", take_old, {**take_old, "heard": "x", "match": 90, "words_per_minute": 150, "language": "en"})
    started = [s for s, b in BLUEPRINTS.items() if b["kind"] == "workflow" and (b["payload"]["definition"].get("trigger") or {}).get("event") == "entry_updated" and matcher.matches(b["payload"]["definition"].get("conditions") or [], write)]
    assert started == []

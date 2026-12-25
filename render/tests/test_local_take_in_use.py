"""v244 (KT replay gap 4): a take of a local voice that the local worker has finished is the line's audio on its own.

A local voice is free and nothing is sent anywhere, so nothing needs approving: before v244 the take landed `recorded` and the line stayed at
draft until a person set the take In use, once per line. `screenplay-use-local-take` sets the take In use when the worker finishes it, and the
existing `screenplay-use-take` does the rest (the other takes of the line go back to recorded, the line gets the audio, approved and its note),
so the line is exactly as if a person had set it.

Each workflow's own conditions are tried against the writes that happen (the worker's, the demotion `screenplay-use-take` makes, a person's, an
ElevenLabs take's), with a small stand-in for Marvin's matcher that reads an update the way Marvin's `entry_service._diff` gives it: only the
changed fields, `before.data.<key>` and `after.data.<key>`."""

import json
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json"
BLUEPRINTS = {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}
LOCAL_USE = "screenplay-use-local-take"


def _flow(slug: str) -> dict:
    return BLUEPRINTS[slug]["payload"]["definition"]


def _holds(cond, context: dict) -> bool:
    """Marvin's condition matcher for the operators these workflows use."""
    if isinstance(cond, list):
        return all(_holds(c, context) for c in cond)
    if "all" in cond or "any" in cond:
        return (all if "all" in cond else any)(_holds(c, context) for c in cond.get("all") or cond.get("any"))
    if "not" in cond:
        return not _holds(cond["not"], context)
    field, op, value = cond["field"], cond.get("op", "eq"), cond.get("value")
    if op in ("changed", "changed_from", "changed_to"):
        key = field.split(".", 1)[1]  # entry.data.status -> data.status: the diff key
        if op == "changed":
            return key in context["event"]["changed_fields"]
        side = context["event"]["before" if op == "changed_from" else "after"]
        actual = side
        for part in key.split("."):
            actual = actual.get(part) if isinstance(actual, dict) else None
        return actual == value
    actual = context
    for part in field.split("."):
        actual = actual.get(part) if isinstance(actual, dict) else None
    present = actual not in (None, "", [], {})
    return {
        "eq": lambda: actual == value,
        "neq": lambda: actual != value,
        "in": lambda: actual in value,
        "exists": lambda: present == (value is not False),
        "longer_than": lambda: len(str(actual or "")) > value,
    }[op]()


def _written(before: dict, after: dict, entry_type: str = "take") -> dict:
    """The context for one update: which data fields changed, and what they were and became (Marvin's diff), and the entry as it is now."""
    keys = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    event = {"event_type": "entry_updated", "changed_fields": [f"data.{k}" for k in keys],
             "before": {"data": {k: before.get(k) for k in keys}}, "after": {"data": {k: after.get(k) for k in keys}}}  # fmt: skip
    return {"event": event, "entry": {"entry_type": entry_type, "slug": "take-1", "title": "Line 1 · take", "data": after}}


QUEUED = {"line": "line-1", "story": "s", "source": "generated", "engine": "local", "status": "queued", "spoken": "Hello there.", "voice": "jared"}
DONE = {"audio": "asset-1", "duration_seconds": 4.2}  # what the local worker writes with `recorded` (speak-take)


def _starts(slug: str, context: dict) -> bool:
    flow = _flow(slug)
    return flow["trigger"]["event"] == context["event"]["event_type"] and _holds(flow["conditions"], context)


def _starting(context: dict) -> set[str]:
    return {
        slug for slug, b in BLUEPRINTS.items()
        if b["kind"] == "workflow" and (b["payload"]["definition"].get("trigger") or {}).get("event") == "entry_updated" and _starts(slug, context)
    }  # fmt: skip


# ── the workflow ─────────────────────────────────────────────────────────────
def test_it_sets_the_take_in_use_and_leaves_the_rest_to_the_workflow_that_does_that_for_a_person():
    flow = _flow(LOCAL_USE)
    assert flow["trigger"] == {"type": "event", "event": "entry_updated"}
    (act,) = flow["actions"]  # nothing is copied from screenplay-use-take: its own run does the line, the demotion and the note
    assert act["kind"] == "entry" and act["op"] == "set_data" and act["entity_slug"] == "${entry.slug}" and act["data"] == {"status": "in_use"}
    assert "when" not in act
    assert BLUEPRINTS[LOCAL_USE]["requires"] == [] and BLUEPRINTS[LOCAL_USE]["payload"]["name"].startswith("Screenplay:")
    assert "local voice" in BLUEPRINTS[LOCAL_USE]["description"] and "In use" in BLUEPRINTS[LOCAL_USE]["description"]


def _without_engine(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "engine"}


MADE = {**QUEUED, **DONE, "status": "recorded"}
#: (id, the take before the write, after it, whether screenplay-use-local-take starts on it)
CASES = [
    ("the worker finished a take", QUEUED, MADE, True),
    ("a take asked for again: still holds the old audio until the new arrives", {**QUEUED, **DONE}, {**MADE, "audio": "asset-2", "duration_seconds": 3.9}, True),
    ("elevenlabs", {**QUEUED, "engine": "elevenlabs"}, {**MADE, "engine": "elevenlabs"}, False),
    ("made before the engine field", _without_engine(QUEUED), _without_engine(MADE), False),
    ("the worker could not make it", QUEUED, {**QUEUED, "status": "draft"}, False),
    ("audio arrived, status did not move", QUEUED, {**QUEUED, **DONE}, False),
    ("no audio", QUEUED, {**QUEUED, "status": "recorded"}, False),
    ("a person's own file is the first-take workflow's", {**QUEUED, "source": "uploaded"}, {**MADE, "source": "uploaded"}, False),
    ("screenplay-use-take demoting it, or a person choosing another take", {**MADE, "status": "in_use"}, MADE, False),
    ("a note", MADE, {**MADE, "notes": "warm"}, False),
    ("from draft", {**MADE, "status": "draft"}, MADE, False),
    ("set in use by hand", MADE, {**MADE, "status": "in_use"}, False),
]


@pytest.mark.parametrize("before, after, starts", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_the_workers_finished_local_take_starts_it_and_nothing_else_does(before, after, starts):
    assert _starts(LOCAL_USE, _written(before, after)) is starts


def test_the_workers_write_does_not_start_use_take_itself():
    assert "screenplay-use-take" not in _starting(_written(QUEUED, MADE))  # use-take starts on this workflow's own write, below


def test_a_person_choosing_another_take_still_wins_and_nothing_sets_the_first_one_back():
    """Take A was made by the worker and is in use. The person sets take B In use: that starts screenplay-use-take, which demotes A to recorded.
    The demotion must not start this workflow (it would put A back in use, and use-take would then demote B)."""
    a = {**QUEUED, **DONE, "status": "in_use"}
    b = {**QUEUED, "audio": "asset-2", "duration_seconds": 3.9, "status": "recorded"}
    by_hand = _written(b, {**b, "status": "in_use"})
    assert _starting(by_hand) == {"screenplay-use-take"}
    demotion = _written(a, {**a, "status": "recorded"})  # what use-take writes on A
    assert not _starts(LOCAL_USE, demotion) and "screenplay-use-take" not in _starting(demotion)


def test_its_own_write_starts_use_take_and_use_take_gives_the_line_the_audio_approved_and_its_note():
    done = {**QUEUED, **DONE, "status": "recorded"}
    mine = _written(done, {**done, "status": "in_use"})
    assert _starting(mine) == {"screenplay-use-take"}  # and not itself: nothing loops
    line_write = next(a for a in _flow("screenplay-use-take")["actions"] if a.get("entity_slug") == "${entry.data.line}")
    assert line_write["data"]["audio"] == "${entry.data.audio}" and line_write["data"]["status"] == "approved"
    assert line_write["data"]["duration_seconds"] == "${entry.data.duration_seconds}" and "Using the take" in line_write["data"]["take_notes"]


def test_a_take_of_elevenlabs_keeps_its_keep_or_redo_question_and_is_not_set_in_use_for_it():
    """The ElevenLabs workflows write recorded (before the question) and in_use (on Keep) themselves; neither is this workflow's to start."""
    for slug in ("screenplay-make-take", "screenplay-remake-take"):
        assert {"field": "entry.data.engine", "op": "neq", "value": "local"} in _flow(slug)["conditions"]
    elevenlabs = {**QUEUED, "engine": "elevenlabs"}
    assert not _starts(LOCAL_USE, _written(elevenlabs, {**elevenlabs, **DONE, "status": "recorded"}))


def test_the_workflow_is_in_the_package_after_the_take_type_and_use_take_so_an_update_adds_it():
    slugs = list(BLUEPRINTS)
    assert slugs.index(LOCAL_USE) > slugs.index("take") and BLUEPRINTS[LOCAL_USE]["kind"] == "workflow"


# ── through Marvin's own matcher and diff (run where Marvin is importable; skipped in CI, which has no Marvin) ─────────────────────────────────
def _marvins(entry_type: str, before: dict, after: dict) -> dict:
    from types import SimpleNamespace

    entry_service = pytest.importorskip("marvin.services.entries.entry_service")
    old, new = (SimpleNamespace(status="draft", title="t", slug="e1", data_json=d) for d in (before, after))
    changed, was, now = entry_service._diff(old, new)
    return {"event": {"event_type": "entry_updated", "changed_fields": changed, "before": was, "after": now},
            "entry": {"entry_type": entry_type, "status": "draft", "title": "t", "slug": "e1", "data": after, "metadata": {}}}  # fmt: skip


@pytest.mark.parametrize("before, after, starts", [c[1:] for c in CASES], ids=[c[0] for c in CASES])
def test_marvins_matcher_agrees_on_every_case(before, after, starts):
    matcher = pytest.importorskip("marvin.services.automation.matcher")
    assert matcher.matches(_flow(LOCAL_USE)["conditions"], _marvins("take", before, after)) is starts
    assert matcher.matches(_flow(LOCAL_USE)["conditions"], _marvins("take", before, after)) is _starts(LOCAL_USE, _written(before, after))  # the stand-in reads it the same


def test_marvins_matcher_starts_use_take_alone_on_its_write_and_nothing_on_the_demotion():
    matcher = pytest.importorskip("marvin.services.automation.matcher")
    ctx = _marvins("take", MADE, {**MADE, "status": "in_use"})
    started = {s for s, b in BLUEPRINTS.items() if b["kind"] == "workflow" and _flow(s).get("trigger", {}).get("event") == "entry_updated" and matcher.matches(_flow(s).get("conditions") or [], ctx)}
    assert started == {"screenplay-use-take"}
    demotion = _marvins("take", {**MADE, "status": "in_use"}, MADE)
    assert not any(matcher.matches(_flow(s).get("conditions") or [], demotion) for s in (LOCAL_USE, "screenplay-use-take"))


def test_marvin_accepts_the_new_and_the_changed_workflows():
    validation = pytest.importorskip("marvin.services.automation.validation")
    for slug in (LOCAL_USE, "screenplay-take-line", "screenplay-take-line-tagged"):
        assert validation.structural_issues(_flow(slug)) == [] and validation.validate_definition(_flow(slug)) == [], slug

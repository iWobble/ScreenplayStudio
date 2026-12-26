"""What a line says about its take once it is queued: `screenplay-take-line` and `screenplay-take-line-tagged` leave the line at draft with a note
(`take_notes`). An ElevenLabs take waits for the person's approval, so its note says so; a take of a local voice is made by the local worker with
no spend and no approval, so its note must not (v243). Each voice is tried against the workflows' own conditions, so a note cannot be shown to the
wrong kind of voice and no line gets two notes (or none)."""

import json
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json"
FLOWS = ("screenplay-take-line", "screenplay-take-line-tagged")

WORKFLOW_NAME = "Screenplay: a take from a local voice is the one in use"  # screenplay-use-local-take's name (v244)
ELEVENLABS_NOTE = "A take was made from this line with its details and is waiting for your approval: open Takes on this page (or the line in the timeline) to approve it, or to change its words first."  # fmt: skip
OWN_NOTE = "This line's take is your own (or its voice has no ElevenLabs id), so nothing was sent to ElevenLabs. Record or upload the take on the Audio field and queue it again; or set Where the take came from to generated for ElevenLabs."  # fmt: skip


def test_the_note_names_the_workflow_that_does_it_by_its_real_name():
    blueprints = {b["slug"]: b for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]}
    assert blueprints["screenplay-use-local-take"]["name"] == WORKFLOW_NAME


def _flow(slug: str) -> dict:
    for b in json.loads(PACKAGE.read_text(encoding="utf-8"))["blueprints"]:
        if b.get("slug") == slug:
            return b["payload"]["definition"]
    raise AssertionError(slug)


def _holds(cond, context: dict) -> bool:
    """Marvin's condition matcher for the operators these `when`s use, on a context of {entry: {data}, steps: {voice: {output: {rows}}}}."""
    if isinstance(cond, list):
        return all(_holds(c, context) for c in cond)
    if "all" in cond or "any" in cond:
        return (all if "all" in cond else any)(_holds(c, context) for c in cond.get("all") or cond.get("any"))
    if "not" in cond:
        return not _holds(cond["not"], context)
    actual = context
    for part in cond["field"].split("."):
        actual = actual.get(part) if isinstance(actual, dict) else (actual[int(part)] if isinstance(actual, list) and part.isdigit() and int(part) < len(actual) else None)
    op, value = cond.get("op", "eq"), cond.get("value")
    present = actual not in (None, "", [], {})
    return {
        "eq": lambda: actual == value,
        "neq": lambda: actual != value,
        "in": lambda: actual in value,
        "exists": lambda: present == (value is not False),
    }[op]()


def _line(voice: str | None, source: str = "generated", audio: str | None = None) -> dict:
    data = {"status": "queued", "text": "Hello.", "source": source}
    data.update({"voice": voice} if voice else {})
    data.update({"audio": audio} if audio else {})
    return data


def _context(entry: dict, voice: dict | None) -> dict:
    """The line being queued, and what the flow's `voice` step finds (nothing, for a line with no voice)."""
    return {"entry": {"data": entry}, "steps": {"voice": {"output": {"rows": [voice] if voice is not None else []}}}}


def _notes_written(flow: dict, context: dict) -> list[dict]:
    """The data of every step that writes the line's take_notes, for the steps whose `when` holds."""
    return [a["data"] for a in flow["actions"] if a.get("op") == "set_data" and "take_notes" in (a.get("data") or {}) and _holds(a.get("when") or [], context)]


# what the flow's `voice` step finds: the voice's fields (`data`) and the details its engine keeps (`metadata`, under the engine's name)
ELEVENLABS_VOICE = {"data": {"provider": "elevenlabs"}, "metadata": {"elevenlabs": {"voice_id": "abc123"}}}
OLD_VOICE = {"data": {}, "metadata": {"elevenlabs": {"voice_id": "abc123"}}}  # a voice from before the provider field
LOCAL_VOICE = {"data": {"provider": "local"}}  # a local voice has no ElevenLabs id
NO_ID_VOICE = {"data": {"provider": "elevenlabs"}}  # an ElevenLabs voice not cloned yet


@pytest.mark.parametrize("slug", FLOWS)
@pytest.mark.parametrize(
    "entry, voice",
    [
        (_line("voice-1"), ELEVENLABS_VOICE),
        (_line("voice-1"), OLD_VOICE),
        (_line(None), None),  # a line with no voice: the default connection makes it
    ],
    ids=["elevenlabs voice", "voice with no provider", "no voice"],
)
def test_an_elevenlabs_take_still_says_it_waits_for_approval(slug, entry, voice):
    assert _notes_written(_flow(slug), _context(entry, voice)) == [{"status": "draft", "take_notes": ELEVENLABS_NOTE}]  # word for word, once


@pytest.mark.parametrize("slug", FLOWS)
def test_a_take_of_a_local_voice_says_it_is_made_by_the_local_voice_and_needs_no_approval(slug):
    (written,) = _notes_written(_flow(slug), _context(_line("voice-1"), LOCAL_VOICE))  # one note, not the ElevenLabs one beside it
    note = written["take_notes"]
    assert written["status"] == "draft"  # off the queue (the flow runs on a line at queued) and still without a take of its own: it gets one when the take is In use
    assert "approval" in note and "waiting for your approval" not in note and note != ELEVENLABS_NOTE
    assert "local voice" in note and "nothing is sent to ElevenLabs" in note
    # v244: screenplay-use-local-take sets the finished take In use, so the line plays it by itself and nothing is left for the person to do
    assert "by itself" in note and "In use" in note and "queued" in note  # what happens, how to choose another take, how to have one made again
    assert f"“{WORKFLOW_NAME}”" in note and "switched off" in note  # a workflow arrives switched off: the note says which one does it and what to do when it is not on
    assert "for the line to play it" not in note and "listen to it there, then" not in note  # the second click of v243's note is gone


@pytest.mark.parametrize("slug", FLOWS)
@pytest.mark.parametrize(
    "entry, voice, note",
    [
        (_line("voice-1", source="uploaded", audio="an-asset"), LOCAL_VOICE, None),  # the person's own file: a take of its own, no note from this step
        (_line("voice-1", source="uploaded"), LOCAL_VOICE, OWN_NOTE),  # own, but no file yet
        (_line("voice-1"), NO_ID_VOICE, OWN_NOTE),  # an ElevenLabs voice that is not cloned
    ],
    ids=["own file", "own, no file", "no ElevenLabs id"],
)
def test_a_line_that_is_not_made_by_a_voice_keeps_its_own_note_and_never_gets_a_take_note(slug, entry, voice, note):
    written = _notes_written(_flow(slug), _context(entry, voice))
    assert [w["take_notes"] for w in written] == ([note] if note else [])


@pytest.mark.parametrize("slug", FLOWS)
def test_a_take_of_a_local_voice_is_made_with_the_local_engine_and_the_other_voices_with_elevenlabs(slug):
    (create,) = [a for a in _flow(slug)["actions"] if a.get("op") == "create" and a["data"].get("source") == "generated"]
    assert create["data"]["engine"] == '${steps.voice.output.rows.0.data.provider|default:"elevenlabs"}'  # the engine the note is told about
    assert "when" in create and _holds(create["when"], _context(_line("voice-1"), LOCAL_VOICE)) and _holds(create["when"], _context(_line("voice-1"), ELEVENLABS_VOICE))

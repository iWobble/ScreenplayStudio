"""The plain card a draft shows for a beat that has no still yet."""

import shutil
import subprocess
from pathlib import Path

import pytest

from storyrender import marvin_pull

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")


def _size(path: Path) -> tuple[int, int]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
    w, h = out.strip().split(",")
    return int(w), int(h)


def test_the_placeholder_is_a_vertical_picture_the_size_of_a_short(tmp_path):
    card = marvin_pull._placeholder(tmp_path / "stills" / "b02-placeholder.png", "02")
    assert card.is_file() and _size(card) == (1080, 1920)


def test_a_beat_number_with_odd_characters_cannot_break_the_picture(tmp_path):
    card = marvin_pull._placeholder(tmp_path / "x.png", "04a:'\\")
    assert card.is_file() and card.stat().st_size > 0


# --- a screenshot or clip that is not captured yet (v241) ---------------------------------------------------------------------------------------

import json  # noqa: E402

from storyrender import cards, manifest  # noqa: E402
from tests.test_listen_pull import _ROWS, S, _FakeMarvin, marvin  # noqa: E402, F401  (the fake Marvin the pull reads)


def _pull_with(marvin, tmp_path, extra, *, placeholders):
    _FakeMarvin.rows = [*_ROWS, *extra]
    try:
        result = marvin_pull.pull(S, tmp_path, creds=(marvin, "tok"), placeholders=placeholders)
    finally:
        _FakeMarvin.rows = _ROWS
    return result, {s["id"]: s for s in json.loads((tmp_path / "manifest.json").read_text())["shots"]}


SCREEN = {"slug": f"{S}-beat-04", "dataJson": {"story": S, "number": "04", "screen": "login-page", "capture": "The sign-in page: 100% of the window, \"quoted\".", "hold_seconds": 5}}
CLIP = {"slug": f"{S}-beat-05", "dataJson": {"story": S, "number": "05", "clip_name": "demo-run", "capture": "The pods coming up.", "hold_seconds": 5}}


def test_a_screen_beat_with_no_still_gets_a_card_that_names_the_file_and_what_to_capture(marvin, tmp_path, monkeypatch):
    drawn = []

    def card(name, kind, words, path, size=cards.SIZE):
        drawn.append((name, kind, words, size))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        return path

    monkeypatch.setattr(cards, "make_capture_card", card)
    result, shots = _pull_with(marvin, tmp_path, [SCREEN, CLIP], placeholders=True)
    assert [d[:3] for d in drawn] == [("login-page", "screen", 'The sign-in page: 100% of the window, "quoted".'), ("demo-run", "clip", "The pods coming up.")]
    assert shots["b04"]["still"] == "stills/b04-capture.png" and shots["b05"]["still"] == "stills/b05-capture.png"
    assert {"04", "05"} <= set(result["placeholders"])  # named, so the draft says a card stands in for them


def test_words_with_quotes_colons_and_percent_signs_are_drawn_as_written(tmp_path):
    pytest.importorskip("PIL")
    words = "Terminal: \"oc get pods\" at 100% | grep 'Running' -- it's 5:30"
    path = cards.make_capture_card("login-page", "screen", words, tmp_path / "card.png", (360, 640))
    from PIL import Image

    image = Image.open(path)
    assert image.size == (360, 640)
    assert len({image.getpixel((x, y)) for x in range(0, 360, 6) for y in range(0, 640, 6)}) > 2  # words on a dark card, not a blank one
    assert cards.make_capture_card("c", "clip", "", tmp_path / "empty.png", (360, 640)).is_file()  # no words: the name and where to save it


def test_a_full_render_still_refuses_a_screen_that_is_not_captured(marvin, tmp_path):
    lines = [{"slug": f"{S}-line-04-1", "dataJson": {"story": S, "beat": f"{S}-beat-04", "speaker": "narrator", "text": "Four.", "audio": "asset-1"}}]
    result, shots = _pull_with(marvin, tmp_path, [SCREEN, *lines], placeholders=False)
    assert "still" not in shots["b04"] and "04" not in result["placeholders"]  # no card stands in for it in a full render
    with pytest.raises(manifest.ManifestError, match="no still"):
        manifest.load(tmp_path / "manifest.json", probe=lambda _p: 1.0, need_stills=True)


def test_a_captured_screen_plays_its_still_and_no_card(marvin, tmp_path, monkeypatch):
    monkeypatch.setattr(cards, "make_capture_card", lambda *a, **k: pytest.fail("a card was drawn for a screen that is there"))
    has = {**SCREEN, "dataJson": {**SCREEN["dataJson"], "still": "asset-1"}}
    result, shots = _pull_with(marvin, tmp_path, [has], placeholders=True)
    assert shots["b04"]["still"].startswith("stills/b04") and "capture" not in shots["b04"]["still"] and "04" not in result["placeholders"]


# --- a console output that is not captured yet: a beat with Terminal notes ------------------------------------------------------------------------

TERMINAL = {"slug": f"{S}-beat-06", "dataJson": {"story": S, "number": "06", "fountain": "INT. LAB - DAY\n\n[[Terminal: pump status | +1s | save: pump-status | expect: the word READY]]\n\n[[Terminal: gauge read | mutates | save: gauge-read]]\n"}}


def test_a_terminal_beat_with_no_still_gets_a_card_that_names_each_command_and_file_a_beat_with_a_picture_gets_none(marvin, tmp_path, monkeypatch):
    drawn = []

    def card(name, kind, words, path, size=cards.SIZE, saved=""):
        drawn.append((name, kind, words, saved))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        return path

    monkeypatch.setattr(cards, "make_capture_card", card)
    result, shots = _pull_with(marvin, tmp_path, [TERMINAL], placeholders=True)
    assert drawn == [("pump-status, gauge-read", "terminal", "Run “pump status”. It should show: the word READY. Run “gauge read”. It changes something (mutates): run it only where that is safe.", "pump-status.txt, gauge-read.txt")]
    assert shots["b06"]["still"] == "stills/b06-capture.png" and "06" in result["placeholders"]
    drawn.clear()
    with_still = {**TERMINAL, "dataJson": {**TERMINAL["dataJson"], "still": "asset-1"}}
    _pull_with(marvin, tmp_path / "again", [with_still], placeholders=True)
    assert not [d for d in drawn if d[1] == "terminal"]  # its picture is there
    drawn.clear()
    result, shots = _pull_with(marvin, tmp_path / "full", [TERMINAL], placeholders=False)
    assert not drawn and "still" not in shots.get("b06", {})  # a full render still insists on a picture (a beat with nothing at all is skipped)


def test_the_card_for_a_console_output_says_what_it_waits_for_and_each_file_to_save(tmp_path):
    pytest.importorskip("PIL")
    path = cards.make_capture_card("pump-status, gauge-read", "terminal", "Run “pump status”.", tmp_path / "card.png", (360, 640), saved="pump-status.txt, gauge-read.txt")
    from PIL import Image

    assert Image.open(path).size == (360, 640) and cards.CAPTURE_HEAD["terminal"] == "CONSOLE OUTPUT NEEDED"
    assert cards.make_capture_card("x", "terminal", "", tmp_path / "plain.png", (360, 640)).is_file()  # the name alone makes the file name


# --- a terminal beat made from typed steps (v246): the card says what it waits for, first the outputs, then the clip ---------------------------

TYPED = {
    "slug": f"{S}-beat-07",
    "dataJson": {
        "story": S, "number": "07",
        "terminal_steps": [
            {"at": {"line": 1, "sentence": "Check the pump.", "offset": 1.0}, "cmd": "pump status", "save": "pump-status", "expect": "the word READY"},
            {"at": {"line": 1, "sentence": "Check the pump.", "offset": 3.0}, "cmd": "clear; cat slides/overview.txt", "hide": True},
        ],
    },
}  # fmt: skip


def _cards(monkeypatch) -> list:
    drawn: list = []

    def card(name, kind, words, path, size=cards.SIZE, saved=""):
        drawn.append((name, kind, words, saved))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        return path

    monkeypatch.setattr(cards, "make_capture_card", card)
    return drawn


def test_a_beat_with_typed_steps_and_no_text_gets_the_console_output_card_until_each_output_is_attached(marvin, tmp_path, monkeypatch):
    drawn = _cards(monkeypatch)
    _pull_with(marvin, tmp_path, [TYPED], placeholders=True)
    assert drawn == [("pump-status, overview", "terminal", "Run “pump status”. It should show: the word READY. Write the text slide “overview”.", "pump-status.txt, overview.txt")]  # the slide's text is a file to come too
    drawn.clear()
    half = {**TYPED, "dataJson": {**TYPED["dataJson"], "terminal_outputs": {"pump-status": "asset-9"}}}
    _pull_with(marvin, tmp_path / "half", [half], placeholders=True)
    assert [d[1] for d in drawn] == ["terminal"]  # the slide text is still missing


def test_with_every_output_attached_the_card_says_the_clip_is_not_made_yet_and_with_the_clip_made_there_is_no_card(marvin, tmp_path, monkeypatch):
    drawn = _cards(monkeypatch)
    every = {**TYPED, "dataJson": {**TYPED["dataJson"], "terminal_outputs": {"pump-status": "asset-9", "overview": "asset-10"}}}
    result, shots = _pull_with(marvin, tmp_path, [every], placeholders=True)
    assert drawn == [("terminal clip", "terminal-clip", "Run “pump status”. It should show: the word READY. Write the text slide “overview”.", "made by the workflow “Make this story's terminal clips”")]
    assert shots["b07"]["still"] == "stills/b07-capture.png" and "07" in result["placeholders"]
    assert cards.CAPTURE_HEAD["terminal-clip"] == "TERMINAL CLIP NOT MADE YET"
    drawn.clear()
    monkeypatch.setattr(marvin_pull.clips, "from_beat", lambda *a, **k: {"video": "video/clips/b07/clip.webm", "id": "asset-clip", "look": "full", "audio": False})  # the beat has its clip
    _pull_with(marvin, tmp_path / "made", [every], placeholders=True)
    assert not drawn  # a plain card carries the clip: no capture card


def test_the_clip_card_is_drawn_with_its_own_last_line(tmp_path):
    pytest.importorskip("PIL")
    path = cards.make_capture_card("terminal clip", "terminal-clip", "Run “pump status”.", tmp_path / "card.png", (360, 640), saved="made by the workflow")
    from PIL import Image

    assert Image.open(path).size == (360, 640)

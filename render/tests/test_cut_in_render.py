"""Cut-ins (v245) in the picture: a screen or a clip is laid over the film for its own seconds in the final encode, in the story's card colour where it does
not fill the frame, and the picture before it is there again when it goes. Real frames of a small film made of plain colours: the colour is read at chosen
seconds. The sound is laid on the film's clock, so the voice of the cut-in beat is heard where the plan puts it."""

import subprocess
from pathlib import Path

import pytest

from storyrender import build, clip as clips, manifest
from storyrender.manifest import CutIn, Line, Manifest, Shot
from tests.test_overlay_music import needs_ffmpeg
from tests.test_picture_lead import _colour, _samples, _strength, _tone

SIZE = (180, 320)  # 9:16, small
BAR = "0x808080"


def _picture(path: Path, rgb: str, size: str = "160x90") -> Path:
    """A screenshot of a shape that is not the frame's: a wide one, one colour all over."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={rgb}:s={size}", "-frames:v", "1", str(path)], check=True)
    return path


def _frame_rgb(film: Path, at: float, crop: str = "crop=20:20:80:150") -> tuple[int, int, int]:
    """The colour in the middle of the frame (or of the part `crop` takes) at `at` seconds."""
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{at:.3f}", "-i", str(film), "-frames:v", "1", "-vf", f"{crop},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return raw[0], raw[1], raw[2]


def _near(got: tuple[int, int, int], want: tuple[int, int, int], slack: int = 28) -> bool:
    return all(abs(a - b) <= slack for a, b in zip(got, want, strict=True))


def _film(tmp_path: Path, cut: CutIn, *, clip: "clips.Clip | None" = None, second: CutIn | None = None, draft: bool = False) -> tuple[Path, dict]:
    """red (a: 2 s of 440 Hz) | the cut-in (b: 3 s of 880 Hz) | green (c: 2 s of 660 Hz); the cut-in asks to be up 1.5 s from where its words start (2 s)."""
    red, green = _colour(tmp_path / "red.png", "red"), _colour(tmp_path / "green.png", "green")
    shot = _picture(tmp_path / "screen.png", "blue")
    voice = lambda name, seconds, hz: Line(name, _tone(tmp_path / f"{name}.wav", seconds, hz), seconds)  # noqa: E731
    shots = [
        Shot("a", red, lines=[voice("a", 2.0, 440)], lead=0, gap=0, tail=0, move_to=manifest.Move()),
        Shot("b", shot, lines=[voice("b", 3.0, 880)], lead=0, gap=0, tail=0, hold=cut.seconds or 0.0, cut_in=cut, clip=clip),
        Shot("c", green, lines=[voice("c", 2.0, 660)], lead=0, gap=0, tail=0, move_to=manifest.Move()),
    ]
    if second is not None:  # a second screen, yellow, whose words start where the first's end (5.0 s)
        shots.insert(2, Shot("b2", _picture(tmp_path / "second.png", "yellow"), lines=[voice("b2", 1.0, 550)], lead=0, gap=0, tail=0, hold=second.seconds or 0.0, cut_in=second))
    out = tmp_path / "film.mp4"
    result = build.render(Manifest("t", SIZE, 24, shots, loudnorm=False), out, draft=draft)
    return out, result


@needs_ffmpeg
def test_the_screen_is_up_for_its_seconds_fitted_in_the_frame_and_the_picture_before_it_returns(tmp_path):
    film, result = _film(tmp_path, CutIn(seconds=1.5, color=BAR))
    assert result["planned_seconds"] == 7.0 and abs(result["measured_seconds"] - 7.0) < 0.2  # nothing was added or taken: the beat lasts its 3 s of words
    assert _near(_frame_rgb(film, 1.0), (255, 0, 0))  # the picture before it
    assert _near(_frame_rgb(film, 2.75), (0, 0, 255))  # the screen, up from 2.0 to 3.5, in the middle of the frame
    assert _near(_frame_rgb(film, 2.75, "crop=180:20:0:0"), (128, 128, 128))  # a wide screenshot is fitted inside a tall frame, not cropped: the story's card colour above it
    assert _near(_frame_rgb(film, 4.25), (255, 0, 0))  # gone: the picture before it is back, as it was running on underneath (not green: that comes at 5.0)
    assert _near(_frame_rgb(film, 5.5), (0, 128, 0))  # the beat after it
    samples = _samples(film)
    assert _strength(samples, 2.5, 880) > 0.05 and _strength(samples, 4.5, 880) > 0.05  # its own voice plays through its words, picture or no picture
    assert _strength(samples, 1.0, 440) > 0.05 and _strength(samples, 6.0, 660) > 0.05


@needs_ffmpeg
def test_a_fade_is_a_cross_fade_each_way_and_a_cut_is_a_cut(tmp_path):
    faded, _ = _film(tmp_path, CutIn(seconds=1.5, fade=0.4, color=BAR))
    during = _frame_rgb(faded, 2.2)  # half way in (2.0 to 2.4): red under blue
    assert 60 < during[0] < 200 and 60 < during[2] < 200, during
    assert _near(_frame_rgb(faded, 2.75), (0, 0, 255)) and _near(_frame_rgb(faded, 1.9), (255, 0, 0))
    leaving = _frame_rgb(faded, 3.3)  # 3.1 to 3.5
    assert 60 < leaving[0] < 200 and 60 < leaving[2] < 200, leaving
    assert _near(_frame_rgb(faded, 3.8), (255, 0, 0))
    cut, _ = _film(tmp_path / "cut", CutIn(seconds=1.5, color=BAR)) if (tmp_path / "cut").mkdir() is None else (None, None)
    assert _near(_frame_rgb(cut, 2.1), (0, 0, 255)) and _near(_frame_rgb(cut, 3.3), (0, 0, 255))  # on and off on the frame


@needs_ffmpeg
def test_two_that_follow_closely_hand_over_and_two_far_apart_show_the_picture_under_them(tmp_path):
    apart, _ = _film(tmp_path / "apart", CutIn(seconds=1.0, color=BAR), second=CutIn(seconds=1.0, color=BAR)) if (tmp_path / "apart").mkdir() is None else (None, None)
    # the first is up from 2.0 for 1 s, the second comes in at 5.0: red shows in between
    assert _near(_frame_rgb(apart, 2.5), (0, 0, 255)) and _near(_frame_rgb(apart, 4.0), (255, 0, 0)) and _near(_frame_rgb(apart, 5.4), (255, 255, 0))
    (tmp_path / "over").mkdir()
    cut, _ = _film(tmp_path / "over", CutIn(seconds=3.2, color=BAR), second=CutIn(seconds=1.0, color=BAR))
    # the first would be up until 5.2: the second comes in at 5.0, within 0.6 s of it, so the first stays until it is there, and the film never shows red between
    assert _near(_frame_rgb(cut, 4.0), (0, 0, 255)) and _near(_frame_rgb(cut, 5.1), (255, 255, 0)) and _near(_frame_rgb(cut, 5.6), (255, 255, 0))
    (tmp_path / "fade").mkdir()
    faded, _ = _film(tmp_path / "fade", CutIn(seconds=3.2, fade=0.4, color=BAR), second=CutIn(seconds=1.0, fade=0.4, color=BAR))
    mixed = _frame_rgb(faded, 5.2)  # half way through the second's fade in: the first under it, no fade out of its own, so no red
    assert 60 < mixed[1] < 200 and 60 < mixed[2] < 200, mixed


@needs_ffmpeg
def test_a_clip_cuts_in_trimmed_and_without_its_own_sound(tmp_path):
    video = tmp_path / "clip.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-filter_complex", "color=c=red:s=64x36:d=1:r=24[a];color=c=yellow:s=64x36:d=3:r=24[b];sine=frequency=1500:duration=4[s];[a][b]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "[s]", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video)],
        check=True,
    )
    shown = clips.Clip(video, duration=2.0, look="full", audio=True, start=1.0, end=3.0)  # the yellow part only; it would have a sound if it were played
    film, _ = _film(tmp_path, CutIn(color=BAR), clip=shown)
    assert _near(_frame_rgb(film, 2.5), (255, 255, 0)) and _near(_frame_rgb(film, 3.9), (255, 255, 0))  # up for the clip's 2 s (from 2.0), the red second of the file never shown
    assert _near(_frame_rgb(film, 4.4), (255, 0, 0))  # and gone
    assert _strength(_samples(film), 3.0, 1500) < 0.01  # the clip's own sound is dropped: the voice and nothing else


@needs_ffmpeg
def test_a_draft_is_made_at_half_size_with_the_same_cut_in(tmp_path):
    film, result = _film(tmp_path, CutIn(seconds=1.5, color=BAR), draft=True)
    assert ffmpeg_size(film) == (SIZE[0] // 2, SIZE[1] // 2) and abs(result["measured_seconds"] - 7.0) < 0.2
    assert _near(_frame_rgb(film, 1.0, "crop=10:10:40:75"), (255, 0, 0)) and _near(_frame_rgb(film, 2.75, "crop=10:10:40:75"), (0, 0, 255)) and _near(_frame_rgb(film, 4.25, "crop=10:10:40:75"), (255, 0, 0))


def ffmpeg_size(film: Path) -> tuple[int, int]:
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(film)], capture_output=True, text=True, check=True).stdout.strip()
    width, height = probe.split(",")
    return int(width), int(height)


@needs_ffmpeg
def test_a_screen_still_up_when_the_film_ends_goes_down_with_the_films_fade_out(tmp_path):
    red = _colour(tmp_path / "red.png", "red")
    shot = _picture(tmp_path / "screen.png", "blue")
    voice = Line("a", _tone(tmp_path / "a.wav", 2.0, 440), 2.0)
    shots = [Shot("a", red, lines=[voice], lead=0, gap=0, tail=0), Shot("b", shot, lines=[Line("b", _tone(tmp_path / "b.wav", 1.0, 880), 1.0)], lead=0, gap=0, tail=0, hold=4.0, cut_in=CutIn(seconds=4.0, color=BAR))]
    film = tmp_path / "film.mp4"
    result = build.render(Manifest("t", SIZE, 24, shots, loudnorm=False, end_transition="fade", end_transition_seconds=1.0), film)
    assert abs(result["measured_seconds"] - 6.0) < 0.2  # 2 + 4: the film waits for the screen
    assert _near(_frame_rgb(film, 4.0), (0, 0, 255)) and sum(_frame_rgb(film, 5.9)) < 90  # blue, then down to black as the film ends


def _last_screen_film(tmp_path: Path, **film) -> tuple[Path, dict]:
    """red (a: 2 s) | a screen (b: 1 s of words, up 4 s, cross-fading 0.4 s each way) that is still up when the film ends: 2 + 4 = 6 s."""
    red = _colour(tmp_path / "red.png", "red")
    shot = _picture(tmp_path / "screen.png", "blue")
    shots = [
        Shot("a", red, lines=[Line("a", _tone(tmp_path / "a.wav", 2.0, 440), 2.0)], lead=0, gap=0, tail=0),
        Shot("b", shot, lines=[Line("b", _tone(tmp_path / "b.wav", 1.0, 880), 1.0)], lead=0, gap=0, tail=0, hold=4.0, cut_in=CutIn(seconds=4.0, fade=0.4, color=BAR)),
    ]
    out = tmp_path / "film.mp4"
    return out, build.render(Manifest("t", SIZE, 24, shots, loudnorm=False, **film), out)


@needs_ffmpeg
def test_a_screen_still_up_when_the_film_ends_stays_up_to_the_last_frame_instead_of_cross_fading_out_onto_the_picture_before_it(tmp_path):
    film, result = _last_screen_film(tmp_path)
    assert abs(result["measured_seconds"] - 6.0) < 0.2  # the film waits for the screen
    assert _near(_frame_rgb(film, 1.5), (255, 0, 0))  # the picture before it
    assert _near(_frame_rgb(film, 2.2), (128, 0, 128), slack=45)  # the cross-fade IN is there: half red, half blue
    assert _near(_frame_rgb(film, 3.5), (0, 0, 255))
    assert _near(_frame_rgb(film, 5.8), (0, 0, 255))  # 0.2 s before the end: the screen, not a blend with the red under it
    assert _near(_frame_rgb(film, 5.95), (0, 0, 255))  # and the last frame still is


@needs_ffmpeg
def test_the_films_end_fade_takes_the_last_screen_down_to_black_with_no_picture_before_it_showing_through(tmp_path):
    film, _ = _last_screen_film(tmp_path, end_transition="fade", end_transition_seconds=1.0)
    assert _near(_frame_rgb(film, 4.5), (0, 0, 255))  # before the fade starts
    near_end = _frame_rgb(film, 5.8)  # a fifth of the fade is left: the screen's blue, dark, with no red in it
    assert 0 < near_end[2] < 120 and near_end[0] < 25 and near_end[1] < 25, near_end
    assert sum(_frame_rgb(film, 5.95)) < 60  # down to black as the film ends


@needs_ffmpeg
def test_a_screen_that_goes_before_the_film_ends_still_cross_fades_out_onto_the_picture_before_it(tmp_path):
    red, green = _colour(tmp_path / "red.png", "red"), _colour(tmp_path / "green.png", "green")
    shot = _picture(tmp_path / "screen.png", "blue")
    shots = [
        Shot("a", red, lines=[Line("a", _tone(tmp_path / "a.wav", 2.0, 440), 2.0)], lead=0, gap=0, tail=0),
        Shot("b", shot, lines=[Line("b", _tone(tmp_path / "b.wav", 1.0, 880), 1.0)], lead=0, gap=0, tail=0, hold=1.0, cut_in=CutIn(seconds=1.0, fade=0.4, color=BAR)),
        Shot("c", green, lines=[Line("c", _tone(tmp_path / "c.wav", 3.0, 660), 3.0)], lead=0, gap=0, tail=0),
    ]
    film = tmp_path / "film.mp4"
    build.render(Manifest("t", SIZE, 24, shots, loudnorm=False), film)  # the screen is up from 2.0 to 3.0, the film runs to 6.0
    assert _near(_frame_rgb(film, 2.5), (0, 0, 255))
    assert _near(_frame_rgb(film, 2.8), (128, 0, 128), slack=45)  # half-way through the cross-fade out (2.6 to 3.0), over the red running on underneath
    assert _near(_frame_rgb(film, 3.5), (0, 128, 0))  # then the beat after it


@needs_ffmpeg
def test_the_filmstrip_shows_the_picture_before_a_cut_in_with_the_cut_ins_words_said_over_it(tmp_path):
    from storyrender import filmstrip

    red, green = _colour(tmp_path / "red.png", "red"), _colour(tmp_path / "green.png", "green")
    shots = [
        Shot("b01", red, lines=[Line("one", duration=2.0)], lead=0, gap=0, tail=0),
        Shot("b02", red, lines=[Line("two", duration=3.0)], lead=0, gap=0, tail=0, cut_in=CutIn(seconds=1.0)),
        Shot("b03", green, lines=[Line("three", duration=1.0)], lead=0, gap=0, tail=0),
    ]
    page = filmstrip.make(Manifest("t", SIZE, 24, shots), tmp_path / "w", audio_url="cut.mp3")
    import json
    import re

    listed = json.loads(re.search(r"const SHOTS=(\[.*?\]);", Path(page["html"]).read_text(), re.S).group(1))
    assert [(s["id"], s["start"], s["duration"], [x["text"] for x in s["lines"]]) for s in listed] == [("b01", 0, 5, ["one", "two"]), ("b03", 5, 1, ["three"])]


@needs_ffmpeg
def test_the_transition_into_the_beat_after_a_cut_in_is_between_the_picture_before_it_and_that_beat(tmp_path):
    red, green = _colour(tmp_path / "red.png", "red"), _colour(tmp_path / "green.png", "green")
    shot = _picture(tmp_path / "screen.png", "blue")
    line = lambda name, seconds, hz: Line(name, _tone(tmp_path / f"{name}.wav", seconds, hz), seconds)  # noqa: E731
    shots = [
        Shot("a", red, lines=[line("a", 2.0, 440)], lead=0, gap=0, tail=0, move_to=manifest.Move()),
        Shot("b", shot, lines=[line("b", 3.0, 880)], lead=0, gap=0, tail=0, cut_in=CutIn(seconds=1.0, color=BAR)),
        Shot("c", green, lines=[line("c", 2.0, 660)], lead=0, gap=0, tail=0, move_to=manifest.Move(), transition="dissolve", transition_seconds=1.0),
    ]
    film = tmp_path / "film.mp4"
    result = build.render(Manifest("t", SIZE, 24, shots, loudnorm=False), film)
    assert abs(result["measured_seconds"] - 7.0) < 0.2
    mixed = _frame_rgb(film, 5.0)  # the dissolve is 4.5 to 5.5, red into green
    assert 60 < mixed[0] < 200 and 40 < mixed[1] < 140, mixed
    assert _near(_frame_rgb(film, 4.0), (255, 0, 0)) and _near(_frame_rgb(film, 6.0), (0, 128, 0))

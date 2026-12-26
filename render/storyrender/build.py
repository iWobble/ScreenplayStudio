"""Assemble: a still per shot moved by its focal path, the shots' audio mixed on one timeline, captions burned in, one mp4 out.

Per shot a silent clip (zoompan over the still, eased) as long as its picture is up; the narration as one wav (per shot and joined
without re-encoding when each shot's sound stays inside its picture, else every line and sound effect laid on the film's own clock, so a
voice runs on across a picture change); then a single final encode that burns
the captions, adds the music bed under everything, normalises loudness and muxes. ffmpeg runs in a temp folder so the
caption file needs no path escaping.
"""

import functools
import math
import re
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import camera, captions, ffmpeg
from . import clip as clips
from .manifest import CUT_IN_AT_END, MAX_SHORT_SECONDS, Ambience, Manifest, Move, Overlay, PlannedShot, Rock, Shot, Timeline, plan

SUPERSAMPLE = 4  # zoompan steps in whole pixels of the picture it moves over: on 4x the frame a slow move is 0.25-pixel steps, where 2x showed a faint jitter
SAMPLE_RATE = 48000


def zoompan_filter(planned: PlannedShot, size: tuple[int, int], fps: int) -> str:
    """cover-fit the still to the frame, then ease the camera from the shot's first position to its second (and rock it, when the shot says so)."""
    width, height = size
    frames = max(2, round(planned.duration * fps))
    a, b = planned.shot.move_from, planned.shot.move_to
    rock = planned.shot.rock
    freezes = [(at, float(cue.get("seconds") or camera.LOOK_DEFAULTS["freeze"][1])) for at, cue in planned.looks if cue["kind"] == "freeze"]
    on = _held("on", fps, freezes)  # the frame count, held still while a freeze lasts (v218); `on` itself when there is none
    p = f"(0.5-0.5*cos(PI*{on}/{frames - 1}))"  # eased 0 → 1 over the shot

    def mix(x: float, y: float) -> str:
        return f"({x}+({y}-{x})*{p})"

    zoom = mix(a.zoom, b.zoom)
    cx, cy = mix(a.x, b.x), mix(a.y, b.y)
    if planned.camera:
        cues = [(at - sum(min(max(at - f, 0.0), s) for f, s in freezes), cue) for at, cue in planned.camera] if freezes else planned.camera
        zoom, cx, cy = camera_cues(cues, fps, zoom, cx, cy, on=on)
    if rock and rock.heave:
        cy = f"({cy}+{rock.heave}*sin(2*PI*({planned.start:.4f}+{on}/{fps})/{rock.seconds * HEAVE_PERIOD:.4f}))"  # rises and falls a little out of step with the roll
    x = f"max(0,min(iw-iw/({zoom}),{cx}*iw-iw/(2*{zoom})))"
    y = f"max(0,min(ih-ih/({zoom}),{cy}*ih-ih/(2*{zoom})))"
    big = (width * SUPERSAMPLE, height * SUPERSAMPLE)
    chain = (
        f"scale={big[0]}:{big[1]}:force_original_aspect_ratio=increase,crop={big[0]}:{big[1]},"
        f"zoompan=z='{zoom}':x='{x}':y='{y}':d=1:s={width}x{height}:fps={fps}"
    )
    if rock and rock.degrees:
        chain += f",{rock_filter(rock, planned.start, size, clock=_held('t', 1, freezes))}"
    return chain + ",format=yuv420p"


def _held(clock: str, fps: int, freezes: list[tuple[float, float]]) -> str:
    """A clock (`on`, frames; or `t`, seconds with fps 1) that stands still for each freeze's seconds from its start, then runs on from where it
    stopped: the camera's move holds and carries on (v218)."""
    if not freezes:
        return clock
    now = clock if fps == 1 else f"{clock}/{fps}"
    held = "+".join(f"clip({now}-{at:.4f},0,{seconds:g})" for at, seconds in freezes)
    return f"({clock}-{fps}*({held}))"


def _bump(t: str, attack: float, release: float) -> str:
    """0, easing up to 1 over `attack` seconds from t = 0 and back to 0 over `release`: 0 outside that window."""
    return f"if(lt({t},0),0,if(lt({t},{attack:g}),0.5-0.5*cos(PI*{t}/{attack:g}),if(lt({t},{attack + release:g}),0.5+0.5*cos(PI*({t}-{attack:g})/{release:g}),0)))"


def _rise(t: str, seconds: float) -> str:
    """0 before t = 0, easing up to 1 over `seconds`, then 1."""
    return f"if(lt({t},0),0,if(lt({t},{seconds:g}),0.5-0.5*cos(PI*{t}/{seconds:g}),1))"


def camera_cues(cues: list[tuple[float, dict]], fps: int, zoom: str, cx: str, cy: str, *, on: str = "on") -> tuple[str, str, str]:
    """The zoompan zoom and centre with the camera cues on words added (v212), each a term that is 0 outside its own short window, on top of the
    shot's own move: a punch multiplies the zoom by up to its amount and settles back; a shake moves the centre by a share of the frame that dies
    away; a nudge zooms in a little and drifts the centre toward its point, and stays. Only ever closer (zoom >= 1), and the x/y clamp after this
    keeps the frame inside the picture however near an edge or a clip's end a cue falls.

    A shake, a sway and a whip-pan slide the frame across the picture, which at zoom 1 leaves it nowhere to go: the clamp flattened a shake to a
    pixel, whatever its amount. So each also zooms in, for as long as it lasts, just enough to make room for its own slide (v218): 1 + 2 × its
    share of the frame, then settles back."""
    grow, shake_x, shake_y, drift_x, drift_y = [], [], [], [], []
    for at, cue in cues:
        t = f"({on}/{fps}-{at:.4f})"
        if cue["kind"] == "punch":
            grow.append(f"{float(cue.get('amount') or camera.PUNCH) - 1:.4f}*{_bump(t, camera.PUNCH_ATTACK, camera.PUNCH_RELEASE)}")
        elif cue["kind"] == "shake":
            amp = float(cue.get("amount") if cue.get("amount") is not None else camera.SHAKE) / 100
            fading = f"{amp:.4f}*exp(-{t}/{camera.SHAKE_DECAY:g})"
            shake_x.append(f"if(between({t},0,{camera.SHAKE_SECONDS:g}),{fading}*sin(2*PI*{camera.SHAKE_HZ[0]:g}*{t}),0)")
            shake_y.append(f"if(between({t},0,{camera.SHAKE_SECONDS:g}),{fading}*sin(2*PI*{camera.SHAKE_HZ[1]:g}*{t}+1),0)")
            grow.append(f"{2 * amp:.4f}*{_bump(t, camera.ROOM_ATTACK, camera.SHAKE_SECONDS)}")  # the room it slides in
        elif cue["kind"] == "sway":
            amp = float(cue.get("amount") if cue.get("amount") is not None else camera.SWAY) / 100
            dying = f"{amp:.4f}*{_bump(t, camera.ROOM_ATTACK, float(cue.get('seconds') or camera.SWAY_SECONDS))}"
            shake_x.append(f"{dying}*sin(2*PI*{camera.SWAY_HZ[0]:g}*{t})")
            shake_y.append(f"0.6*{dying}*sin(2*PI*{camera.SWAY_HZ[1]:g}*{t}+1)")
            grow.append(f"2*{dying}")
        elif cue["kind"] == "whip-pan":
            amp = float(cue.get("amount") if cue.get("amount") is not None else camera.WHIP)
            sweep = f"{amp:.4f}*{_bump(t, camera.WHIP_OUT, camera.WHIP_BACK)}"
            shake_x.append(f"{-1 if float(cue.get('x') or 1) < 0 else 1}*{sweep}")
            grow.append(f"2*{sweep}")
        elif cue["kind"] == "nudge":
            ease = _rise(t, camera.NUDGE_SECONDS)
            grow.append(f"{camera.NUDGE_ZOOM - 1:.4f}*{ease}")
            drift_x.append(f"{camera.NUDGE_SHARE}*({float(cue['x']):.4f}-{cx})*{ease}")
            drift_y.append(f"{camera.NUDGE_SHARE}*({float(cue['y']):.4f}-{cy})*{ease}")
    if grow:
        zoom = f"({zoom})*(1+{'+'.join(grow)})"
    # a drift is a share of the picture; a shake, of the frame, which on the picture is less the closer the camera is
    cx = f"({cx}{''.join('+' + d for d in drift_x)}{f'+({chr(43).join(shake_x)})/({zoom})' if shake_x else ''})" if drift_x or shake_x else cx
    cy = f"({cy}{''.join('+' + d for d in drift_y)}{f'+({chr(43).join(shake_y)})/({zoom})' if shake_y else ''})" if drift_y or shake_y else cy
    return zoom, cx, cy


def _layer(n: int, made: str, at: float, seconds: float) -> str:
    """The picture with a copy of itself, changed by `made` and fading by its own alpha, laid over it while `at` to `at + seconds` lasts."""
    return f"split[k{n}a][k{n}b];[k{n}b]{made}[k{n}c];[k{n}a][k{n}c]overlay=enable='between(t,{at:.4f},{at + seconds:.4f})'"


def looks_filter(planned: PlannedShot, size: tuple[int, int]) -> str:
    """The filters (joined by commas, or nothing) for the looks on words that fall while this shot's picture is up (v218), on the shot's own clock:
    each changes the picture for its window only, and none changes the clip's length. Also the streak of motion blur on a whip-pan's sweep."""
    width = size[0]
    parts: list[str] = []
    for n, (at, cue) in enumerate(planned.looks):
        kind = cue["kind"]
        amount_default, seconds_default, colour_default = camera.LOOK_DEFAULTS[kind]
        amount = float(cue["amount"]) if cue.get("amount") is not None else amount_default
        seconds = float(cue["seconds"]) if cue.get("seconds") is not None else seconds_default
        colour = str(cue.get("color") or colour_default or "")
        if kind in ("flash", "burn", "dip"):
            rise = min(camera.FLASH_RISE, seconds / 3) if kind != "dip" else seconds / 2
            paint = f"drawbox=x=0:y=0:w=iw:h=ih:color={camera.FLASHES[colour]}:t=fill,format=rgba,colorchannelmixer=aa={amount:.3f}"
            fades = f"fade=t=in:st={at:.4f}:d={rise:.4f}:alpha=1,fade=t=out:st={at + rise:.4f}:d={seconds - rise:.4f}:alpha=1"
            parts.append(_layer(n, f"{paint},{fades}", at, seconds))
        elif kind == "tint":
            matrix = camera.TINTS[colour]
            mixed = [[(1 - amount) * (i == j) + amount * matrix[i][j] for j in range(3)] for i in range(3)]
            gains = ":".join(f"{'rgb'[i]}{'rgb'[j]}={mixed[i][j]:.4f}" for i in range(3) for j in range(3))
            until = f"between(t,{at:.4f},{at + seconds:.4f})" if seconds else f"gte(t,{at:.4f})"
            parts.append(f"colorchannelmixer={gains}:enable='{until}'")
        elif kind == "blur":
            sigma = max(0.5, amount * width / 30)
            parts.append(_layer(n, f"gblur=sigma={sigma:.2f},format=rgba,fade=t=out:st={at:.4f}:d={seconds:.4f}:alpha=1", at, seconds))
        elif kind == "vignette":
            rise = min(0.3, seconds / 3)
            angle = f"{0.25 + amount:.3f}*{_bump(f'(t-{at:.4f})', rise, seconds - rise)}"
            parts.append(f"vignette=angle='{angle}':eval=frame:enable='between(t,{at:.4f},{at + seconds:.4f})'")
        elif kind == "glitch":
            k, third = max(2, round(width * 0.025)), seconds / 3
            for i, shift in enumerate((f"rh={k}:bh=-{k}", f"rh=-{k}:gh={k // 2}:rv={k // 2}:gv={k // 2}:bv={k // 2}", f"bh={k}:gv=-{k // 2}")):
                parts.append(f"rgbashift={shift}:enable='between(t,{at + i * third:.4f},{at + (i + 1) * third:.4f})'")
    for at, cue in planned.camera:
        if cue["kind"] == "whip-pan":
            streak = max(3, round(width * 0.05 * float(cue.get("amount") or camera.WHIP) / camera.WHIP))
            parts.append(f"avgblur=sizeX={streak}:sizeY=1:enable='between(t,{at + 0.02:.4f},{at + camera.WHIP_OUT + 0.08:.4f})'")
    return ",".join(parts)


HEAVE_PERIOD = 0.8  # the heave runs a little faster than the roll, so the two do not move as one


def rock_filter(rock: Rock, start: float, size: tuple[int, int], *, clock: str = "t") -> str:
    """The roll: the frame is scaled up just enough that, turned as far as it goes, it still covers the frame (no black corners), rolled by a sine on the film's
    clock (`start` seconds in, so a rocking carries on across cuts), and cut back to the frame."""
    width, height = size
    most = math.radians(rock.degrees)
    cover = max((width * math.cos(most) + height * math.sin(most)) / width, (width * math.sin(most) + height * math.cos(most)) / height)
    wide, high = 2 * math.ceil(width * cover / 2), 2 * math.ceil(height * cover / 2)
    angle = f"{most:.5f}*sin(2*PI*({start:.4f}+{clock})/{rock.seconds:g})"
    return f"scale={wide}:{high},rotate=a='{angle}':ow=iw:oh=ih:c=black,crop={width}:{height}"


BLEND_FILTERS = {"screen": "screen", "multiply": "multiply", "overlay": "overlay", "lighten": "lighten", "addition": "addition"}


STILL_PICTURES = (".png", ".jpg", ".jpeg", ".webp")  # one picture, held for the whole shot
ANIMATED_PICTURES = (".gif", ".apng")  # a short animation (typed-out text): played once and held on its last frame, unless asked to loop
NEUTRAL = {"screen": "black", "lighten": "black", "addition": "black", "multiply": "white", "overlay": "0x808080"}  # what a blend leaves the picture as it was


def plays_once(overlay: Overlay) -> bool:
    """Whether the overlay plays through once and holds its last frame (an animated picture, by default) rather than looping (a video)."""
    return overlay.play == "once" or (overlay.play == "" and overlay.video.suffix.lower() in ANIMATED_PICTURES)


def overlay_filter(overlay: Overlay, size: tuple[int, int], fps: int, duration: float = 0.0) -> str:
    """The filter graph part that lays the overlay ([1:v]) over the still's clip ([base]) and leaves the result as [v]. The overlay is cover-fitted
    to the frame. `normal` keeps its own transparency (and fades it by `opacity`); the other blends need no alpha at all. It starts after `delay`
    seconds and fades in and out over `fade` (to nothing for `normal`, to the colour the blend leaves alone for the others)."""
    width, height = size
    once = plays_once(overlay) and overlay.video.suffix.lower() not in STILL_PICTURES
    # a finite overlay that is done before the shot is: hold its last frame, and let the clip's own frame count end the picture
    ends = ":shortest=0:eof_action=repeat" if once else ":shortest=1"
    prepared = f"[1:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps={fps}"
    in_at, out_at = overlay.delay, max(overlay.delay, duration - overlay.fade)
    if overlay.blend == "normal":
        steps = [prepared, "format=rgba"]
        if overlay.delay > 0:
            steps.append(f"tpad=start_mode=add:start_duration={overlay.delay:.3f}:color=black@0")
        if overlay.fade > 0 and duration > 0:
            steps += [f"fade=t=in:st={in_at:.3f}:d={overlay.fade:.3f}:alpha=1", f"fade=t=out:st={out_at:.3f}:d={overlay.fade:.3f}:alpha=1"]
        if overlay.opacity < 1:
            steps.append(f"colorchannelmixer=aa={overlay.opacity:.3f}")
        return f"{','.join(steps)}[ov];[base]format=rgba[b];[b][ov]overlay=format=auto{ends},format=yuv420p[v]"
    neutral = NEUTRAL[overlay.blend]
    steps = [prepared]
    if overlay.delay > 0:
        steps.append(f"tpad=start_mode=add:start_duration={overlay.delay:.3f}:color={neutral}")
    if overlay.fade > 0 and duration > 0:
        steps += [f"fade=t=in:st={in_at:.3f}:d={overlay.fade:.3f}:color={neutral}", f"fade=t=out:st={out_at:.3f}:d={overlay.fade:.3f}:color={neutral}"]
    mode = BLEND_FILTERS[overlay.blend]
    return f"{','.join(steps)},format=gbrp[ov];[base]format=gbrp[b];[b][ov]blend=all_mode={mode}:all_opacity={overlay.opacity:.3f}{ends},format=yuv420p[v]"


@functools.lru_cache(maxsize=None)
def _has_decoder(name: str) -> bool:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-decoders"], capture_output=True, text=True)
    return any(line.split()[1:2] == [name] for line in done.stdout.splitlines())


def _overlay_input(overlay: Overlay, fps: int = 30) -> list[str]:
    """Input arguments for the overlay: a still picture held without end; an animation or video looped without end (the clip's length decides) or,
    to play once, left to finish; and a WebM read with the VP9 decoder that keeps its transparency (ffmpeg's built-in one drops it)."""
    suffix = overlay.video.suffix.lower()
    if suffix in STILL_PICTURES:
        return ["-loop", "1", "-framerate", str(fps), "-i", str(overlay.video)]
    keep_alpha = ["-c:v", "libvpx-vp9"] if suffix == ".webm" and _has_decoder("libvpx-vp9") else []
    return [*([] if plays_once(overlay) else ["-stream_loop", "-1"]), *keep_alpha, "-i", str(overlay.video)]


def clip_frames(planned: PlannedShot, fps: int) -> int:
    """How many frames a shot's clip has: what the clip, its trims and its transitions are all counted in, so a film's length never drifts."""
    return max(2, round(planned.duration * fps))


@dataclass
class Edges:
    """What a shot's two ends do, in frames: `dip_in` / `dip_out` frames of fade from and to black inside the clip; `blend_in` / `blend_out` frames
    that a dissolve takes from this shot's two ends (the dissolve itself is a short segment of its own, see `_dissolve`)."""

    dip_in: int = 0
    dip_out: int = 0
    blend_in: int = 0
    blend_out: int = 0


def edges_of(timeline: Timeline, fps: int, end_fade: float = 0.0) -> list[Edges]:
    """Per shot, the effect of the transitions around it. A transition is *into* a shot, from the one before, and one never takes more than half of
    either shot. Cuts do nothing; a fade splits its time over the two shots; a dissolve takes half from each. Nothing comes before the first shot, so
    its transition (FADE IN:) is a fade up from black over its whole length; `end_fade` seconds is the last shot's fade down to black (FADE OUT.)."""
    shots = timeline.pictures  # a cut-in has no turn of its own: the transitions are between the pictures
    edges = [Edges() for _ in shots]
    opening = shots[0].shot if shots else None
    if opening is not None and opening.transition != "cut" and opening.transition_seconds > 0:
        edges[0].dip_in = max(0, min(round(opening.transition_seconds * fps), (clip_frames(shots[0], fps) - 1) // 2))
    for k in range(1, len(shots)):
        shot = shots[k].shot
        if shot.transition == "cut" or shot.transition_seconds <= 0:
            continue
        half = round(shot.transition_seconds * fps / 2)
        half = min(half, (clip_frames(shots[k - 1], fps) - 1) // 2, (clip_frames(shots[k], fps) - 1) // 2)  # both sides of a shot may take at most all but one of its frames
        if half < 1:
            continue
        if shot.transition == "fade":
            edges[k - 1].dip_out, edges[k].dip_in = half, half
        else:
            edges[k - 1].blend_out, edges[k].blend_in = half, half
    if shots and end_fade > 0:
        left = clip_frames(shots[-1], fps) - 1 - edges[-1].dip_in - edges[-1].blend_in  # what the way into the last shot has not taken, less a frame
        edges[-1].dip_out = max(0, min(round(end_fade * fps), left))
    return edges


def _dips(edge: Edges, frames: int, fps: int) -> str:
    """The fade filters for a clip whose ends dip to black, or nothing."""
    parts = []
    if edge.dip_in:
        parts.append(f"fade=t=in:st=0:d={edge.dip_in / fps:.4f}")
    if edge.dip_out:
        parts.append(f"fade=t=out:st={(frames - edge.dip_out) / fps:.4f}:d={edge.dip_out / fps:.4f}")
    return ",".join(parts)


def _clip(planned: PlannedShot, size, fps, out: Path, *, draft: bool, edge: Edges | None = None) -> None:
    frames = str(max(2, round(planned.duration * fps)))
    dips = _dips(edge, int(frames), fps) if edge else ""
    looks = looks_filter(planned, size)  # over the whole picture, its overlay too, and under the fades of its transitions
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", str(fps), "-t", f"{planned.duration:.3f}", "-i", str(planned.shot.still)]
    if planned.shot.clip is not None:  # the author's clip in a corner, over the still and its overlay, under the dips (clip.py)
        graph = f"[0:v]{zoompan_filter(planned, size, fps)}[base];{overlay_filter(planned.shot.overlay, size, fps, planned.duration)}" if planned.shot.overlay else f"[0:v]{zoompan_filter(planned, size, fps)}[v]"
        cmd += [*(_overlay_input(planned.shot.overlay, fps) if planned.shot.overlay else []), "-i", str(planned.shot.clip.video)]
        graph += ";" + clips.video_filter(planned.shot.clip, 2 if planned.shot.overlay else 1, size, fps, planned.duration, "[v]", "[vc]")
        after = ",".join(x for x in (looks, dips) if x)  # the looks on words over the whole frame, the clip too, then the transitions' fades
        cmd += ["-filter_complex", graph + (f";[vc]{after}[vd]" if after else ""), "-map", "[vd]" if after else "[vc]"]
    elif planned.shot.overlay is not None:
        cmd += _overlay_input(planned.shot.overlay, fps)
        graph = f"[0:v]{zoompan_filter(planned, size, fps)}[base];{overlay_filter(planned.shot.overlay, size, fps, planned.duration)}"
        after = ",".join(x for x in (looks, dips) if x)
        if after:
            graph += f";[v]{after}[vd]"
        cmd += ["-filter_complex", graph, "-map", "[vd]" if after else "[v]"]
    else:
        cmd += ["-vf", zoompan_filter(planned, size, fps) + (f",{looks}" if looks else "") + (f",{dips}" if dips else "")]
    cmd += ["-frames:v", frames, "-c:v", "libx264", "-preset", "ultrafast" if draft else "veryfast", "-crf", "20" if draft else "12", "-an", str(out)]
    ffmpeg.run(cmd)


def _cut(line) -> str:
    """The filter that takes a line out of a longer take (empty when it is the whole file)."""
    if not line.start and line.end is None:
        return ""
    end = f":end={line.end:.4f}" if line.end is not None else ""
    return f"atrim=start={line.start:.4f}{end},asetpts=PTS-STARTPTS,"


def fades(length: float, fade_in: float = 0.0, fade_out: float = 0.0) -> str:
    """ffmpeg filters (with a trailing comma, or nothing) that fade a sound in over `fade_in` seconds and out over `fade_out`, each held to at most
    half the sound so the two never overlap. A sound with no fades gets none."""
    half = max(length, 0.0) / 2
    parts = []
    if fade_in > 0:
        parts.append(f"afade=t=in:st=0:d={min(fade_in, half):.3f}")
    if fade_out > 0:
        d = min(fade_out, half)
        parts.append(f"afade=t=out:st={max(length, 0.0) - d:.3f}:d={d:.3f}")
    return ",".join(parts) + "," if parts else ""


TRIM_FADE = 1.2  # seconds a trimmed sound effect fades out over (v242): it is cut short, so it is eased out, not chopped
Piece = tuple[Path, float, float, str, str, float]  # file, seconds into the film, volume, its cut, its filters, its length


def _pieces(planned: PlannedShot, silences: list[tuple[float, dict]] | None = None) -> list[Piece]:
    """A shot's sounds with where each starts on the film: its lines, and its sound effects counted from where its sound starts. A sound effect
    goes quiet with the beds through dead air (`silences`, v219), unless it starts with it: the cue's own sound rings out into the silence."""
    effects = [(fx, planned.audio_start + (planned.sfx_at[i] if i < len(planned.sfx_at) else max(fx.at, -planned.audio_start))) for i, fx in enumerate(planned.shot.sfx)]
    return [(p.line.audio, p.start, p.line.volume, _cut(p.line), f"lowpass=f={MUFFLE_HZ}," if p.line.muffled else "", p.line.duration) for p in planned.lines if p.line.audio] + [
        (fx.audio, at, fx.volume, f"atrim=end={fx.trim:.4f},asetpts=PTS-STARTPTS," if fx.trim else "", fades(fx.duration, fx.fade_in, max(fx.fade_out, TRIM_FADE) if fx.trim else fx.fade_out) + _hushed(silences, at, fx.duration), fx.duration) for fx, at in effects
    ] + ([(c.video, planned.start, c.volume, clips.audio_cut(c), "", c.duration)] if not planned.cut_in and clips.heard(c := planned.shot.clip) else [])  # the clip's sound, with its picture (one that cuts in plays without it)


SAME_MOMENT = 0.05  # seconds: a sound that starts this close to dead air starts with it (the cue's own sound), and is not silenced


def _hushed(silences: list[tuple[float, dict]] | None, at: float, length: float) -> str:
    """The volume filter (with a trailing comma, or nothing) that silences a sound starting `at` seconds into the film through each dead air it
    overlaps, on the sound's own clock; not one it starts with."""
    caught = [
        (when, cue) for when, cue in silences or []
        if cue["kind"] == "dead-air" and abs(at - when) > SAME_MOMENT and when < at + length and at < when + _lasts(cue) + camera.MIX_RAMPS["dead-air"][1]
    ]  # fmt: skip
    gain = mix_gain(caught, ("dead-air",))
    return f"volume='{_shifted(gain, at)}':eval=frame," if gain else ""


def _lasts(cue: dict) -> float:
    return float(cue["seconds"]) if cue.get("seconds") is not None else camera.MIX_DEFAULTS[cue["kind"]][1]


def mix_gain(cues: list[tuple[float, dict]], kinds: tuple[str, ...]) -> str | None:
    """The gain over the film (an ffmpeg expression in t, film seconds) of the mix cues of these kinds (v219): 1, going down to each cue's level
    (0 for dead air, its amount for a duck) at its word, held for its seconds and back. None when there are none, so nothing changes."""
    terms = []
    for at, cue in cues:
        if cue["kind"] not in kinds:
            continue
        level = float(cue["amount"]) if cue.get("amount") is not None else camera.MIX_DEFAULTS[cue["kind"]][0]
        seconds = _lasts(cue)
        down, up = camera.MIX_RAMPS[cue["kind"]]
        terms.append(f"(1-{1 - level:.4f}*min(clip((t-{at:.4f})/{down:g},0,1),clip(({at + seconds + up:.4f}-t)/{up:g},0,1)))")
    return "*".join(terms) or None


def _mix(pieces: list[tuple[Path, float, float, str, str]], length: float, out: Path) -> None:
    """One wav, exactly `length` seconds: each piece delayed to its place (seconds from the wav's start)."""
    inputs: list[str] = []
    chains: list[str] = []
    labels: list[str] = []
    for n, (file, at, volume, cut, fade) in enumerate(pieces):
        inputs += ["-i", str(file)]
        chains.append(
            f"[{n}:a]{cut}aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,{fade}adelay={round(max(at, 0) * 1000)}:all=1,volume={volume}[a{n}]"
        )
        labels.append(f"[a{n}]")
    if not pieces:
        ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo", "-t", f"{length:.3f}", str(out)])
        return
    mix = f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,apad=whole_dur={length:.3f},atrim=0:{length:.3f}[out]"
    # The mix is padded to exactly the planned length (`whole_dur`), never endless: a bare `apad` followed by `atrim` did not end the stream on some ffmpeg builds
    # (CI's), so it ran until the disk was full. The output is also bounded by `-t`, and ffmpeg never waits on a keyboard.
    ffmpeg.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join([*chains, mix]), "-map", "[out]", "-ar", str(SAMPLE_RATE), "-t", f"{length:.3f}", str(out)])


def _narration(planned: PlannedShot, out: Path, silences: list[tuple[float, dict]] | None = None) -> None:
    """One wav, exactly the shot's (picture's) length: its lines and sound effects delayed into place."""
    _mix([(file, at - planned.start, volume, cut, fade) for file, at, volume, cut, fade, _ in _pieces(planned, silences)], planned.duration, out)


def stays_in_its_shot(timeline: Timeline) -> bool:
    """Whether every shot's sound lies inside its own picture: then each shot's sound is made on its own and the shots are joined, as they always were.
    A picture lead (the next picture comes while a line is still spoken) or a nudge (a line reaching back into the shot before) makes it cross."""
    return all(
        planned.start - 1e-6 <= at and at + length <= planned.start + planned.duration + 1e-6
        for planned in timeline.shots
        for _, at, _, _, _, length in _pieces(planned)
    )


MIX_INPUTS = 32  # sounds mixed in one ffmpeg run when the film's sound is laid on its own clock; more are mixed in groups, then the groups together


def narration(timeline: Timeline, work: Path) -> Path:
    """The film's spoken lines and sound effects as one wav, exactly the film's length (`work/narration.wav`). When each shot's sound stays inside its
    picture, per shot and joined (as it always was); else laid on the film's own clock, each sound at its place, so a voice runs on across a cut."""
    out = work / "narration.wav"
    if not timeline.cut_ins and stays_in_its_shot(timeline):  # a cut-in's words lie outside any picture of its own: the sound is laid on the film's clock
        wavs = []
        for i, planned in enumerate(timeline.shots):
            wav = work / f"narration{i:03d}.wav"
            _narration(planned, wav, timeline.mix)
            wavs.append(wav)
        _join(wavs, out, work, kind="audio")
        return out
    pieces = [piece[:5] for planned in timeline.shots for piece in _pieces(planned, timeline.mix)]
    groups = [pieces[i : i + MIX_INPUTS] for i in range(0, len(pieces), MIX_INPUTS)] or [[]]
    if len(groups) == 1:
        _mix(groups[0], timeline.duration, out)
        return out
    parts = []
    for n, group in enumerate(groups):
        part = work / f"narration-part{n:03d}.wav"
        _mix(group, timeline.duration, part)
        parts.append((part, 0.0, 1.0, "", ""))
    _mix(parts, timeline.duration, out)
    return out


MUFFLE_HZ = 700  # heard through a wall: the highs go, the low wash of the sea stays
BED_FADE = 0.6  # seconds a bed fades in or out where the place changes (neighbouring beds overlap by half of it: a crossfade)


@dataclass
class Bed:
    """One continuous run of an ambience under consecutive shots, with the level each shot asks for."""

    ambience: Ambience
    start: float
    end: float
    levels: list[tuple[float, float, float]] = field(default_factory=list)  # (from, to, volume) in timeline seconds
    level_expr: str | None = None  # the whole level over time, when it eases between shots (the story's bed, a scene turns it down): film seconds
    muffle_expr: str | None = None  # 0 (heard as it is) to 1 (heard from inside) over time: the bed crossfades between the two, so there is no seam
    over: bool = False  # a beat's own bed, laid over its scene's (which runs on under it)


def beds(timeline: Timeline) -> list[Bed]:
    """Group consecutive shots that share an ambience (same sound, same muffling) into one bed each. The level can change shot to shot
    inside a bed (the cabin goes quiet for the letters) without the sound restarting. The scenes' beds come first, as they always did, then the
    beats' own beds laid over them, grouped the same way; a beat's bed that is silent throughout (level 0) is left out."""
    over = [run for run in _runs(timeline, lambda shot: shot.beat_ambience, over=True) if any(v > 0 for _, _, v in run.levels)]
    return _runs(timeline, lambda shot: shot.ambience) + over


def _runs(timeline: Timeline, bed_of: Callable[[Shot], Ambience | None], *, over: bool = False) -> list[Bed]:
    runs: list[Bed] = []
    for planned in timeline.pictures:
        amb = bed_of(planned.shot)
        if amb is None:
            continue
        key = (amb.audio, amb.muffled)
        last = runs[-1] if runs else None
        if last is not None and (last.ambience.audio, last.ambience.muffled) == key and abs(last.end - planned.start) < 1e-6:
            last.end = planned.start + planned.duration
            last.levels.append((planned.start, last.end, amb.volume))
        else:
            runs.append(Bed(amb, planned.start, planned.start + planned.duration, [(planned.start, planned.start + planned.duration, amb.volume)], over=over))
    return runs


def _level(bed: Bed) -> str:
    """The bed's volume over time as one ffmpeg expression (a step per shot), in the bed's own clock."""
    if bed.level_expr:
        return bed.level_expr
    expr = f"{bed.levels[-1][2]:.4f}"
    for begin, end, volume in reversed(bed.levels[:-1]):
        expr = f"if(lt(t,{end - bed.start:.4f}),{volume:.4f},{expr})"
    return expr


def _mix_beds(
    narration: Path, runs: list[Bed], total: float, out: Path, end_fade: float | None = None, start_fade: float | None = None, duck: str | None = None, cued: str | None = None
) -> None:
    """Lay each bed under the narration: looped to length, muffled if heard from inside, at the level each shot asks for, faded in and
    out so a change of place is a crossfade. The narration is the base: nothing here makes the cut longer."""
    inputs, chains, labels = [], [], []
    for n, bed in enumerate(runs, 1):
        begin, end = max(0.0, bed.start - BED_FADE / 2), min(total, bed.end + BED_FADE / 2)
        length = end - begin
        fade_in = min(bed.ambience.fade_in or BED_FADE, length / 2)  # the sound's own fades, else the crossfade
        if start_fade and bed.start <= 1e-6 and not bed.ambience.fade_in_set:  # the bed that starts the film fades in over the story's setting, unless more specific
            fade_in = min(start_fade, length / 2)
        fade_out = min(bed.ambience.fade_out or BED_FADE, length / 2)
        if end_fade and bed.end >= total - 1e-6 and not bed.ambience.fade_out_set:  # the bed that runs to the end of the film fades out over the story's setting, unless the story's ambience or the beat set its own
            fade_out = min(end_fade, length / 2)
        shifted = Bed(bed.ambience, begin, end, [(max(b, begin), e, v) for b, e, v in bed.levels], level_expr=bed.level_expr, muffle_expr=bed.muffle_expr)
        shifted.levels[0] = (begin, shifted.levels[0][1], shifted.levels[0][2])
        inputs += ["-stream_loop", "-1", "-i", str(bed.ambience.audio)]
        level = _level(shifted)
        speech = f"*({_shifted(duck, begin)})" if duck else ""  # every bed goes down under a spoken line, when the story asks for it
        speech += f"*({_shifted(cued, begin)})" if cued else ""  # and for dead air, or a duck, on a word (v219)
        tail = f"afade=t=in:st=0:d={fade_in:.3f},afade=t=out:st={length - fade_out:.3f}:d={fade_out:.3f},adelay={round(begin * 1000)}:all=1"
        head = f"[{n}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo"
        if bed.muffle_expr:
            # The bed heard from inside in some scenes and not in others: the same sound twice, as it is and low-passed, each at its share of the level, so the
            # change is a crossfade between the two and the sound itself never restarts.
            m = _shifted(bed.muffle_expr, begin)
            chains += [
                f"{head},atrim=0:{length:.3f},asetpts=PTS-STARTPTS,asplit=2[d{n}][w{n}]",
                f"[d{n}]volume='({level})*(1-({m})){speech}':eval=frame,{tail}[b{n}a]",
                f"[w{n}]lowpass=f={MUFFLE_HZ},volume='({level})*({m}){speech}':eval=frame,{tail}[b{n}b]",
            ]
            labels += [f"[b{n}a]", f"[b{n}b]"]
        else:
            muffle = f",lowpass=f={MUFFLE_HZ}" if bed.ambience.muffled else ""
            chains.append(f"{head}{muffle},atrim=0:{length:.3f},asetpts=PTS-STARTPTS,volume='({level}){speech}':eval=frame,{tail}[b{n}]")
            labels.append(f"[b{n}]")
    mix = f"[0:a]{''.join(labels)}amix=inputs={len(labels) + 1}:normalize=0:duration=first[out]"
    ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(narration), *inputs, "-filter_complex", ";".join([*chains, mix]), "-map", "[out]", "-ar", str(SAMPLE_RATE), str(out)])


def _with_ambience(
    timeline: Timeline, narration: Path, end_fade: float | None = None, story_bed: Ambience | None = None, start_fade: float | None = None, ambience_duck: str = ""
) -> Path:
    """The narration with its ambience beds under it (the same file when there are none). The story's own bed runs under the whole film and
    plays together with the beds of the scenes, which layer over it, and a beat's own bed layers over its scene's."""
    runs = beds(timeline)
    if story_bed is not None and timeline.duration > 0:
        runs.insert(
            0,
            Bed(
                story_bed,
                0.0,
                timeline.duration,
                [(0.0, timeline.duration, story_bed.volume)],
                level_expr=story_bed_level(timeline, story_bed.volume),  # a scene or a beat turns it down: eased, the bed itself never stops
                muffle_expr=story_bed_muffle(timeline),
            ),
        )
    if not runs:
        return narration
    depth = DUCK_DEPTH.get(ambience_duck)
    duck = duck_gain(speech_windows(timeline), depth) if depth else None
    mixed = narration.with_name("narration-mixed.wav")
    _mix_beds(narration, runs, timeline.duration, mixed, end_fade, start_fade, duck, mix_gain(timeline.mix, ("dead-air", "duck")))
    return mixed


def _encode(draft: bool) -> list[str]:
    return ["-c:v", "libx264", "-preset", "ultrafast" if draft else "veryfast", "-crf", "20" if draft else "12", "-pix_fmt", "yuv420p", "-an"]


def _dissolve(before: Path, after: Path, before_frames: int, half: int, fps: int, out: Path, *, draft: bool) -> None:
    """The cross-fade at a boundary, `2 × half` frames long: the last `half` frames of the shot before, held on its last frame for `half` more, mixed
    into the first `half` frames of the shot after, preceded by `half` held on its first. It stands in for exactly those frames, so the film is no
    longer or shorter. (A camera move eases to rest at both ends, so holding an end frame does not show.)"""
    d = 2 * half / fps
    graph = (
        # fps= on both: xfade stops at an input whose frame rate is unknown ("rate of 1/0"), which a trimmed and padded stream can end up with.
        f"[0:v]trim=start_frame={before_frames - half},setpts=PTS-STARTPTS,fps={fps},tpad=stop_mode=clone:stop={half + 1},fps={fps}[a];"  # one frame over: xfade drops its last
        f"[1:v]trim=end_frame={half},setpts=PTS-STARTPTS,fps={fps},tpad=start_mode=clone:start={half}:stop_mode=clone:stop=1,fps={fps}[b];"
        f"[a][b]xfade=transition=fade:duration={d:.4f}:offset=0,fps={fps}[v]"
    )
    ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(before), "-i", str(after), "-filter_complex", graph, "-map", "[v]", "-frames:v", str(2 * half), *_encode(draft), str(out)])


def _body(clip: Path, frames: int, edge: Edges, out: Path, *, draft: bool) -> Path:
    """A clip without the frames its dissolves took from its two ends (the clip itself when it lost none)."""
    if not (edge.blend_in or edge.blend_out):
        return clip
    keep = f"trim=start_frame={edge.blend_in}:end_frame={frames - edge.blend_out},setpts=PTS-STARTPTS"
    ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(clip), "-vf", keep, "-frames:v", str(frames - edge.blend_in - edge.blend_out), *_encode(draft), str(out)])
    return out


def _video_parts(clips: list[Path], timeline: Timeline, edges: list[Edges], work: Path, fps: int, *, draft: bool) -> tuple[list[Path], list[float] | None]:
    """The clips to join: as they are for cuts and dips, and with the dissolves cut in where there are any (their bodies, and a short segment of
    cross-fade between each pair). With dissolves each piece's exact length comes too (its frames over the frame rate), for `_join` to state: the
    pieces are cut by frame count, and the length their files give for themselves is not to be trusted (see `_join`). Cuts and dips: None, as ever."""
    if not any(e.blend_in or e.blend_out for e in edges):
        return clips, None
    parts: list[Path] = []
    seconds: list[float] = []
    for i, clip in enumerate(clips):
        frames = clip_frames(timeline.pictures[i], fps)
        if i > 0 and edges[i].blend_in:
            seg = work / f"dissolve{i:03d}.mp4"
            _dissolve(clips[i - 1], clip, clip_frames(timeline.pictures[i - 1], fps), edges[i].blend_in, fps, seg, draft=draft)
            parts.append(seg)
            seconds.append(2 * edges[i].blend_in / fps)
        parts.append(_body(clip, frames, edges[i], work / f"body{i:03d}.mp4", draft=draft))
        seconds.append((frames - edges[i].blend_in - edges[i].blend_out) / fps)
    return parts, seconds


def _join(files: list[Path], out: Path, work: Path, *, kind: str, seconds: list[float] | None = None) -> None:
    """Join files end to end without re-encoding. By default each file's own length says where the next begins. `seconds` states every file's length
    instead (a `duration` line in the list): ffmpeg 7 writes a piece cut by frame count (the bodies between dissolves) one frame short in its file
    header, so the next piece began a frame early, two frames shared a time, and everything after a dissolve ran early against the sound."""
    listing = work / f"{kind}.txt"
    lengths = seconds if seconds is not None else [None] * len(files)
    assert len(lengths) == len(files), "a length for every file, or none"
    listing.write_text("".join(f"file '{f}'\n" + (f"duration {s:.6f}\n" if s is not None else "") for f, s in zip(files, lengths, strict=True)))
    ffmpeg.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)])


def render(manifest: Manifest, out: Path, *, draft: bool = False, keep: Path | None = None) -> dict:
    """Render the manifest to `out`. Returns what was made: duration and the measured result."""
    timeline: Timeline = plan(manifest)
    size = (manifest.size[0] // 2 // 2 * 2, manifest.size[1] // 2 // 2 * 2) if draft else manifest.size  # half, and even: the encoder takes no odd side (4:5's 1350 halves to 675)
    fps = 24 if draft else manifest.fps
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="storyrender-") as tmp:
        work = Path(keep) if keep else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        clips = []
        edges = edges_of(timeline, fps, manifest.end_transition_seconds if manifest.end_transition == "fade" else 0.0)  # how the transitions treat each shot's ends (all cuts: nothing)
        for i, planned in enumerate(timeline.pictures):  # (a cut-in is laid over these in the final encode)
            clip = work / f"clip{i:03d}.mp4"
            _clip(planned, size, fps, clip, draft=draft, edge=edges[i])
            clips.append(clip)
        parts, lengths = _video_parts(clips, timeline, edges, work, fps, draft=draft)
        _join(parts, work / "video.mp4", work, kind="video", seconds=lengths)
        narration(timeline, work)
        mixed = _with_ambience(timeline, work / "narration.wav", manifest.end_fade, manifest.ambience, manifest.start_fade, manifest.ambience_duck)
        if mixed != work / "narration.wav":
            mixed.replace(work / "narration.wav")  # the final encode reads narration.wav
        (work / "captions.ass").write_text(captions.ass(timeline, size, manifest.caption))
        _final(manifest, timeline, work, out, size, fps, draft=draft)
    result = ffmpeg.probe(out)
    seconds = float(result["format"]["duration"])
    return {
        "output": str(out),
        "planned_seconds": round(timeline.duration, 3),
        "measured_seconds": round(seconds, 3),
        "shots": len(timeline.shots),
        "captions": len(captions.cues(timeline)),
        "short_ok": seconds <= MAX_SHORT_SECONDS,
        **({"notes": manifest.notes} if manifest.notes else {}),  # what was left out and why (a beat's clip that could not be read)
    }


MUSIC_RAMP = 0.5  # seconds a change of the music's level takes, so it eases rather than clicks
DUCK_DEPTH = {"light": 0.35, "strong": 0.12}  # the music's gain while someone speaks: about -9 dB and -18 dB, however loud the voice is
DUCK_ATTACK = 0.2  # seconds the music takes to go down, finished as the line starts
DUCK_RELEASE = 0.5  # and to come back after the line ends


def speech_windows(timeline: Timeline) -> list[tuple[float, float]]:
    """When someone is speaking, as (start, end) seconds on the film: each line's span, with lines closer than one attack plus one release
    joined, so the music does not pump up in a short pause between two lines and the ramps never overlap."""
    spans = sorted((pl.start, pl.start + pl.line.duration) for p in timeline.shots for pl in p.lines if pl.line.duration > 0)
    spans = sorted(spans + [(p.start, p.start + p.shot.clip.duration) for p in timeline.pictures if clips.heard(p.shot.clip)])  # a clip's sound is a voice
    joined: list[tuple[float, float]] = []
    for begin, end in spans:
        if joined and begin - joined[-1][1] < DUCK_ATTACK + DUCK_RELEASE:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((begin, end))
    return joined


def duck_gain(windows: list[tuple[float, float]], depth: float) -> str | None:
    """The music's gain over the film as one ffmpeg expression: 1, falling to `depth` over each speech window and back after it. None when
    nobody speaks. The windows do not overlap (speech_windows), so the ramps simply add."""
    if not windows:
        return None
    ramps = "+".join(
        f"min(clip((t-{begin - DUCK_ATTACK:.3f})/{DUCK_ATTACK},0,1),clip(({end + DUCK_RELEASE:.3f}-t)/{DUCK_RELEASE},0,1))" for begin, end in windows
    )
    return f"1-{1 - depth:.3f}*({ramps})"


def _eased(spans: list[tuple[float, float, float]], base: float, ramp: float, ramps: list[tuple[float | None, float | None]] | None = None) -> str | None:
    """A value over the film as one ffmpeg expression from (start, end, value) spans, or None when it stays at `base` throughout. Neighbours at the
    same value are one run; the value eases between runs over `ramp` seconds, centred on the cut, and a ramp never outlasts the shorter run beside it.
    `ramps` (one (in, out) pair per span, seconds or None) lets a span ask for its own: the later run's `in` if it has one, else the earlier run's `out`."""
    runs: list[tuple[float, float, float, float | None, float | None]] = []
    for i, (begin, end, level) in enumerate(spans):
        enter, leave = ramps[i] if ramps else (None, None)
        if runs and abs(runs[-1][2] - level) < 1e-9:
            runs[-1] = (runs[-1][0], end, level, runs[-1][3], leave)
        else:
            runs.append((begin, end, level, enter, leave))
    if not runs or (len(runs) == 1 and abs(runs[0][2] - base) < 1e-9):
        return None
    expr = f"{runs[0][2]:.4f}"
    for before, after in zip(runs, runs[1:], strict=False):
        wanted = after[3] if after[3] is not None else before[4] if before[4] is not None else ramp
        r = max(0.05, min(wanted, before[1] - before[0], after[1] - after[0]))
        expr += f"+({after[2] - before[2]:.4f})*clip((t-{after[0] - r / 2:.4f})/{r:.4f},0,1)"
    return expr


def music_level(timeline: Timeline, base: float, ramp: float = MUSIC_RAMP) -> str | None:
    """The music's volume over the film as one ffmpeg expression, or None when no shot asks for a level of its own. A shot's `music_volume`
    replaces the story's level while it plays (0 = silence); the level eases between shots over `ramp` seconds, centred on the cut."""
    return _eased(
        [(p.start, p.start + p.duration, p.shot.music_volume if p.shot.music_volume is not None else base) for p in timeline.pictures],
        base,
        ramp,
        [(p.shot.music_fade_in, p.shot.music_fade_out) for p in timeline.pictures],
    )


BED_RAMP = 1.0  # seconds a change of the story's bed (its level, its muffling) takes at a scene's edge: slow enough to be a place changing, never a seam


def story_bed_level(timeline: Timeline, base: float, ramp: float = BED_RAMP) -> str | None:
    """The story's own ambience bed's level over the film, or None when no shot turns it up or down: a shot's `bed_volume` replaces the story's level
    while it plays. The bed itself runs on without a seam; only its level eases."""
    return _eased([(p.start, p.start + p.duration, p.shot.bed_volume if p.shot.bed_volume is not None else base) for p in timeline.pictures], base, ramp)


def story_bed_muffle(timeline: Timeline, ramp: float = BED_RAMP) -> str | None:
    """How far the story's bed is heard from inside over the film (0 as it is, 1 muffled), or None when no shot is indoors."""
    return _eased([(p.start, p.start + p.duration, 1.0 if p.shot.bed_muffled else 0.0) for p in timeline.pictures], 0.0, ramp)


def _shifted(expr: str, begin: float) -> str:
    """A film-time expression in a bed's own clock, for a bed that starts `begin` seconds into the film (its filters count from the bed's start)."""
    return re.sub(r"\bt\b", f"(t+{begin:.4f})", expr) if begin > 1e-9 else expr


def final_video_args(draft: bool) -> list[str]:
    """The film's own encode. A draft was ultrafast at CRF 28, which let a textured still shimmer as the camera moved (the texture froze and jumped):
    veryfast at 23 is still quick and follows the move."""
    return ["-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "23" if draft else "18", "-pix_fmt", "yuv420p"]


def cut_in_layers(timeline: Timeline, size: tuple[int, int], fps: int, first: int, end_fade: float = 0.0) -> tuple[list[str], list[str], str]:
    """The pictures laid over the film (v245): the ffmpeg inputs (from input number `first`), the filter graph parts, and the label the film comes out
    as, for the final encode to put the captions on. Each picture is its still fitted inside the frame on the story's card colour (it does not move; a
    screenshot is not cropped), with its clip laid on that as a clip is (`clip.py`: trimmed, its own sound left out), placed on the film's clock and
    laid over the film while its window lasts: a cut is a window, a cross-fade the picture's alpha rising and falling over it. One still up when the
    film ends, with the story's end fade on, fades to black with the film. Nothing here is a pass of its own: the inputs only last as long as they are up."""
    width, height = size
    args: list[str] = []
    parts: list[str] = []
    top = "[0:v]"
    index = first
    for n, w in enumerate(timeline.cut_ins):
        shot, up = w.shot, w.end - w.start
        args += ["-loop", "1", "-framerate", str(fps), "-t", f"{up:.3f}", "-i", str(shot.still)]
        fitted = f"[ci{n}b]"
        parts.append(
            f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={(shot.cut_in.color if shot.cut_in else '') or 'black'},setsar=1,fps={fps},format=yuv420p{fitted}"
        )
        index += 1
        picture = fitted
        if shot.clip is not None:
            args += ["-i", str(shot.clip.video)]
            picture = f"[ci{n}p]"
            parts.append(clips.video_filter(shot.clip, index, size, fps, up, fitted, picture, tag=f"c{n}"))
            index += 1
        asked_alpha = w.fade_in > 0 or w.fade_out > 0
        steps = ["format=yuv420p", f"setpts=PTS-STARTPTS+{w.start:.4f}/TB"]  # onto the film's clock, then the fades are on it
        if end_fade > 0 and w.end >= timeline.duration - CUT_IN_AT_END:  # the film's own fade to black (FADE OUT.) takes this picture down with it
            d = min(end_fade, up)
            steps.append(f"fade=t=out:st={w.end - d:.4f}:d={d:.4f}")  # (while it is still opaque: on a picture with alpha, `fade` takes the alpha down too and the picture under it shows through)
        if asked_alpha:
            steps.append("format=rgba")
        if w.fade_in > 0:
            steps.append(f"fade=t=in:st={w.start:.4f}:d={w.fade_in:.4f}:alpha=1")
        if w.fade_out > 0:
            steps.append(f"fade=t=out:st={w.end - w.fade_out:.4f}:d={w.fade_out:.4f}:alpha=1")
        parts.append(f"{picture}{','.join(steps)}[ci{n}]")
        parts.append(f"{top}[ci{n}]overlay=eof_action=pass:enable='gte(t,{w.start:.4f})*lt(t,{w.end:.4f})'[cv{n}]")
        top = f"[cv{n}]"
    return args, parts, top


def _final(manifest: Manifest, timeline: Timeline, work: Path, out: Path, size, fps, *, draft: bool) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", "video.mp4", "-i", "narration.wav"]
    audio = "[1:a]"
    chain: list[str] = []
    if manifest.music:
        cmd += ["-stream_loop", "-1", "-i", manifest.music["audio"]]
        fade_out = float(manifest.music.get("story_fade_out") or manifest.end_fade or manifest.music.get("fade_out") or 2.0)  # the music fades out at the end: the story's music setting, else the story's for every bed, else the sound's, else 2 s
        fade_in = float(manifest.music.get("story_fade_in") or manifest.start_fade or manifest.music.get("fade_in") or 0)  # the same order, else none
        fade_at = max(0.0, timeline.duration - fade_out)
        rise = f"afade=t=in:st=0:d={min(fade_in, timeline.duration / 2):.3f}," if fade_in > 0 else ""
        level = music_level(timeline, float(manifest.music["volume"]))
        depth = DUCK_DEPTH.get(str(manifest.music.get("duck") or ""))
        duck = duck_gain(speech_windows(timeline), depth) if depth else None
        cued = mix_gain(timeline.mix, ("dead-air", "duck"))  # dead air, or a duck, on a word (v219)
        if cued:
            duck = f"({duck or 1})*{cued}"
        if level or duck:  # the level the beats ask for, times the dip under speech
            volume = f"volume='({level or manifest.music['volume']})*({duck or 1})':eval=frame"
        else:
            volume = f"volume={manifest.music['volume']}"
        chain.append(
            f"[2:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,{volume},{rise}afade=t=out:st={fade_at:.3f}:d={fade_out:g},atrim=0:{timeline.duration:.3f}[bed]"
        )
        chain.append("[1:a][bed]amix=inputs=2:normalize=0:duration=first[mix]")
        audio = "[mix]"
    if manifest.loudnorm:
        chain.append(f"{audio}loudnorm=I={manifest.loudness:g}:TP=-1.5:LRA=11[aout]")
        audio = "[aout]"
    video = ["-vf", "subtitles=captions.ass", "-map", "0:v"]
    graph = list(chain)
    if timeline.cut_ins:  # the pictures laid over the film, on the film's clock, under the captions: no encode of their own
        args, layers, top = cut_in_layers(timeline, size, fps, 3 if manifest.music else 2, manifest.end_transition_seconds if manifest.end_transition == "fade" else 0.0)
        cmd += args
        graph += [*layers, f"{top}subtitles=captions.ass[vout]"]
        video = ["-map", "[vout]"]
    cmd += ["-filter_complex", ";".join(graph)] if graph else []
    cmd += [
        *video, "-map", audio if chain else "1:a",
        *final_video_args(draft), "-r", str(fps),
        "-c:a", "aac", "-b:a", "192k", "-ar", str(SAMPLE_RATE), "-t", f"{timeline.duration:.3f}", "-movflags", "+faststart",
        "-metadata", f"title={manifest.title}", str(out.resolve()),
    ]  # fmt: skip
    ffmpeg.run(cmd, cwd=work)





def listen(manifest: Manifest, out: Path, *, keep: Path | None = None) -> dict:
    """Stitch the story's sound alone into one mp3, with the same timing a render would have, and say where each line sits.
    Returns the length and the `timeline`: every shot and line with its start and end in seconds, so "at 0:41 it needs to
    say something else" can be turned into the line to change."""
    timeline: Timeline = plan(manifest)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="storyrender-") as tmp:
        work = Path(keep) if keep else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        narration(timeline, work)
        heard = _with_ambience(timeline, work / "narration.wav", manifest.end_fade, manifest.ambience, manifest.start_fade, manifest.ambience_duck)
        ffmpeg.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", str(heard), "-af", f"loudnorm=I={manifest.loudness:g}:TP=-1.5:LRA=11", "-c:a", "libmp3lame", "-q:a", "2", str(out)]
        )
    return {
        "output": str(out),
        "seconds": round(float(ffmpeg.probe(out)["format"]["duration"]), 3),
        "ambience": [
            {"id": b.ambience.ref, "start": round(b.start, 3), "end": round(b.end, 3), "muffled": b.ambience.muffled, "levels": [[round(x, 3), round(y, 3), v] for x, y, v in b.levels], **({"over": "scene"} if b.over else {})}
            for b in beds(timeline)  # a beat's own bed says it is laid over its scene's
        ],
        "timeline": [
            {
                "shot": planned.shot.id,
                "start": round(planned.audio_start, 3),  # where its sound starts (a picture lead may bring its picture earlier)
                "sounds": [
                    {"id": fx.ref, "start": round(planned.audio_start + at, 3), "end": round(planned.audio_start + at + fx.duration, 3), "volume": fx.volume, **({"ring": True} if fx.ring else {})}
                    for at, fx in zip(planned.sfx_at, planned.shot.sfx, strict=True)
                ],
                "lines": [
                    {
                        "id": p.line.ref,
                        "speaker": p.line.speaker,
                        "text": p.line.text,
                        "start": round(p.start, 3),
                        "end": round(p.start + p.line.duration, 3),
                    }
                    for p in planned.lines
                ],
            }
            for planned in timeline.shots
            if planned.lines or planned.shot.sfx
        ],
    }


def timecode(seconds: float) -> str:
    """m:ss.s, as a player shows it, so a note like "at 0:41" matches the timeline."""
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:04.1f}"

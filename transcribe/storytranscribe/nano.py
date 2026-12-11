"""The `transcribe-nano` kind of job: the same job as `transcribe`, heard by Cohere Transcribe 2.0 Nano (through transcribe.cpp) instead of
faster-whisper, so the two can be compared on one recording. A trial kind, offered only by its own container (docker/Dockerfile.nano): the
asset is only read, and the transcript is kept as new assets, so it never replaces what `transcribe` made.

What differs from faster-whisper: the model takes no hotwords, does not say which language it heard, and returns its text in blocks of about
30 s, so the sentences are cut here from its word times. The model file is downloaded once into `HF_HOME` and checked against its checksum.

transcribe_cpp is imported only when a file is heard, so the module loads (and its tests run) where it is not installed.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path

from marvin_worker import marvin_api
from marvin_worker.jobs import Context, JobError, job_kind
from mediajobs.transcribe import has_sound

from . import text
from .jobs import LABEL, MIME

REVISION = "e964315c3683c5c767418452ccce0819f455ac11"
REPO = "https://huggingface.co/handy-computer/cohere-transcribe-2.0-nano-gguf/resolve"
QUANTS = {
    "q8": ("cohere-transcribe-2.0-nano-Q8_0.gguf", "2afb16bce03e75f2c25aefc3dbc0eaba8734a98a6ddb3bba50147d6b6fcbcd89"),
    "q4": ("cohere-transcribe-2.0-nano-Q4_K_M.gguf", "96685bb54510d43e6cd7c729d02931a232466721cc4de3cec5d5d4f3438bcf81"),
}
QUANT = os.environ.get("NANO_QUANT", "q8")  # q8 (528 MB) or q4 (335 MB, smaller and a little less exact)
THREADS = int(os.environ.get("NANO_THREADS", "0"))  # 0: the library's own choice
STYLES = ("verbatim", "clean")
_models: dict[str, object] = {}


def model_path(quant: str) -> Path:
    """The model file, downloaded on first use. It is only put in place once its checksum is right."""
    if quant not in QUANTS:
        raise JobError(f"no Nano model “{quant}”: ask for {' or '.join(QUANTS)}")
    name, sha = QUANTS[quant]
    path = Path(os.environ.get("HF_HOME", "/models")) / "nano" / name
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    urllib.request.urlretrieve(f"{REPO}/{REVISION}/{name}", part)
    digest = hashlib.sha256()
    with part.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    if digest.hexdigest() != sha:
        part.unlink()
        raise JobError(f"{name} did not download whole (checksum differs): run the job again")
    part.replace(path)
    return path


def load_model(quant: str):
    """The model, read once and kept."""
    if quant not in _models:
        import transcribe_cpp

        _models[quant] = transcribe_cpp.Model(model_path(quant))
    return _models[quant]


def sentences(words: list[dict], *, gap: float = 1.0, longest: float = 20.0) -> list[dict]:
    """Segments the size faster-whisper gives, cut from word times: after a sentence's end, before a pause of `gap` seconds, or at `longest`."""
    out: list[dict] = []
    line: list[dict] = []

    def close() -> None:
        if line:
            out.append({"start": round(line[0]["start"], 2), "end": round(line[-1]["end"], 2), "text": " ".join(w["text"] for w in line)})
            line.clear()

    for w in words:
        if line and (w["start"] - line[-1]["end"] >= gap or w["end"] - line[0]["start"] > longest):
            close()
        line.append(w)
        if w["text"].rstrip("\"'”’)").endswith((".", "?", "!")):
            close()
    close()
    return out


def transcribe_file(model, audio: Path, out: Path, *, language: str | None = None, style: str | None = None, note=lambda _t: None) -> dict:
    """Run `model` over `audio`, writing the same four files `transcribe` writes. Returns {language, seconds, segments, words, took, files}."""
    from faster_whisper import decode_audio

    pcm = decode_audio(str(audio), sampling_rate=16000)
    seconds = len(pcm) / 16000
    note(f"{seconds:.0f} s of audio")
    started = time.monotonic()
    with model.session(n_threads=THREADS) as session:
        heard = session.run(pcm, language=language or None, timestamps="word", transcript_style=style or "default")
    took = time.monotonic() - started
    words = [{"text": w.text.strip(), "start": w.t0_ms / 1000, "end": w.t1_ms / 1000} for w in heard.words if w.text.strip()]
    segments = sentences(words)
    spoken = language or str(heard.language or "")
    files = {
        "text": out.with_name(out.name + ".txt"),
        "timestamped": out.with_name(out.name + ".timestamped.txt"),
        "paragraphs": out.with_name(out.name + ".paragraphs.txt"),
        "json": out.with_name(out.name + ".json"),
    }
    files["text"].write_text("".join(s["text"] + "\n" for s in segments), encoding="utf-8")
    files["timestamped"].write_text(text.timestamped(segments), encoding="utf-8")
    files["paragraphs"].write_text(text.paragraphs(segments), encoding="utf-8")
    body = {"language": spoken, "duration": seconds, "segments": segments, "words": words}
    files["json"].write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return {"language": spoken, "seconds": round(seconds, 1), "segments": len(segments), "words": len(words), "took": round(took, 1), "files": files}


@job_kind(
    "transcribe-nano",
    description="Turn a recording into text with Cohere Transcribe 2.0 Nano, on this machine's CPU (free), to compare with `transcribe`. The same four files as `transcribe`, marked Nano. The result says how long the model took. It takes no hotwords and does not report the language",
    inputs={
        "audio": {"type": "asset", "accepts": ["audio/*", "video/*"], "description": "the recording: an audio or video asset (its slug or id)"},
        "language": {"type": "string", "required": False, "description": "the spoken language as a code, e.g. en; empty to let the model detect it"},
        "hotwords": {"type": "string", "required": False, "description": "accepted so the same arguments work as for transcribe, and ignored: Nano has no hotwords"},
        "style": {"type": "string", "required": False, "description": "verbatim (keeps um and repeats) or clean (drops them); empty for the model's own"},
        "quant": {"type": "string", "required": False, "description": "q8 (default) or q4 (smaller)"},
    },
    produces=["text/plain", "application/json"],
    needs=["transcribe-cpp"],
)
def transcribe_nano(job: dict, ctx: Context) -> dict:
    args = job.get("args") or {}
    ref, name = str(args.get("audio") or "").strip(), job["job"]
    if not ref:
        raise JobError("transcribe-nano needs an audio asset")
    style = str(args.get("style") or "").strip().lower()
    if style and style not in STYLES:
        raise JobError(f"style is {' or '.join(STYLES)}, not “{style}”")
    quant = str(args.get("quant") or QUANT).strip().lower()
    record = marvin_api.asset(ctx.creds, ref)
    asset_id = str(record.get("id") or ref)
    title = record.get("name") or record.get("slug") or ref
    ext = Path(str(record.get("originalFilename") or "audio.wav")).suffix or ".wav"
    source = ctx.work / f"source{ext}"
    marvin_api.download_asset(ctx.creds, asset_id, source)
    ctx.note(f"downloaded {title} ({source.stat().st_size / 1e6:.1f} MB)")
    if not has_sound(source):
        raise JobError(f"“{title}” has no sound")
    if str(args.get("hotwords") or "").strip():
        ctx.note("hotwords ignored: Nano has none")
    made = transcribe_file(load_model(quant), source, ctx.work / name, language=str(args.get("language") or "").strip() or None, style=style or None, note=ctx.note)
    uploaded = {}
    for kind, path in made["files"].items():
        if not made["words"]:
            break
        asset = marvin_api.upload_asset(
            ctx.creds,
            path,
            slug=f"{name}-{kind}",
            name=f"{LABEL[kind].capitalize()} (Nano): {title}",
            mime=MIME[kind],
            description=f"Speech in {title}, as text (Cohere Transcribe 2.0 Nano, {quant}).",
            metadata={"kind": "transcript", "engine": f"cohere-transcribe-2.0-nano-{quant}", "source": asset_id, "derived_from": asset_id,
                      "language": made["language"], "seconds": made["seconds"]},
        )
        uploaded[kind] = {"id": asset["id"], "url": asset.get("publicUrl")}
    said = f"{made['words']} words in {made['segments']} segments, {made['seconds']} s of audio heard in {made['took']} s"
    ctx.note(said)
    result = {
        "source_id": asset_id, "source_name": title, "engine": f"cohere-transcribe-2.0-nano-{quant}", "language": made["language"],
        "seconds": made["seconds"], "took_seconds": made["took"], "segments": made["segments"], "words": made["words"], "files": uploaded,
        "url": uploaded.get("paragraphs", {}).get("url"),
    }  # fmt: skip
    return {"result": result, "log": said + "."}

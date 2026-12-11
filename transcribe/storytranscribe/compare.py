"""Hear one local file with faster-whisper and with Nano, one after the other, and print how long each took and what each wrote. Each engine
is run by the same function its Marvin job uses. Nothing is sent to Marvin. Run it with docker/compare.sh.

    python -m storytranscribe.compare recording.mp3 [--whisper small,turbo] [--hotwords "..."] [--language en] > compare.md
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

from mediajobs.transcribe import MODEL, load_model

from . import jobs, nano


def note(said: str) -> None:
    print(f"  {said}", file=sys.stderr, flush=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("audio", type=Path)
    parser.add_argument("--whisper", default=MODEL, help="faster-whisper models, comma-separated (default %(default)s)")
    parser.add_argument("--quant", default=nano.QUANT, help="Nano quantizations, comma-separated (default %(default)s)")
    parser.add_argument("--language", default=None)
    parser.add_argument("--hotwords", default=None, help="faster-whisper only: Nano has none")
    args = parser.parse_args(argv)

    heard: list[tuple[str, dict, str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        for size in filter(None, args.whisper.split(",")):
            print(f"faster-whisper {size}...", file=sys.stderr, flush=True)
            model = load_model(size)
            started = time.monotonic()
            made = jobs.transcribe_file(model, args.audio, Path(tmp) / f"whisper-{size}", language=args.language, hotwords=args.hotwords, note=note)
            made["took"] = time.monotonic() - started
            heard.append((f"faster-whisper {size}", made, made["files"]["paragraphs"].read_text(encoding="utf-8")))
        for quant in filter(None, args.quant.split(",")):
            print(f"Nano {quant}...", file=sys.stderr, flush=True)
            model = nano.load_model(quant)
            started = time.monotonic()
            made = nano.transcribe_file(model, args.audio, Path(tmp) / f"nano-{quant}", language=args.language, note=note)
            made["took"] = time.monotonic() - started  # the whole call, as for faster-whisper: decoding and the files count for both
            heard.append((f"Nano {quant}", made, made["files"]["paragraphs"].read_text(encoding="utf-8")))

    print(f"# {args.audio.name}\n\n| engine | audio (s) | took (s) | times real time |\n|---|---|---|---|")
    for name, made, _ in heard:
        print(f"| {name} | {made['seconds']:.0f} | {made['took']:.1f} | {made['seconds'] / max(made['took'], 0.1):.1f}x |")
    for name, _, body in heard:
        print(f"\n## {name}\n\n{body.strip()}")


if __name__ == "__main__":
    main()

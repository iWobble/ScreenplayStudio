#!/usr/bin/env bash
# Hear one local recording with faster-whisper and with Cohere Nano, and print both transcripts with their times. Nothing is sent to Marvin.
#   docker/compare.sh recording.mp3 [--whisper small,turbo] [--hotwords "..."] [--language en] > compare.md
# Needs the screenplay-studio-nano-worker image (docker/Dockerfile.nano). Models are kept in the transcribe-models volume.
set -euo pipefail
[ $# -ge 1 ] && [ -f "$1" ] || { echo "usage: docker/compare.sh <audio or video file> [options]" >&2; exit 2; }
file="$(realpath "$1")"; shift
name="$(basename "$file")"
exec docker run --rm --entrypoint python -v transcribe-models:/models --mount "type=bind,source=$file,target=/audio/$name,readonly" \
  "screenplay-studio-nano-worker:${NANO_VERSION:-latest}" -m storytranscribe.compare "/audio/$name" "$@"

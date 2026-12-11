"""The `transcribe-nano` kind: sentences cut from word times, the four files, and the model file only kept when its checksum is right."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from marvin_worker.jobs import JobError
from storytranscribe import nano


def word(t, start, end):
    return {"text": t, "start": start, "end": end}


def test_sentences_cut_at_a_full_stop_a_pause_and_a_long_run():
    words = [word("Hello", 0, 0.4), word("there.", 0.5, 0.9), word("And", 1.0, 1.2), word("then", 3.0, 3.2), word("on", 3.3, 25.0), word("end", 25.1, 25.3)]
    assert [s["text"] for s in nano.sentences(words)] == ["Hello there.", "And", "then", "on", "end"]
    assert nano.sentences(words)[0] == {"start": 0, "end": 0.9, "text": "Hello there."}
    assert nano.sentences([]) == []


def test_transcribe_file_writes_the_four_files(tmp_path, monkeypatch):
    asked = {}

    def run(pcm, **kw):
        asked.update(kw)
        return SimpleNamespace(language="", words=[SimpleNamespace(text="Hello.", t0_ms=350, t1_ms=900)])

    model = SimpleNamespace(session=lambda **kw: nullcontext(SimpleNamespace(run=run)))
    monkeypatch.setitem(__import__("sys").modules, "faster_whisper", SimpleNamespace(decode_audio=lambda *a, **kw: [0.0] * 32000))
    made = nano.transcribe_file(model, tmp_path / "in.wav", tmp_path / "job", language="en", style="clean")
    assert (made["language"], made["seconds"], made["segments"], made["words"]) == ("en", 2.0, 1, 1)
    assert asked == {"language": "en", "timestamps": "word", "transcript_style": "clean"}
    assert made["files"]["text"].read_text() == "Hello.\n"
    assert json.loads(made["files"]["json"].read_text())["words"] == [{"text": "Hello.", "start": 0.35, "end": 0.9}]


def test_a_download_with_the_wrong_checksum_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    monkeypatch.setattr(nano.urllib.request, "urlretrieve", lambda _url, to: to.write_bytes(b"half a model"))
    with pytest.raises(JobError, match="checksum"):
        nano.model_path("q8")
    assert list((tmp_path / "nano").iterdir()) == []
    with pytest.raises(JobError, match="no Nano model"):
        nano.model_path("q2")


def test_the_job_uploads_the_files_marked_nano_and_says_how_long_it_took(tmp_path, monkeypatch):
    uploads = []

    def heard(model, audio, out, **kw):
        files = {kind: out.with_name(f"{out.name}.{kind}") for kind in ("text", "timestamped", "paragraphs", "json")}
        return {"language": "", "seconds": 90.0, "segments": 3, "words": 191, "took": 3.1, "files": files}

    def upload(creds, path, **kw):
        uploads.append(kw)
        return {"id": f"id-{len(uploads)}", "publicUrl": f"https://example.test/{len(uploads)}"}

    monkeypatch.setattr(nano.marvin_api, "asset", lambda *a: {"id": "a1", "name": "Take 1", "originalFilename": "t.mp3"})
    monkeypatch.setattr(nano.marvin_api, "download_asset", lambda creds, ref, to: to.write_bytes(b"x"))
    monkeypatch.setattr(nano.marvin_api, "upload_asset", upload)
    monkeypatch.setattr(nano, "has_sound", lambda _p: True)
    monkeypatch.setattr(nano, "load_model", lambda _q: object())
    monkeypatch.setattr(nano, "transcribe_file", heard)
    notes = []
    ctx = SimpleNamespace(creds=None, work=tmp_path, note=notes.append)

    out = nano.transcribe_nano({"job": "job-1", "args": {"audio": "take-1", "hotwords": "Ahab"}}, ctx)

    assert (out["result"]["took_seconds"], out["result"]["words"], out["result"]["url"]) == (3.1, 191, "https://example.test/3")
    assert [u["slug"] for u in uploads] == ["job-1-text", "job-1-timestamped", "job-1-paragraphs", "job-1-json"]
    assert all("(Nano)" in u["name"] and u["metadata"]["engine"] == "cohere-transcribe-2.0-nano-q8" for u in uploads)
    assert "hotwords ignored: Nano has none" in notes

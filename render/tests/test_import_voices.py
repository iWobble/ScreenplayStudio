"""import-voices: the voices on the workspace's ElevenLabs key become `voice` records, with a preview clip and their labels as tags.

The job talks to Marvin with `marvin_api` over HTTP, as the image has no Node and no Marvin CLI: a fake Marvin answers the integration's action, the
tags and the entry calls, and `Context.marvin` (the CLI) is made to fail so a call to it cannot go unnoticed."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from marvin_worker import jobs as worker_jobs, marvin_api, serve

from storyrender import jobs  # noqa: F401 — importing registers the kinds

JOB = "import-voices-1"


class FakeMarvin(BaseHTTPRequestHandler):
    """An entry listing, the voice entry type, one ElevenLabs integration with a `list_voices` action, tags, entry and asset creation."""

    entries: list = []
    integrations: list = []
    voices: list = []
    action_answer: dict | None = None  # overrides the answer to list_voices
    action_calls: list = []
    created: list = []
    uploads: list = []
    tags: dict = {}  # name -> id
    attached: list = []
    previews_asked: list = []
    dead_previews: set = set()  # voice ids whose preview clip ElevenLabs no longer serves (404)
    drop_next: int = 0  # answers to throw away (the connection dropped) before one is given
    admin_only: bool = False  # the integrations API refuses the caller (403), as it does a worker whose token is capped below Admin

    def _json(self, status, body):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/api/platform/entries"):
            return self._json(200, FakeMarvin.entries)
        if self.path == "/api/platform/entry-types":
            return self._json(200, [{"id": "type-voice", "slug": "voice"}, {"id": "type-story", "slug": "story"}])
        if self.path == "/api/groups/integrations":
            if FakeMarvin.admin_only:
                return self._json(403, {"detail": "ADMIN or OWNER role required."})
            return self._json(200, FakeMarvin.integrations)
        if self.path.startswith("/preview/"):
            FakeMarvin.previews_asked.append(self.path)
            if self.path.split("/")[-1].removesuffix(".mp3") in FakeMarvin.dead_previews:
                return self._json(404, {"detail": "gone"})
            self.send_response(200)
            self.end_headers()
            return self.wfile.write(b"ID3 a preview clip")
        self._json(404, {})

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if FakeMarvin.drop_next and "/actions/" in self.path:
            FakeMarvin.drop_next -= 1
            self.connection.close()  # the connection drops after the request was sent
            return
        if self.path == "/api/groups/integrations/int-1/actions/list_voices":
            if FakeMarvin.admin_only:
                return self._json(403, {"detail": "ADMIN or OWNER role required."})
            FakeMarvin.action_calls.append(json.loads(body))
            return self._json(200, FakeMarvin.action_answer or {"ok": True, "result": {"voices": FakeMarvin.voices}})
        if self.path == "/api/platform/tags":
            name = json.loads(body)["name"]
            tag_id = FakeMarvin.tags.setdefault(name, f"tag-{len(FakeMarvin.tags) + 1}")  # find-or-create, as Marvin does
            return self._json(201, {"id": tag_id, "name": name, "slug": name})
        if self.path.startswith("/api/platform/tags/") and "/entries/" in self.path:
            _, _, rest = self.path.partition("/api/platform/tags/")
            tag_id, _, entry_id = rest.partition("/entries/")
            FakeMarvin.attached.append((tag_id, entry_id, body))
            return self._json(201, {"status": "ok"})
        if self.path == "/api/platform/entries":
            made = json.loads(body)
            row = {"id": f"entry-{len(FakeMarvin.created) + 1}", "slug": made["slug"], "dataJson": made["dataJson"]}
            FakeMarvin.created.append(made)
            FakeMarvin.entries.append(row)
            return self._json(201, row)
        if self.path == "/api/platform/assets/upload":
            FakeMarvin.uploads.append(body)
            return self._json(201, {"id": f"asset-{len(FakeMarvin.uploads)}"})
        if self.path == "/api/platform/entries/query":
            wanted = json.loads(body)["spec"].get("entries")
            hits = [e for e in FakeMarvin.entries if e["slug"] == wanted]
            return self._json(200, {"entries": hits, "total": len(hits)})
        self._json(404, {"detail": self.path})

    def do_PATCH(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        row = next(e for e in FakeMarvin.entries if f"/{e['id']}" in self.path)
        row["dataJson"] = body["dataJson"]
        self._json(200, row)

    def log_message(self, *args):
        pass


def voice(voice_id, name, **labels):
    return {"voice_id": voice_id, "name": name, "category": "premade", "preview_url": f"{FakeMarvin.base}/preview/{voice_id}.mp3", "labels": labels}


@pytest.fixture
def marvin(monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), FakeMarvin)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    FakeMarvin.base = f"http://127.0.0.1:{server.server_port}"
    FakeMarvin.entries = [{"id": "job-row", "slug": JOB, "dataJson": {"kind": "import-voices", "status": "claimed", "args": {}}}]
    FakeMarvin.integrations = [{"id": "int-0", "slug": "openai-images"}, {"id": "int-1", "slug": "elevenlabs"}]
    FakeMarvin.voices = [
        voice("v1", "Roger - Laid-Back, Casual", gender="male", age="middle_aged", accent="american"),
        voice("v2", "Sarah", gender="female", age="young", accent="american"),
    ]
    FakeMarvin.action_answer, FakeMarvin.drop_next, FakeMarvin.admin_only = None, 0, False
    FakeMarvin.dead_previews = set()
    FakeMarvin.action_calls, FakeMarvin.created, FakeMarvin.uploads, FakeMarvin.tags, FakeMarvin.attached, FakeMarvin.previews_asked = [], [], [], {}, [], []
    monkeypatch.setattr(marvin_api, "ATTEMPTS", 3)
    monkeypatch.setattr(marvin_api.time, "sleep", lambda _s: None)

    def no_cli(self, *args):
        raise AssertionError(f"the Marvin CLI was called: marvin {' '.join(args)}")

    monkeypatch.setattr(worker_jobs.Context, "marvin", no_cli)  # the image has no Node: no call may reach for the CLI
    yield (FakeMarvin.base, "tok")
    server.shutdown()


def run(marvin, args=None):
    FakeMarvin.entries[0]["dataJson"]["args"] = args or {}
    serve.run_job({"kind": "import-voices", "job": JOB, "args": args or {}}, marvin)
    return FakeMarvin.entries[0]["dataJson"]


def test_the_voices_on_the_key_become_voice_records_with_a_clip_and_tags_and_no_cli_call(marvin):
    done = run(marvin)

    assert done["status"] == "done", done.get("log")
    assert done["result"] == {"listed": 2, "created": ["Roger - Laid-Back, Casual", "Sarah"], "already": 0}
    assert FakeMarvin.action_calls == [{"limit": 100}]  # the same arguments the CLI call carried
    assert [c["slug"] for c in FakeMarvin.created] == ["voice-roger", "voice-sarah"]
    assert all(c["entryTypeId"] == "type-voice" and c["status"] == "draft" for c in FakeMarvin.created)
    assert FakeMarvin.created[0]["dataJson"]["preview"] == "asset-1"
    assert FakeMarvin.created[0]["metadataJson"] == {"elevenlabs": {"voice_id": "v1", "category": "premade"}}  # the engine's own details are metadata
    assert not {"elevenlabs_voice_id", "category"} & set(FakeMarvin.created[0]["dataJson"])  # the voice form holds nothing of one engine
    assert FakeMarvin.created[0]["dataJson"]["engine"] == "elevenlabs"  # what speaks it, in the form's one neutral field
    assert len(FakeMarvin.uploads) == 2 and FakeMarvin.previews_asked == ["/preview/v1.mp3", "/preview/v2.mp3"]
    assert set(FakeMarvin.tags) == {"male", "middle-aged", "american", "female", "young"}


def test_a_tag_is_made_once_and_attached_to_every_voice_that_has_it(marvin):
    run(marvin)

    american = FakeMarvin.tags["american"]
    assert [e for t, e, _ in FakeMarvin.attached if t == american] == ["entry-1", "entry-2"]  # both voices are american, one tag
    assert sorted(t for t, e, _ in FakeMarvin.attached if e == "entry-1") == sorted(FakeMarvin.tags[n] for n in ("male", "middle-aged", "american"))
    assert all(body == b"{}" for _, _, body in FakeMarvin.attached)  # what the SDK sends


@pytest.mark.parametrize(
    "known",
    [
        {"metadataJson": {"elevenlabs": {"voice_id": "v1"}}},  # moved to metadata (v252)
        {"dataJson": {"elevenlabs_voice_id": "v1"}},  # not moved yet (v251 and earlier)
    ],
    ids=["in metadata", "still a field"],
)
def test_a_voice_already_in_marvin_is_left_alone_and_only_the_new_ones_are_added(marvin, known):
    FakeMarvin.entries.append({"id": "old", "slug": "voice-roger", **known})

    done = run(marvin)

    assert done["result"] == {"listed": 2, "created": ["Sarah"], "already": 1}
    assert [c["slug"] for c in FakeMarvin.created] == ["voice-sarah"]
    assert "Roger" not in " ".join(FakeMarvin.previews_asked) and FakeMarvin.previews_asked == ["/preview/v2.mp3"]


def test_a_search_is_passed_to_the_action(marvin):
    run(marvin, {"search": "sarah"})

    assert FakeMarvin.action_calls == [{"limit": 100, "search": "sarah"}]


def test_a_workspace_with_no_elevenlabs_integration_fails_the_job_in_plain_words(marvin):
    FakeMarvin.integrations = [{"id": "int-0", "slug": "openai-images"}]

    done = run(marvin)

    assert done["status"] == "failed" and "no “elevenlabs” integration" in done["log"] and "Settings -> Integrations" in done["log"]
    assert FakeMarvin.created == []


def test_an_action_that_comes_back_not_ok_fails_the_job_and_makes_nothing(marvin):
    FakeMarvin.action_answer = {"ok": False, "result": {"error": "invalid api key"}}

    done = run(marvin)

    assert done["status"] == "failed" and "list_voices did not work" in done["log"] and "invalid api key" in done["log"]
    assert FakeMarvin.created == []


def test_a_dropped_connection_while_listing_the_voices_is_tried_again(marvin):
    """Listing is a read, though it is a POST: a lost answer is asked for again instead of failing the whole import."""
    FakeMarvin.drop_next = 1

    done = run(marvin)

    assert done["status"] == "done", done.get("log")
    assert len(FakeMarvin.action_calls) == 1 and done["result"]["created"] == ["Roger - Laid-Back, Casual", "Sarah"]


# -- v249: the workflow hands the job the list, so a worker capped at Editor can run it --------------------------------------------------------


def test_a_list_handed_with_the_job_is_used_and_the_admin_only_integrations_api_is_never_called(marvin):
    FakeMarvin.admin_only = True  # a worker capped at Editor: any call to the integrations API would be refused

    done = run(marvin, {"listing": {"voices": FakeMarvin.voices, "has_more": False, "configured": None}})

    assert done["status"] == "done", done.get("log")
    assert done["result"] == {"listed": 2, "created": ["Roger - Laid-Back, Casual", "Sarah"], "already": 0}
    assert FakeMarvin.action_calls == []
    assert [c["slug"] for c in FakeMarvin.created] == ["voice-roger", "voice-sarah"]
    assert len(FakeMarvin.uploads) == 2  # the preview clips came from ElevenLabs' public addresses, not from the integrations API


def test_the_list_may_come_wrapped_as_the_integrations_api_wraps_it(marvin):
    FakeMarvin.admin_only = True

    done = run(marvin, {"listing": {"ok": True, "result": {"voices": [FakeMarvin.voices[1]]}}})

    assert done["status"] == "done" and done["result"]["created"] == ["Sarah"] and FakeMarvin.action_calls == []


def test_an_empty_list_is_an_answer_not_a_reason_to_ask_again(marvin):
    FakeMarvin.admin_only = True

    done = run(marvin, {"listing": {"voices": []}})

    assert done["status"] == "done" and done["result"] == {"listed": 0, "created": [], "already": 0} and "No new voices" in done["log"]


@pytest.mark.parametrize("listing", [{}, {"voices": "not a list"}, {"result": {"nothing": 1}}])
def test_a_listing_with_no_voices_in_it_falls_back_to_asking_the_integration(marvin, listing):
    done = run(marvin, {"search": "sarah", "listing": listing})

    assert done["status"] == "done" and FakeMarvin.action_calls == [{"limit": 100, "search": "sarah"}]


def test_a_job_with_no_list_still_needs_an_admin_token_as_before(marvin):
    FakeMarvin.admin_only = True

    done = run(marvin)

    assert done["status"] == "failed" and "403" in done["log"] and FakeMarvin.created == []


def test_the_contract_says_the_list_is_optional_and_an_object():
    (contract,) = worker_jobs.describe_kinds(["import-voices"])

    assert contract["inputs"]["listing"]["required"] is False and contract["inputs"]["listing"]["type"] == "object"
    assert contract["inputs"]["search"]["required"] is False


def test_the_workflow_lists_the_voices_inside_marvin_and_gives_the_job_the_answer():
    import pathlib

    package = json.loads((pathlib.Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json").read_text(encoding="utf-8"))
    workflow = next(b for b in package["blueprints"] if b.get("slug") == "screenplay-import-voices")
    steps = workflow["payload"]["definition"]["actions"]

    listing, queue = steps
    assert (listing["kind"], listing["integration"], listing["action"], listing["id"]) == ("integration", "elevenlabs", "list_voices", "list")
    assert listing["args"] == {"limit": 100, "search": "${input.search}"}
    assert queue["kind"] == "entry" and queue["data"]["kind"] == "import-voices" and queue["data"]["status"] == "queued"
    assert queue["data"]["args"] == {"search": "${input.search}", "listing": "${steps.list.output}"}  # the step's answer rides on the job


# -- a preview clip ElevenLabs no longer serves must not stop the import --------------------------------------------------------------------


def test_a_voice_whose_preview_clip_is_gone_is_still_imported_without_one_and_the_rest_carry_on(marvin):
    FakeMarvin.dead_previews = {"v1"}

    done = run(marvin)

    assert done["status"] == "done", done.get("log")
    assert done["result"]["created"] == ["Roger - Laid-Back, Casual", "Sarah"]
    assert done["result"]["no_preview"] == ["Roger - Laid-Back, Casual (404)"]
    assert "No preview clip for 1: Roger - Laid-Back, Casual (404)" in done["log"] and "that voice was made without one" in done["log"]
    assert [c["slug"] for c in FakeMarvin.created] == ["voice-roger", "voice-sarah"]
    assert "preview" not in FakeMarvin.created[0]["dataJson"] and FakeMarvin.created[1]["dataJson"]["preview"] == "asset-1"  # only Sarah's clip was kept
    assert len(FakeMarvin.uploads) == 1


def test_when_every_clip_is_gone_every_voice_is_still_made(marvin):
    FakeMarvin.dead_previews = {"v1", "v2"}

    done = run(marvin)

    assert done["status"] == "done" and len(done["result"]["created"]) == 2 and len(done["result"]["no_preview"]) == 2 and FakeMarvin.uploads == []
    assert "those voices were made without one" in done["log"]


def test_a_clean_import_has_no_no_preview_note(marvin):
    done = run(marvin)

    assert "no_preview" not in done["result"] and "No preview clip" not in done["log"]

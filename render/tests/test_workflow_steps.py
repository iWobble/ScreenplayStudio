"""A workflow runs its first ten steps and ignores the rest (a workspace may raise the limit, but one that has not is the common case): a package
workflow with an eleventh step silently loses it. `screenplay-take-still` had one: choosing Redo on a still did nothing, because the step that sets
the beat's status to `redo` was the eleventh."""

import json
from pathlib import Path

PACKAGE = json.loads((Path(__file__).resolve().parents[2] / "docs" / "screenplay-studio.marvin-package.json").read_text(encoding="utf-8"))
WORKFLOWS = {b["slug"]: b["payload"]["definition"] for b in PACKAGE["blueprints"] if b["kind"] == "workflow"}


def test_no_workflow_has_more_steps_than_a_workspace_runs_by_default():
    over = {slug: len(d.get("actions") or []) for slug, d in WORKFLOWS.items() if len(d.get("actions") or []) > 10}
    assert not over, f"steps past the tenth never run: {over}"
    assert not {slug for slug, d in WORKFLOWS.items() if len(d.get("on_failure") or []) > 10}


def test_a_still_that_is_redone_gets_the_status_that_requeues_it_inside_the_first_ten_steps():
    steps = WORKFLOWS["screenplay-take-still"]["actions"]
    (settle,) = [s for s in steps if s.get("op") == "set_data" and "steps.keep.output.choice" in json.dumps(s)]
    assert steps.index(settle) < 10 and settle["when"]["value"] == ["Keep", "Redo"]
    assert settle["data"]["status"] == '${steps.keep.output.choice|lower|replace:"keep","approved"}'  # Keep -> approved, Redo -> redo (what screenplay-requeue-redo waits for)

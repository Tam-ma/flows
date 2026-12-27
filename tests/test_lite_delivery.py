"""The Lite playbooks: a declined push or pull request ends the run with the work on its branch.

Follows the routes of the pack deploy makes active, as Lite's engine takes them: a done action goes to `on_pass`, a
declined one to `on_denied`, and a deliver stage whose attempts are used up asks the person, whose "skip this action"
takes `on_denied` too (`use_fallback` in tamma-brain's crates/tamma-brain-core/src/engine.rs).
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import enabled  # noqa: E402
from check import work_tree  # noqa: E402


def active() -> dict:
    tree = work_tree(ROOT)
    return {name: json.loads(tree[path]) for name, path in enabled.active_packs(tree).items()}


def switched_on() -> dict[str, dict]:
    flags = json.loads((ROOT / "enabled.json").read_text("utf-8"))["lite"]
    return {w["workflow_id"]: w for pack in active().values() for w in pack["workflows"] if flags.get(w["workflow_id"], True)}


def calls(stage: dict) -> list[str]:
    return [c.get("action_key") for c in stage.get("exact_calls", []) if c["type"] == "git_action"]


def deliver(workflow: dict, first: str, answers: dict[str, str]) -> tuple[list[str], str]:
    """The delivery actions a run asks for from the stage `first` on, and how it ends."""
    stages, at, asked = {s["stage_id"]: s for s in workflow["stages"]}, first, []
    while True:
        stage = stages[at]
        asked += calls(stage)
        answer = answers.get(at, "done")
        if answer == "skipped after failures":
            if stage["on_exhausted"] != "escalate":
                raise AssertionError(f"{at}: the person isn't asked when the attempts are used up")
            answer = "declined"
        target = stage["on_pass"] if answer == "done" else stage.get("on_denied", "complete")
        if isinstance(target, str):
            return asked, {"complete": "delivered" if answer == "done" else "not delivered"}.get(target, target)
        at = target["goto"]


class Delivery(unittest.TestCase):
    PUSHING = ("issue-to-pr", "bugfix-fast")

    def each(self, answers, want):
        for name in self.PUSHING:
            with self.subTest(name):
                self.assertEqual(deliver(switched_on()[name], "push", answers), want)

    def test_a_declined_push_ends_the_run(self):
        self.each({"push": "declined"}, (["push"], "not delivered"))

    def test_a_declined_pull_request_ends_the_run(self):
        self.each({"open_pr": "declined"}, (["push", "open_pull_request"], "not delivered"))

    def test_skipping_an_action_that_keeps_failing_ends_the_run(self):
        self.each({"push": "skipped after failures"}, (["push"], "not delivered"))
        self.each({"open_pr": "skipped after failures"}, (["push", "open_pull_request"], "not delivered"))

    def test_a_done_push_and_pull_request_end_the_run_delivered(self):
        """Also a project without a remote, where the app answers both with done."""
        self.each({}, (["push", "open_pull_request"], "delivered"))

    def test_no_workflow_that_is_on_calls_merge(self):
        self.assertEqual([(name, s["stage_id"]) for name, w in switched_on().items() for s in w["stages"] if "merge" in calls(s)], [])

    def test_no_step_text_promises_a_local_merge(self):
        self.assertEqual([(name, s["stage_id"]) for name, w in switched_on().items() for s in w["stages"]
                          if "local merge" in s["template"].lower()], [])


if __name__ == "__main__":
    unittest.main()

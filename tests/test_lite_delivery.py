import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
from layout import work_tree  # noqa: E402


def newest_lite_pack() -> tuple[str, dict]:
    head = work_tree(ROOT)
    path = max((p for p in head if cr.parts(p) and cr.parts(p)[0] == "lite"), key=lambda p: cr.parts(p)[2])
    return path, json.loads(head[path])


# The playbooks of the newest pack that deliver: each pushes its branch and then opens a pull request.
DELIVERING = ("issue-to-pr", "bugfix-fast", "lite-spec", "lite-git-commit-push", "lite-branch-sync",
              "lite-pr-review-feedback", "lite-revert", "lite-backport")


def delivery_stage(playbook: dict, action: str) -> dict | None:
    return next((s for s in playbook["stages"] if s.get("kind") == "deliver" and any(
        c.get("type") == "git_action" and c.get("action_key") == action for c in s.get("exact_calls") or [])), None)


class NewestLitePackDelivers(unittest.TestCase):
    """A denied push or pull request ends the run as not_delivered. Nothing falls back to a local merge."""

    def test_each_delivering_playbook_pushes_and_then_opens_a_pull_request(self):
        path, pack = newest_lite_pack()
        playbooks = {w["workflow_id"]: w for w in pack["workflows"]}
        for flow in DELIVERING:
            self.assertIn(flow, playbooks, path)
            push, pr = delivery_stage(playbooks[flow], "push"), delivery_stage(playbooks[flow], "open_pull_request")
            self.assertIsNotNone(push, f"{flow} has no push stage")
            self.assertIsNotNone(pr, f"{flow} has no open_pull_request stage")
            self.assertEqual(push.get("on_pass"), {"goto": pr["stage_id"]}, f"{flow}: a done push goes on to the pull request")
            self.assertEqual(pr.get("on_pass"), "complete", f"{flow}: a done pull request delivers")
        others = [w["workflow_id"] for w in pack["workflows"] if w["workflow_id"] not in DELIVERING
                  and (delivery_stage(w, "push") or delivery_stage(w, "open_pull_request"))]
        self.assertEqual(others, [], "a new delivering playbook is listed in DELIVERING")

    def test_no_stage_merges_locally(self):
        path, pack = newest_lite_pack()
        merges = [f"{w['workflow_id']}/{s['stage_id']}" for w in pack["workflows"] for s in w["stages"]
                  for c in s.get("exact_calls") or [] if c.get("type") == "git_action" and c.get("action_key") == "merge"]
        self.assertEqual(merges, [], path)

    def test_a_denied_push_or_pull_request_ends_the_run_and_a_failure_goes_to_the_person(self):
        path, pack = newest_lite_pack()
        for w in pack["workflows"]:
            for s in w["stages"]:
                keys = {c.get("action_key") for c in s.get("exact_calls") or [] if c.get("type") == "git_action"}
                if s.get("kind") != "deliver" or not keys & {"push", "open_pull_request"}:
                    continue
                where = f"{path}: {w['workflow_id']}/{s['stage_id']}"
                self.assertEqual(s.get("on_denied"), "complete", where)
                self.assertEqual((s.get("on_fail"), s.get("on_exhausted")), ("retry", "escalate"), where)
                self.assertGreaterEqual(s.get("max_retries", 0), 1, where)
                self.assertNotIn("local merge", s.get("template", ""), where)


if __name__ == "__main__":
    unittest.main()

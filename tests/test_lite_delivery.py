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


class NewestLitePackDelivers(unittest.TestCase):
    """A denied push or pull request ends the run as not_delivered. Nothing falls back to a local merge."""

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

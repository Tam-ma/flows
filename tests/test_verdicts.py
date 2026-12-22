import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
import verdicts  # noqa: E402
from layout import commit_tree, work_tree  # noqa: E402


def turn(role):
    return {"type": "provider_turn", "role": role, "tier": "balanced", "allowed_tools": ["read_file", "search"]}


def review(role="reviewer", turn_role=None, documents=("review",), on_revise=None, calls=None):
    return {"stage_id": "check", "role": role, "kind": "review", "requires": {"documents": list(documents)},
            "on_revise": {"goto": "draft"} if on_revise is None else on_revise,
            "exact_calls": [turn(turn_role or role)] if calls is None else calls}


def pack(*stages, v="1.0.0"):
    return {"pack_id": "pack", "version": v, "workflows": [{"workflow_id": "play", "stages": list(stages)}]}


class Verdicts(unittest.TestCase):
    def test_a_reviewer_turn_that_requires_its_review_routes_on_its_verdict(self):
        self.assertEqual(verdicts.findings(pack(review())), [])

    def test_a_review_stage_run_by_another_role_never_gets_a_verdict(self):
        for role, doc in (("orchestrator", "summary"), ("product_owner", "summary"), ("tester", "test_report"),
                          ("developer", "patch"), ("ux_designer", "summary")):
            found = verdicts.findings(pack(review(role, documents=(doc,))))
            self.assertEqual(len(found), 1, role)
            self.assertIn("play: review stage check routes on a verdict", found[0])
            self.assertIn("its provider turn is not a reviewer turn", found[0])
            self.assertIn("requires", found[0])

    def test_each_part_is_checked(self):
        self.assertIn("its provider turn is not a reviewer turn", verdicts.findings(pack(review(turn_role="planner")))[0])
        self.assertIn("it requires summary, which a reviewer turn does not report",
                      verdicts.findings(pack(review(documents=("summary",))))[0])

    def test_desktop_reads_the_verdict_by_the_provider_turns_role_not_the_stages(self):
        self.assertEqual(verdicts.findings(pack(review("planner", turn_role="reviewer"))), [],
                         "an explicit reviewer turn has a verdict whatever the stage's role")
        self.assertEqual(verdicts.findings(pack(review("orchestrator", turn_role="reviewer"))), [])

    def test_brain_accepts_a_stage_that_requires_no_document(self):
        self.assertEqual(verdicts.findings(pack(review(documents=()))), [])
        bare = review()
        del bare["requires"]
        self.assertEqual(verdicts.findings(pack(bare)), [])

    def test_a_reviewer_turn_reports_only_review_so_every_required_document_has_to_accept_it(self):
        both = review(documents=("review", "patch"))
        self.assertIn("requires patch, which a reviewer turn does not report", verdicts.findings(pack(both))[0])
        both["requires"]["document_aliases"] = {"patch": ["review"]}
        self.assertEqual(verdicts.findings(pack(both)), [], "an alias lets review stand in for patch")
        aliased = review(documents=("summary",))
        aliased["requires"]["document_aliases"] = {"summary": ["review"]}
        self.assertEqual(verdicts.findings(pack(aliased)), [])

    def test_omitted_or_empty_calls_are_a_default_turn_in_the_stages_role(self):
        omitted = review()
        del omitted["exact_calls"]
        self.assertEqual(verdicts.findings(pack(omitted)), [], "Brain's default call is a turn in the stage's role")
        self.assertEqual(verdicts.findings(pack(review(calls=[]))), [], "Desktop's default turn is in the stage's role")
        other = review("orchestrator", documents=("summary",), calls=[])
        self.assertIn("its provider turn is not a reviewer turn", verdicts.findings(pack(other))[0])
        only_git = review(calls=[{"type": "git_action", "action_key": "diff_stat"}])
        self.assertIn("it has no provider turn", verdicts.findings(pack(only_git))[0])

    def test_a_review_stage_whose_rejection_halts_may_be_a_persons_decision(self):
        stage = review("orchestrator", documents=("summary",), on_revise="halt")
        self.assertEqual(verdicts.findings(pack(stage)), [])

    def test_a_rejection_that_escalates_or_fails_still_routes_on_a_verdict(self):
        for target in ("escalate", None):
            stage = review("orchestrator", documents=("summary",), on_revise=target or {})
            if target is None:
                del stage["on_revise"]
            self.assertEqual(len(verdicts.findings(pack(stage))), 1, target)
            ok = review(on_revise=target or {})
            if target is None:
                del ok["on_revise"]
            self.assertEqual(verdicts.findings(pack(ok)), [], target)

    def test_work_stages_are_not_checked(self):
        self.assertEqual(verdicts.findings(pack({**review("developer", documents=("patch",)), "kind": "work"})), [])

    def test_findings_name_no_brief(self):
        stage = {**review("orchestrator", documents=("summary",)), "template": "SECRET BRIEF", "title": "SECRET TITLE"}
        self.assertNotIn("SECRET", " ".join(verdicts.findings(pack(stage))))


class VerdictProblems(unittest.TestCase):
    def file(self, *stages, v):
        return json.dumps(pack(*stages, v=v)).encode()

    def test_a_new_version_fails_and_the_newest_published_one_is_a_note(self):
        base = {"lite/pack/1.0.0.json": self.file(review("orchestrator", documents=("summary",)), v="1.0.0")}
        failed, notes = cr.verdict_problems(base, base)
        self.assertEqual(failed, [])
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith("lite/pack/1.0.0.json (published): play: review stage check"), notes)
        bad = {**base, "lite/pack/1.1.0.json": self.file(review("orchestrator", documents=("summary",)), v="1.1.0")}
        failed, notes = cr.verdict_problems(base, bad)
        self.assertEqual(notes, [], "the new version is checked instead of the published one")
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0].startswith("lite/pack/1.1.0.json: play: review stage check"), failed)
        good = {**base, "lite/pack/1.1.0.json": self.file(review(), v="1.1.0")}
        self.assertEqual(cr.verdict_problems(base, good), ([], []))

    def test_brain_flows_are_not_checked(self):
        head = {"brain/alpha/1.0.0.json": json.dumps({"definitionId": "alpha"}).encode()}
        self.assertEqual(cr.verdict_problems({}, head), ([], []))

    def test_every_review_stage_of_the_newest_lite_pack_that_loops_back_has_a_reviewer_turn(self):
        head = work_tree(ROOT)
        lite = [p for p in head if cr.parts(p) and cr.parts(p)[0] == "lite"]
        newest = max(lite, key=lambda p: cr.parts(p)[2])
        self.assertEqual(verdicts.findings(json.loads(head[newest])), [], newest)
        self.assertEqual(cr.verdict_problems(commit_tree(ROOT, "origin/main"), head)[0], [])


if __name__ == "__main__":
    unittest.main()

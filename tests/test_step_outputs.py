import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import step_outputs as so  # noqa: E402
from layout import ROOT  # noqa: E402

S = so.Step


def reads(*stages, role="architect", stage="later", ai=True):
    return S(stage, role, tuple(stages), ai=ai)


class DesktopPasses(unittest.TestCase):
    """cloud_inputs.rs, as it is today: the issue-cycle roles only."""

    def test_the_plan_reaches_the_roles_that_need_it(self):
        earlier = [S("clarify", "planner"), S("plan", "planner")]
        for role in ("tester", "implementer", "repairer", "reviewer"):
            self.assertEqual(so.passed(role, earlier), ["plan"], role)
        for role in ("planner", "architect", "developer", "devops", "sre", "pentester", "orchestrator", "researcher"):
            self.assertEqual(so.passed(role, earlier), [], role)
        self.assertEqual(so.passed("tester", [S("clarify", "planner")]), [], "a clarify step is a summary, not a plan")
        self.assertEqual(so.passed("tester", [S("design", "architect")]), [], "an architect's output is no plan")

    def test_the_test_spec_reaches_the_implementer_alone(self):
        earlier = [S("red", "tester")]
        self.assertEqual(so.passed("implementer", earlier), ["red"])
        self.assertEqual(so.passed("reviewer", earlier), [])
        self.assertEqual(so.passed("developer", earlier), [])

    def test_a_review_reaches_its_answer_and_the_next_review(self):
        review = [S("change", "implementer"), S("review", "reviewer")]
        self.assertEqual(so.passed("implementer", review), ["review"])
        self.assertEqual(so.passed("reviewer", review), ["review"])
        self.assertEqual(so.passed("repairer", review), [], "the repairer's row has no review")
        answered = review + [S("fix", "implementer")]
        self.assertEqual(so.passed("implementer", answered), [], "a change came after it")
        self.assertEqual(so.passed("reviewer", answered), ["review"], "a re-review always sees its last review")
        self.assertEqual(so.passed("reviewer", [S("vote", "pentester")]), [])

    def test_only_ai_turns_are_kept_and_only_the_last_32(self):
        self.assertEqual(so.passed("tester", [S("plan", "planner", ai=False)]), [])
        old = [S("plan", "planner")] + [S(f"s{n}", "developer") for n in range(so.KEPT)]
        self.assertEqual(so.passed("tester", old), [])
        self.assertEqual(so.passed("tester", old[1:] + [S("plan", "planner")]), ["plan"])

    def test_desktops_own_checks_stand_for_a_verify_report(self):
        earlier = [S("verify", "tester", checks=True)]
        self.assertEqual(so.passed("reviewer", earlier), ["verify"])
        self.assertEqual(so.passed("repairer", earlier), ["verify"])
        self.assertEqual(so.passed("developer", earlier), [])

    def test_declared_reads_pass_only_once_desktop_forwards_them(self):
        earlier = [S("inventory", "researcher")]
        self.assertEqual(so.passed("devops", earlier, ["inventory"]), [])
        with unittest.mock.patch.object(so, "READS_STAGES", True):
            self.assertEqual(so.passed("devops", earlier, ["inventory"]), ["inventory"])
            self.assertEqual(so.passed("devops", earlier, []), [])
            self.assertEqual(so.run_findings(earlier + [reads("inventory", role="devops")]), [])


class Findings(unittest.TestCase):
    def test_a_step_that_reads_an_output_it_would_not_get(self):
        steps = [S("inventory", "researcher"), S("apply", "devops"), reads("inventory", role="devops")]
        self.assertEqual(so.run_findings(steps), [{"stage": "later", "role": "devops", "reads": ["inventory"], "desktop_passes": []}])
        self.assertEqual(so.text(so.run_findings(steps)[0]),
                         "step later (devops) reads the output of inventory; a real Desktop passes it nothing")

    def test_what_desktop_passes_is_no_finding(self):
        self.assertEqual(so.run_findings([S("plan", "planner"), reads("plan", role="tester")]), [])
        self.assertEqual(so.run_findings([S("plan", "planner"), reads("plan", role="architect")])[0]["reads"], ["plan"])

    def test_a_stage_that_did_not_run_is_not_missed(self):
        self.assertEqual(so.run_findings([S("a", "researcher"), reads("b")]), [])

    def test_an_action_step_gets_nothing_and_leaves_nothing(self):
        found = so.run_findings([S("plan", "planner"), reads("plan", role="reviewer", ai=False)])
        self.assertEqual(found, [{"stage": "later", "role": "reviewer", "reads": ["plan"], "desktop_passes": []}])
        self.assertEqual(so.run_findings([S("file", "orchestrator", ai=False), reads("file")]), [])

    def test_a_brief_that_refers_back_reads_some_earlier_step(self):
        back = so.step("file", "orchestrator", "File one issue per stale grant the audit identified.", True, None, None)
        self.assertTrue(back.refers_back)
        self.assertEqual(so.run_findings([S("audit", "pentester"), back])[0]["reads"], [so.EARLIER])
        self.assertEqual(so.run_findings([back]), [], "the first step has nothing to read")
        plain = so.step("scan", "pentester", "Scan the repository for secrets.", True, None, None)
        self.assertFalse(plain.refers_back)

    def test_a_reading_comes_before_the_wording_and_a_declaration_before_both(self):
        brief = "Rank the findings."
        self.assertTrue(so.step("rank", "po", brief, True, None, None).refers_back)
        self.assertEqual(so.step("rank", "po", brief, True, None, {}), S("rank", "po"))
        self.assertEqual(so.step("rank", "po", brief, True, None, {"rank": ["scan"]}).reads, ("scan",))
        self.assertEqual(so.step("rank", "po", brief, True, ["audit"], {"rank": ["scan"]}).reads, ("audit",))

    def test_a_lite_prior_reads_the_ai_step_just_before(self):
        def lite(stage, role, prior=True, ai=True, checks=False):
            return S(stage, role, None, prior, False, ai, checks)
        self.assertEqual(so.run_findings([lite("a", "researcher", False), lite("b", "architect")])[0]["reads"], ["a"])
        self.assertEqual(so.run_findings([lite("plan", "planner", False), lite("impl", "implementer")]), [])
        self.assertEqual(so.run_findings([lite("verify", "tester", False, checks=True), lite("review", "reviewer")]), [])
        self.assertEqual(so.run_findings([lite("a", "researcher", False), lite("push", "orchestrator", ai=False)]), [],
                         "a git action has no use for its template")
        self.assertEqual(so.run_findings([lite("gate", "orchestrator", False, ai=False), lite("b", "architect")]), [])
        self.assertEqual(so.run_findings([lite("b", "architect", False), lite("b", "architect")]), [], "its own retry")


class Flows(unittest.TestCase):
    def brain(self, *stages):
        return {"customProperties": {"tamma:catalogSpec": {"stages": [
            {"stage_id": s, "role": r, "kind": k, "brief": b} for s, r, k, b in stages]}}}

    def test_a_brain_flow_runs_its_stages_in_order_and_a_gate_is_no_step(self):
        doc = self.brain(("scan", "pentester", "work", "Scan it."), ("ok", "orchestrator", "gate", ""),
                         ("file", "orchestrator", "bookkeeping", "File the findings."))
        self.assertEqual(so.findings("brain", doc), ["step file (orchestrator) reads the output of an earlier step; "
                                                      "a real Desktop passes it nothing"])
        self.assertEqual(so.findings("brain", doc, {"brain/x/1.0.0": {}}, "x/1.0.0"), [])
        self.assertEqual(so.findings("brain", doc, {"brain/x/1.0.0": {"file": ["scan"]}}, "x/1.0.0"),
                         ["step file (orchestrator) reads the output of scan; a real Desktop passes it nothing"])
        self.assertEqual(so.findings("brain", {"customProperties": {}}), [])

    def test_a_lite_playbook_is_walked_along_its_transitions(self):
        def stage(sid, role, nxt=None, template="{{prior.summary}}", **more):
            return {"stage_id": sid, "role": role, "template": template, "exact_calls": [{"type": "provider_turn"}],
                    **({"on_pass": {"goto": nxt}} if nxt else {}), **more}
        wf = {"workflow_id": "w", "version": "1.0.0", "entry": "plan", "stages": [
            stage("plan", "planner", "impl", template="Plan it."), stage("impl", "implementer", "review"),
            stage("review", "reviewer", "store", on_revise={"goto": "impl"}), stage("store", "orchestrator")]}
        self.assertEqual(so.findings("lite", {"workflows": [wf]}), [
            "w: step review (reviewer) reads the output of impl; a real Desktop passes it plan",
            "w: step store (orchestrator) reads the output of review; a real Desktop passes it nothing",
            "w: step review (reviewer) reads the output of impl; a real Desktop passes it plan, review"])  # round 2
        self.assertEqual(so.findings("lite", {"workflows": [wf]}, {"lite/w/1.0.0": {}}), [])


class Readings(unittest.TestCase):
    def test_every_reading_names_earlier_stages_of_a_version_here(self):
        readings = so.load_readings()
        self.assertTrue(readings)
        for name, reading in readings.items():
            path = ROOT / f"{name}.json"
            self.assertTrue(path.exists(), name)
            spec = (json.loads(path.read_bytes()).get("customProperties") or {}).get("tamma:catalogSpec")
            if not spec:
                continue  # Desktop's own flows: their stages come from the Elsa definition
            ids = [s["stage_id"] for s in spec["stages"]]
            for stage, earlier in reading.items():
                self.assertIn(stage, ids, name)
                for e in earlier:
                    self.assertLess(ids.index(e), ids.index(stage), f"{name}: {stage} reads {e}")


if __name__ == "__main__":
    unittest.main()

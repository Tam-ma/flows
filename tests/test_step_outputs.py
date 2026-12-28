import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import features as ft  # noqa: E402
import routes  # noqa: E402
import step_outputs as so  # noqa: E402
from layout import ROOT  # noqa: E402

S = so.Step


def reads(*stages, role="architect", stage="later", ai=True):
    return S(stage, role, tuple(stages), ai=ai)


def declares(*stages, role="architect", stage="later", inferred=None):
    return S(stage, role, inferred, declared=tuple(stages))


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

    def test_a_verify_report_is_no_check_output(self):
        # Desktop gives a reviewer its own test and lint output, not the report a verify step wrote (coverage
        # before and after, as lite-test-authoring's coverage_verify reports and its review reads).
        verify = S("coverage_verify", "tester")
        self.assertEqual(so.passed("reviewer", [verify]), [])
        self.assertEqual(so.passed("repairer", [verify]), [])
        lite = [verify, S("review", "reviewer", prior=True)]
        self.assertEqual(so.run_findings(lite), [{"stage": "review", "role": "reviewer", "reads": ["coverage_verify"],
                                                  "desktop_passes": []}])

    def test_declared_reads_pass_only_once_desktop_forwards_them(self):
        earlier = [S("inventory", "researcher")]
        with unittest.mock.patch.object(so, "READS_STAGES", False):
            self.assertEqual(so.passed("devops", earlier, ["inventory"]), [])
            self.assertFalse(so.fails_new_versions())
        with unittest.mock.patch.object(so, "READS_STAGES", True):
            self.assertTrue(so.fails_new_versions())
            self.assertEqual(so.passed("devops", earlier, ["inventory"]), ["inventory"])
            self.assertEqual(so.passed("devops", earlier, []), [])
            self.assertEqual(so.run_findings(earlier + [declares("inventory", role="devops")]), [])

    def test_with_forwarding_on_an_inferred_read_that_is_not_declared_stays_a_finding(self):
        earlier = [S("dry_run", "dba"), S("notes", "sre")]
        with unittest.mock.patch.object(so, "READS_STAGES", True):
            self.assertEqual(so.run_findings(earlier + [reads("dry_run", role="reviewer")])[0]["reads"], ["dry_run"],
                             "recorded by hand, declared nowhere")
            both = so.run_findings(earlier + [declares("notes", role="reviewer", inferred=("dry_run", "notes"))])
            self.assertEqual(both, [{"stage": "later", "role": "reviewer", "reads": ["dry_run"], "desktop_passes": ["notes"]}])
            self.assertEqual(so.run_findings(earlier + [declares("notes", inferred=("notes",))]), [])
            prior = S("later", "architect", None, True, declared=("dry_run",))
            self.assertEqual(so.run_findings(earlier + [prior])[0]["reads"], ["notes"], "{{prior}} is not declared")
            vague = so.step("later", "architect", "Rank the findings.", True, ["notes"], None)
            self.assertEqual(so.run_findings(earlier + [vague]), [], "it says what it reads")
            self.assertEqual(so.run_findings(earlier + [so.step("later", "architect", "Rank the findings.", True, None, None)])[0]["reads"],
                             [so.EARLIER])

    def test_with_forwarding_on_db_still_needs_its_dry_run(self):
        doc = json.loads((ROOT / "brain/db/1.0.0.json").read_bytes())
        readings = so.load_readings()
        before = so.findings("brain", doc, readings, "db/1.0.0")
        with unittest.mock.patch.object(so, "READS_STAGES", True):
            self.assertEqual(so.findings("brain", doc, readings, "db/1.0.0"), before)
        self.assertIn("step review_db_plan (reviewer) reads the output of dry_run_db_op; a real Desktop passes it nothing",
                      before)
        self.assertEqual(len(before), 2)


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

    def test_a_reading_comes_before_the_wording_and_a_declaration_is_kept_apart(self):
        brief = "Rank the findings."
        self.assertTrue(so.step("rank", "po", brief, True, None, None).refers_back)
        self.assertEqual(so.step("rank", "po", brief, True, None, {}), S("rank", "po"))
        self.assertEqual(so.step("rank", "po", brief, True, None, {"rank": ["scan"]}).reads, ("scan",))
        both = so.step("rank", "po", brief, True, ["audit"], {"rank": ["scan"]})
        self.assertEqual((both.declared, both.reads), (("audit",), ("scan",)))

    def test_a_lite_prior_reads_the_ai_step_just_before(self):
        def lite(stage, role, prior=True, ai=True):
            return S(stage, role, None, prior, False, ai)
        self.assertEqual(so.run_findings([lite("a", "researcher", False), lite("b", "architect")])[0]["reads"], ["a"])
        self.assertEqual(so.run_findings([lite("plan", "planner", False), lite("impl", "implementer")]), [])
        self.assertEqual(so.run_findings([lite("verify", "tester", False), lite("review", "reviewer")])[0]["reads"], ["verify"])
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

    def test_a_brief_given_as_a_fill_is_read_by_its_text(self):
        doc = {"customProperties": {"tamma:catalogSpec": {"stages": [
            {"stage_id": "scan", "role": "pentester", "kind": "work", "brief": "Scan it."},
            {"stage_id": "rank", "role": "po", "kind": "work", "brief": {"fill": "Rank the findings, pass {input.pass}."}}]}}}
        self.assertEqual(so.findings("brain", doc), ["step rank (po) reads the output of an earlier step; "
                                                      "a real Desktop passes it nothing"])

    def test_a_call_gets_what_its_fill_names_from_the_client(self):
        """A fill is filled by the client itself (calls-and-fill), not passed as a turn's input. A bookkeeping stage
        can't declare reads_stages, so its fills alone say what it gets."""
        def flow(params):
            return {"customProperties": {"tamma:catalogSpec": {"stages": [
                {"stage_id": "settle", "role": "orchestrator", "kind": "work", "brief": "Decide."},
                {"stage_id": "rate", "role": "orchestrator", "kind": "work", "brief": "Rate."},
                {"stage_id": "file", "role": "orchestrator", "kind": "bookkeeping", "brief": "File one issue.",
                 "call": {"type": "tracker_action", "key": "file_issue", "params": params}}]}}}
        reading = {"brain/x/1.0.0": {"file": ["settle", "rate"]}}
        nested = {"title": {"fill": "Tech debt: {settle.issue_title}"}, "labels": ["x", {"fill": "tamma:{rate.priority}"}]}
        self.assertEqual(so.findings("brain", flow(nested), reading, "x/1.0.0"), [])
        self.assertEqual(so.fills(nested), ("settle", "rate"))
        self.assertEqual(so.findings("brain", flow({"title": {"fill": "Tech debt: {settle.issue_title}"}}), reading, "x/1.0.0"),
                         ["step file (orchestrator) reads the output of rate; a real Desktop passes it settle"],
                         "a stage it reads but never fills from is not passed")
        self.assertEqual(so.fills({"fill": "pass {input.pass}"}), (), "an input is no stage")

    def test_a_call_gets_the_list_its_items_name_from_the_client(self):
        """Engine 14: a call's items come from the client's own output of the stage `from` names, which the stage also
        declares in reads_stages. The client reads that list itself; no turn is passed it."""
        items = {"items": {"from": "draft_issues.issues"}}
        self.assertEqual(so.fills(items), ("draft_issues",))
        self.assertEqual(so.fills({"type": "tracker_action", "action": "tracker.issue.create", "params": items}),
                         ("draft_issues",), "the wire step's call has the same params")
        self.assertEqual(so.findings("brain", self.items_flow(items, ["draft_issues"])), [])
        self.assertEqual(so.findings("brain", self.items_flow(items, ["draft_issues", "rate"])),
                         ["step create (orchestrator) reads the output of rate; a real Desktop passes it draft_issues"],
                         "a stage it declares but takes no list from is not passed")
        self.assertEqual(so.fills({"items": ["draft_issues.issues"]}), (), "only the object form names a stage")

    @staticmethod
    def items_flow(params, reads, first="draft_issues", after=None):
        stages = [{"stage_id": first, "role": "product_owner", "kind": "work", "brief": "Draft."},
                  {"stage_id": "rate", "role": "orchestrator", "kind": "work", "brief": "Rate."},
                  {"stage_id": "create", "role": "orchestrator", "kind": "bookkeeping",
                   "call": {"type": "tracker_action", "key": "tracker.issue.create", "params": params}}]
        if reads is not None:
            stages[2]["reads_stages"] = reads
        if after:
            stages.append(after)
        return {"customProperties": {"tamma:catalogSpec": {"stages": stages}}}

    def test_an_items_source_is_split_at_its_last_dot_as_tamma_does(self):
        """CatalogPlaceholders.Split (tamma 5444175a): the field is after the last dot and is an id; the stage is all
        before it, dots and all, and is never empty."""
        self.assertEqual(so.fills({"items": {"from": "draft.missing.issues"}}), ("draft.missing",))
        self.assertEqual(so.fills({"items": {"from": "draft.missing.issues"}}, ("draft",)), ("draft.missing",),
                         "a shorter known id does not win: the split is at the last dot")
        for bad in ("draft.", "draft", ".issues", "draft.Issues", "draft.1st"):
            with self.subTest(bad=bad):
                self.assertEqual(so.fills({"items": {"from": bad}}), ())

    def test_an_items_source_the_engine_refuses_is_a_finding(self):
        """CatalogFlowPolicy.Calls.cs ValidateParam: the source is stage.field, its stage is in the call stage's
        reads_stages and is no gate. The stage also has to exist and run before the call."""
        def found(params, reads, **kw):
            return so.findings("brain", self.items_flow(params, reads, **kw))
        # A source that names no stage.field gives no list, so the stage it declares is not passed either.
        bad = ["step create: its call's items are not {\"from\": \"stage.field\"} and nothing else",
               "step create (orchestrator) reads the output of draft_issues; a real Desktop passes it nothing"]
        self.assertEqual(found({"items": {"from": "draft_issues"}}, ["draft_issues"]), bad, "no field")
        self.assertEqual(found({"items": {"from": "draft_issues."}}, ["draft_issues"]), bad, "a trailing dot")
        self.assertEqual(found({"items": {"from": "draft_issues.issues"}}, None),
                         ["step create: its call's items name draft_issues, which is not in its reads_stages"], "not declared")
        self.assertEqual(found({"items": {"from": "draft_issues.issues"}}, ["rate"]),
                         ["step create: its call's items name draft_issues, which is not in its reads_stages",
                          "step create (orchestrator) reads the output of rate; a real Desktop passes it draft_issues"])
        self.assertEqual(found({"items": {"from": "draft.missing.issues"}}, ["draft.missing"]),
                         ["step create: its call's items name draft.missing, a stage the flow does not have"],
                         "a dotted stage name that is no stage")
        self.assertEqual(found({"items": {"from": "draft.v2.issues"}}, ["draft.v2"], first="draft.v2"), [],
                         "a stage id may hold dots")
        self.assertEqual(found({"items": {"from": "nowhere.issues"}}, ["nowhere"]),
                         ["step create: its call's items name nowhere, a stage the flow does not have"])
        shape = "step create: its call's items are not {\"from\": \"stage.field\"} and nothing else"
        for items in ({"from": "draft_issues.issues", "extra": True}, "draft_issues.issues", ["draft_issues.issues"], {"from": 3}, None):
            with self.subTest(items=items):
                self.assertIn(shape, found({"items": items}, ["draft_issues"]),
                              "ValidateParam: an object with exactly one property, from, a string")
        for items in ({"from": "ok.issues"}, {"from": "ok.issues", "extra": True}):
            with self.subTest(items=items):
                gate = {"stage_id": "ok", "role": "orchestrator", "kind": "gate",
                        "questions_from": {"stage": "draft_issues", "field": "questions"}}
                doc = self.items_flow({"items": items}, ["ok"])
                doc["customProperties"]["tamma:catalogSpec"]["stages"].insert(1, gate)
                self.assertIn("step create: its call's items name ok, a gate, which has no list"
                              if len(items) == 1 else shape, so.findings("brain", doc),
                              "a gate gives no list, one with questions_from too")
        after = {"stage_id": "work", "role": "developer", "kind": "work", "brief": "Do it.", "reads_stages": ["rate"],
                 "after": [{"type": "tracker_action", "key": "tracker.issue.label", "params": {"items": {"from": "draft_issues.labels"}}}]}
        doc = self.items_flow({"items": {"from": "draft_issues.issues"}}, ["draft_issues"], after=after)
        self.assertEqual(so.findings("brain", doc), ["step work: its call's items name draft_issues, which is not in its reads_stages"],
                         "an after call is held to the same rules")

    def test_when_an_items_source_runs_is_left_to_the_reads_stages_rules(self):
        """tamma checks only the source's shape, its reads_stages and the gate in ValidateParam; whether the stage can
        run before the call is ValidateReadsStages' question. A stage with a call makes the version a routed one
        (UsesRoutes, CatalogFlowPolicy.cs:290-294 at b36f4da7), so the route graph answers it (Routes.cs:794), and
        on_revise_stage is refused there (ValidateReplacedFields, Routes.cs:553-561): tools/routes.py, not
        features.reads_stages_problems, says so, through the findings() the structure check runs."""
        later = {"stage_id": "later", "role": "orchestrator", "kind": "work", "brief": "Later."}
        doc = self.items_flow({"items": {"from": "later.issues"}}, ["later"], after=later)
        self.assertEqual(so.item_findings(doc), [])
        spec = doc["customProperties"]["tamma:catalogSpec"]
        self.assertEqual(ft.reads_stages_problems(spec), [], "a routed version: the route graph decides")
        for st in spec["stages"]:
            st["title"] = st["stage_id"]  # a stage without a title does not deserialize, and findings() stops there
        self.assertIn("routes: stage 3: reads_stages 1 names stage 4, which always runs later", routes.findings(doc))
        spec["stages"][3]["on_revise_stage"] = "create"
        self.assertIn("routes: stage 4: on_revise_stage cannot be used with routes", routes.findings(doc))
        self.assertEqual(so.item_findings(doc), [])

    def test_a_fill_names_any_stage_id_the_flow_can_have(self):
        """Stage ids are letters, digits and . _ : - (features.STAGE_ID); a dotted id is the longest one known."""
        for sid in ("Scan", "1scan", "scan:one", "scan_two-3"):
            doc = {"customProperties": {"tamma:catalogSpec": {"stages": [
                {"stage_id": sid, "role": "pentester", "kind": "work", "brief": "Scan it."},
                {"stage_id": "rank", "role": "po", "kind": "work", "brief": {"fill": "Rank the findings: {%s.items}" % sid}}]}}}
            self.assertEqual(so.findings("brain", doc), [], sid)
        self.assertEqual(so.fills({"fill": "{scan.v2.title}"}, ("scan", "scan.v2")), ("scan.v2",))
        self.assertEqual(so.fills({"fill": "{scan.v2.title}"}, ("scan",)), ("scan",))
        self.assertEqual(so.fills({"fill": "{scan.title}"}), ("scan",), "without the flow's ids, up to the first dot")

    def test_a_lite_playbook_is_walked_along_its_transitions(self):
        def stage(sid, role, nxt=None, template="{{prior.summary}}", **more):
            return {"stage_id": sid, "role": role, "template": template, "exact_calls": [{"type": "provider_turn"}],
                    **({"on_pass": {"goto": nxt}} if nxt else {}), **more}
        # A playbook Desktop starts as a workflow: issue-to-pr. A standalone one is passed nothing (class Standalone).
        wf = {"workflow_id": "issue-to-pr", "version": "1.0.0", "entry": "plan", "stages": [
            stage("plan", "planner", "impl", template="Plan it."), stage("impl", "implementer", "review"),
            stage("review", "reviewer", "store", on_revise={"goto": "impl"}), stage("store", "orchestrator")]}
        self.assertEqual(so.findings("lite", {"workflows": [wf]}), [
            "issue-to-pr: step review (reviewer) reads the output of impl; a real Desktop passes it plan",
            "issue-to-pr: step store (orchestrator) reads the output of review; a real Desktop passes it nothing",
            "issue-to-pr: step review (reviewer) reads the output of impl; a real Desktop passes it plan, review"])  # round 2
        self.assertEqual(so.findings("lite", {"workflows": [wf]}, {"lite/issue-to-pr/1.0.0": {}}), [])


    def test_a_lite_review_of_a_verify_report_is_a_finding(self):
        # lite-test-authoring: coverage_verify writes a test report with coverage before and after; review reads it.
        call = [{"type": "provider_turn"}]
        wf = {"workflow_id": "w", "version": "1.0.0", "entry": "coverage_verify", "stages": [
            {"stage_id": "coverage_verify", "role": "tester", "kind": "verify", "template": "Report coverage.",
             "requires": {"documents": ["test_report"]}, "exact_calls": call, "on_pass": {"goto": "review"}},
            {"stage_id": "review", "role": "reviewer", "kind": "review", "template": "{{prior.summary}}", "exact_calls": call}]}
        self.assertEqual(so.findings("lite", {"workflows": [wf]}),
                         ["w: step review (reviewer) reads the output of coverage_verify; a real Desktop passes it nothing"])
        pack = json.loads((ROOT / "lite/reference/1.4.0.json").read_bytes())
        self.assertIn("lite-test-authoring: step review (reviewer) reads the output of coverage_verify; a real Desktop "
                      "passes it nothing", so.findings("lite", pack))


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


class Standalone(unittest.TestCase):
    """Released Desktop starts only three Lite playbooks as workflows; the others get only what a step declares."""

    def test_a_standalone_playbook_is_passed_nothing(self):
        steps = [so.Step("plan", "planner"), so.Step("review", "reviewer", reads=("plan",))]
        self.assertEqual(so.run_findings(steps), [])
        self.assertEqual(so.run_findings(steps, standalone=True),
                         [{"stage": "review", "role": "reviewer", "reads": ["plan"], "desktop_passes": []}])

    def test_a_standalone_playbook_is_passed_what_a_step_declares_and_no_more(self):
        steps = [so.Step("plan", "planner"), so.Step("ask", "planner"),
                 so.Step("review", "reviewer", reads=("plan", "ask"), declared=("plan",))]
        self.assertEqual(so.run_findings(steps, standalone=True),
                         [{"stage": "review", "role": "reviewer", "reads": ["ask"], "desktop_passes": ["plan"]}])

    def test_which_playbooks_desktop_starts_as_workflows(self):
        self.assertEqual(so.WORKFLOW_PLAYBOOKS, {"issue-to-pr", "bugfix-fast", "parallel-feature"})
        def pack(wid):
            return {"workflows": [{"workflow_id": wid, "version": "1.0.0", "entry": "plan", "stages": [
                {"stage_id": "plan", "role": "planner", "exact_calls": [{"type": "provider_turn"}], "on_pass": {"goto": "review"}},
                {"stage_id": "review", "role": "reviewer", "exact_calls": [{"type": "provider_turn"}]}]}]}
        reading = {"review": ["plan"]}
        self.assertEqual(so.findings("lite", pack("issue-to-pr"), {"lite/issue-to-pr/1.0.0": reading}), [])
        self.assertEqual(len(so.findings("lite", pack("lite-plan"), {"lite/lite-plan/1.0.0": reading})), 1)


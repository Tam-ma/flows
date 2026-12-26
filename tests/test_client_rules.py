import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check  # noqa: E402
import client_rules as cr  # noqa: E402
from layout import FLOW_PATH, ROOT, work_tree  # noqa: E402

PATH = "brain/made-up/1.0.0.json"


def flow(*stages, spec=None):
    return {"definitionId": "made-up", "customProperties": {
        "tamma:catalogSpec": spec if spec is not None else {"workflow_id": "made-up", "stages": list(stages)}}}


def gate(choices, routes, action="forge.pr.create", **more):
    return {"stage_id": "ask", "title": "Ask", "role": "orchestrator", "kind": "gate", "human_approval_action": action,
            "choices": choices, "routes": routes, **more}


def step(output):
    return {"stage_id": "plan", "title": "Plan", "role": "architect", "kind": "work", "output": output}


def local(**fields):
    return cr.findings(flow(step({"local": fields})))


class ReviewerSteps(unittest.TestCase):
    """Desktop 0.1.75 reads from the declaration whether a reviewer step is a review (tamma-desktop#1250)."""

    def found(self, base=False, **more):
        stage = {"stage_id": "look", "role": "reviewer", "kind": "work", **more}
        head = {PATH: json.dumps(flow(stage)).encode()}
        return cr.undeclared(head if base else {}, head)

    def test_a_new_one_declares_a_review_or_a_report(self):
        self.assertIn(f"{PATH}: stage look: a reviewer step declares", self.found()[0])
        self.assertTrue(self.found(output={"local": {"text": {"max_chars": 10}}}))
        self.assertTrue(self.found(output={"report": {}}))
        report = {"report": {"same": {"enum": ["yes", "no"]}}}
        for more in ({"kind": "review_vote"}, {"output_schema": "review_findings"}, {"output_schema": "review_vote"},
                     {"output": report}):
            self.assertEqual(self.found(**more), [], more)
        # Desktop reads any other output_schema as a report, so a mistyped review name drops the verdict.
        for schema in ("review_votes", " "):
            self.assertTrue(self.found(output_schema=schema), schema)
        self.assertTrue(self.found(output_schema="review_votes", output=report))
        self.assertTrue(self.found(role="reviewer "))

    def test_a_step_that_needs_an_approval_cannot_be_a_report(self):
        report = {"report": {"same": {"enum": ["yes", "no"]}}}
        self.assertIn("stage look: proof_kind review_approved", self.found(proof_kind="review_approved", output=report)[0])

    def test_a_sub_flow_stage_runs_no_step_of_its_own(self):
        self.assertEqual(self.found(sub_flow={"flow": "made-up", "version": "1.0.0"}), [])

    def test_other_roles_and_published_versions_are_left(self):
        self.assertEqual(self.found(role="architect"), [])
        self.assertEqual(self.found(kind="gate"), [])
        self.assertEqual(self.found(base=True), [])


class Gates(unittest.TestCase):
    def test_a_yes_may_go_on(self):
        for yes in ("accept", "add", "approve", "create", "file", "go", "post", "publish", "run"):
            self.assertEqual(cr.findings(flow(gate({yes: "Yes", "decline": "No"}, {yes: "next", "decline": {"end": "declined"}}))),
                             [], yes)

    def test_any_other_choice_may_not(self):
        # Fail closed: an id nobody listed counts as no yes, a refusal or not.
        for other in ("reject", "decline", "skip", "propose", "approve_later", "continue", "yes"):
            found = cr.findings(flow(gate({"approve": "Yes", other: "Other"}, {"approve": "next", other: "next"})))
            self.assertEqual(len(found), 1, other)
            self.assertIn(f"stage ask: choice {other} routes next", found[0])

    def test_a_choice_that_goes_elsewhere_approves_nothing(self):
        for route in ({"goto": "record"}, {"goto": "plan", "loop": "again", "else": "next"}, {"end": "declined"}, "halt", "escalate"):
            self.assertEqual(cr.findings(flow(gate({"approve": "Yes", "reject": "No"}, {"approve": "next", "reject": route}))), [], route)

    def test_a_gate_that_names_no_action_is_a_question(self):
        for action in (None, "", "  "):
            self.assertEqual(cr.findings(flow(gate({"answer": "Send it"}, {"answer": "next"}, action))), [])

    def test_an_action_of_control_characters_is_still_an_action(self):
        """.NET's IsNullOrWhiteSpace takes U+001C to U+001F for text, so tamma marks the choices of such a gate."""
        for action in ("\x1c", "\x1f"):
            with self.subTest(action=action):
                found = cr.gate_problems(gate({"run": {}, "hold": {}}, {"hold": "next"}, action=action))
                self.assertEqual(len(found), 1, found)
        for action in (None, "", "  \t\n"):
            with self.subTest(blank=action):
                self.assertEqual(cr.gate_problems(gate({"run": {}, "hold": {}}, {"hold": "next"}, action=action)), [])

    def test_a_refusal_name_never_goes_on_at_any_gate(self):
        """Desktop up to 0.1.73 reads an answer with one of these names as a refusal, and takes it unverified."""
        for name in ("reject", "No", "CANCEL", "abort", "stop", "edit", "change", "deny", "ask-later", "Ask_Later"):
            for action in (None, "forge.pr.create"):
                with self.subTest(name=name, action=action):
                    found = cr.gate_problems(gate({"approve": {}, name: {}}, {"approve": "next", name: "next"}, action=action))
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(name, found[0])
        self.assertEqual(cr.gate_problems(gate({"answer": {}, "stop": {}}, {"answer": "next", "stop": "halt"}, action=None)), [])

    def test_a_gate_without_choices_has_approve_alone(self):
        self.assertEqual(cr.findings(flow(gate(None, {"denied": "halt"}))), [])
        self.assertEqual(cr.findings(flow(gate(None, None))), [])

    def test_a_failure_route_is_no_choice(self):
        self.assertEqual(cr.findings(flow(gate({"approve": "Yes"}, {"approve": "next", "failed": "next"}))), [])


class LocalFields(unittest.TestCase):
    def test_a_field_has_a_cap(self):
        for caps in ({"max_chars": 1}, {"max_chars": 10000}, {"max_items": 1}, {"max_items": 100}, {"max_items": 5, "max_chars": 200}):
            self.assertEqual(local(notes=caps), [], caps)
        for caps in ({}, None, [], "text", 5, {"type": "string"}, {"max_chars": 5, "min_chars": 1}, {"max_chars": 0},
                     {"max_chars": 10001}, {"max_items": 101}, {"max_items": 0}, {"max_chars": True}, {"max_chars": 1.5},
                     {"max_chars": None}, {"max_chars": "5"}):
            found = local(notes=caps)
            self.assertEqual(len(found), 1, caps)
            self.assertIn("stage plan: output.local.notes declares max_chars", found[0])

    def test_no_sections_or_documents(self):
        for name in ("sections", "documents"):
            for value in (["plan"], {"max_chars": 5}):
                found = local(**{name: value})
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"output.local.{name}", found[0])

    def test_a_result_keeps_its_own_names(self):
        for name in ("status", "data", "files", "full_json_path", "data_omitted_inline"):
            self.assertIn(f"output.local.{name}: ", local(**{name: {"max_chars": 5}})[0])
            self.assertIn(f"output.report.{name}: ", cr.findings(flow(step({"report": {name: {"bool": True}}})))[0])

    def test_summary_is_local_only(self):
        self.assertEqual(local(summary={"max_chars": 500}), [])
        self.assertIn("output.report.summary: ", cr.findings(flow(step({"report": {"summary": {"enum": ["good"]}}})))[0])

    def test_a_name_is_in_one_of_the_two(self):
        found = cr.findings(flow(step({"report": {"plan": {"bool": True}}, "local": {"plan": {"max_chars": 5}}})))
        self.assertEqual(len(found), 1)
        self.assertIn("plan is in both report and local", found[0])

    def test_the_caps_together_fit_64_kib(self):
        six = {f"f{n}": {"max_chars": 10000} for n in range(6)}
        self.assertEqual(local(**six, rest={"max_chars": 5536}), [])
        found = local(**six, rest={"max_chars": 5537})
        self.assertEqual(len(found), 1)
        self.assertIn("65537", found[0])
        self.assertIn("65536", found[0])
        self.assertEqual(local(rows={"max_items": 8, "max_chars": 8192}), [])
        self.assertEqual(len(local(rows={"max_items": 9, "max_chars": 8192})), 1)

    def test_a_list_without_max_chars_adds_nothing(self):
        self.assertEqual(local(rows={"max_items": 100}, rest={"max_chars": 10000}), [])

    def test_a_stage_without_local_fields(self):
        for output in (None, {}, {"local": None}, {"report": {"done": {"bool": True}}, "result_from": "done"}):
            self.assertEqual(cr.findings(flow(step(output))), [], output)
        self.assertEqual(len(cr.findings(flow(step({"local": ["notes"]})))), 1)


class Files(unittest.TestCase):
    BAD = gate({"reject": "No"}, {"reject": "next"})

    def test_a_spec_is_read_wherever_tamma_reads_it(self):
        spec = {"stages": [self.BAD]}
        activity = {"definitionId": "x", "root": {"activities": [{"type": "Tamma.BrainCell.InitCatalogFlow", "specJson": {
            "expression": {"type": "Literal", "value": json.dumps(spec)}}}]}}
        for doc in (flow(spec=spec), flow(spec=json.dumps(spec)), activity):
            self.assertEqual(len(cr.findings(doc)), 1)

    def test_a_shape_it_cannot_read_is_no_crash(self):
        for spec in ({}, {"stages": None}, {"stages": ["x", None]}, {"stages": [{"kind": "gate", "human_approval_action": 5, "choices": [], "routes": 3}]},
                     {"stages": [{"output": "x"}, {"output": {"report": [], "local": {}}}]}):
            self.assertEqual(cr.findings(flow(spec=spec)), [], spec)
        self.assertEqual(cr.problems({PATH: b"{", "lite/x/1.0.0.json": b"{}", "brain/y/1.0.0.json": b"[]"}), [])

    def test_a_message_repeats_only_a_plain_id(self):
        bad = {**gate({"No\nway": "No"}, {"No\nway": "next"}), "stage_id": "A b"}
        found = cr.findings(flow(bad))
        self.assertEqual(len(found), 1)
        self.assertIn("stage 1: a choice routes next", found[0])

    def test_the_structure_check_runs_it(self):
        found = check.problems({}, {PATH: json.dumps(flow(self.BAD)).encode()})
        self.assertTrue(any(p.startswith(f"{PATH}: stage ask: choice reject") for p in found), found)

    def test_every_published_version_holds(self):
        tree = work_tree(ROOT)
        self.assertEqual(cr.problems(tree), [])
        path = "brain/load-test/1.1.0.json"
        self.assertTrue(FLOW_PATH.fullmatch(path))
        doc = json.loads(tree[path])
        asks = next(s for s in doc["customProperties"]["tamma:catalogSpec"]["stages"] if s["stage_id"] == "approve_run")
        asks["routes"].update({c: "next" for c in asks["choices"]})
        self.assertTrue(cr.problems({path: json.dumps(doc).encode()}))


if __name__ == "__main__":
    unittest.main()

"""desktop-coding 2.0.0 and desktop-issue-cycle 1.1.0: where a disputed refusal goes.

The runner cannot dispute a refusal: the cell makes a refusal's id anew in every run, and a stubbed reply is fixed text.
So expected/brain/desktop-coding/2.0.0.json records the runs without a dispute, and these tests hold the routes to what
tamma takes (DesktopRefusals.Outcomes at 4f6b6f9) with the cases in fixtures/desktop-coding-refusals.json."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).resolve().parent)]
import check  # noqa: E402
import subflows  # noqa: E402
from layout import work_tree  # noqa: E402
from refusal_flows import cases as flow_cases, follow, load  # noqa: E402

INIT = "Tamma.BrainCell.DesktopCodingInitActivity"
# The one place each outcome can go besides the person, and the outcomes tamma knows (DesktopRefusals.Outcomes).
TARGETS = {
    "refusal_wrong": "continue", "refusal_agreed": "same_stage", "real_bug": "flow:desktop-debug",
    "tests_change": "stage:red_review", "design_change": "stage:design", "unsettled": "person",
    "requirement_unclear": "flow:requirement-question", "tool_missing": "flow:tool-availability",
}
STARTED = {"requirement-question", "tool-availability"}
# How the coding run goes on after each end of a flow it started (DesktopCodingPolicy.AfterRefusalFlow).
AFTER = {
    "answered": {"stage": "green", "note": "answered"}, "declined": {"stage": "green"},
    "available": {"stage": "green", "note": "available"}, "alternative": {"stage": "green", "note": "alternative"},
    "proceed_without": {"stage": "green", "note": "proceed_without"},
    "install_requested": {"stage": "green", "note": "install_requested"},
    "not_available": {"asks": "refusal_disputed"}, "stopped_by_person": {"ends": "escalate"},
}


def flow(flow_id, version):
    return json.loads((ROOT / "brain" / flow_id / f"{version}.json").read_text("utf-8"))


def without_header(doc):
    """What a run of the flow does: the file without what says which version it is and what it needs."""
    return {k: v for k, v in doc.items() if k not in ("version", "requires", "customProperties", "description")}


class DesktopCodingRefusals(unittest.TestCase):
    def setUp(self):
        self.coding, self.cycle = flow("desktop-coding", "2.0.0"), flow("desktop-issue-cycle", "1.1.0")
        self.init = next(a for a in self.coding["root"]["activities"] if a["type"] == INIT)
        self.cases = json.loads((ROOT / "tests/fixtures/desktop-coding-refusals.json").read_text("utf-8"))

    def routes(self):
        given = self.init["refusalRoutes"]
        self.assertEqual((given["typeName"], given["expression"]["type"]), ("String", "Literal"))  # tamma refuses anything else
        return json.loads(given["expression"]["value"])

    def ending(self, case):
        spec = load(case["flow"])[1]
        return follow(spec, flow_cases(case["flow"])[case["flow_case"]])

    def test_every_outcome_goes_where_tamma_can_send_it(self):
        self.assertEqual(self.routes(), TARGETS)

    def test_the_flows_a_refusal_starts_are_the_ones_it_lists(self):
        self.assertEqual(subflows.refusal_flows(self.coding), STARTED)
        self.assertEqual(self.coding["requires"], {"engine": ">=23", "flows": dict.fromkeys(sorted(STARTED), "^1.0.0")})

    def test_nothing_else_differs_from_the_version_before(self):
        del self.init["refusalRoutes"]
        self.assertEqual(without_header(self.coding), without_header(flow("desktop-coding", "1.0.0")))
        self.assertEqual(without_header(self.cycle), without_header(flow("desktop-issue-cycle", "1.0.0")))

    def test_the_issue_cycle_starts_this_version_and_the_same_subtask(self):
        self.assertEqual(self.cycle["requires"], {"engine": ">=23", "flows": {"desktop-subtask": "^1.0.0", "desktop-coding": "^2.0.0"}})

    def test_neither_version_is_active_before_desktop_can_run_the_flows(self):
        held = check.held_brain(work_tree(ROOT))
        for name in ("desktop-coding@2.0.0", "desktop-issue-cycle@1.1.0"):
            self.assertIn("refusal-flows", held.get(name, []), name)

    def test_there_is_a_case_for_every_outcome_and_every_end_of_the_flows(self):
        # A lifted refusal needs no answer: its first offered outcome is the one taken.
        took = {c["answer"] or c["offers"][0] for c in self.cases.values()}
        self.assertEqual(took - {"abort"}, set(TARGETS))
        for flow_id in STARTED:
            ends = {self.ending(c)[0] for c in self.cases.values() if c.get("flow") == flow_id}
            self.assertEqual(ends, set(load(flow_id)[1]["outcomes"]), flow_id)

    def test_every_case_goes_where_the_routes_say(self):
        routes = self.routes()
        for name, case in self.cases.items():
            with self.subTest(case=name):
                self.assertLessEqual(set(case["offers"]), set(TARGETS))
                if case["answer"] is None:
                    self.assertEqual(routes[case["offers"][0]], "continue")
                    continue
                self.assertIn(case["answer"], [*case["offers"], "abort"])
                target = routes.get(case["answer"], "person")
                # The Orchestrator may pick only what the flow sends somewhere.
                self.assertEqual(case["by"], "person" if target == "person" else "orchestrator")
                self.assertEqual(target if "flow" in case else None, f"flow:{case['flow']}" if "flow" in case else None)
                if "flow" in case and not case.get("again"):
                    self.assertEqual(case["then"], AFTER[self.ending(case)[0]])
                if target.startswith("stage:") and case["refused"] == "red_tests_edited" or target == "stage:design":
                    self.assertEqual(case["then"], {"stage": target.partition(":")[2]})

    def test_only_the_persons_own_choice_installs_or_stops(self):
        """The cell takes both only when that choice was the very step that ended the flow."""
        for case in self.cases.values():
            if case.get("flow") == "tool-availability":
                end, by, _ = self.ending(case)
                if end in ("install_requested", "stopped_by_person"):
                    self.assertEqual(by, "gate", end)


if __name__ == "__main__":
    unittest.main()

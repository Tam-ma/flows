"""desktop-coding 2.0.0 and desktop-issue-cycle 1.1.0: where a disputed refusal goes.

No recorded run disputes a refusal: tamma makes a refusal's id anew in every run, and the runner's stubbed reply is fixed
text that cannot name it. expected/brain/desktop-coding/2.0.0.json records two kinds of runs: of a client that does not
declare refusal_dispute, and, in the two cases that declare it with refusal_flows, of one that gets a refusal it may
dispute and does the step again instead. What a dispute leads to is in no recording. It is written down in
fixtures/desktop-coding-refusals.json, and these tests hold it to the flow's routes, to the ends of the flows it starts
and to a copy of the rules by which tamma offers an outcome (AllowedBy in DesktopCodingPolicy.Refusals.cs at 4f6b6f9)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(Path(__file__).resolve().parent)]
import check  # noqa: E402
import deploy  # noqa: E402
import enabled  # noqa: E402
import features  # noqa: E402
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
# tamma's DesktopRefusals.ClaimCodes, and what a case may say: `by` gave `answer`, `then` is what follows, and its `by`
# is who alone may answer the question it asks.
CLAIMS = {"not_edited", "tests_fail", "tests_pass", "tests_wrong", "requirement_conflict", "design_infeasible", "tool_missing"}
FIELDS = {"refused", "claim", "verdict", "facts", "offers", "answer", "by", "says", "gives_reason", "measured_failing", "flow", "flow_case", "again", "then"}
STARTED = {"requirement-question", "tool-availability"}
# How the coding run goes on after each end of a flow it started (DesktopCodingPolicy.AfterRefusalFlow).
AFTER = {
    "answered": {"stage": "green", "note": "answered"}, "declined": {"stage": "green"},
    "available": {"stage": "green", "note": "available"}, "alternative": {"stage": "green", "note": "alternative"},
    "proceed_without": {"stage": "green", "note": "proceed_without"},
    "install_requested": {"stage": "green", "note": "install_requested"},
    "not_available": {"asks": "refusal_disputed", "by": "person"}, "stopped_by_person": {"ends": "escalate"},
}
# How it goes on after an answer that starts no flow (DesktopCodingPolicy.Follow), but for tests_change: `then`, below.
SETTLED = {
    "refusal_wrong": {"stage": "refactor"}, "refusal_agreed": {"stage": "green"}, "real_bug": {"asks": "needs_debug"},
    "design_change": {"stage": "design"}, "unsettled": {"stage": "green"}, "abort": {"ends": "escalate"},
}


def offered(case):
    """The outcomes tamma offers, in its order, for what the client's check of the refusal found."""
    codes = {f["code"] for f in case["facts"]}
    same = {f.get("kind") for f in case["facts"] if f["code"] == "doc_hash_match"}
    failing = case.get("measured_failing", 0) > 0
    allowed = {
        # tests_not_passing is lifted by a run in which the tests pass. No case lifts red_tests_edited.
        "refusal_wrong": case["verdict"] == "lifted" and case["refused"] == "tests_not_passing"
        and "test_passed" in codes and not codes & {"test_failed", "test_absent"},
        "refusal_agreed": True,
        "real_bug": failing,
        "tests_change": "blob_differs" in codes and case.get("gives_reason", False) if case["refused"] == "red_tests_edited"
        else "requirement" in same,
        "design_change": "design" in same and (failing or bool(codes & {"test_failed", "check_failed", "check_unavailable"})),
        "requirement_unclear": "requirement" in same and bool(codes & {"test_failed", "test_passed"}),
        "tool_missing": bool(codes & {"command_not_found", "check_unavailable"}),
        "unsettled": True,
    }
    return [o for o, yes in allowed.items() if yes]


def then(case):
    """How the coding run goes on after the case's answer, for one that starts no flow."""
    if case["answer"] == "tests_change":  # the changed tests are reviewed; tests still to change get leave for it
        return {"stage": "red_review"} if case["refused"] == "red_tests_edited" else {"stage": "green", "note": "red_change_reason"}
    said = {"note": case["says"]} if "says" in case else {}
    return {**SETTLED[case["answer"] or case["offers"][0]], **said}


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
        tree, new = work_tree(ROOT), {"desktop-coding": "2.0.0", "desktop-issue-cycle": "1.1.0"}
        held = check.held_brain(tree)
        for name, version in new.items():
            self.assertIn("refusal-flows", held.get(f"{name}@{version}", []), name)

        def active(tree):
            flows, _, held = deploy.build_flows(tree, ("brain",), "brain")
            return {n: flows[n]["active"] for n in new}, {h["flow"]: h.get("switched_off") for h in held if new.get(h["flow"]) == h["version"]}

        old = dict.fromkeys(new, "1.0.0")
        self.assertEqual(active(tree)[0], old)
        # Every feature released: tamma still refuses to start a flow while one it lists, at any depth, is off.
        reg = json.loads(tree[features.REGISTRY])
        for f in reg["features"].values():
            f["desktop"] = f["desktop"] or reg["targets"]["desktop"]["release"]
        tree[features.REGISTRY] = json.dumps(reg).encode()
        flags = json.loads(tree[enabled.FILE])
        for on in ((), ("requirement-question",), ("tool-availability",), tuple(sorted(STARTED))):
            with self.subTest(on=on):
                brain = {**flags["brain"], **{f: f in on for f in STARTED}}
                got = active({**tree, enabled.FILE: json.dumps({**flags, "brain": brain}).encode()})
                off = sorted(STARTED - set(on))
                self.assertEqual(got, (old, dict.fromkeys(new, off)) if off else (new, {}))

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

    def test_every_case_is_offered_what_tamma_offers_and_goes_on_as_it_does(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                self.assertEqual(case["offers"], offered(case))
                self.assertEqual(case["verdict"] == "lifted", "refusal_wrong" in case["offers"])
                self.assertIn(case["claim"], CLAIMS)
                self.assertLessEqual(set(case), FIELDS)
                if "flow" not in case:
                    self.assertEqual(case["then"], then(case))
                elif case.get("again"):
                    # The flow's word did not hold, so it is not asked again: `by` gave the first answer, a person gives this one.
                    self.assertIn(self.ending(case)[0], ("available", "alternative"))
                    self.assertEqual(case["then"], {"asks": "refusal_disputed", "by": "person"})
                else:
                    self.assertEqual(case["then"], AFTER[self.ending(case)[0]])

    def test_a_recorded_client_that_may_dispute_gets_the_refusal_on_the_next_try(self):
        results = json.loads((ROOT / "expected/brain/desktop-coding/2.0.0.json").read_text("utf-8"))
        cases = json.loads((ROOT / "expected/brain/desktop-coding/cases/2.0.0.json").read_text("utf-8"))
        self.assertEqual({k: v for k, v in cases.items() if "$capabilities" not in v},
                         json.loads((ROOT / "expected/brain/desktop-coding/cases.json").read_text("utf-8")))
        codes = {}
        for name, case in cases.items():
            sent = [results["directives"][line] for line in results["runs"][f"v3, {name}"] if isinstance(line, str) and line in results["directives"]]
            refusals = [r for d in sent if (r := (d.get("body") or {}).get("refusal"))]
            if "$capabilities" in case:
                self.assertEqual(case["$capabilities"], ["refusal_dispute", "refusal_flows"])
                self.assertEqual([(r["refusal_id"], r["stage"], r["dispute_allowed"]) for r in refusals], [("<generated>", "green", True)], name)
                codes[refusals[0]["code"]] = name
            else:
                self.assertEqual(refusals, [], name)
        self.assertEqual(set(codes), {c["refused"] for c in self.cases.values()})

    def test_only_the_persons_own_choice_installs_or_stops(self):
        """The cell takes both only when that choice was the very step that ended the flow."""
        for case in self.cases.values():
            if case.get("flow") == "tool-availability":
                end, by, _ = self.ending(case)
                if end in ("install_requested", "stopped_by_person"):
                    self.assertEqual(by, "gate", end)


if __name__ == "__main__":
    unittest.main()

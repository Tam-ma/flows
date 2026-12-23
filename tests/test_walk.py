import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import walk  # noqa: E402


def st(sid, **more):
    return {"stage_id": sid, "kind": "work", **more}


class Targets(unittest.TestCase):
    def test_how_a_route_ends_the_run(self):
        w = walk.Walk([st("a"), st("b"), st("undo", only_on_fail=True)], {"done_early": "complete", "unfinished": "escalate"})
        for raw, want in (("complete", {walk.OK}), ({"end": "completed"}, {walk.OK}), ({"end": "done_early"}, {walk.OK}),
                          ({"end": "unfinished"}, {walk.STOP}), ({"end": "nowhere"}, {walk.STOP}),
                          ("halt", {walk.STOP}), ("escalate", {walk.STOP}), ({"goto": "undo"}, {walk.STOP}),
                          ("retry", {0}), ("ask", {0}), ("next", {1})):
            with self.subTest(raw=raw):
                self.assertEqual(w.targets(0, raw), want)
        # Past the last stage that does work, the run ends well: undo and finally stages do not count.
        self.assertEqual(w.targets(1, "next"), {walk.OK})
        self.assertEqual(walk.Walk([st("a"), st("tidy", **{"finally": True})]).targets(0, "next"), {walk.OK})

    def test_every_else_and_every_choice_counts(self):
        w = walk.Walk([st("a"), st("b"), st("c")])
        raw = {"ask": {"choices": {"again": {"goto": "a", "loop": "l", "else": "escalate"}, "skip": {"goto": "c"},
                                   "stop": "halt"}}}
        self.assertEqual(w.targets(1, raw), {0, 2, walk.STOP})

    def test_odd_routes_never_crash(self):
        w = walk.Walk([st("a")])
        for raw in (None, 3, {"goto": 5}, {"what": 1}, ["next"]):
            with self.subTest(raw=raw):
                self.assertIsInstance(w.targets(0, raw), set)


    def test_a_capped_loop_with_no_else_takes_the_failed_route_once_it_runs_out(self):
        stages = [st("a"), st("b", routes={"revise": {"goto": "a", "loop": "l"}, "failed": {"goto": "c"}}), st("c")]
        w = walk.Walk(stages)
        self.assertEqual(w.targets(1, stages[1]["routes"]["revise"], "revise"), {0, 2})
        # On failed itself, or with no failed route, the run stops.
        self.assertEqual(w.targets(1, {"goto": "a", "loop": "l"}, "failed"), {0, walk.STOP})
        plain = walk.Walk([st("a"), st("b", routes={"revise": {"goto": "a", "loop": "l"}})])
        self.assertEqual(plain.after(1, "all"), {0, walk.OK, walk.STOP})

    def test_an_else_is_followed(self):
        w = walk.Walk([st("a"), st("b"), st("c")])
        self.assertEqual(w.targets(1, {"goto": "a", "loop": "l", "else": {"goto": "c"}}), {0, 2})
        self.assertEqual(w.targets(1, {"goto": "a", "loop": "l", "else": "escalate"}), {0, walk.STOP})

    def test_without_choices_only_the_ways_the_run_takes_itself(self):
        w = walk.Walk([st("a"), st("b"), st("c")])
        raw = {"ask": {"choices": {"skip": {"goto": "c"}}}}
        self.assertEqual(w.targets(0, raw), {2})
        self.assertEqual(w.targets(0, raw, choices=False), set())

    def test_a_marked_outcome_is_its_own_goal(self):
        w = walk.Walk([st("a", routes={"pass": {"end": "declined"}})], {"declined": "complete"}, marks={"declined": "D"})
        self.assertEqual(w.after(0), {"D"})


class Modes(unittest.TestCase):
    def test_success_leaves_out_the_failures_and_all_takes_them(self):
        stages = [st("a", routes={"failed": {"goto": "c"}, "blocked": "halt"}), st("b"), st("c")]
        w = walk.Walk(stages)
        self.assertEqual(w.after(0), {1})
        self.assertEqual(w.after(0, "all"), {1, 2, walk.STOP})

    def test_results_and_old_style_routes(self):
        stages = [st("a", result=["done", "none"], routes={"none": {"goto": "c"}}), st("b"),
                  st("c", on_revise_stage="a"), st("u", only_on_fail=True)]
        w = walk.Walk(stages)
        self.assertEqual(w.after(0), {1, 2})
        self.assertEqual(w.after(2, "all"), {walk.OK, 0})


    def test_a_gate_with_choices_has_no_pass_and_a_sub_flow_goes_on_by_completed(self):
        gate = {"stage_id": "g", "kind": "gate", "choices": {"go": "Go", "back": "Back"},
                "routes": {"go": "next", "back": {"goto": "a", "loop": "l"}}}
        w = walk.Walk([st("a"), gate, st("b")])
        self.assertEqual([k for k, _ in w.raws(1)], ["back", "go"])
        self.assertEqual(w.after(1), {0, 2, walk.STOP})
        child = st("c", sub_flow={"workflow_id": "x"}, routes={"checks_failing": {"goto": "b"}})
        w = walk.Walk([child, st("a"), st("b")])
        self.assertEqual(sorted(k for k, _ in w.raws(0)), ["checks_failing", "completed"])
        # Unrouted, a child that finished escalates the run.
        self.assertEqual(w.after(0), {2, walk.STOP})
        w = walk.Walk([{**child, "routes": {"completed": "next"}}, st("a"), st("b")])
        self.assertEqual(w.after(0), {1})

    def test_a_stage_with_when_may_be_skipped(self):
        w = walk.Walk([st("a", when={"input": "x"}, routes={"pass": {"goto": "c"}}), st("b"), st("c")])
        self.assertEqual(w.after(0), {1, 2})

    def test_route_keys_of_other_types_are_left_out(self):
        w = walk.Walk([st("a", routes={1: "halt", "failed": "halt"}), st("b")])
        self.assertEqual(w.after(0, "all"), {1, walk.STOP})


class Reaches(unittest.TestCase):
    def test_a_covered_stage_stops_the_walk_but_its_escapes(self):
        gate = {"stage_id": "accept", "kind": "gate", "routes": {"revise": {"goto": "work"}, "denied": {"goto": "report"}}}
        stages = [st("work"), gate, st("ship"), st("report", routes={"pass": "complete"})]
        w = walk.Walk(stages)
        self.assertFalse(w.reaches([0], walk.OK, "all", covered={1: None}))
        # Turned down, the gate leads to a report that ends well: that way has not passed the gate.
        self.assertTrue(w.reaches([0], walk.OK, "all", covered={1: frozenset({"revise", "denied"})}))
        self.assertFalse(w.reaches([0], walk.OK, "all", covered={1: frozenset({"revise"})}))

    def test_a_stage_with_when_never_covers(self):
        stages = [st("work"), {"stage_id": "accept", "kind": "gate", "when": {"input": "x"}}, st("report")]
        w = walk.Walk(stages)
        self.assertTrue(w.reaches([0], walk.OK, "all", covered={1: None}))
        self.assertFalse(walk.Walk([st("work"), {"stage_id": "accept", "kind": "gate"}, st("report")])
                         .reaches([0], walk.OK, "all", covered={1: None}))

    def test_a_stage_index_may_be_the_goal(self):
        stages = [st("a", routes={"pass": {"goto": "c"}}), st("b"), st("c")]
        w = walk.Walk(stages)
        self.assertTrue(w.reaches([0], 2, covered={1: None}))
        self.assertFalse(w.reaches([0], 1))


if __name__ == "__main__":
    unittest.main()

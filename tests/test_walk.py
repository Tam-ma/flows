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


class Reaches(unittest.TestCase):
    def test_a_covered_stage_stops_the_walk_but_its_escapes(self):
        gate = {"stage_id": "accept", "kind": "gate", "routes": {"revise": {"goto": "work"}, "denied": {"goto": "report"}}}
        stages = [st("work"), gate, st("ship"), st("report", routes={"pass": "complete"})]
        w = walk.Walk(stages)
        self.assertFalse(w.reaches([0], walk.OK, "all", covered={1: None}))
        # Turned down, the gate leads to a report that ends well: that way has not passed the gate.
        self.assertTrue(w.reaches([0], walk.OK, "all", covered={1: frozenset({"revise", "denied"})}))
        self.assertFalse(w.reaches([0], walk.OK, "all", covered={1: frozenset({"revise"})}))

    def test_a_stage_index_may_be_the_goal(self):
        stages = [st("a", routes={"pass": {"goto": "c"}}), st("b"), st("c")]
        w = walk.Walk(stages)
        self.assertTrue(w.reaches([0], 2, covered={1: None}))
        self.assertFalse(w.reaches([0], 1))


if __name__ == "__main__":
    unittest.main()

"""Tests of review/drawn: step lists of Brain flows whose order is in engine code, drawn by reading that code.

They are for the review diagrams only and run nothing. A `source` is a line of the engine at `drawn_from.commit`,
in the folder `drawn_from.path`; whether the line says what the path says takes a reader.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
DRAWN = sorted((ROOT / "review" / "drawn").glob("*/*.json"))
SOURCE = re.compile(r"[\w.]+\.cs:\d+(, [\w.]+\.cs:\d+)*")


def _flow_review():
    sys.path.insert(0, str(ROOT / "tools"))  # it imports layout, beside it
    spec = importlib.util.spec_from_file_location("flow_review", ROOT / "tools" / "flow_review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def routes_in(route):
    """The route and every route inside it: after a limit, and behind each choice of a question."""
    yield route
    if isinstance(route, dict):
        if "else" in route:
            yield from routes_in(route["else"])
        for choice in ((route.get("ask") or {}).get("choices") or {}).values():
            yield from routes_in(choice)


class DrawnFlows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flows = {path: json.loads(path.read_text(encoding="utf-8")) for path in DRAWN}

    def test_there_are_some(self):
        self.assertTrue(self.flows)

    def test_names_what_it_draws(self):
        live = {}
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                self.assertEqual((path.parent.name, path.stem), (flow["flow"], flow["version"]))
                self.assertRegex(flow["drawn_from"]["commit"], r"^[0-9a-f]{40}$")
                live[flow["flow"]] = live.get(flow["flow"], 0) + flow["live"]
        self.assertEqual({1}, set(live.values()), "one live version of each flow")

    def test_renders_with_every_stage(self):
        review = _flow_review()
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                svg = review.flow_svg(flow["stages"], flow["loops"])
                texts = {"".join(t.itertext()) for t in ElementTree.fromstring(svg).iter() if t.tag.endswith("text")}
                for n, stage in enumerate(flow["stages"], 1):
                    self.assertTrue(any(f"{n}. {stage['stage_id']}" in t for t in texts), stage["stage_id"])
                self.assertNotIn("reached from the asks that name it", svg)

    def test_notes_for_the_owner_are_in_the_diagram(self):
        """A note that starts like one of these says what really happens to a person, so the owner has to see it."""
        starts = ("Bug:", "In the app:")
        review, found = _flow_review(), 0
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                svg = ElementTree.fromstring(review.flow_svg(flow["stages"], flow["loops"]))
                shown = " ".join(" ".join(t[-1].tail.split()) for t in svg.iter() if t.tag.endswith("text"))
                for note in (n for s in flow["stages"] for n in s.get("notes", ()) if n.startswith(starts)):
                    found += 1
                    self.assertIn(note, shown)
        self.assertGreater(found, 0)

    def test_every_path_is_explicit(self):
        """A stage or choice without a route of its own would go to the next stage without a word."""
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                for stage in flow["stages"]:
                    if stage["kind"] == "gate":
                        self.assertLessEqual(set(stage["choices"]), set(stage["routes"]), stage["stage_id"])
                    else:
                        self.assertTrue(stage.get("result"), stage["stage_id"])
                    for label, route in stage["routes"].items():
                        for r in routes_in(route):
                            kinds = {"goto", "end", "ask"} & set(r) if isinstance(r, dict) else {r} & {"complete"}
                            self.assertEqual(len(kinds), 1,
                                            f"{stage['stage_id']}: {label}")

    def test_gotos_and_loops_are_known(self):
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                ids = [s["stage_id"] for s in flow["stages"]]
                self.assertEqual(len(ids), len(set(ids)))
                used = set()
                for stage in flow["stages"]:
                    for label, route in stage["routes"].items():
                        for r in routes_in(route):
                            if not isinstance(r, dict):
                                continue
                            where = f"{stage['stage_id']}: {label}"
                            if "goto" in r:
                                self.assertIn(r["goto"], ids, where)
                            if "loop" in r:
                                used.add(r["loop"])
                                self.assertIn("else", r, where)
                            self.assertLessEqual(set(r.get("restarts", ())), set(flow["loops"]), where)
                self.assertEqual(used, set(flow["loops"]))
                self.assertTrue(all(loop["max"] > 0 for loop in flow["loops"].values()))

    def test_every_stage_is_reachable(self):
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                to = {s["stage_id"]: {r["goto"] for route in s["routes"].values() for r in routes_in(route)
                                      if isinstance(r, dict) and "goto" in r} for s in flow["stages"]}
                seen, todo = set(), [flow["stages"][0]["stage_id"]]
                while todo:
                    stage = todo.pop()
                    if stage not in seen:
                        seen.add(stage)
                        todo += to[stage]
                self.assertEqual(set(to) - seen, set())

    def test_every_path_has_a_source(self):
        for path, flow in self.flows.items():
            with self.subTest(f"{path.parent.name}/{path.stem}"):
                for stage in flow["stages"]:
                    for label, route in stage["routes"].items():
                        for r in routes_in(route):
                            source = r.get("source") if isinstance(r, dict) else stage.get("sources", {}).get(label)
                            self.assertRegex(source or "", rf"^{SOURCE.pattern}$", f"{stage['stage_id']}: {label}")


if __name__ == "__main__":
    unittest.main()

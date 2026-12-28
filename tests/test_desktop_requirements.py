"""brain/desktop-requirements 1.1.0: no limit on question rounds (tamma engine 25, untilAnswered), and what its recorded
runs show of that. The runner always answers as the person, and declares the capability requirements_settled_by by itself.
So two things only tamma's own tests show: automatic answers coming to an end, and a client without the capability
getting 1.0.0."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import deploy as dp  # noqa: E402
import features as ft  # noqa: E402
from layout import work_tree  # noqa: E402

FLOW = "desktop-requirements"
INIT = "Tamma.BrainCell.DesktopRequirementsInitActivity"
GENERAL = "Something about this request is still open. What should Tamma know before it writes the requirements?"


def path(version):
    return f"brain/{FLOW}/{version}.json"


def doc(version):
    return json.loads((ROOT / path(version)).read_text("utf-8"))


def init(d):
    return next(a for a in d["root"]["activities"] if a["type"] == INIT)


def literal(type_name, value):
    return {"typeName": type_name, "expression": {"type": "Literal", "value": value}}


class TheVersion(unittest.TestCase):
    def test_only_the_round_settings_differ_from_1_0_0(self):
        old, new = doc("1.0.0"), doc("1.1.0")
        self.assertEqual((new.pop("version"), new.pop("requires"), new["customProperties"].pop("tamma:flowVersion")),
                         (2, {"engine": ">=25"}, "1.1.0"))
        for key in ("version", "requires"):
            old.pop(key)
        old["customProperties"].pop("tamma:flowVersion")
        a, b = init(old), init(new)
        self.assertEqual(a.pop("maxRounds"), literal("Int32", 3))
        self.assertNotIn("maxRounds", b)
        # A literal true: tamma reads it from the file, to know that a client needs requirements_settled_by.
        self.assertIs(b["untilAnswered"]["expression"]["value"], True)
        self.assertEqual((b.pop("untilAnswered"), b.pop("maxChangeRounds")), (literal("Boolean", True), literal("Int32", 3)))
        self.assertEqual(old, new)

    def test_an_older_version_without_the_setting_stays_for_other_clients(self):
        """tamma passes 1.1.0 over for a client without the capability and takes the newest version without the setting."""
        self.assertFalse({k.lower() for k in init(doc("1.0.0"))} & {"untilanswered", "maxchangerounds"})
        self.assertEqual(doc("1.0.0")["requires"], {"engine": ">=1"})

    def test_no_flow_starts_it(self):
        for p, data in work_tree(ROOT).items():
            if p.startswith("brain/") and p.endswith(".json"):
                self.assertNotIn(FLOW, (json.loads(data).get("requires") or {}).get("flows") or {}, p)


class WhatTheIndexSays(unittest.TestCase):
    """How 1.1.0 is switched on, and the ways back. 1.1.1 is left out, but where a test puts it in."""

    def index(self, engine="25", **files):
        tree = {p: d for p, d in work_tree(ROOT).items() if p != path("1.1.1")}
        registry = json.loads(tree[ft.REGISTRY])
        registry["targets"]["brain"]["engine"] = engine
        flows, _, held = dp.build_flows({**tree, ft.REGISTRY: json.dumps(registry).encode(), **files}, ("brain",), "brain")
        return flows[FLOW], [h["version"] for h in held if h["flow"] == FLOW]

    def test_the_pin_at_engine_25_makes_it_active(self):
        entry, held = self.index()
        self.assertEqual((entry["active"], entry["enabled"], held), ("1.1.0", True, []))
        self.assertEqual(sorted(entry["versions"]), ["1.0.0", "1.1.0"])
        # A cell still on engine 24 takes 1.0.0 from the same index.
        self.assertEqual([dp.choose(entry, {"engine": e}) for e in ("24", "25")], ["1.0.0", "1.1.0"])

    def test_a_pin_below_25_holds_it(self):
        entry, held = self.index(engine="24")
        self.assertEqual((entry["active"], held), ("1.0.0", ["1.1.0"]))
        self.assertEqual(dp.choose(entry, {"engine": "25"}), "1.0.0")

    def test_a_newer_version_with_the_old_content_takes_it_back_out(self):
        entry, held = self.index(**{path("1.1.1"): (ROOT / path("1.1.1")).read_bytes()})
        self.assertEqual((entry["active"], held), ("1.1.1", []))
        self.assertEqual([dp.choose(entry, {"engine": e}) for e in ("24", "25")], ["1.1.1", "1.1.1"])


class TheWayBack(unittest.TestCase):
    def test_1_1_1_is_1_0_0_but_for_its_version(self):
        old, back = doc("1.0.0"), doc("1.1.1")
        self.assertEqual((back.pop("version"), back["customProperties"].pop("tamma:flowVersion"),
                          back["customProperties"].pop("tamma:rollbackOf")), (3, "1.1.1", "1.0.0"))
        old.pop("version")
        old["customProperties"].pop("tamma:flowVersion")
        self.assertEqual(old, back)

    def test_its_runs_are_those_of_1_0_0(self):
        def recorded(version):
            return (ROOT / f"expected/brain/{FLOW}/{version}.json").read_text("utf-8")
        self.assertIn('"flow_version": "1.1.1"', recorded("1.1.1"))
        self.assertEqual(recorded("1.0.0").replace('"flow_version": "1.0.0"', '"flow_version": "1.1.1"'), recorded("1.1.1"))


RECORDED = ROOT / f"expected/brain/{FLOW}/1.1.0.json"


@unittest.skipUnless(RECORDED.exists(), "not recorded yet; the Brain check fails until it is, and it runs only after these tests")
class TheRecordedRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorded = json.loads(RECORDED.read_text("utf-8"))

    def directives(self, case):
        """What the run was told, in order."""
        return [self.recorded["directives"][x] for x in self.recorded["runs"][f"v3, {case}"]
                if isinstance(x, str) and x in self.recorded["directives"]]

    def waits(self, case, stage="ask"):
        return [d["body"] for d in self.directives(case) if d["kind"] == "await_human" and d["body"]["stage_id"] == stage]

    def asked(self, case):
        return [(w["reason_code"], [q["text"] for q in w["questions"]]) for w in self.waits(case)]

    def ask_steps(self, case):
        return [d["body"]["brief"] for d in self.directives(case) if d["kind"] == "execute" and d["body"]["stage_id"] == "ask"]

    def end(self, case):
        return self.recorded["runs"][f"v3, {case}"][-1]

    def automatic(self, wait):
        return [o["id"] for o in wait["options"] if o.get("orchestrator")]

    def test_a_question_open_after_round_3_gets_more_rounds(self):
        case = "open through five rounds"
        self.assertEqual(self.asked(case), [("clarifying_questions", [f"Question {n}?"]) for n in range(1, 6)])
        self.assertEqual(self.end(case), "finished: complete")
        self.assertIsNone(self.waits(case, "approve")[0].get("assumed"))
        # 1.0.0 stops after three and writes on assumptions.
        old = json.loads((ROOT / f"expected/brain/{FLOW}/1.0.0.json").read_text("utf-8"))
        run = [old["directives"].get(x, {}) for x in old["runs"]["v3, unclear, with new questions each time"] if isinstance(x, str)]
        self.assertEqual(sum(d.get("kind") == "await_human" and d["body"]["stage_id"] == "ask" for d in run), 3)

    def test_an_answered_question_is_not_asked_again(self):
        case = "an answered question comes back"
        self.assertEqual(self.asked(case), [("clarifying_questions", ["Which users?"])])
        briefs = self.ask_steps(case)
        self.assertEqual(len(briefs), 3)
        self.assertIn("Something is still open", briefs[2])
        self.assertEqual(self.end(case), "finished: complete")

    def test_a_question_left_open_is_asked_again(self):
        self.assertEqual(self.asked("an open question comes back"),
                         [("clarifying_questions", ["Which users?", "Past ones too?"]), ("questions_unsettled", ["Past ones too?"])])

    def test_an_open_point_nobody_names_reaches_the_person(self):
        case = "nothing asked, and nothing says why"
        self.assertEqual(self.asked(case), [("clarifying_questions", ["Which users?"]), ("questions_unsettled", [GENERAL])])
        self.assertEqual([self.automatic(w) for w in self.waits(case)], [["answer"], ["escalate"]], "the general question is the person's")
        approve = self.waits(case, "approve")[0]
        self.assertEqual((approve["assumed"], approve["assumption_reason"]), (True, "no_new_questions"))

    def test_a_request_that_never_gets_clear_ends(self):
        """assess says clarify every time and ask brings the same question every time: the person gets the general
        question, and the run ends."""
        case = "unclear, without new questions"
        self.assertEqual([texts for _, texts in self.asked(case)], [["Which option should it use?"], [GENERAL]])
        self.assertEqual(self.end(case), "finished: complete")

    def test_what_settled_it_decides_whether_something_is_assumed(self):
        for case, assumed in (("settled by the answers", None), ("left to Tamma", "left_to_tamma")):
            with self.subTest(case):
                self.assertEqual(len(self.waits(case)), 1)
                approve = self.waits(case, "approve")[0]
                self.assertEqual((approve.get("assumed"), approve.get("assumption_reason")), (True if assumed else None, assumed))

    def test_the_orchestrator_may_ask_for_three_changes(self):
        self.assertEqual([self.automatic(w) for w in self.waits("four changes at the approval", "approve")],
                         [["approve", "change"]] * 3 + [["approve"]] * 2, "the fourth change is the person's to ask for")

    def test_every_run_ends(self):
        for name, run in self.recorded["runs"].items():
            self.assertTrue(re.match(r"finished: |bridge_error: 422 protocol_v2_required$", run[-1]), name)


if __name__ == "__main__":
    unittest.main()

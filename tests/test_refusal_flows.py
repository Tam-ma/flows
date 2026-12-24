"""The two flows a disputed refusal starts (tamma engine 22): requirement-question and tool-availability.

No flow here starts them yet, so the runner records nothing for them. These tests hold them to the contract tamma's
bridge document gives ("The two flows"): each case in expected/brain/<flow>/cases.json is followed along the flow's
own routes to the way it ends, and every way to the outcomes that matter is looked at, not only the cases' ones."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import features as ft  # noqa: E402
import routes  # noqa: E402

QUESTION, TOOL = "requirement-question", "tool-availability"
AUTO, PERSON = "auto", "user"


def load(flow):
    doc = json.loads((ROOT / "brain" / flow / "1.0.0.json").read_text("utf-8"))
    return doc, doc["customProperties"]["tamma:catalogSpec"]


def cases(flow):
    return json.loads((ROOT / "expected/brain" / flow / "cases.json").read_text("utf-8"))


def follow(spec, stubs):
    """How a run with these stubs ends: (the end, what took it there: result, choice, timed_out or failed; the stages)."""
    stages = {s["stage_id"]: s for s in spec["stages"]}
    order = list(stages)
    visits, counts, path, tries = {}, {}, [], 0

    def stub(sid, kind):
        entry = stubs.get(sid, {})
        if not isinstance(entry, list):
            entry = [entry] * 99
        mine = [e for e in entry if ("receipt" in e) == (kind == "receipt")]
        n = visits[sid, kind] = visits.get((sid, kind), -1) + 1
        return mine[n] if n < len(mine) else {}

    def take(sid, route, by):
        while True:
            if route == "next":
                return order[order.index(sid) + 1], by
            if route == "retry":
                return sid, by
            if isinstance(route, str):
                return (route,), by
            if "end" in route:
                return (route["end"],), by
            if "ask" in route:
                ask, a = route["ask"], stub(sid, "answer")
                if a.get("expired"):
                    assert ask.get("timeout") != "none", "a wait without a deadline cannot expire"
                    return ("wait_expired",), "timed_out"
                route, by = ask["choices"][a["choice"]], "choice"
                continue
            loop = route.get("loop")
            for r in route.get("reset", []):
                counts.pop(r, None)
            if loop and counts.get(loop, 0) >= spec["loops"][loop].get("max", 99):
                route = route["else"]
                continue
            counts[loop] = counts.get(loop, 0) + 1
            return route["goto"], by

    at, by = order[0], None
    while isinstance(at, str):
        path.append(at)
        assert len(path) < 50, path
        s, taken = stages[at], stages[at]["routes"]
        if s["kind"] == "gate":
            a = stub(at, "answer")
            key = "timed_out" if a.get("expired") else a["choice"]
            assert key != "timed_out" or s.get("timeout") != "none", "a gate without a deadline cannot expire"
            at, by = take(at, taken[key], "timed_out" if key == "timed_out" else "choice")
            continue
        receipt = stub(at, "receipt").get("receipt", {})
        status = receipt.get("status", "succeeded")
        if receipt.get("action_outcome") == "denied":
            key = "denied"
        elif status != "succeeded":
            key = status
        else:
            key = receipt.get("report", {}).get(s["output"]["result_from"], s["result"][0])
        if key == "failed" and tries < s["max_retries"]:  # the cell tries again by itself first
            tries += 1
            continue
        tries = 0
        at, by = take(at, taken[key], "result" if status == "succeeded" else key)
    return at[0], by, path


def ends(spec):
    """Every way a stage of the spec can end the run: (outcome, stage, how it is reached, who may take it)."""
    out = []

    def walk(stage, key, route, who):
        if isinstance(route, str):
            if route in ("escalate", "halt", "complete"):
                out.append((route, stage["stage_id"], key, who))
            return
        if "end" in route:
            out.append((route["end"], stage["stage_id"], key, who))
        if "else" in route:
            walk(stage, key, route["else"], who)
        if "ask" in route:
            for name, r in route["ask"]["choices"].items():
                walk(stage, name, r, PERSON)  # an end is never the Orchestrator's, whatever the ask says

    for s in spec["stages"]:
        for key, route in s["routes"].items():
            walk(s, key, route, PERSON if s["kind"] == "gate" and key in s.get("choices", {}) else None)
    return out


def asks(node):
    """Every ask in the routes of a spec."""
    if isinstance(node, dict):
        if isinstance(node.get("ask"), dict):
            yield node["ask"]
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from asks(v)


class Contract(unittest.TestCase):
    OUTCOMES = {QUESTION: {"answered", "declined"},
                TOOL: {"available", "alternative", "not_available", "proceed_without", "install_requested",
                       "stopped_by_person"}}
    CODES = {QUESTION: ["question_code", "from_run_id"], TOOL: ["needed_for", "missing_code", "from_run_id"]}

    def test_the_outcomes_are_the_ones_the_cell_reads_and_each_ends_complete(self):
        for flow, outcomes in self.OUTCOMES.items():
            _, spec = load(flow)
            self.assertEqual(spec["outcomes"], {o: "complete" for o in outcomes}, flow)
            self.assertEqual({e[0] for e in ends(spec)}, outcomes, flow)

    def test_the_cell_sends_only_codes_and_what_the_client_adds_is_not_required(self):
        for flow, codes in self.CODES.items():
            doc, _ = load(flow)
            inputs = doc["customProperties"]["tamma:subflow"]["inputs"]
            self.assertEqual([i["name"] for i in inputs if i["required"]], codes, flow)

    def test_each_starts_with_its_own_read_only_step(self):
        for flow in self.OUTCOMES:
            _, spec = load(flow)
            first = spec["stages"][0]
            self.assertEqual((first["kind"], first.get("read_only")), ("work", True), flow)
            self.assertFalse(any(k in first for k in ("human_approval_action", "sub_flow", "when")), flow)

    def test_no_step_can_change_anything(self):
        reads = {"read", "grep", "glob", "git_read"}
        for flow in self.OUTCOMES:
            _, spec = load(flow)
            for s in spec["stages"]:
                self.assertFalse({"call", "after", "action_key", "sub_flow", "for_each"} & s.keys(), s["stage_id"])
                allowed = reads | {"bash"} if s.get("read_only") else reads
                self.assertLessEqual(set(s.get("allowed_tools", [])), allowed, s["stage_id"])

    def test_a_wait_for_the_person_has_no_deadline(self):
        for flow in self.OUTCOMES:
            _, spec = load(flow)
            for s in spec["stages"]:
                self.assertNotIn("timeout_seconds", s)
                self.assertNotIn("timed_out", s["routes"])
                if s["kind"] == "gate":
                    self.assertEqual(s.get("timeout"), "none", s["stage_id"])
            self.assertTrue(all(a.get("timeout") == "none" for a in asks(spec)), flow)

    def test_no_stage_runs_at_the_end(self):
        for flow in self.OUTCOMES:
            _, spec = load(flow)
            for s in spec["stages"]:
                self.assertNotIn("finally", s)  # a step after the person's stop would undo that it was theirs

    def test_both_are_held_for_the_desktop_that_can_run_them_and_are_off(self):
        registry = json.loads((ROOT / "engine-features.json").read_text("utf-8"))
        enabled = json.loads((ROOT / "enabled.json").read_text("utf-8"))["brain"]
        for flow in self.OUTCOMES:
            doc, _ = load(flow)
            # The cell knows install_requested from engine 23; before that it reads it as no result.
            self.assertEqual(doc["requires"], {"engine": ">=23" if flow == TOOL else ">=22"})
            self.assertIn("refusal-flows", doc["customProperties"][ft.BRAIN_KEY])
            self.assertIn("desktop", doc["customProperties"]["tamma:pools"])
            self.assertIn(flow, enabled)
        self.assertIn("refusal-flows", registry["features"])


class Cases(unittest.TestCase):
    """Each case ends as its name says, after 'ends as'."""

    def test_every_case_ends_as_it_says(self):
        for flow in (QUESTION, TOOL):
            _, spec = load(flow)
            found = cases(flow)
            for name, stubs in found.items():
                with self.subTest(flow=flow, case=name):
                    self.assertEqual(follow(spec, stubs)[0], name.rsplit(" ends as ", 1)[1])
            self.assertEqual({n.rsplit(" ends as ", 1)[1] for n in found}, Contract.OUTCOMES[flow])


class ThePersonsOwnChoice(unittest.TestCase):
    """The cell takes `stopped_by_person` and `install_requested` only when the person's own choice was the very step
    that ended the flow."""
    OWN = {"stopped_by_person": "stop", "install_requested": "install"}

    def setUp(self):
        _, self.spec = load(TOOL)
        self.stages = {s["stage_id"]: s for s in self.spec["stages"]}
        self.ways = [e for e in ends(self.spec) if e[0] in self.OWN]

    def test_only_the_persons_choice_of_that_name_ends_there_and_directly(self):
        self.assertEqual({w[0] for w in self.ways}, set(self.OWN))
        for outcome, stage, key, who in self.ways:
            self.assertEqual((key, who, stage), (self.OWN[outcome], PERSON, "ask_person"))

    def test_nothing_is_installed_unless_the_question_was_shown(self):
        gate = self.stages["ask_person"]
        self.assertEqual(gate["routes"]["install"], {"end": "install_requested"})
        self.assertNotIn("install", gate["routes"]["failed"]["ask"]["choices"])

    def test_looking_again_checks_the_tool_again(self):
        gate = self.stages["ask_person"]
        self.assertEqual(gate["routes"]["look_again"], {"goto": "check_tool", "loop": "person"})
        self.assertEqual(self.spec["loops"]["person"], {})

    def test_what_to_install_comes_from_the_step_before_the_question(self):
        find = self.stages["find_way"]
        self.assertEqual(self.stages["ask_person"]["questions_from"]["stage"], "find_way")
        self.assertIn("`install` (object (tool, how) or null)", find["brief"])

    def test_no_result_failure_or_deadline_ends_there(self):
        self.assertEqual([w for w in self.ways if w[3] is None], [])

    def test_the_orchestrator_answers_nothing_here(self):
        self.assertNotIn('"answers"', json.dumps(self.spec))

    def with_a_deadline(self):
        """The flow as it would be if a later version gave the person's question a deadline. The flow itself has no
        route for one: the engine refuses that route on a wait that cannot run out."""
        spec = copy.deepcopy(self.spec)
        gate = next(s for s in spec["stages"] if s["stage_id"] == "ask_person")
        del gate["timeout"]
        gate["timeout_seconds"] = 86400
        gate["routes"]["timed_out"] = {"goto": "report_not_available"}
        return spec

    def test_a_deadline_set_some_day_ends_as_not_available(self):
        spec = self.with_a_deadline()
        self.assertEqual(routes.validate(spec), [])
        self.assertEqual({(end, who) for end, stage, _, who in ends(spec) if stage == "report_not_available"},
                         {("not_available", None), ("not_available", PERSON)})
        found = {"check_tool": {"receipt": {"report": {"tool_state": "missing"}}},
                 "find_way": {"receipt": {"report": {"way": "nothing_found"}}}}
        for answers in ([{"expired": True}], [{"choice": "look_again"}, {"expired": True}]):
            end, by, path = follow(spec, {**found, "ask_person": answers})
            self.assertEqual((end, by, path[-1]), ("not_available", "result", "report_not_available"))

    def test_the_persons_choice_is_the_last_thing_in_every_case_that_ends_there(self):
        for name, stubs in cases(TOOL).items():
            end, by, path = follow(self.spec, stubs)
            if end in self.OWN:
                self.assertEqual((by, path[-1]), ("choice", "ask_person"), name)


class ToolAvailability(unittest.TestCase):
    def setUp(self):
        _, self.spec = load(TOOL)
        self.stages = {s["stage_id"]: s for s in self.spec["stages"]}

    def test_a_denial_never_reaches_the_search_for_another_way(self):
        for key in ("access_denied", "denied"):
            route = self.stages["check_tool"]["routes"][key]
            self.assertIn(route, ({"end": "not_available"}, {"goto": "report_not_available"}))

    def test_going_on_without_the_tool_is_only_the_persons(self):
        ways = [e for e in ends(self.spec) if e[0] == "proceed_without"]
        self.assertEqual([(k, w) for _, _, k, w in ways], [("proceed", PERSON)])


class RequirementQuestion(unittest.TestCase):
    def setUp(self):
        _, self.spec = load(QUESTION)

    def test_an_ask_the_orchestrator_may_answer_has_a_capped_way_on_and_nothing_that_starts_over(self):
        marked = [a for a in asks(self.spec) if a.get("answers") == "orchestrator"]
        self.assertTrue(marked)
        for a in marked:
            on = [c for c in a["choices"].values() if isinstance(c, dict) and "goto" in c]
            self.assertTrue(on)
            for c in on:
                self.assertIn("max", self.spec["loops"][c["loop"]])
                self.assertNotIn("reset", c)
                self.assertNotIn("answers", c["else"]["ask"])

    def test_starting_a_loop_over_is_only_the_persons(self):
        for a in asks(self.spec):
            for c in a["choices"].values():
                if isinstance(c, dict) and ("reset" in c or self.spec["loops"].get(c.get("loop")) == {}):
                    self.assertNotIn("answers", a)


if __name__ == "__main__":
    unittest.main()

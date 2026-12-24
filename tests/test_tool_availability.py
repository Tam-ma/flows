"""tool-availability: what only the person may choose, and that nothing goes round a denial."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from refusal_flows import Contract, cases, ends, follow, routes  # noqa: E402


class ToolAvailability(Contract, unittest.TestCase):
    FLOW, LEFT = "tool-availability", "not_available"
    ENGINE = ">=23"  # the cell knows install_requested from engine 23; before that it reads it as no result
    OUTCOMES = {"available", "alternative", "not_available", "proceed_without", "install_requested", "stopped_by_person"}
    CODES = ["needed_for", "missing_code", "from_run_id"]
    ADDED = ["tool", "why", "checks"]
    # What the cell takes only when the person's own choice was the very step that ended the flow, and that choice.
    OWN = {"stopped_by_person": "stop", "install_requested": "install"}
    GATES = ("ask_person", "ask_without_install")

    def setUp(self):
        super().setUp()
        self.ways = [e for e in ends(self.spec) if e[0] in self.OWN]

    def test_only_the_persons_choice_of_that_name_ends_there_and_directly(self):
        self.assertEqual(sorted(self.ways), [("install_requested", "ask_person", "install", "gate"),
                                             ("stopped_by_person", "ask_person", "stop", "gate"),
                                             ("stopped_by_person", "ask_without_install", "stop", "gate")])

    def test_looking_again_checks_the_tool_again(self):
        for gate in self.GATES:
            self.assertEqual(self.stages[gate]["routes"]["look_again"], {"goto": "check_tool", "loop": "person"})
        self.assertEqual(self.spec["loops"]["person"], {})

    def test_installing_is_offered_only_when_the_project_says_how(self):
        find = self.stages["find_way"]
        order = [s["stage_id"] for s in self.spec["stages"]]
        self.assertEqual((find["routes"]["install_known"], order[order.index("find_way") + 1]), ("next", "ask_person"))
        self.assertEqual(find["routes"]["install_unknown"], {"goto": "ask_without_install"})
        self.assertNotIn("install", self.stages["ask_without_install"]["choices"])
        self.assertIn("null unless way is install_known", find["brief"])

    def test_the_person_sees_exactly_what_would_be_installed_and_how(self):
        checks = " ".join(self.stages["find_way"]["acceptance_checks"])
        self.assertIn("holds install.tool and install.how word for word when way is install_known", checks)
        for gate in self.GATES:
            self.assertEqual(self.stages[gate]["questions_from"], {"stage": "find_way", "field": "person_question"})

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
                         {("not_available", None), ("not_available", "ask")})
        found = {"check_tool": {"receipt": {"report": {"tool_state": "missing"}}},
                 "find_way": {"receipt": {"report": {"way": "install_known"}}}}
        for answers in ([{"expired": True}], [{"choice": "look_again"}, {"expired": True}]):
            end, by, path = follow(spec, {**found, "ask_person": answers})
            self.assertEqual((end, by, path[-1]), ("not_available", "result", "report_not_available"))

    def test_the_persons_choice_is_the_last_thing_in_every_case_that_ends_there(self):
        for name, stubs in cases(self.FLOW).items():
            end, by, path = follow(self.spec, stubs)
            if end in self.OWN:
                self.assertEqual((by, path[-1] in self.GATES), ("gate", True), name)

    def test_a_denial_never_reaches_the_search_for_another_way(self):
        for key in ("access_denied", "denied"):
            route = self.stages["check_tool"]["routes"][key]
            self.assertIn(route, ({"end": "not_available"}, {"goto": "report_not_available"}))

    def test_going_on_without_the_tool_is_only_the_persons(self):
        ways = [e for e in ends(self.spec) if e[0] == "proceed_without"]
        self.assertEqual(ways, [("proceed_without", g, "proceed", "gate") for g in self.GATES])

    def test_when_nothing_is_found_the_decision_is_marked_as_the_persons(self):
        """Every way on from there is a choice of the person, and no step can run after it to say so."""
        self.assertIn("tamma when way is alternative; person in every other case", self.stages["find_way"]["brief"])
        for gate in self.GATES:
            self.assertEqual({w for _, s, _, w in ends(self.spec) if s == gate}, {"gate", "ask"})

    def test_a_usable_tool_is_known_as_an_agents_word_or_after_a_persons_answer(self):
        """The engine asks the person, not this flow, when a tool is missing again that only an agent said can be used.
        It goes by whether a person answered in this run, so each such end needs a case with and one without an answer."""
        asked = {}
        for name, stubs in cases(self.FLOW).items():
            end, _, path = follow(self.spec, stubs)
            if end in ("available", "alternative"):
                asked.setdefault(end, set()).add(bool(set(path) & set(self.GATES)))
        self.assertEqual(asked, {"available": {False, True}, "alternative": {False, True}})


if __name__ == "__main__":
    unittest.main()

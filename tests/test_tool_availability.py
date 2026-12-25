"""tool-availability: what only the person may choose, and that nothing goes round a denial."""
import copy
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from refusal_flows import Contract, cases, ends, follow, load, routes  # noqa: E402

FILLED = re.compile(r"\{find_way\.([a-z_]+)\}")
INSTALL = ("install_tool", "install_how")  # the only fields the caller installs from


class Trail(list):
    """The routes a run took, in order (follow() adds to a set)."""
    add = list.append


def not_bound(spec):
    """Why the install a person approves could be another than the one the caller does; [] when it cannot."""
    stages = {s["stage_id"]: s for s in spec["stages"]}
    find, out = stages["find_way"], []
    for _, gate, _, _ in (e for e in ends(spec) if e[0] == "install_requested"):
        question = stages[gate]["human_approval_question"]
        shown = set(FILLED.findall(question["fill"])) if isinstance(question, dict) else set()
        out += [f"{gate}: {f} is not in the question" for f in INSTALL if f not in shown]
    for f in INSTALL:
        caps = find["output"].get("local", {}).get(f, {})
        if set(caps) != {"max_chars"}:  # one text the client keeps, or refuses whole when it is longer
            out.append(f"find_way: {f} is not one text with a cap")
    # A second place for the command could differ from the one shown.
    out += [f"{s['stage_id']}: also hands on install" for s in spec["stages"] if "`install` (" in s.get("brief", "")]
    return out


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
        self.assertIn("all three are always present, filled when way is install_known, and empty in every other case", find["brief"])

    def test_what_the_person_approves_is_what_is_installed(self):
        self.assertEqual(not_bound(self.spec), [])
        self.assertIn("filled from these same two fields", self.doc["customProperties"]["tamma:subflow"]["outputs"][0]["meaning"])

    def test_the_version_before_did_not_bind_them(self):
        """1.0.0 wrote the question's text and data.install apart from each other. This shows the test above sees it."""
        found = not_bound(load(self.FLOW, "1.0.0")[1])
        for problem in ("ask_person: install_tool is not in the question", "ask_person: install_how is not in the question",
                        "find_way: also hands on install"):
            self.assertIn(problem, found)

    def test_the_shared_cases_hold_for_the_version_before_too(self):
        """cases.json is for every version of the flow. What only 1.0.1 takes is in its own fixture and not used here."""
        spec = load(self.FLOW, "1.0.0")[1]
        shared = cases(self.FLOW, "1.0.0")
        self.assertEqual(len(cases(self.FLOW)) - len(shared), 6)
        declared = {s["stage_id"]: set(s.get("output", {}).get("report", {})) for s in spec["stages"]}
        for name, stubs in shared.items():
            self.assertEqual(follow(spec, stubs)[0], name.rsplit(" ends as ", 1)[1], name)
            for stage, entry in stubs.items():
                for e in entry if isinstance(entry, list) else [entry]:
                    self.assertLessEqual(set(e.get("receipt", {}).get("report", {})), declared[stage], name)

    def test_the_question_shows_the_install_fields_as_what_the_step_found(self):
        wrote = {"install_tool": "exampletool", "install_how": "pkg add exampletool", "install_from": "SETUP.md:12"}
        text = FILLED.sub(lambda m: wrote[m[1]], self.stages["ask_person"]["human_approval_question"]["fill"])
        self.assertIn("\nTool: exampletool\nCommand: pkg add exampletool\nFrom: SETUP.md:12\n", text)
        self.assertIn("the step found", text)
        self.assertNotIn("project's own setup installs", text)  # only the step says so

    def test_the_checks_the_person_reads_are_the_ones_handed_on(self):
        """The list beside the question is skip_checks itself. The person's own words come back only from a gate with
        questions_from, so both gates have it."""
        local = self.stages["find_way"]["output"]["local"]
        self.assertEqual(set(local["skip_checks"]), {"max_items", "max_chars"})
        self.assertLess(local["skip_checks"]["max_items"] * (local["skip_checks"]["max_chars"] + 3), 4000)  # what Desktop shows
        for gate in self.GATES:
            self.assertEqual(self.stages[gate]["questions_from"], {"stage": "find_way", "field": "skip_checks"})
        self.assertNotIn("person_question", json.dumps(self.spec))
        self.assertNotIn("install_how", json.dumps(self.stages["ask_without_install"]))

    def test_the_cell_keeps_the_hash_of_what_the_person_answered(self):
        self.assertEqual(self.spec["hashes"], ["question"])
        self.assertEqual(self.stages["find_way"]["hash"], {"lock": "question"})
        self.assertEqual({s: x["binds"] for s, x in self.stages.items() if "binds" in x}, dict.fromkeys(self.GATES, "question"))
        self.assertIn("hash-lock", self.doc["customProperties"]["tamma:needsEngine"])
        stubs = cases(self.FLOW)["the person looks again, the command is another one and they let Tamma install it ends as install_requested"]
        locks = [r["receipt"]["hashes"]["question"] for r in stubs["find_way"]]
        trail, kept, answered = Trail(), None, {}
        follow(self.spec, stubs, trail)
        for stage, key, *_ in trail:  # as tamma's WithLock and WithBoundAnswer: a new lock drops the answers to another one
            if stage == "find_way":
                kept = locks.pop(0)
                answered = {g: a for g, a in answered.items() if a[0] == kept}
            elif stage in self.GATES:
                answered[stage] = (kept, key)
        self.assertEqual(answered, {"ask_person": ("b" * 64, "install")})

    def test_an_install_the_step_does_not_vouch_for_in_every_point_is_not_offered(self):
        output = self.stages["find_way"]["output"]
        points = {n for n, f in output["report"].items() if f == {"bool": True}}
        self.assertEqual(points, {"install_base_known", "install_files_unchanged", "install_only_installs", "install_one_command", "install_plain_text"})
        for point in points:
            self.assertIn(f"`{point}`", self.stages["find_way"]["brief"])
            for way, end in (("install_known", "ask_without_install"), ("alternative", None)):
                stubs = {"check_tool": {"receipt": {"report": {"tool_state": "missing"}}},
                         "find_way": {"receipt": {"report": {"way": way, point: False}}}, "ask_without_install": {"choice": "stop"}}
                got = follow(self.spec, stubs)
                self.assertEqual(got[2][-1] if end else got[0], end or "alternative", point)

    def test_the_install_text_is_one_plain_command(self):
        brief = self.stages["find_way"]["brief"]
        for rule in ("&&", "||", ";", "|", "redirect", "substitution", "zero-width", "control character", "changes the direction of the text", "neither is empty"):
            self.assertIn(rule, brief)

    def test_a_question_that_could_not_be_shown_does_not_go_on(self):
        """tamma's rule for a gate with a filled question or questions_from (GoesOn in CatalogFlowPolicy.Fill.cs): no way
        from routes.failed leads to a later stage. The product check runs it too, but only in CI."""
        order = [s["stage_id"] for s in self.spec["stages"]]

        def on(gate, route):
            if route == "next":
                return True
            if not isinstance(route, dict):
                return False
            later = "goto" in route and order.index(route["goto"]) > order.index(gate)
            return later or on(gate, route.get("else")) or any(on(gate, c) for c in route.get("ask", {}).get("choices", {}).values())

        for gate in self.GATES:
            self.assertFalse(on(gate, self.stages[gate]["routes"]["failed"]), gate)

    def test_no_install_is_handed_on_when_the_tool_is_not_available(self):
        """Each way to not_available ends on a step that leaves the install empty, also after an earlier find_way. The one
        way that does not is a question that could not be shown: no step may run after it, so the contract says how to
        tell it, and that nobody was asked."""
        for name, stubs in cases(self.FLOW).items():
            end, by, path = follow(self.spec, stubs)
            if end == "not_available":
                if path[-1] in self.GATES:
                    self.assertEqual(by, "ask", name)
                    self.assertIn("cannot be shown", name)
                else:
                    self.assertIn(path[-1], ("check_tool", "report_not_available"), name)
        for sid in ("check_tool", "report_not_available"):
            self.assertIn("`install_tool` (string) and `install_how` (string): always empty here, also when an earlier step filled them", self.stages[sid]["brief"])
        self.assertNotIn("install_", self.stages["report_not_available"]["brief"].split("Reply data:")[0])
        meaning = self.doc["customProperties"]["tamma:subflow"]["outputs"][0]["meaning"]
        self.assertIn("only when the run ended as install_requested", meaning)
        self.assertIn("when it ends so right after find_way, the question could not be shown: the person was not asked, and nothing may be installed", meaning)

    def test_the_install_comes_from_files_the_branch_did_not_change_and_only_installs(self):
        find = self.stages["find_way"]
        self.assertIn("git_read", find["allowed_tools"])
        for rule in ("take it only from files this branch has not changed", "git symbolic-ref refs/remotes/origin/HEAD", "this flow is not given it",
                     "When there is no such branch, or no such commit, no file counts", "A file of this branch never says which base it is",
                     "The same holds for every file the command uses", "the command only installs", "one that cannot be read in full"):
            self.assertIn(rule, find["brief"])

    def test_no_wrapper_is_run_for_a_version(self):
        for sid in ("check_tool", "find_way"):
            self.assertIn("not even for a version: it may download and run code", self.stages[sid]["brief"], sid)
            self.assertIn("no project script, wrapper or launcher that can fetch code was run", " ".join(self.stages[sid]["acceptance_checks"]), sid)

    def test_going_on_without_the_tool_does_not_promise_skipped_checks(self):
        for gate in self.GATES:
            question = self.stages[gate]["human_approval_question"]
            question = question["fill"] if isinstance(question, dict) else question
            self.assertNotIn("do not run", question, gate)
            self.assertIn("None is switched off: when its step cannot pass without them, you are asked again.", question, gate)

    def test_looking_again_has_a_case_for_every_way_the_next_steps_can_go(self):
        """Both gates, and what the two steps after "look again" can come to."""
        wanted = {("check_tool", k) for k in self.stages["check_tool"]["routes"]} | {("find_way", k) for k in self.stages["find_way"]["routes"]}
        for gate in self.GATES:
            after = set()
            for stubs in cases(self.FLOW).values():
                trail = Trail()
                follow(self.spec, stubs, trail)
                if (gate, "look_again") in trail:
                    after |= {step[:2] for step in trail[trail.index((gate, "look_again")) + 1:]}
            self.assertEqual(wanted - after, set(), gate)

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

"""tools/routes.py against the cases of tamma's BrainCellRoutesCheckerTests (Tam-ma/tamma d00eed47), one test each.

The flows are small made-up ones, built the way tamma's tests build them: S() is a work stage with
max_retries 0, Gate() a gate, Flow() a spec from top-level fields and stages.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import routes  # noqa: E402
from layout import semver  # noqa: E402

LOOPS = ' "loops": {"l": {"max": 2}, "m": {"max": 1}, "n": {"max": 1}, "o": {"max": 1}} '
UNDO = ' "only_on_fail": true '
EDITS = ', "allowed_tools": ["read", "edit"] '
ASKS = ' "human_approval_action": "sample.apply" '


def S(id, fields="", kind="work"):
    stage = {"stage_id": id, "title": id, "role": "developer", "kind": kind, "max_retries": 0}
    stage.update(json.loads("{" + fields + "}"))
    return json.dumps(stage)


def Gate(id, fields=""):
    return S(id, fields, "gate")


def R(id, routes_, more=""):
    return S(id, f'"routes": {{{routes_}}}' + ("," + more if more else ""))


def Flow(top, *stages):
    return "{" + top + ("," if top else "") + '"stages":[' + ",".join(stages) + "]}"


def problems(top, *stages):
    return routes.validate(Flow(top, *stages))


class Base(unittest.TestCase):
    def accepted(self, top, *stages):
        self.assertEqual(problems(top, *stages), [])

    def refused(self, because, top, *stages):
        found = problems(top, *stages)
        self.assertTrue(any(because in e for e in found), found)


class KeysAreClosed(Base):
    def test(self):
        self.accepted("", R("a", ' "pass": "next", "revise": "escalate", "failed": "halt", "blocked": "escalate", "denied": "escalate", "needs_approval": "ask" '))
        self.accepted("", R("a", ' "timed_out": "escalate" ', ASKS))
        self.accepted("", Gate("g", ' "routes": {"pass": "next", "denied": "escalate", "timed_out": "halt"} '))
        self.refused("not a reserved key", "", R("a", ' "passed": "next" '))
        self.refused("routes.timed_out cannot fire", "", R("a", ' "timed_out": "escalate" '))
        self.refused("routes.blocked cannot fire", "", Gate("g", ' "routes": {"blocked": "ask"} '))
        self.refused("routes.pass cannot fire", "", S("a", ' "result": ["x"], "routes": {"x": "next", "pass": "next"} '))
        self.refused("routes.pass cannot fire", "", Gate("g", ' "choices": {"x": "X"}, "routes": {"x": "next", "pass": "next"} '))
        self.refused("routes.hash_changed is not supported", "", R("a", ' "hash_changed": "ask" '))
        self.refused("routes.depth_limit is not supported", "", R("a", ' "depth_limit": "halt" '))


class EveryDeclaredValueNeedsARoute(Base):
    def test(self):
        self.accepted("", S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": "halt"} '))
        self.refused("no route for result 2", "", S("a", ' "result": ["x", "y"], "routes": {"x": "next"} '))
        self.refused("no route for choice 2", "", Gate("g", ' "choices": {"x": "X", "y": "Y"}, "routes": {"x": "next"} '))
        self.refused("no route for result 1", "", S("a", ' "result": ["x"] '))


class ResultsChoicesAndNamesAreIds(Base):
    def test(self):
        self.refused("an id is lower-case", "", S("a", ' "result": ["Not ok"], "routes": {"Not ok": "next"} '))
        self.refused("result: value 1 is a reserved key", "", S("a", ' "result": ["failed"], "routes": {"failed": "next"} '))
        self.refused("repeats a value", "", S("a", ' "result": ["x", "x"], "routes": {"x": "next"} '))
        self.refused("a gate has choices", "", Gate("g", ' "result": ["x"], "routes": {"x": "next"} '))
        self.refused("only allowed on a gate", "", S("a", ' "choices": {"x": "X"}, "routes": {"x": "next"} '))
        self.refused("a name is lower-case", ' "loops": {"A b": {"max": 1}} ', S("a"))
        self.refused("a name is lower-case", ' "outcomes": {"A b": "complete"} ', S("a"))
        self.refused("complete or escalate", ' "outcomes": {"x": "halt"} ', S("a"))
        self.refused("always complete", ' "outcomes": {"completed": "escalate"} ', S("a"))
        self.refused("ask reason is not an id", "", R("a", ' "failed": {"ask": {"reason": "Some text"}} '))
        self.refused("a choice is not an id", "", R("a", ' "failed": {"ask": {"choices": {"Some text": "retry"}}} '))


class TargetsExist(Base):
    def test(self):
        outcomes = ' "outcomes": {"done": "complete"} '
        self.accepted(outcomes, R("a", ' "pass": {"end": "done"} '))
        self.refused("does not name a declared outcome", outcomes, R("a", ' "pass": {"end": "dome"} '))
        self.refused("goto does not match", "", R("a", ' "failed": {"goto": "x"} '))
        self.refused("loop is not declared", "", R("a", ' "failed": {"goto": "b", "loop": "x"} '), S("b"))
        self.refused("reset names a loop that is not declared", "", R("a", ' "failed": {"ask": {"choices": {"x": {"goto": "b", "reset": ["x"]}}}} '), S("b"))


class ARouteThatCannotBeReadIsNamed(Base):
    def test(self):
        for route, because in ((' {"goto": "b", "next": 1} ', "may be used together"),
                               (' {"end": "completed", "next_flow": "other"} ', "next_flow is not supported"),
                               (' {"retry": {"attempts": 2}} ', "retry takes only"),
                               (" {} ", "holds goto, end, ask or retry"),
                               (' "later" ', "not a route word"),
                               (" 1 ", "a word or an object"),
                               (" null ", "a word or an object")):
            with self.subTest(route=route):
                self.refused(because, "", R("a", f'"failed": {route}'), S("b"))
                found = problems("", R("a", f'"failed": {route}'), S("b"))
                self.assertEqual(len([e for e in found if e.startswith("stage 1: routes.failed:")]), 1, found)


class GoingBackNeedsALoop(Base):
    def test(self):
        self.accepted(LOOPS, S("a"), R("b", ' "failed": {"goto": "a", "loop": "l"} '))
        self.accepted("", R("a", ' "failed": {"goto": "b"} '), S("b"))
        self.refused("going back needs a loop", LOOPS, S("a"), R("b", ' "failed": {"goto": "a"} '))
        self.refused("going back needs a loop", LOOPS, R("a", ' "failed": {"goto": "a"} '))
        self.refused("going back needs a loop", LOOPS, S("a"), R("b", ' "failed": {"ask": {"choices": {"back": {"goto": "a", "reset": ["l"]}}}} '))
        self.refused("going back needs a loop", LOOPS, S("a"), R("b", ' "failed": {"goto": "a", "loop": "l", "else": {"goto": "b"}} '))


class ElseChainsAreShortAndChangeTheLoop(Base):
    def test(self):
        def chain(*loops):
            rest = '"ask"'
            for loop in reversed(loops):
                rest = f'{{"goto": "a", "loop": "{loop}", "else": {rest}}}'
            return rest
        self.accepted(LOOPS, R("a", f'"failed": {chain("l", "m", "n")}'))
        self.refused("at most 3 elses", LOOPS, R("a", f'"failed": {chain("l", "m", "n", "o")}'))
        self.refused("must not use the same loop", LOOPS, R("a", f'"failed": {chain("l", "l")}'))
        self.refused("else needs a loop", LOOPS, R("a", ' "failed": {"goto": "b", "else": "ask"} '), S("b"))


class OnlyAPersonResetsALoopOrRetries(Base):
    def test(self):
        back = ' {"goto": "a", "loop": "l", "reset": ["m"]} '
        self.accepted(LOOPS, R("a", f'"failed": {{"ask": {{"choices": {{"x": {back}, "y": "retry"}}}}}}'))
        self.accepted(LOOPS, S("a"), Gate("g", f'"choices": {{"x": "X", "y": "Y", "z": "Z"}}, "routes": {{"x": {back}, "y": "retry", "z": "next"}}'))
        self.refused("only a person's choice may reset", LOOPS, R("a", f'"failed": {back}'))
        self.refused("only a person's choice may reset", LOOPS, S("a"), Gate("g", f'"routes": {{"timed_out": {back}}}'))
        self.refused("retry is only for a person's choice", "", R("a", ' "failed": "retry" '))
        self.refused("retry is only for a person's choice", "", S("a", ' "result": ["x"], "routes": {"x": {"retry": {"attempts": 1}}} '))


class UndoStagesAreReachedOnlyByAFailureAndOnlyGoOn(Base):
    def test(self):
        self.accepted("", R("a", ' "failed": {"goto": "u"}, "denied": {"goto": "v"} '), S("u", UNDO), S("v", UNDO))
        self.accepted("", Gate("g", ' "routes": {"timed_out": {"goto": "u"}} '), S("u", UNDO))
        self.accepted("", R("a", ' "failed": {"ask": {"choices": {"retry": "retry", "undo": {"goto": "u"}}}} '), S("u", UNDO))
        self.accepted("", R("a", ' "failed": {"goto": "u"} '), R("u", ' "pass": "next", "failed": "next", "blocked": "halt", "denied": "escalate" ', UNDO))
        self.refused("only failed, denied and timed_out", "", R("a", ' "pass": {"goto": "u"} '), S("u", UNDO))
        self.refused("only failed, denied and timed_out", "", R("a", ' "blocked": {"goto": "u"} '), S("u", UNDO))
        self.refused("must come later", LOOPS, R("a", ' "failed": {"goto": "u"} '), S("u", UNDO), R("b", ' "failed": {"goto": "u", "loop": "l"} '))
        self.refused("only goes to next, escalate or halt", "", R("a", ' "failed": {"goto": "u"} '), R("u", ' "failed": "ask" ', UNDO))
        self.refused("only goes to next, escalate or halt", "", R("a", ' "failed": {"goto": "u"} '), R("u", ' "pass": {"goto": "b"} ', UNDO), S("b"))


class EveryStageCanBeReached(Base):
    def test(self):
        self.accepted("", S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} '), R("b", ' "pass": "complete" '), S("c"))
        self.refused("stage 2: no route leads to it", "", R("a", ' "pass": {"goto": "c"} '), S("b"), S("c"))
        self.refused("only_on_fail, but no failed", "", R("a", ' "pass": "next" '), S("u", UNDO))
        self.refused("only_on_fail, but no failed", "", R("a", ' "failed": {"goto": "u"} '), R("u", ' "pass": "halt" ', UNDO), S("v", UNDO))
        self.refused("at least one stage without", "", S("t", ' "finally": true '))


class EveryStageCanEndTheRun(Base):
    def test(self):
        wait = ' {"ask": {"choices": {"again": "retry"}}} '

        def stuck(failed):
            return R("a", f'"pass": {wait}, "failed": {failed}, "blocked": {wait}, "denied": {wait}')
        self.accepted("", stuck('"escalate"'))
        self.refused("none of its routes ever ends the run", "", stuck(wait))


class AStageThatChangesSomethingReadsOnlyWhatAlwaysRan(Base):
    def test(self):
        def branch():
            return S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        self.accepted("", branch(), S("b"), S("c", ' "reads_stages": ["b"] '))
        self.accepted("", branch(), S("b"), S("c", ' "reads_stages": ["a"] ' + EDITS))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", branch(), S("b"), S("c", ' "reads_stages": ["b"] ' + EDITS))
        # A later stage that sends the run back here is left out until it has run (Tam-ma/tamma#821).
        self.accepted(LOOPS, S("a"), S("b", ' "reads_stages": ["c"] ' + EDITS), R("c", ' "revise": {"goto": "b", "loop": "l"} '))
        self.refused("stage 1: reads_stages 1 names stage 2, which always runs later", "", R("a", ' "pass": "next" ', ' "reads_stages": ["b"] '), S("b"))
        self.refused("stage 2: reads_stages 1 names stage 1, which runs only at the end", "", S("t", ' "finally": true '), S("a", ' "reads_stages": ["t"] '))
        self.accepted("", R("a", ' "failed": {"goto": "u"} '), S("u", UNDO + ', "reads_stages": ["a"] ' + EDITS),
                      S("t", ' "finally": true, "reads_stages": ["a"] ' + EDITS))


class AReadOnlyStepChangesNothingByItsTools(Base):
    """tamma's ChangesSomething (Routes.cs:903 at f61e0c2): a read_only step with a shell changes nothing by its tools."""

    def test(self):
        def branch():
            return S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        shell = ', "allowed_tools": ["read", "bash"] '
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", branch(), S("b"),
                     S("c", ' "reads_stages": ["b"] ' + shell))
        self.accepted("", branch(), S("b"), S("c", ' "reads_stages": ["b"], "read_only": true ' + shell))


class ReadsThatCanBeSkippedAsTammaRefusesThem(Base):
    """CatalogFlowPolicy.Routes.cs:795-809 at Tam-ma/tamma b36f4da7: a stage that changes something (ChangesSomething,
    :899-903: a tool beyond read, grep and glob, a sub-flow, an action_key, a human_approval_action, or a call that
    changes something) may not read a stage that can be skipped on the way to it, and no stage may need one in a
    filled text or its questions. A stage with a `when` can be skipped too (StageGraph's _skips, :846, and Walk,
    :886-898)."""
    SKIPPED = "reads_stages 1 names stage 2, which can be skipped on the way here"

    def test_a_stage_with_when_can_be_skipped(self):
        when = ' "when": [{"stage": "a", "in": ["x"]}] '
        a = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": "next"} ')
        self.refused("stage 3: " + self.SKIPPED + ", and this stage changes something", "", a, S("b", when), S("c", ' "reads_stages": ["b"] ' + EDITS))
        self.accepted("", a, S("b", when), S("c", ' "reads_stages": ["b"] '))
        self.accepted("", a, S("b"), S("c", ' "reads_stages": ["b"] ' + EDITS))

    def test_a_sub_flow_or_a_changing_call_changes_something(self):
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        for name, fields in (("a sub-flow", ' "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": ["b"]} '),
                             ("a changing call", ' "reads_stages": ["b"], "call": {"type": "git_action", "key": "push"} '),
                             ("an unknown call", ' "reads_stages": ["b"], "call": {"type": "tracker_action", "key": "made.up"} ')):
            with self.subTest(name):
                self.assertTrue(any(self.SKIPPED in e for e in problems("", branch, S("b"), S("c", fields))))

    def test_a_call_that_changes_nothing_may_read_it(self):
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        for call in ('{"type": "verify_gate", "checks": ["tests"]}', '{"type": "project_probe", "key": "git_status"}',
                     '{"type": "git_action", "key": "propose"}', '{"type": "hygiene_action", "key": "scan"}'):
            with self.subTest(call):
                found = problems("", branch, S("b"), S("c", f' "reads_stages": ["b"], "call": {call} '))
                self.assertFalse(any(self.SKIPPED in e for e in found), found)

    def test_questions_that_need_a_stage_that_can_be_skipped(self):
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        self.refused("stage 3: " + self.SKIPPED + ", and a text of this stage needs it", "", branch, S("b"),
                     Gate("c", ' "reads_stages": ["b"], "questions_from": {"stage": "b", "field": "q"}, "routes": {"pass": "next"} '))
        self.accepted("", branch, S("b"), Gate("c", ' "reads_stages": ["a"], "questions_from": {"stage": "a", "field": "q"}, "routes": {"pass": "next"} '))

    def test_the_structure_check_applies_it_to_a_spec_with_later_fields(self):
        # findings() is what tools/check.py runs; a spec with `when` (a later field) still gets the reach rule.
        when = ' "when": [{"stage": "a", "in": ["x"]}] '
        a = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": "next"} ')
        found = routes.findings(brain_file(Flow("", a, S("b", when), S("c", ' "reads_stages": ["b"] ' + EDITS)), ">=15"))
        self.assertTrue(any(self.SKIPPED in f for f in found), found)
        self.assertEqual(routes.findings(brain_file(Flow("", a, S("b", when), S("c", ' "reads_stages": ["b"] ')), ">=15")), [])

    def test_a_loop_without_max_does_not_hide_it(self):
        # CatalogLoop (CatalogRoutes.cs:41-47): max is optional, so such a spec is read and checked too.
        when = ' "when": [{"stage": "a", "in": ["x"]}] '
        a = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": "next"} ')
        c = S("c", ' "reads_stages": ["b"], "routes": {"pass": "next", "revise": {"ask": {"choices": {"again": {"goto": "a", "loop": "p"}}}}} ' + EDITS)
        found = routes.findings(brain_file(Flow(' "loops": {"p": {}} ', a, S("b", when), c), ">=15"))
        self.assertTrue(any(self.SKIPPED in f for f in found), found)

    def test_a_spec_with_only_newer_fields_follows_the_routing_rules(self):
        # UsesRoutes (CatalogFlowPolicy.cs:290-294 at b36f4da7) counts inputs, when, calls, fills and the other newer
        # fields too, so such a spec gets the reach rule with no route, result, choice or loop of its own.
        top = ' "inputs": {"size": {"values": ["s", "l"]}} '
        spec = Flow(top, S("a", ' "when": [{"input": "size", "in": ["l"]}] '), S("b", ' "reads_stages": ["a"] ' + EDITS))
        self.assertTrue(routes.uses_routes(json.loads(spec)))
        found = routes.findings(brain_file(spec, ">=15"))
        self.assertTrue(any("reads_stages 1 names stage 1, which can be skipped on the way here" in f for f in found), found)
        for field in ('"call": {"type": "verify_gate", "checks": ["tests"]}', '"brief": {"fill": "x"}', '"timeout": "none"',
                      '"output": {}', '"hash": {}', '"binds": "h"', '"after": []', '"seats": {}', '"pass": {}',
                      '"questions_from": {"stage": "a", "field": "q"}', '"human_approval_question": {"fill": "x"}'):
            with self.subTest(field):
                self.assertTrue(routes.uses_routes(json.loads(Flow("", S("a", field)))))
        for field in ('"sub_flow": {"workflow_id": "c", "version": "1.0.0"}', '"for_each": {"items": "x"}',
                      '"brief": "plain"', '"finally": false'):
            with self.subTest(field):
                self.assertFalse(routes.uses_routes(json.loads(Flow("", S("a", field)))))
        self.assertTrue(routes.uses_routes(json.loads(Flow(' "hashes": ["h"] ', S("a")))))

    def test_a_sub_flow_without_routes_is_checked_for_mixed_reads(self):
        # ValidateSubFlows (CatalogFlowPolicy.cs:570) runs before UsesRoutes decides anything else.
        mixed = S("c", ' "reads_stages": ["a"], "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": ["a"]} ')
        self.assertIn("routes: stage 2: reads_stages cannot be used with sub_flow; use sub_flow.reads_stages",
                      routes.findings(brain_file(Flow("", S("a"), mixed), ">=15")))

    def test_a_sub_flow_reads_what_its_own_reads_stages_names(self):
        # CatalogStageSpec.Reads (CatalogFlowPolicy.cs:244): a sub-flow's reads are sub_flow.reads_stages, and
        # CatalogFlowPolicy.SubFlows.cs:76 refuses reads_stages next to sub_flow.
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        child = S("c", ' "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": ["b"]} ')
        self.refused("stage 3: " + self.SKIPPED + ", and this stage changes something", "", branch, S("b"), child)
        found = routes.findings(brain_file(Flow("", branch, S("b"), child), ">=15"))
        self.assertTrue(any(self.SKIPPED in f for f in found), found)
        mixed = S("c", ' "reads_stages": ["a"], "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": ["a"]} ')
        why = "reads_stages cannot be used with sub_flow; use sub_flow.reads_stages"
        self.refused("stage 3: " + why, "", branch, S("b"), mixed)
        self.assertIn("routes: stage 3: " + why, routes.findings(brain_file(Flow("", branch, S("b"), mixed), ">=15")))

    def test_an_unknown_probe_counts_as_one_that_changes_something(self):
        # CatalogCall.Changes (CatalogCalls.cs:35): a key nobody knows changes something; project_probe knows only
        # the ProjectProbeKind values (BrainCellDtos.cs:252-260, CatalogCalls.cs:156).
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        found = problems("", branch, S("b"), S("c", ' "reads_stages": ["b"], "call": {"type": "project_probe", "key": "made.up"} '))
        self.assertTrue(any(self.SKIPPED in e for e in found), found)

    def test_questions_need_their_stage_without_reading_it(self):
        # :799: a stage that changes nothing is checked against all of NeededBy, not only against what it reads.
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        gate = Gate("c", ' "questions_from": {"stage": "b", "field": "q"}, "routes": {"pass": "next"} ')
        self.refused("stage 3: a text of this stage needs stage 2, which can be skipped on the way here", "", branch, S("b"), gate)

    def test_a_filled_brief_goes_through_the_whole_check(self):
        # CatalogText (CatalogFill.cs:17-38): a text is a string or exactly {"fill": "..."}.
        branch = S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} ')
        fill = ' "reads_stages": ["%s"], "brief": {"fill": "Use {%s.items}"} '
        self.assertEqual(routes.findings(brain_file(Flow("", branch, S("b"), S("c", fill % ("a", "a"))), ">=15")), [])
        found = routes.findings(brain_file(Flow("", branch, S("b"), S("c", fill % ("b", "b"))), ">=15"))
        self.assertTrue(any("a text of this stage needs it" in f for f in found), found)
        self.refused("catalog spec JSON is invalid", "", S("a", ' "brief": {"fill": "x", "more": 1} '))

    def test_what_a_filled_text_needs(self):
        # validate() leaves a filled text to tamma (read() refuses it), so NeededBy is checked on its own here.
        self.assertEqual(routes._needed_by({"brief": {"fill": "Use {b.items} and {input.goal} for {plan.v2.files}"}}), {"b", "plan.v2"})
        self.assertEqual(routes._needed_by({"call": {"type": "tracker_action", "key": "k", "params": {"title": {"fill": "{d.title}"},
                                                                                                      "labels": [{"fill": "{e.label}"}]}}}), {"d", "e"})
        self.assertEqual(routes._needed_by({"questions_from": {"stage": "q", "field": "f"}}), {"q"})
        self.assertEqual(routes._needed_by({"brief": "Use {b.items}"}), set(), "a plain text fills nothing")


class AStepThatEditsReadsWhyItWasSentBack(Base):
    """Tam-ma/tamma#821: a work or review_vote stage that edits may read a later stage, which the run leaves out
    until it has returned something. Cleanup, undo, sub-flows, loops over items, changing calls and questions taken
    from that stage keep the strict rule."""
    REDO = ' "loops": {"redo": {"max": 3}} '
    SKIPPED = "reads_stages 1 names stage 2, which can be skipped on the way here"

    def sent_back(self, fix="", kind="work", reads='"checks", "review"'):
        return (S("fix", f' "allowed_tools": ["read", "bash"], "reads_stages": [{reads}] ' + fix, kind),
                R("checks", ' "revise": {"goto": "fix", "loop": "redo"} '),
                R("review", ' "revise": {"goto": "fix", "loop": "redo"}, "failed": {"goto": "fix", "loop": "redo"} '))

    def test_a_step_that_edits_reads_the_checks_and_the_review(self):
        self.accepted(self.REDO, *self.sent_back())
        self.accepted(self.REDO, *self.sent_back(kind="review_vote"))

    def test_a_failed_check_that_sends_the_run_back_can_be_read(self):
        self.accepted(self.REDO, S("fix", ' "allowed_tools": ["read", "bash"], "reads_stages": ["checks"] '),
                      R("checks", ' "failed": {"goto": "fix", "loop": "redo"} '))

    def test_the_strict_rule_stays_for_what_cannot_do_without_it(self):
        for name, fix in (("a changing call", ', "after": [{"type": "git_action", "key": "push"}] '),
                          ("a loop over items", ', "for_each": {"items": "x"} ')):
            with self.subTest(name):
                self.refused("stage 1: " + self.SKIPPED, self.REDO, *self.sent_back(fix))
        # A sub-flow's reads are its own sub_flow.reads_stages (CatalogFlowPolicy.cs:244).
        child = S("fix", ' "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": ["checks", "review"]} ')
        self.refused("stage 1: " + self.SKIPPED, self.REDO, child, *self.sent_back()[1:])

    def test_questions_or_a_fill_from_the_later_stage_keep_it_strict(self):
        # Engine 9 fields: findings() leaves such a spec to tamma's checker, and validate() reads no ask of them.
        def fix(fields):
            return routes.Stage({"stage_id": "fix", "kind": "work", **fields})
        ask = {"ask": {"questions_from": {"stage": "checks", "field": "q"}, "choices": {"go": "next"}}}
        self.assertTrue(fix({}).reads_when_sent_back(0, 1, "checks"))
        self.assertFalse(fix({}).reads_when_sent_back(1, 0, "checks"), "only a later stage")
        self.assertFalse(fix({"routes": {"pass": ask}}).reads_when_sent_back(0, 1, "checks"))
        self.assertFalse(fix({"routes": {"pass": {"else": {"ask": {"choices": {"x": ask}}}}}}).reads_when_sent_back(0, 1, "checks"))
        self.assertTrue(fix({"routes": {"pass": ask}}).reads_when_sent_back(0, 1, "review"))
        self.assertFalse(fix({"questions_from": {"stage": "checks", "field": "q"}}).reads_when_sent_back(0, 1, "checks"))
        self.assertFalse(fix({"brief": {"fill": "Fix {checks.issues}"}}).reads_when_sent_back(0, 1, "checks"))
        self.assertFalse(fix({"call": {"type": "git_action", "key": "push"}}).reads_when_sent_back(0, 1, "checks"))
        self.assertFalse(routes.Stage({"stage_id": "fix", "kind": "gate"}).reads_when_sent_back(0, 1, "checks"))

    def test_cleanup_and_undo_keep_it_strict(self):
        # The end of a run may come before the later stage.
        self.refused("stage 1: reads_stages 1 names stage 3, which can be skipped on the way here", "",
                     S("cleanup", ' "finally": true, "allowed_tools": ["read", "bash"], "reads_stages": ["b"] '),
                     S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} '), S("b"), S("c"))
        self.refused("stage 2: reads_stages 1 names stage 3, which can be skipped on the way here", "",
                     R("a", ' "failed": {"goto": "u"} '), S("u", UNDO + ', "allowed_tools": ["read", "bash"], "reads_stages": ["v"] '),
                     S("v", UNDO))

    def test_an_earlier_stage_that_can_be_skipped_is_still_refused(self):
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "",
                     S("a", ' "result": ["x", "y"], "routes": {"x": "next", "y": {"goto": "c"}} '), S("b"), S("c", ' "reads_stages": ["b"] ' + EDITS))


class AnAskTheOrchestratorMayAnswer(Base):
    """tamma#826 (engine 15): `"answers": "orchestrator"` on an ask. The checker refuses it with questions_from and on
    a needs_approval route (CatalogFlowPolicy.Routes.cs:718-719); the cell marks the options that keep the run going
    (KeepsGoing, CatalogFlowPolicy.Routes.cs:461-472)."""
    ASK = '{"ask": {"answers": "orchestrator", "choices": {%s}}}'
    LOOPS = ' "loops": {"capped": {"max": 2}, "open": {}} '

    def test_the_field(self):
        self.accepted("", S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator"}}} '))
        self.accepted("", S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator", "reason": "stuck", "choices": {"go": "next"}}}} '), S("b"))
        self.refused("routes.failed: answers is orchestrator, or left out", "", S("a", ' "routes": {"failed": {"ask": {"answers": "person"}}} '))
        self.refused("routes.failed: answers is a string", "", S("a", ' "routes": {"failed": {"ask": {"answers": true}}} '))

    def test_not_with_questions_from(self):
        self.refused("stage 1: routes.failed: questions_from asks the person, so answers must not be orchestrator", "",
                     S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator", "questions_from": {"stage": "a", "field": "q"}}}} '))

    def test_not_on_a_needs_approval_route(self):
        because = "stage 1: routes.needs_approval: only a person approves, so answers must not be orchestrator"
        self.refused(because, "", S("a", ' "routes": {"needs_approval": {"ask": {"answers": "orchestrator"}}} '))
        self.refused(because, "", S("a", ' "routes": {"needs_approval": {"ask": {"choices": {"x": {"ask": {"answers": "orchestrator"}}}}}} '))
        self.refused(because, ' "loops": {"l": {"max": 1}} ', S("a", ' "routes": {"needs_approval": {"goto": "a", "loop": "l", "else": {"ask": {"answers": "orchestrator"}}}} '))
        self.accepted("", S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator"}}} '))

    def picks(self, choices, *more, top=None, key="failed", **kw):
        spec = json.loads(Flow(self.LOOPS if top is None else top, S("a", f' "routes": {{"{key}": {self.ASK % choices}}} '), *more))
        return routes.orchestrator_options(spec, "a", key, **kw)

    def test_it_may_pick_only_what_keeps_the_run_going(self):
        self.assertEqual(self.picks('"go": "next", "redo": "retry", "more": {"ask": {}}', S("b")), {"go": True, "redo": True, "more": True})
        for choice in ('"escalate"', '"halt"', '"complete"', '{"end": "completed"}'):
            with self.subTest(choice=choice):
                self.assertEqual(self.picks(f'"x": {choice}', S("b")), {"x": False})

    def test_a_next_or_goto_with_no_stage_that_always_runs_after_it(self):
        self.assertEqual(self.picks('"go": "next"'), {"go": False}, "nothing is left")
        self.assertEqual(self.picks('"go": "next"', S("b", ' "when": [{"input": "size", "in": ["l"]}] ')), {"go": False}, "each has a when")
        self.assertEqual(self.picks('"go": "next"', S("b", ' "when": [{"input": "size", "in": ["l"]}] '), S("c")), {"go": True})
        self.assertEqual(self.picks('"go": "next"', S("t", ' "finally": true ')), {"go": False}, "a finally stage is not one that runs next")
        self.assertEqual(self.picks('"go": {"goto": "b"}', S("b")), {"go": True})
        self.assertEqual(self.picks('"go": {"goto": "b"}', S("b", ' "when": [{"input": "size", "in": ["l"]}] ')), {"go": False})
        self.assertEqual(self.picks('"go": {"goto": "u"}', S("b"), S("u", UNDO)), {"go": False}, "an undo ends the run")

    def test_a_loop_that_can_run_out(self):
        self.assertEqual(self.picks('"go": {"goto": "a", "loop": "capped"}', S("b")), {"go": False}, "max and no else")
        self.assertEqual(self.picks('"go": {"goto": "a", "loop": "capped", "else": "escalate"}', S("b")), {"go": False})
        self.assertEqual(self.picks('"go": {"goto": "a", "loop": "capped", "else": "next"}', S("b")), {"go": True})
        self.assertEqual(self.picks('"go": {"goto": "a", "loop": "capped", "else": "next"}'), {"go": False}, "its else completes the run")
        self.assertEqual(self.picks('"go": {"goto": "a", "loop": "open"}', S("b")), {"go": True}, "a loop without max")

    def test_an_ask_without_choices(self):
        spec = json.loads(Flow("", S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator"}}} ')))
        self.assertEqual(routes.orchestrator_options(spec, "a", "failed"), {"retry": True, "abort": False})

    def test_a_retry_of_a_step_whose_locked_hash_may_have_no_approval(self):
        # MatchProblem (CatalogFlowPolicy.Hashes.cs:77) reads the run; with no run to read, the person decides.
        self.assertEqual(self.picks('"redo": "retry"', S("b")), {"redo": True})
        spec = json.loads(Flow("", S("a", ' "hash": {"match": "h"}, "routes": {"failed": {"ask": {"answers": "orchestrator", "choices": {"redo": "retry"}}}} ')))
        self.assertEqual(routes.orchestrator_options(spec, "a", "failed"), {"redo": False})

    def test_only_a_person_answers_otherwise(self):
        spec = json.loads(Flow("", S("a", ' "routes": {"failed": {"ask": {"choices": {"go": "next"}}}} '), S("b")))
        self.assertEqual(routes.orchestrator_options(spec, "a", "failed"), {"go": False}, "without answers")
        self.assertEqual(self.picks('"go": "next"', S("b"), declined=True), {"go": False}, "after a person's no")
        approval = json.loads(Flow("", S("a", ' "routes": {"needs_approval": "ask"} '), S("b")))
        self.assertEqual(routes.orchestrator_options(approval, "a", "needs_approval"), {"approve": False, "deny": False})

    def test_through_a_loop_that_ran_out(self):
        spec = json.loads(Flow(self.LOOPS, S("a", ' "routes": {"failed": {"goto": "a", "loop": "capped", "else": %s}} ' % (self.ASK % '"go": "next"')), S("b")))
        self.assertEqual(routes.orchestrator_options(spec, "a", "failed"), {"go": True})
        self.assertEqual(routes.orchestrator_options(spec, "a", "failed", declined=True), {"go": False}, "Declined stays set through it")

    def test_the_catalog_decides_its_engine(self):
        catalog = {"engines": CATALOG["engines"] + [{"engine": 15, "spec_fields_added": ["stages.routes.ask.answers"]}]}
        self.assertEqual(routes.catalog_problems(catalog), [])
        self.assertEqual(routes.catalog_problems(CATALOG), [], "a tamma before #826 has nothing to compare")
        moved = {"engines": CATALOG["engines"] + [{"engine": 16, "spec_fields_added": ["stages.routes.ask.answers"]}]}
        self.assertEqual(routes.catalog_problems(moved),
                         ["tamma's catalog puts stages.routes.ask.answers at engine 16, not 15; update tools/routes.py"])

    def test_a_spec_whose_stages_are_not_a_list(self):
        for stages in (1, "x", {"a": {}}, None):
            with self.subTest(stages=stages):
                self.assertEqual(routes.fields_used({"stages": stages}), set())

    def test_a_child_a_person_stopped_ends_the_run_cancelled(self):
        # CatalogFlowPolicy.Routes.cs:165: such an ask on halted is not asked. Through a loop it is the ask reached
        # once the loop has run out: before that, the run goes round the loop.
        def stage(halted):
            return routes.Stage(json.loads(S("a", ' "sub_flow": {"workflow_id": "x", "version": "1.0.0"}, "routes": {"halted": %s} ' % halted)))
        self.assertTrue(routes.child_stop_may_cancel(stage(self.ASK % '"go": "next"')))
        self.assertTrue(routes.child_stop_may_cancel(stage('{"goto": "a", "loop": "capped", "else": %s}' % (self.ASK % '"go": "next"'))))
        self.assertFalse(routes.child_stop_may_cancel(stage('{"ask": {"choices": {"go": "next"}}}')), "a person's ask is asked")
        self.assertFalse(routes.child_stop_may_cancel(stage('{"ask": {"choices": {"go": %s}}}' % (self.ASK % '"x": "next"'))),
                         "a choice is a person's pick, not reached by itself")
        self.assertFalse(routes.child_stop_may_cancel(stage('"halt"')), "halt ends it cancelled by its own rule")

    def test_the_wire_marks_only_those_options(self):
        self.assertEqual(routes.wait_options({"go": True, "retry": False, "abort": False, "try_again-now": False}), [
            {"id": "go", "label": "Go", "orchestrator": True}, {"id": "retry", "label": "Try again"},
            {"id": "abort", "label": "Stop the run"}, {"id": "try_again-now", "label": "Try again now"}])

    def test_it_needs_engine_15(self):
        table = {**routes.engine_fields(CATALOG), "stages.routes.ask.answers": 15}
        for routes_ in (' "failed": {"ask": {"answers": "orchestrator"}} ',
                        ' "failed": {"goto": "a", "loop": "capped", "else": {"ask": {"answers": "orchestrator"}}} ',
                        ' "failed": {"ask": {"choices": {"x": {"ask": {"answers": "orchestrator"}}}}} '):
            with self.subTest(routes=routes_):
                spec = Flow(' "loops": {"capped": {"max": 2}} ', S("a", f' "routes": {{{routes_}}} '))
                self.assertEqual(routes.required_engine(json.loads(spec), table), 15)
                for with_table in (table, None):  # the structure check has no tamma catalog: this module's own table
                    self.assertEqual(routes.findings(brain_file(spec, ">=14"), with_table),
                                     ["routes: requires.engine is >=14, but its catalog spec uses fields from engine 15"])
                self.assertEqual(routes.findings(brain_file(spec, ">=15")), [])
        self.assertEqual(routes.required_engine(json.loads(Flow("", S("a", ' "routes": {"failed": "ask"} '))), table), 5)


class AChoiceThatAcceptsOpenFindings(Base):
    """tamma#889 (engine 23): `"accepts_open_findings": true` on a goto or an end that a person picks (CatalogRoutes.cs,
    ValidateRoute and ValidateNobodyChoosesOnFail at Tam-ma/tamma 5d2dfb92)."""
    LOOPS = ' "loops": {"again": {"max": 2}} '
    END = '{"end": "completed", "accepts_open_findings": true}'
    GOTO = '{"goto": "b", "accepts_open_findings": true}'
    ONLY = "only a person's choice may accept open findings; put an ask before it"
    TRUE = "accepts_open_findings is true, or left out"
    # Without and with a field of a later engine, for which findings() applies fewer rules.
    TIMEOUTS = ("", ', "timeout": "none"')

    @staticmethod
    def ask(choices, more=""):
        return '{"ask": {"choices": {%s}%s}}' % (choices, more)

    def found(self, route, key="failed", engine=">=23", fields="", kind="work", top=None, undo=False):
        a = S("a", ' "routes": {"%s": %s} ' % (key, route) + fields, kind)
        more = [S("u", UNDO)] if undo else []
        return routes.findings(string_spec(Flow(self.LOOPS if top is None else top, a, S("b"), *more), engine))

    def test_a_choice_of_an_ask_may_have_it(self):
        for more in self.TIMEOUTS:
            for route in (self.END, self.GOTO, '{"goto": "a", "loop": "again", "else": %s}' % self.END,
                          '{"goto": "a", "loop": "again", "accepts_open_findings": true, "else": "ask"}',
                          self.ask('"y": ' + self.GOTO)):
                with self.subTest(route=route, more=more):
                    self.assertEqual(self.found(self.ask('"x": ' + route, more)), [])

    def test_the_else_of_a_loop_may_lead_to_such_an_ask(self):
        for more in self.TIMEOUTS:
            with self.subTest(more=more):
                self.assertEqual(self.found('{"goto": "a", "loop": "again", "else": %s}' % self.ask('"x": ' + self.END, more)), [])

    def test_a_gates_own_choice_may_have_it(self):
        for fields in ("", ', "timeout": "none"'):
            for route in (self.END, self.GOTO, '{"goto": "a", "loop": "again", "else": %s}' % self.GOTO):
                with self.subTest(route=route, fields=fields):
                    spec = Flow(self.LOOPS, Gate("a", ' "choices": {"x": "X", "y": "Y"}, "routes": {"x": %s, "y": "next"} ' % route + fields), S("b"))
                    self.assertEqual(routes.findings(brain_file(spec, ">=23")), [])

    def test_next_to_next_flow(self):
        self.assertEqual(self.found(self.ask('"x": {"end": "completed", "next_flow": "other", "accepts_open_findings": true}')), [])
        for value in ("false", "null"):
            route = self.ask('"x": {"end": "completed", "next_flow": "other", "accepts_open_findings": %s}' % value)
            self.assertEqual(self.found(route), [f"routes: stage 1: routes.failed: {self.TRUE}"])

    def test_not_next_to_next_flow_on_a_goto(self):
        found = self.found(self.ask('"x": {"goto": "b", "next_flow": "other", "accepts_open_findings": true}'))
        self.assertEqual(len(found), 1, found)
        self.assertIn("routes.failed: only goto, loop, else, reset, accepts_open_findings may be used together here", found[0])

    def test_a_field_written_twice(self):
        def found(route, more=""):  # put in as text, as S() would keep only the last of the two
            a = S("a", ' "routes": {"failed": %s} ' % self.ask('"x": "halt"', more)).replace('"halt"', route)
            return through_check(string_spec(Flow(self.LOOPS, a, S("b")), ">=23"))
        for more in self.TIMEOUTS:
            for route in ('{"goto": "b", "accepts_open_findings": false, "accepts_open_findings": true}',
                          '{"end": "completed", "accepts_open_findings": true, "accepts_open_findings": true}'):
                with self.subTest(route=route, more=more):
                    self.assertEqual(found(route, more), ["routes: stage 1: routes.failed: a field is written twice"])
        route = '{"end": "completed", "next_flow": "other", "accepts_open_findings": false, "accepts_open_findings": true}'
        self.assertEqual(found(route), ["routes: stage 1: routes.failed: a field is written twice"])

    def test_not_on_a_route_nobody_chooses(self):
        for fields in ("", ', "output": {"local": {"notes": {"max_items": 5}}}'):
            for key in ("pass", "failed"):
                for route in (self.GOTO, '{"end": "left", "accepts_open_findings": true}',
                              '{"goto": "a", "loop": "again", "else": %s}' % self.GOTO):
                    with self.subTest(key=key, route=route, fields=fields):
                        self.assertEqual(self.found(route, key=key, fields=fields, top=self.LOOPS + ', "outcomes": {"left": "escalate"}'),
                                         [f"routes: stage 1: routes.{key}: {self.ONLY}"])

    def test_not_on_a_result_or_a_plain_gates_pass(self):
        for fields in ("", ', "output": {"local": {"notes": {"max_items": 5}}}'):
            self.assertEqual(self.found(self.GOTO, key="good", fields=', "result": ["good"]' + fields),
                             [f"routes: stage 1: the route of result 1: {self.ONLY}"])
        for fields in ("", ', "timeout": "none"'):
            self.assertEqual(self.found(self.GOTO, key="pass", kind="gate", fields=fields),
                             [f"routes: stage 1: routes.pass: {self.ONLY}"])

    def test_not_on_on_fail(self):
        # tamma refuses the field there whatever its value, whether or not the version uses routes.
        for kind in ("work", "gate"):
            for value in ("true", "false", "null"):
                for more in ("", ', "routes": {"pass": "next"}', ', "timeout": "none"' if kind == "gate" else ', "after": []'):
                    with self.subTest(kind=kind, value=value, more=more):
                        spec = Flow("", S("a", ' "on_fail": {"goto": "u", "accepts_open_findings": %s}%s ' % (value, more), kind),
                                    S("b"), S("u", UNDO))
                        because = f"stage 1: on_fail: {self.ONLY}"
                        self.assertEqual(routes.findings(brain_file(spec, ">=23")), ["routes: " + because])
                        self.assertEqual(routes.validate(spec), [because])

    def test_it_is_true_or_left_out(self):
        for more in self.TIMEOUTS:
            for value in ("false", "null", '"true"', "1"):
                for route in ('{"goto": "b", "accepts_open_findings": %s}', '{"end": "completed", "accepts_open_findings": %s}'):
                    with self.subTest(value=value, route=route, more=more):
                        self.assertEqual(self.found(self.ask('"x": ' + route % value, more)), [f"routes: stage 1: routes.failed: {self.TRUE}"])

    def test_only_on_a_goto_or_an_end(self):
        for route, because in (('{"retry": {"attempts": 1}, "accepts_open_findings": true}', "only retry may be used together here"),
                               ('{"ask": {"choices": {"y": "retry"}}, "accepts_open_findings": true}', "only ask may be used together here"),
                               ('{"ask": {"choices": {"y": "retry"}, "accepts_open_findings": true}}', "may be used together here"),
                               ('{"accepts_open_findings": true}', "a route object holds goto, end, ask or retry")):
            for more in self.TIMEOUTS:
                with self.subTest(route=route, more=more):
                    found = self.found(self.ask('"x": ' + route, more))
                    self.assertEqual(len(found), 1, found)
                    self.assertIn(because, found[0])

    def test_it_needs_engine_23(self):
        because = "routes: requires.engine is >=22, but its catalog spec uses fields from engine 23"
        for more in self.TIMEOUTS:
            for route in (self.ask('"x": ' + self.END, more), self.ask('"x": ' + self.GOTO, more),
                          self.ask('"x": {"goto": "a", "loop": "again", "else": %s}' % self.END, more),
                          '{"goto": "a", "loop": "again", "else": %s}' % self.ask('"x": ' + self.END, more),
                          self.ask('"x": ' + self.ask('"y": ' + self.END), more)):
                with self.subTest(route=route):
                    self.assertEqual(self.found(route, engine=">=22"), [because])
                    self.assertEqual(self.found(route), [])

    def test_the_catalog_decides_its_engine(self):
        def catalog(engine):
            return {"engines": CATALOG["engines"] + [{"engine": engine, "spec_fields_added": ["stages.routes.accepts_open_findings"]}]}
        self.assertEqual(routes.catalog_problems(catalog(23)), [])
        self.assertEqual(routes.catalog_problems(catalog(24)),
                         ["tamma's catalog puts stages.routes.accepts_open_findings at engine 24, not 23; update tools/routes.py"])

    def test_the_orchestrator_may_not_pick_it(self):
        def picks(choices):
            spec = json.loads(Flow(self.LOOPS, S("a", ' "routes": {"failed": %s} ' % self.ask(choices, ', "answers": "orchestrator"')), S("b")))
            return routes.orchestrator_options(spec, "a", "failed")
        self.assertEqual(picks('"x": %s, "y": {"goto": "b"}' % self.GOTO), {"x": False, "y": True})
        self.assertEqual(picks('"x": {"goto": "a", "loop": "again", "accepts_open_findings": true, "else": "next"}'), {"x": False})
        self.assertEqual(picks('"x": {"goto": "a", "loop": "again", "else": %s}' % self.GOTO), {"x": False}, "once the loop has run out")

    def test_a_mark_on_an_ask_with_only_such_choices_does_nothing(self):
        idle = ["routes: stage 1: routes.failed: " + AnAskMarkedForTheOrchestratorHasAChoiceItCanPick.BECAUSE_ACCEPTS]
        plain = ["routes: stage 1: routes.failed: " + AnAskMarkedForTheOrchestratorHasAChoiceItCanPick.BECAUSE]
        for more in self.TIMEOUTS:
            marked = more + ', "answers": "orchestrator"'
            with self.subTest(more=more):
                self.assertEqual(self.found(self.ask('"x": %s, "y": %s' % (self.GOTO, self.END), marked)), idle)
                self.assertEqual(self.found(self.ask('"x": {"goto": "a", "loop": "again", "accepts_open_findings": true}', marked)), idle)
                self.assertEqual(self.found(self.ask('"x": %s, "y": {"goto": "b"}' % self.GOTO, marked)), [])
                self.assertEqual(self.found(self.ask('"x": {"goto": "a", "loop": "again", "else": %s}' % self.GOTO, marked)), [],
                                 "a round may be left")
                # The field is named only for an ask that has it on a choice, its else included, not on an ask behind one.
                self.assertEqual(self.found(self.ask('"x": "halt"', marked)), plain)
                self.assertEqual(self.found(self.ask('"x": "halt"', marked), engine=">=22"), plain)
                self.assertEqual(self.found(self.ask('"x": "halt", "y": %s' % self.END, marked)), idle)
                self.assertEqual(self.found(self.ask('"x": {"goto": "u", "loop": "again", "else": %s}' % self.END, marked), undo=True), idle)
                self.assertEqual(self.found(self.ask('"abort": %s' % self.ask('"y": ' + self.END), marked)), plain)


class AFieldThatIsNoPathNeedsItsEngine(Base):
    """The entries of tamma's engine table that a literal path does not find (RequiredEngine, CatalogFlowPolicy.cs:604-654
    at Tam-ma/tamma 5d2dfb92): fields under a route key, and shapes of a spec."""
    LOOPS = ' "loops": {"again": {"max": 2}} '

    def needs(self, engine, spec, field):
        """`spec` needs `engine`: for this module's own table, and for tamma's by the field's name in features.py."""
        import features
        self.assertIn(field, routes.fields_used(json.loads(spec)))
        self.assertEqual(routes.KNOWN_ENGINES[field], engine)
        because = f"routes: requires.engine is >={engine - 1}, but its catalog spec uses fields from engine {engine}"
        self.assertIn(because, routes.findings(brain_file(spec, f">={engine - 1}")))
        self.assertFalse([f for f in routes.findings(brain_file(spec, f">={engine}")) if "requires.engine" in f])
        catalog = {"engines": [{"engine": 1}, {"engine": engine, "spec_fields_added": [field]}]}
        for says, found in ((engine - 1, 1), (engine, 0)):
            doc = json.dumps(brain_file(spec, f">={says}")).encode()
            self.assertEqual(len(features.catalog_problems("brain", catalog, {"p": doc})), found)

    def test_a_commit_stage_with_a_route_for_nothing_to_commit(self):
        """TakesNothingToDo (CatalogFlowPolicy.NothingToDo.cs at 314d8b4): only on a stage whose own call is the commit. On
        any other stage it is a name the flow gave a result or an outcome, which needs no engine of its own."""
        field, route = "stages.routes.nothing_to_do", ' "routes": {"nothing_to_do": {"end": "completed"}}'
        commit = ' "call": {"type": "git_action", "key": "commit"},'
        self.needs(24, Flow("", S("a", commit + route)), field)
        self.needs(24, Flow("", S("a", commit + ' "result": ["made"],' + route)), field)
        for other in ("", ' "result": ["nothing_to_do", "found"],', commit + ' "result": ["nothing_to_do"],', commit + ' "for_each": "repos",',
                      ' "call": {"type": "git_action", "key": "push"},', ' "call": {"type": "tracker_action", "key": "commit"},',
                      ' "after": [{"type": "git_action", "key": "commit"}],'):
            with self.subTest(other=other):
                self.assertNotIn(field, routes.fields_used(json.loads(Flow("", S("a", other + route)))))
        self.assertNotIn(field, routes.fields_used(json.loads(Flow("", S("a", commit + ' "routes": {"failed": "ask"}')))))

    def test_the_catalog_decides_the_engine_of_nothing_to_do(self):
        def catalog(engine):
            return {"engines": CATALOG["engines"] + [{"engine": engine, "spec_fields_added": ["stages.routes.nothing_to_do"]}]}
        self.assertEqual(routes.catalog_problems(catalog(24)), [])
        self.assertEqual(routes.catalog_problems(catalog(25)),
                         ["tamma's catalog puts stages.routes.nothing_to_do at engine 25, not 24; update tools/routes.py"])

    def test_no_published_version_is_held_to_engine_24_for_a_result_of_that_name(self):
        import features
        import layout
        catalog = {"engines": [{"engine": 1}, {"engine": 24, "spec_fields_added": ["stages.routes.nothing_to_do"]}]}
        brain = {p: d for p, d in layout.work_tree(layout.ROOT).items() if p.startswith("brain/")}
        self.assertIn("brain/docs-drift-scan/1.1.0.json", brain)
        self.assertEqual(features.catalog_problems("brain", catalog, brain), [])

    def everywhere(self, route):
        """Specs with `route` as it is, in an else, and as an ask's choice."""
        for r in (route, '{"goto": "a", "loop": "again", "else": %s}' % route, '{"ask": {"choices": {"x": %s}}}' % route):
            yield Flow(self.LOOPS, S("a", ' "routes": {"failed": %s} ' % r), S("b"))

    def test_an_asks_timeout_and_questions(self):
        for spec in self.everywhere('{"ask": {"timeout": "none", "choices": {"on": {"goto": "b"}}}}'):
            self.needs(8, spec, "stages.routes.ask.timeout")
        for spec in self.everywhere('{"ask": {"questions_from": {"stage": "a", "field": "q"}}}'):
            self.needs(9, spec, "stages.routes.ask.questions_from")

    def test_the_flow_an_end_offers(self):
        for spec in self.everywhere('{"end": "completed", "next_flow": "other"}'):
            self.needs(10, spec, "stages.routes.end.next_flow")

    def test_a_loop_without_max(self):
        for loop in ("{}", '{"max": null}'):
            self.needs(8, Flow(' "loops": {"open": %s} ' % loop, S("a")), "loops without max")
        for loop in ('{"max": 1}', "null"):
            self.assertNotIn("loops without max", routes.fields_used(json.loads(Flow(' "loops": {"l": %s} ' % loop, S("a")))))

    def test_a_flow_per_target(self):
        sub, each = ' "sub_flow": {"workflow_id": "x", "version": "1.0.0"} ', ' "for_each": {"from_stage": "z", "max": 3} '
        self.needs(11, Flow("", S("z"), S("a", sub + "," + each)), "stages.for_each with sub_flow")
        for fields in (sub, each):
            self.assertNotIn("stages.for_each with sub_flow", routes.fields_used(json.loads(Flow("", S("z"), S("a", fields)))))

    BACK = "stages.routes.revise back from a delivery"

    @staticmethod
    def delivery(revise, key="push", more="", field="call", check=""):
        call = '{"type": "git_action", "key": "%s"}' % key
        return Flow(' "loops": {"again": {"max": 2}, "more": {"max": 1}} ',
                    S("edit", ' "allowed_tools": ["edit"] '), S("check", ' "proof_kind": "tests_passed" ' + check), S("review", "", "review_vote"),
                    S("send", ' "%s": %s, "routes": {"revise": %s} ' % (field, call if field == "call" else f"[{call}]", revise) + more), S("z"))

    def test_a_delivery_that_goes_back(self):
        back = '{"goto": "check", "loop": "again"%s}'
        for key in ("push", "open_pull_request", "merge", "merge_pull_request"):
            self.needs(20, self.delivery(back % "", key), self.BACK)
        self.needs(20, self.delivery('{"goto": "z", "loop": "again", "else": {"goto": "check", "loop": "more"}}'), self.BACK)
        self.needs(20, self.delivery(back % "", check=', "when": [{"input": "size", "in": ["l"]}] '), self.BACK)

    def test_what_is_no_delivery_going_back_by_itself(self):
        back = '{"goto": "check", "loop": "again"}'
        for why, spec in (("a person picks it", self.delivery('{"ask": {"choices": {"x": %s}}}' % back)),
                          ("it goes on", self.delivery('{"goto": "z"}')),
                          ("a commit", self.delivery(back, "commit")),
                          ("another call", self.delivery(back, "propose")),
                          ("in after", self.delivery(back, field="after")),
                          ("once per target", self.delivery(back, more=', "for_each": {"from_stage": "edit", "max": 3} ')),
                          ("it never comes to the delivery again", self.delivery(back, check=', "routes": {"pass": {"goto": "z"}} ')),
                          ("only a person sends it on to an earlier stage that does", Flow(
                              ' "loops": {"again": {"max": 2}, "more": {"max": 1}} ', S("first", ' "routes": {"pass": {"goto": "send"}} '),
                              S("ask", ' "choices": {"x": "X", "y": "Y"}, "routes": {"x": {"goto": "first", "loop": "more"}, "y": {"goto": "z"}} ', "gate"),
                              S("send", ' "call": {"type": "git_action", "key": "push"}, "routes": {"revise": {"goto": "ask", "loop": "again"}} '), S("z")))):
            with self.subTest(why):
                self.assertNotIn(self.BACK, routes.fields_used(json.loads(spec)))

    def test_a_spec_it_cannot_read_has_no_such_delivery(self):
        for stage in ({"call": {"type": "git_action", "key": "push"}, "routes": {"revise": {"goto": "a", "loop": "l"}}},
                      {"stage_id": "a", "call": {"type": "git_action", "key": "push"}, "routes": {"revise": {"goto": 1}}}):
            self.assertNotIn(self.BACK, routes.fields_used({"stages": [stage]}))


class AnAskMarkedForTheOrchestratorHasAChoiceItCanPick(Base):
    """An ask with `"answers": "orchestrator"` whose every choice is the person's in every state of the run: the mark
    does nothing (MayPickItself and KeepsGoing, CatalogFlowPolicy.Routes.cs:485-516 at Tam-ma/tamma eaf749c4)."""
    LOOPS = ' "loops": {"capped": {"max": 2}, "spare": {"max": 1}, "open": {}} '
    WHEN = ' "when": [{"input": "size", "in": ["l"]}] '
    PUSH = ' "call": {"type": "git_action", "key": "push"} '
    BECAUSE = ("answers is orchestrator, but every choice of this ask is always the person's; leave answers out, or add "
               "a choice that keeps the run going within its limits")
    BECAUSE_ACCEPTS = BECAUSE.replace("a choice that", "a choice without accepts_open_findings that")

    def marks(self, choices, *more, key="failed", fields="", kind="work", loops=None):
        """The findings of stage a's marked ask, followed by the stages `more`."""
        ask = '{"ask": {"answers": "orchestrator"%s}}' % ("" if choices is None else ', "choices": {%s}' % choices)
        a = S("a", ' "routes": {"%s": %s} ' % (key, ask) + ("," + fields if fields else ""), kind)
        return routes.idle_marks(json.loads(Flow(self.LOOPS if loops is None else loops, a, *more)))

    def idle(self, choices, *more, **kw):
        self.assertEqual(self.marks(choices, *more, **kw), [f"stage 1: routes.{kw.get('key', 'failed')}: {self.BECAUSE}"])

    def works(self, choices, *more, **kw):
        self.assertEqual(self.marks(choices, *more, **kw), [])

    def test_an_ask_whose_every_choice_is_the_persons(self):
        self.idle('"stop": "halt", "give_up": "escalate", "done": "complete", "over": {"end": "completed"}, "abort": "next"', S("b"))

    def test_a_mixed_ask_is_fine(self):
        self.works('"stop": "halt", "redo": "retry"', S("b"))
        self.works('"stop": "halt", "go": "next"', S("b"))
        self.works('"over": {"goto": "a", "loop": "open"}, "go": {"goto": "b"}', S("b"))

    def test_each_choice_alone(self):
        for choice in ('"halt"', '"escalate"', '"complete"', '{"end": "completed"}', '{"retry": {"attempts": 1}}',
                       '{"goto": "b", "reset": ["capped"]}', '{"goto": "a", "loop": "capped", "reset": ["capped"], "else": "next"}',
                       '{"goto": "a", "loop": "open"}', '{"goto": "u"}'):
            with self.subTest(persons=choice):
                self.idle(f'"x": {choice}', S("b"), S("u", UNDO))
        for choice in ('"retry"', '"next"', '"ask"', '{"ask": {"choices": {"y": "halt"}}}', '{"goto": "b"}'):
            with self.subTest(orchestrators=choice):
                self.works(f'"x": {choice}', S("b"), S("u", UNDO))

    def test_abort_is_the_persons_wherever_it_goes(self):
        self.idle('"abort": "next"', S("b"))

    def test_a_loop_with_a_max_may_have_a_round_left(self):
        for other in ("", ', "else": "escalate"', ', "else": "next"'):
            with self.subTest(other=other):
                self.works('"x": {"goto": "a", "loop": "capped"%s}' % other, S("b"))

    def test_a_loop_that_ran_out_takes_its_else(self):
        self.works('"x": {"goto": "u", "loop": "capped", "else": "next"}', S("b"), S("u", UNDO))
        self.idle('"x": {"goto": "u", "loop": "capped", "else": "halt"}', S("b"), S("u", UNDO))
        self.idle('"x": {"goto": "u", "loop": "capped"}', S("b"), S("u", UNDO))

    def test_a_loop_with_max_0_never_has_a_round_left(self):
        zero = ' "loops": {"z": {"max": 0}} '
        self.idle('"x": {"goto": "a", "loop": "z"}', S("b"), loops=zero)
        self.idle('"x": {"goto": "a", "loop": "z", "else": "halt"}', S("b"), loops=zero)
        self.works('"x": {"goto": "a", "loop": "z", "else": "next"}', S("b"), loops=zero)

    def test_an_ask_without_choices_offers_a_retry(self):
        self.works(None)
        self.works(None, fields=' "max_retries": 2 ')

    def test_a_next_or_goto_that_may_run_nothing_more(self):
        self.idle('"go": "next"')
        self.idle('"go": "next"', S("t", ' "finally": true '))
        self.idle('"go": "next"', S("b", self.WHEN))
        self.idle('"go": {"goto": "b"}', S("b", self.WHEN))
        self.works('"go": "next"', S("b", self.WHEN), S("c"))

    def test_a_retry_that_would_change_something_again(self):
        each = ' "for_each": {"from_stage": "z", "max": 3} '
        self.idle(None, fields=self.PUSH)
        self.idle('"x": {"goto": "a", "loop": "capped"}', S("b"), fields=self.PUSH)
        self.idle(None, fields=each + EDITS)
        self.works(None, fields=each)
        self.idle(None, fields=each + ', "sub_flow": {"workflow_id": "x", "version": "1.0.0"} ')  # a flow per target
        self.idle(None, fields=each + EDITS + ', "after": [{"type": "tracker_action", "key": "local_flow.run"}] ')
        self.works('"go": "next"', S("b"), fields=self.PUSH)
        self.works(None, fields=' "sub_flow": {"workflow_id": "x", "version": "1.0.0"} ')  # the run knows whether it repeats

    def test_a_call_that_changes_nothing_may_be_tried_again(self):
        for kind, key in (("project_probe", "git_status"), ("git_action", "propose"),
                          ("tracker_action", "forge.pr.checks.wait"), ("tracker_action", "local_flow.run")):
            with self.subTest(key=key):
                self.works(None, fields=f' "call": {{"type": "{kind}", "key": "{key}"}} ')
        self.works(None, fields=' "call": {"type": "verify_gate", "checks": ["tests"]} ')

    def test_a_retry_of_a_step_with_a_hash_to_match(self):
        self.works(None, fields=' "hash": {"match": "h"} ')  # its approval is in the run

    def test_what_follows_a_persons_no_to_a_gate(self):
        self.idle('"go": "next"', S("b"), key="denied", kind="gate")
        self.works('"go": "next"', S("b"), key="timed_out", kind="gate")
        self.works('"go": "next"', S("b"), key="denied")  # also refused by the client, which is nobody's no

    def test_a_needs_approval_ask(self):
        self.idle('"go": "next"', S("b"), key="needs_approval")

    def test_every_ask_on_a_route_is_looked_at(self):
        ask = '{"ask": {"answers": "orchestrator", "choices": {"x": "halt"}}}'
        for route in (ask, '{"goto": "a", "loop": "capped", "else": %s}' % ask, '{"ask": {"choices": {"more": %s}}}' % ask,
                      '{"ask": {"choices": {"more": {"goto": "a", "loop": "capped", "else": %s}}}}' % ask):
            with self.subTest(route=route):
                spec = json.loads(Flow(self.LOOPS, S("z"), S("a", ' "routes": {"failed": %s} ' % route), S("b")))
                self.assertEqual(routes.idle_marks(spec), ["stage 2: routes.failed: " + self.BECAUSE])
        nested = '"more": {"ask": {"answers": "orchestrator", "choices": {"x": "halt"}}}'
        self.assertEqual(len(self.marks(nested, S("b"))), 1, "the outer ask leads to another ask; the inner one is idle")

    def test_an_ask_that_is_not_marked(self):
        spec = json.loads(Flow("", S("a", ' "routes": {"failed": {"ask": {"choices": {"x": "halt"}}}} ')))
        self.assertEqual(routes.idle_marks(spec), [])

    def test_a_result_is_named_by_its_place(self):
        spec = Flow("", S("a", ' "result": ["good", "secret-marker"], "routes": {"good": "next", "secret-marker": {"ask": {"answers": "orchestrator", "choices": {"x": "halt"}}}} '))
        self.assertEqual(routes.idle_marks(json.loads(spec)), ["stage 1: the route of result 2: " + self.BECAUSE])

    def test_a_sub_flows_endings_are_told_apart(self):
        # The engine's own endings by name (s_childEndings); one the child declares by its place, never its name.
        ask = '{"ask": {"answers": "orchestrator", "choices": {"x": "halt"}}}'
        spec = Flow("", S("a", ' "sub_flow": {"workflow_id": "x", "version": "1.0.0"}, "routes": '
                               '{"escalated": %s, "halted": %s, "secret-marker": %s} ' % (ask, ask, ask)))
        self.assertEqual(routes.idle_marks(json.loads(spec)), [
            "stage 1: routes.escalated: " + self.BECAUSE, "stage 1: routes.halted: " + self.BECAUSE,
            "stage 1: route 3: " + self.BECAUSE])

    def test_only_a_version_for_engine_22_or_later(self):
        # An older cell lets the Orchestrator go round a loop without max (keeps_going), so there the mark works.
        ask = ' "routes": {"failed": {"ask": {"answers": "orchestrator", "choices": {"retry": {"goto": "a", "loop": "open"}, "stop": "halt"}}}} '
        for fields in ("", ', "timeout_seconds": 60', ' ,"when": [{"input": "size", "in": ["l"]}] '):
            spec = Flow(self.LOOPS, S("a", ask + fields), S("b"))
            self.assertTrue(routes.orchestrator_options(json.loads(spec), "a", "failed")["retry"])
            for engine in (">=16", ">=21"):
                with self.subTest(engine=engine, fields=fields):
                    self.assertEqual(routes.findings(brain_file(spec, engine)), [])
            for engine in (">=22", ">=23"):
                with self.subTest(engine=engine, fields=fields):
                    self.assertEqual(routes.findings(brain_file(spec, engine)), ["routes: stage 1: routes.failed: " + self.BECAUSE])

    def test_a_spec_that_cannot_be_read_is_left_to_the_other_rules(self):
        for spec in ("{", "[]", '{"stages": 1}', '{"stages": [1]}', '{"stages": []}', '{}'):
            with self.subTest(spec=spec):
                self.assertEqual(routes.idle_marks(spec), [])

    def test_a_requires_that_is_not_an_object_is_left_to_the_other_rules(self):
        self.assertEqual(routes.findings({"requires": [">=22"], "customProperties": {}}), [])

    def test_check_refuses_it_in_a_new_version_only(self):
        import check
        idle, mixed = '"x": "halt"', '"x": "halt", "go": "next"'
        for fields in ("", self.PUSH):  # with a field of a later engine the other rules are tamma's
            def file(choices):
                ask = ' "routes": {"failed": {"ask": {"answers": "orchestrator", "choices": {%s}}}} ' % choices
                return {"brain/sample/1.0.0.json": json.dumps(brain_file(Flow("", S("a", ask + ("," + fields if fields else "")), S("b")), ">=22")).encode()}
            with self.subTest(fields=fields):
                self.assertEqual(check.route_problems({}, file(idle)),
                                 ["brain/sample/1.0.0.json: routes: stage 1: routes.failed: " + self.BECAUSE])
                self.assertEqual(check.route_problems({}, file(mixed)), [])
                self.assertEqual(check.route_problems(file(idle), file(idle)), [])


class ARefusedOrUnansweredApprovalLeavesNoOutput(Base):
    def test(self):
        for routes_ in (' "denied": "next" ', ' "timed_out": "next" ', ' "denied": {"ask": {"choices": {"skip": "next"}}} ',
                        ' "failed": "next", "denied": {"goto": "b", "loop": "l"} '):
            with self.subTest(routes=routes_):
                self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", LOOPS, S("a"), R("b", routes_, ASKS), S("c", ' "reads_stages": ["b"] ' + EDITS))
                self.refused("stage 2: reads_stages 1 names stage 1, which can be skipped", LOOPS, R("b", routes_, ASKS), S("c", ' "reads_stages": ["b"] ' + EDITS))
                self.accepted(LOOPS, S("a"), R("b", routes_, ASKS), S("c", ' "reads_stages": ["b"] '))


class AnApprovedStepThatAlwaysRanCanBeRead(Base):
    def test(self):
        self.accepted("", S("a"), R("b", ' "failed": "next" ', ASKS), S("c", ' "reads_stages": ["b"] ' + EDITS))


class AnUndoThatChangesSomethingReadsOnlyWhatAlwaysRan(Base):
    def test(self):
        def reads(id):
            return UNDO + f', "reads_stages": ["{id}"]'
        undo = ' "failed": {"goto": "u"} '
        self.accepted("", S("a"), R("b", undo), S("u", reads("b") + EDITS))
        self.accepted("", S("a"), R("b", undo, ASKS), S("u", reads("b") + EDITS))
        self.accepted("", R("a", undo), R("b", undo), S("u", reads("a") + EDITS))
        self.accepted("", R("a", undo), R("b", undo), S("u", reads("b")))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", R("a", undo), R("b", undo), S("u", reads("b") + EDITS))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", S("a"), R("b", undo + ', "denied": {"goto": "u"} ', ASKS), S("u", reads("b") + EDITS))
        self.refused("stage 4: reads_stages 1 names stage 3, which can be skipped", "", R("a", undo), R("b", ' "failed": {"goto": "v"} '), S("u", UNDO), S("v", reads("u") + EDITS))


class AFinallyStageThatChangesSomethingReadsOnlyWhatAlwaysRan(Base):
    def test(self):
        def reads(id):
            return f'"finally": true, "reads_stages": ["{id}"]'
        self.accepted("", S("a"), S("b"), S("t", reads("a") + EDITS))
        self.accepted("", S("a"), S("b"), S("t", reads("b")))
        self.accepted("", S("a"), S("s", ' "finally": true '), S("t", reads("s") + EDITS))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", S("a"), S("b"), S("t", reads("b") + EDITS))
        self.refused("stage 2: reads_stages 1 names stage 1, which can be skipped", "", S("a", ASKS), S("t", reads("a") + EDITS))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", R("a", ' "failed": {"goto": "u"} '), S("u", UNDO), S("t", reads("u") + EDITS))
        self.refused("stage 3: reads_stages 1 names stage 2, which can be skipped", "", S("a"), S("s", ' "finally": true, "human_approval_action": "sample.apply" '), S("t", reads("s") + EDITS))


class AGateFailsOnlyWhereSomethingFallsBackOnFailed(Base):
    def test(self):
        one = ' "choices": {"x": "X"}, "routes": {"x": "complete", "failed": {"goto": "b"} '
        self.refused("stage 2: no route leads to it", "", Gate("g", one + ', "timed_out": "halt"} '), S("b"))
        self.accepted("", Gate("g", one + "}"), S("b"))
        self.accepted(LOOPS, S("a"), Gate("g", ' "choices": {"x": "X", "y": "Y"}, "routes": {"x": "complete", "y": {"goto": "a", "loop": "l"}, "failed": {"goto": "b"}, "timed_out": "halt"} '), S("b"))
        plain = ' "routes": {"pass": "complete", "failed": {"goto": "b"}, "timed_out": "halt" '
        self.accepted("", Gate("g", plain + "}"), S("b"))
        self.refused("stage 2: no route leads to it", "", Gate("g", plain + ', "denied": "halt"} '), S("b"))
        self.accepted("", Gate("g", ' "routes": {"denied": "ask", "timed_out": "halt", "failed": {"goto": "u"}} '), S("u", UNDO))
        self.refused("only_on_fail, but no failed", "", Gate("g", ' "routes": {"denied": "halt", "timed_out": "halt", "failed": {"goto": "u"}} '), S("u", UNDO))


class AnUndoGateHasNoChoicesOfItsOwn(Base):
    def test(self):
        self.accepted("", R("a", ' "failed": {"goto": "u"} '), Gate("u", UNDO))
        self.refused("an only_on_fail gate has no choices", "", R("a", ' "failed": {"goto": "u"} '),
                     Gate("u", UNDO + ', "choices": {"x": "X"}, "routes": {"x": "next"} '))


class Limits(Base):
    def test(self):
        def ids(n, each):
            return ",".join(each(i) for i in range(n))

        def results(n):
            return S("a", '"result": [' + ids(n, lambda i: '"r%d"' % i) + '], "routes": {' + ids(n, lambda i: '"r%d": "next"' % i) + "}")

        def choices(n, label="Yes"):
            return Gate("g", '"choices": {' + ids(n, lambda i: '"c%d": "%s"' % (i, label)) + '}, "routes": {'
                        + ids(n, lambda i: '"c%d": "next"' % i) + "}")

        def loop_set(n, mx=1):
            return '"loops": {' + ids(n, lambda i: '"l%d": {"max": %d}' % (i, mx)) + "}"

        def end_set(n):
            return '"outcomes": {' + ids(n, lambda i: '"o%d": "complete"' % i) + "}"

        def finals(n):
            return ",".join(S(f"t{i}", ' "finally": true ') for i in range(n))

        self.accepted("", results(16))
        self.refused("1 to 16 values", "", results(17))
        self.refused("routes holds at most 16", "", results(17))
        self.accepted("", choices(6, "x" * 40))
        self.refused("1 to 6 choices", "", choices(7))
        self.refused("1 to 40 characters", "", choices(1, "x" * 41))
        self.refused("1 to 6 choices", "", R("a", '"failed": {"ask": {"choices": {' + ids(7, lambda i: '"c%d": "retry"' % i) + "}}}"))
        self.accepted(loop_set(8, 10), S("a"))
        self.refused("at most 8", loop_set(9), S("a"))
        self.refused("max is 1 to 10", loop_set(1, 11), S("a"))
        self.refused("max is 1 to 10", loop_set(1, 0), S("a"))
        self.accepted(end_set(16), S("a"))
        self.refused("at most 16", end_set(17), S("a"))
        self.accepted("", S("a"), finals(2))
        self.refused("at most 2 stages may be finally", "", S("a"), finals(3))


class FinallyStagesOnlyGoOn(Base):
    def test(self):
        self.accepted("", S("a"), R("t", ' "pass": "next", "failed": "next", "needs_approval": "next" ', ' "finally": true '))
        self.refused("only goes to next", "", S("a"), R("t", ' "failed": "escalate" ', ' "finally": true '))
        self.refused("cannot be a gate", "", S("a"), Gate("t", ' "finally": true '))
        self.refused("either finally or only_on_fail", "", S("a"), S("t", ' "finally": true, "only_on_fail": true '))
        self.refused("goto must not name it", "", R("a", ' "failed": {"goto": "t"} '), S("t", ' "finally": true '))


class OnlyAPassAResultOrAPersonCompletesARun(Base):
    def test(self):
        self.accepted("", R("a", ' "failed": "next" '), S("b"))
        self.accepted("", R("a", ' "failed": {"ask": {"choices": {"finish": "complete", "stop": "escalate"}}} '))
        self.refused("may complete the run", "", R("a", ' "failed": "next" '))
        self.refused("may complete the run", "", R("a", ' "blocked": "complete" '))
        self.refused("may complete the run", "", Gate("g", ' "routes": {"timed_out": "complete"} '))
        self.refused("not done", "", R("a", ' "needs_approval": "next" '), S("b"))


class OldFieldsDoNotMixWithRoutes(Base):
    def test(self):
        rt = ' "routes": {"pass": "next"} '
        self.accepted("", S("a", rt + ', "on_fail": {"goto": "u"} '), S("u", UNDO))
        self.refused("either on_fail or routes.failed", "", S("a", ' "on_fail": {"goto": "u"} '), R("b", ' "failed": {"goto": "u"} '), S("u", UNDO))
        self.refused("on_revise_stage cannot be used", "", S("a", rt), S("b", ' "on_revise_stage": "a" '))
        self.refused("max_revise_rounds cannot be used", ' "max_revise_rounds": 3 ', S("a", rt))
        for field in ("on_pass", "on_revise", "on_exhausted", "on_denied", "on_depth_limit"):
            with self.subTest(field=field):
                self.refused(f"{field} cannot be used", "", S("a", f'{rt}, "{field}": "retry"'))


class OnFailGoesAtOnceSoANewVersionMayNotAlsoRetry(Base):
    def test(self):
        on_fail = ' "on_fail": {"goto": "u"}, "max_retries": 1 '
        self.assertEqual(routes.validate(Flow("", S("a", on_fail), S("u", UNDO))), [], "without routes the R1 rules do not apply")
        self.refused("max_retries must be 0", "", S("a", on_fail), S("u", UNDO), S("t", ' "finally": true '))
        self.accepted("", R("a", ' "failed": {"goto": "u"} ', ' "max_retries": 1 '), S("u", UNDO))
        # Left out, max_retries is 2.
        self.refused("max_retries must be 0", "", S("a", ' "on_fail": {"goto": "u"}, "routes": {"pass": "next"} ').replace('"max_retries": 0, ', ""), S("u", UNDO))


class TheExampleInTheReadmeIsValid(Base):
    def test(self):
        # flows/brain/README.md, "Routing (routes, engine 5)", at d00eed47.
        self.assertEqual(routes.validate("""{
          "loops": { "redo": { "max": 2 } },
          "outcomes": { "declined": "escalate" },
          "stages": [
            { "stage_id": "draft", "title": "Draft", "role": "architect", "kind": "work", "result": ["ready", "unclear"],
              "routes": { "ready": "next", "unclear": { "goto": "draft", "loop": "redo", "else": "ask" }, "failed": "ask" } },
            { "stage_id": "confirm", "title": "Confirm", "role": "product_owner", "kind": "gate",
              "choices": { "yes": "Go ahead", "edit": "Change the draft", "stop": "Stop" },
              "routes": { "yes": "next", "edit": { "goto": "draft", "loop": "redo" }, "stop": { "end": "declined" } } },
            { "stage_id": "tidy", "title": "Tidy up", "role": "developer", "kind": "work", "finally": true }
          ]
        }"""), [])


CATALOG = {"engines": [{"engine": 3, "spec_fields_added": ["stages.reads_stages"]},
                       {"engine": 4, "spec_fields_added": ["stages.on_fail", "stages.only_on_fail"]},
                       {"engine": 5, "spec_fields_added": list(routes.R1_FIELDS)}]}


class EveryNewFieldNeedsEngine5(Base):
    def test(self):
        table = routes.engine_fields(CATALOG)
        for top, stage in ((' "loops": {"l": {"max": 1}} ', ""), (' "outcomes": {"x": "complete"} ', ""),
                           ("", ' "routes": {"pass": "next"} '), ("", ' "result": ["x"], "routes": {"x": "next"} '),
                           ("", ' "choices": {"x": "X"} '), ("", ' "finally": true ')):
            with self.subTest(top=top, stage=stage):
                self.assertEqual(routes.required_engine(json.loads(Flow(top, S("a", stage))), table), 5)
        self.assertEqual(routes.required_engine(json.loads(Flow("", S("a", ' "finally": false '))), table), 1)
        self.assertEqual(routes.required_engine(json.loads(Flow("", S("a", ' "reads_stages": ["b"] '), S("b"))), table), 3)


def brain_file(spec, engine=">=5"):
    return {"definitionId": "sample", "requires": {"engine": engine},
            "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": json.loads(spec)}}


class AVersionThatClaimsEngine4IsRefused(Base):
    def test(self):
        spec = Flow("", R("a", ' "pass": "next" '))
        self.assertEqual(routes.findings(brain_file(spec)), [])
        self.assertEqual(routes.findings(brain_file(spec), routes.engine_fields(CATALOG)), [])
        found = routes.findings(brain_file(spec, ">=4"))
        self.assertEqual(found, ["routes: requires.engine is >=4, but its catalog spec uses fields from engine 5"])

    def test_a_spec_written_on_the_init_activity_counts_too(self):
        spec = Flow("", R("a", ' "pass": "nope" '))
        doc = {"definitionId": "sample", "requires": {"engine": ">=5"}, "customProperties": {"tamma:flowVersion": "1.0.0"},
               "root": {"activities": [{"type": routes.INIT_CATALOG_FLOW, "specJson": {"expression": {"type": "Literal", "value": spec}}}]}}
        self.assertTrue(any("not a route word" in f for f in routes.findings(doc)), routes.findings(doc))

    def test_a_version_without_routes_has_no_findings_here(self):
        self.assertEqual(routes.findings(brain_file(Flow("", S("a", ' "on_revise_stage": "x" ')), ">=1")), [])


class TheCatalogDecidesTheEngine(Base):
    def test(self):
        self.assertEqual(routes.catalog_problems(CATALOG), [])
        self.assertEqual(routes.catalog_problems({"engines": [{"engine": 4, "spec_fields_added": ["stages.on_fail"]}]}), [],
                         "a tamma before R1 has nothing to compare")
        moved = {"engines": [{"engine": 6, "spec_fields_added": list(routes.R1_FIELDS)}]}
        self.assertEqual(len(routes.catalog_problems(moved)), len(routes.R1_FIELDS))


class ShapesTammaCannotRead(Base):
    def test(self):
        for top, stage, why in (("", ' "finally": "yes" ', "finally"), ("", ' "choices": {"x": 1} ', "choices"),
                                (' "loops": {"l": {"max": 1, "min": 0}} ', "", "loops"), (' "loops": {"l": {"max": "2"}} ', "", "loops"),
                                ("", ' "max_retries": 1.5 ', "max_retries")):
            with self.subTest(why=why):
                found = problems(top, S("a", stage))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("catalog spec JSON is invalid"), found)
        self.assertEqual(routes.validate('{"loops": {}}'), ["catalog spec JSON is invalid: stages is required"])
        self.assertEqual(routes.validate('{"stages": []}'), ["catalog spec must define at least one stage"])


class CheckRunsItOnNewBrainVersions(Base):
    def test(self):
        import check
        good = json.dumps(brain_file(Flow("", R("a", ' "pass": "next" ')))).encode()
        bad = json.dumps(brain_file(Flow("", R("a", ' "pass": "back" ')))).encode()
        base = {"brain/sample/1.0.0.json": bad}
        self.assertEqual(check.route_problems(base, base), [], "a published version is not checked again")
        self.assertEqual(check.route_problems({}, {"brain/sample/1.0.0.json": good}), [])
        found = check.route_problems({}, {"brain/sample/1.0.0.json": bad})
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: routes: stage 1: routes.pass: not a route word"), found)


class APersonsQuestionHasNoTimeLimit(unittest.TestCase):
    def found(self, stage=None, variables=(), **wait):
        import check
        doc = {"customProperties": {"tamma:catalogSpec": {"stages": [{"kind": "gate", **(stage or {})}]}},
               "root": {"variables": list(variables),
                        "activities": [{"type": "Tamma.BrainCell.WaitForHumanResponseActivity", "id": "Wait", **wait}]}}
        path = "brain/sample/1.0.0.json"
        data = json.dumps(doc).encode()
        self.assertEqual(check.person_timeout_problems({path: data}, {path: data}), [], "a published version stays")
        return check.person_timeout_problems({}, {path: data})

    def test_a_time_limit_is_refused(self):
        literal = {"typeName": "Int32", "expression": {"type": "Literal", "value": 3600}}
        variable = {"expression": {"type": "Variable", "value": {"id": "v", "value": "60"}}}
        for args in ({"stage": {"timeout": "1h"}}, {"stage": {"timeout_seconds": 60}},
                     {"stage": {"kind": "prompt", "human_approval_action": "a", "timeout_seconds": 60}},
                     {"stage": {"routes": {"failed": {"ask": {"choices": {}, "timeout": 30}}}}},
                     {"timeoutSeconds": literal}, {"timeoutSeconds": variable}, {"waitTimeoutSeconds": literal},
                     {"timeoutSeconds": {"expression": {"type": "JavaScript", "value": "3600"}}},
                     {"defaultHumanWaitTimeoutSeconds": literal},
                     {"variables": [{"id": "v", "value": "60"}],
                      "timeoutSeconds": {"expression": {"type": "Variable", "value": {"id": "v"}}}},
                     {"variables": [{"id": "v", "value": "60"}],
                      "timeoutSeconds": {"expression": {"type": "Variable", "value": {"id": "v", "value": "-1"}}}},
                     {"stage": {"routes": {"failed": {"ask": {"choices": {"again": {"ask": {"choices": {}, "timeout": 5}}}}}}}}):
            with self.subTest(args):
                found = self.found(**args)
                self.assertEqual(len(found), 1, found)
                self.assertIn("brain/sample/1.0.0.json: ", found[0])
                self.assertIn("time limit", found[0])

    def test_no_limit_and_other_limits_are_fine(self):
        for args in ({}, {"stage": {"timeout": "none"}}, {"stage": {"timeout_seconds": None}},
                     {"stage": {"kind": "prompt", "timeout_seconds": 60}},
                     {"stage": {"routes": {"failed": {"ask": {"choices": {}, "timeout": "none"}}}}},
                     {"stage": {"routes": {"failed": {"ask": {"choices": {"timeout": {"goto": "report"}}, "timeout": "none"}}}}},
                     {"stage": {"routes": {"timeout": "next"}, "choices": {"timeout": "next"}}},
                     {"timeoutSeconds": {"expression": {"type": "Literal", "value": -1}}},
                     {"timeoutSeconds": {"expression": {"type": "Variable", "value": {"id": "waitTimeoutSeconds"}}}},
                     {"waitTimeoutSeconds": {"typeName": "Int32", "memoryReference": {"id": "v"}}}):
            with self.subTest(args):
                self.assertEqual(self.found(**args), [])


class TheEngineFeatureTooling(Base):
    """tools/features.py (engine-feature activation) with versions that use routes."""

    def setUp(self):
        import check
        import features
        self.cr, self.ft = check, features
        self.reg = json.loads((Path(__file__).resolve().parent.parent / features.REGISTRY).read_text("utf-8"))

    def doc(self, spec, needs=None, engine=">=5"):
        d = brain_file(spec, engine)
        if needs is not None:
            d["customProperties"][self.ft.BRAIN_KEY] = needs
        return json.dumps(d).encode()

    def test_routes_is_a_desktop_feature_no_desktop_has_yet(self):
        f = self.reg["features"]["routes"]
        self.assertNotIn("routes", self.ft.supported(self.reg, "brain"), "Desktop reports result and answers choices from its next release")
        self.assertEqual(f["detect"]["desktop"], [], "Local and shared flows take no routes yet")
        spec = Flow("", S("a", ' "result": ["x"], "routes": {"x": "next"} '))
        reg = json.dumps(self.reg).encode()
        found = self.ft.problems({self.ft.REGISTRY: reg}, {self.ft.REGISTRY: reg, "brain/sample/1.0.0.json": self.doc(spec)}, self.cr.parts)
        self.assertEqual(found, ["brain/sample/1.0.0.json: uses routes (stages.routes) but does not declare it in customProperties.tamma:needsEngine"])
        head = {self.ft.REGISTRY: reg, "brain/sample/1.0.0.json": self.doc(spec, ["routes"])}
        self.assertEqual(self.ft.problems({self.ft.REGISTRY: reg}, head, self.cr.parts), [])
        # Stored, and held for the feature and, under a tamma pin older than engine 5, for tamma's engine too.
        # The pin is set here so the test doesn't depend on engine-features.json's current brain pin.
        old_pin = copy.deepcopy(self.reg)
        old_pin["targets"]["brain"]["engine"] = "4"
        why = self.ft.held("brain", "brain", "sample", "1.0.0", json.loads(head["brain/sample/1.0.0.json"]), old_pin, {})
        self.assertEqual(why, {"waiting_for": ["routes"], "requires": {"engine": ">=5"}})
        new_pin = copy.deepcopy(self.reg)
        new_pin["targets"]["brain"]["engine"] = "12"
        why = self.ft.held("brain", "brain", "sample", "1.0.0", json.loads(head["brain/sample/1.0.0.json"]), new_pin, {})
        self.assertEqual(why, {"waiting_for": ["routes"], "requires": {}})
        # A Desktop pinned at the release that brings routes lets it go; one before that still holds it.
        since = self.reg["features"]["routes"]["desktop"]
        if since:
            at = copy.deepcopy(new_pin)
            at["targets"]["desktop"]["release"] = since
            self.assertIsNone(self.ft.held("brain", "brain", "sample", "1.0.0", json.loads(head["brain/sample/1.0.0.json"]), at, {}))
            self.assertIn("routes", self.ft.held("brain", "brain", "sample", "1.0.0", json.loads(head["brain/sample/1.0.0.json"]), new_pin, {})["waiting_for"])

    def test_reads_stages_on_a_stage_without_a_turn(self):
        """CatalogFlowPolicy.ValidateReadsStages (tamma 5444175a): besides work and review_vote stages, a stage with a
        call, a sub-flow, and a gate that shows a filled text or questions may read earlier stages."""
        only = ("stage 2: reads_stages is only allowed on work and review_vote stages, a stage with call, and a gate that "
                "shows a filled text or questions")
        self.assertIn(only, routes.validate(Flow(LOOPS, S("a"), S("b", ' "reads_stages": ["a"] ', "bookkeeping"))))
        self.assertIn(only, routes.validate(Flow(LOOPS, S("a"), Gate("b", ' "reads_stages": ["a"] '))))
        for fields, kind in ((' "reads_stages": ["a"], "call": {"type": "git_action", "key": "push"} ', "bookkeeping"),
                             (' "reads_stages": ["a"], "sub_flow": {"workflow_id": "x", "version": "1.0.0"} ', "work")):
            with self.subTest(fields=fields):
                self.assertNotIn(only, routes.validate(Flow(LOOPS, S("a"), S("b", fields, kind))))
        for fields in (' "reads_stages": ["a"], "human_approval_question": {"fill": "Go on with {a.n}?"} ',
                       ' "reads_stages": ["a"], "questions_from": {"stage": "a", "field": "q"} '):
            with self.subTest(fields=fields):
                self.assertNotIn(only, routes.validate(Flow(LOOPS, S("a"), Gate("b", fields))))

    def test_a_gate_with_questions_from_may_be_read(self):
        """CatalogFlowPolicy.ValidateReadsStages (tamma 5444175a): `{ IsGate: true, QuestionsFrom: null }` is the gate
        that has no output; one with questions_from keeps the answers."""
        gate = "stage 3: reads_stages 1 names stage 2, which is a gate and has no output"
        asks = ' "reads_stages": ["a"], "questions_from": {"stage": "a", "field": "q"} '
        self.assertNotIn(gate, routes.validate(Flow(LOOPS, S("a"), Gate("ok", asks), S("c", ' "reads_stages": ["ok"] '))))
        self.assertIn(gate, routes.validate(Flow(LOOPS, S("a"), Gate("ok"), S("c", ' "reads_stages": ["ok"] '))))

    def test_the_reads_rules_of_a_version_without_routes_do_not_apply(self):
        # Reading a later stage the run loops back from: fine with routes, refused by #791's rules without them.
        spec = Flow(LOOPS, S("a"), S("b", ' "reads_stages": ["c"] '), R("c", ' "revise": {"goto": "b", "loop": "l"} '))
        self.assertEqual(routes.validate(spec), [])
        self.assertEqual(self.ft.reads_stages_problems(json.loads(spec)), [])
        old = json.loads(spec)
        old["stages"][2].pop("routes")
        old.pop("loops")
        self.assertEqual(len(self.ft.reads_stages_problems(old)), 1)

    def test_a_field_left_null_or_false_needs_no_engine(self):
        catalog = {"engines": [{"engine": 1, "spec_fields_added": []}, *CATALOG["engines"]]}
        for stage, found in ((' "finally": false ', 0), (' "result": null ', 0), (' "reads_stages": null ', 0),
                             (' "finally": true ', 1), (' "routes": {"pass": "next"} ', 1)):
            with self.subTest(stage=stage):
                got = self.ft.catalog_problems("brain", catalog, {"p": self.doc(Flow("", S("a", stage)), engine=">=1")})
                self.assertEqual(len(got), found, got)
                spec = json.loads(Flow("", S("a", stage)))
                self.assertEqual(routes.required_engine(spec, routes.engine_fields(catalog)) > 1, bool(found))


def through_check(doc):
    """What check.py says about a new Brain version `doc` (a dict, or the file's text)."""
    import check
    text = doc.encode() if isinstance(doc, str) else json.dumps(doc).encode()
    return [f.split(": ", 1)[1] for f in check.route_problems({}, {"brain/sample/1.0.0.json": text})]


def string_spec(spec, engine=">=5"):
    """A version whose catalog spec is written as a JSON string, as tamma also takes it."""
    return {"definitionId": "sample", "requires": {"engine": engine},
            "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": spec}}


def literal_spec(value):
    """A version whose spec is written on the InitCatalogFlow activity as a Literal."""
    return {"definitionId": "sample", "requires": {"engine": ">=5"}, "customProperties": {"tamma:flowVersion": "1.0.0"},
            "root": {"activities": [{"type": routes.INIT_CATALOG_FLOW, "specJson": {"expression": {"type": "Literal", "value": value}}}]}}


STAGE_A = '"stage_id":"a","title":"A","role":"developer","kind":"work"'


class ASpecTammaCannotReadIsAFinding(Base):
    """tamma refuses a spec that does not deserialize, with or without routes, before any other rule."""

    def test_the_review_example(self):
        spec = '{"stages":[{' + STAGE_A + ',"routes":{},"max_retries":1.5,"reads_stages":["a"]}]}'
        for doc in (brain_file(spec), string_spec(spec)):
            found = through_check(doc)
            self.assertEqual(len(found), 1, found)
            self.assertTrue(found[0].startswith("routes: catalog spec JSON is invalid"), found)

    def test_bad_loops_choices_and_fields_without_routes(self):
        for spec in ('{"loops":{"l":{"max":1,"min":0}},"stages":[{' + STAGE_A + ',"routes":{"pass":"next"}}]}',
                     '{"stages":[{"stage_id":"a","title":"A","role":"developer","kind":"gate","choices":{"x":1},"routes":{"x":"complete"}}]}',
                     '{"stages":[{' + STAGE_A + ',"max_retries":1.5}]}',
                     '{"stages":[{' + STAGE_A + ',"only_on_fail":"yes"}]}',
                     '{"loops":{}}', "5", "not json"):
            with self.subTest(spec=spec):
                found = through_check(string_spec(spec))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("routes: catalog spec JSON is invalid"), found)

    def test_a_catalog_spec_that_is_neither_an_object_nor_a_string(self):
        for value in (5, True, ["stages"]):
            with self.subTest(value=value):
                self.assertEqual(through_check(string_spec(value)),
                                 ["routes: customProperties.tamma:catalogSpec must be an object or JSON string"])
        self.assertEqual(through_check(string_spec(None)), [], "a null spec is no spec")


class ALiteralSpecIsReadAsTammaReadsIt(Base):
    """BrainFlowValidator.LiteralSpec takes the Literal value's ToString(): an object is checked as its JSON."""

    def test_an_object_value(self):
        spec = {"stages": [{"stage_id": "a", "title": "A", "role": "developer", "kind": "work",
                            "routes": {"failed": "complete"}, "max_retries": 0}]}
        self.assertEqual(through_check(literal_spec(spec)),
                         ["routes: stage 1: routes.failed: only a pass, a result or a person's choice may complete the run"])
        self.assertEqual(through_check(literal_spec(json.dumps(spec))), through_check(literal_spec(spec)))

    def test_other_values(self):
        self.assertEqual(through_check(literal_spec(None)), [])
        self.assertEqual(through_check(literal_spec("  ")), [])
        found = through_check(literal_spec(5))
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("routes: catalog spec JSON is invalid"), found)


class ANullOnFailTargetIsRefused(Base):
    def test(self):
        spec = '{"stages":[{' + STAGE_A + ',"routes":{"pass":"next"},"on_fail":{"goto":null},"max_retries":0}]}'
        self.assertEqual(through_check(string_spec(spec)), ["routes: stage 1: on_fail.goto does not match any stage_id"])
        self.refused("either on_fail or routes.failed", "", R("a", ' "failed": "escalate" ', '"on_fail": {"goto": null}'))
        self.refused("a finally stage cannot have on_fail", "", R("a", ' "pass": "next" '), S("f", ' "finally": true, "on_fail": {"goto": null} '))


class OnFailRefusesOnlyRetriesAboveZero(Base):
    def test(self):
        undo = '{"stage_id":"u","title":"U","role":"developer","kind":"work","only_on_fail":true}'
        for retries, found in (("-1", []), ("0", []),
                               ("1", ["routes: stage 1: on_fail goes to the undo at once, so max_retries must be 0; use routes.failed to retry first"])):
            with self.subTest(max_retries=retries):
                spec = '{"stages":[{' + STAGE_A + ',"routes":{"pass":"next"},"on_fail":{"goto":"u"},"max_retries":' + retries + '},' + undo + ']}'
                self.assertEqual(through_check(string_spec(spec)), found)


class AFieldWrittenTwice(Base):
    """System.Text.Json keeps the last of two fields with one name; tamma's route reader refuses them in a
    route object, an ask, its choices and a retry."""

    def test_refused_in_a_route(self):
        twice = "routes: stage 1: routes.failed: a field is written twice"
        for routes_ in ('{"failed":{"goto":"b","goto":"b"}}', '{"failed":{"ask":{"reason":"x","reason":"y"}}}',
                        '{"failed":{"ask":{"choices":{"x":"retry","x":"escalate"}}}}', '{"failed":{"retry":{"attempts":1,"attempts":1}}}'):
            with self.subTest(routes=routes_):
                spec = ('{"stages":[{' + STAGE_A + ',"routes":' + routes_ + ',"max_retries":0},'
                        '{"stage_id":"b","title":"B","role":"developer","kind":"work"}]}')
                self.assertIn(twice, through_check(string_spec(spec)))

    def test_the_last_one_counts_elsewhere(self):
        for spec in ('{"stages":[{' + STAGE_A + ',"routes":{"pass":"next"},"max_retries":0,"max_retries":0}]}',
                     '{"stages":[{' + STAGE_A + ',"routes":{"pass":"next","pass":"halt"},"max_retries":0}]}',
                     '{"loops":{"l":{"max":1},"l":{"max":2}},"stages":[{' + STAGE_A + ',"routes":{"pass":"next"},"max_retries":0}]}',
                     '{"stages":[{"stage_id":"a","title":"A","role":"developer","kind":"gate","choices":{"x":"X","x":"Y"},"routes":{"x":"complete"},"max_retries":0}]}'):
            with self.subTest(spec=spec):
                self.assertEqual(through_check(string_spec(spec)), [])


class TheRoutesFeatureIsSeenOnlyOnStages(Base):
    """features.py: routes, result and choices count when a catalog spec's stage sets them to a value."""

    def setUp(self):
        import check
        import features
        self.cr, self.ft = check, features
        self.reg = json.dumps(json.loads((Path(__file__).resolve().parent.parent / features.REGISTRY).read_text("utf-8"))).encode()

    def found(self, doc):
        return self.ft.problems({self.ft.REGISTRY: self.reg},
                                {self.ft.REGISTRY: self.reg, "brain/sample/1.0.0.json": json.dumps(doc).encode()}, self.cr.parts)

    def test_null_fields(self):
        spec = {"stages": [{"stage_id": "a", "title": "A", "role": "developer", "kind": "work",
                            "routes": None, "result": None, "choices": None}]}
        self.assertEqual(self.found(string_spec(spec, ">=1")), [])
        self.assertEqual(self.found(string_spec(json.dumps(spec), ">=1")), [])

    def test_a_field_of_that_name_outside_a_stage(self):
        doc = string_spec({"stages": [{"stage_id": "a", "title": "A", "role": "developer", "kind": "work"}]}, ">=1")
        doc["root"] = {"activities": [{"type": "Elsa.SetVariable", "result": {"x": 1}, "choices": {"y": "Y"}, "routes": {"z": 1}}]}
        doc["customProperties"]["tamma:catalogSpec"]["routes"] = {"pass": "next"}
        self.assertEqual(self.found(doc), [])

    def test_a_stage_that_sets_one(self):
        for field in ('"routes": {"pass": "next"}', '"result": ["x"], "routes": {"x": "next"}', '"choices": {"x": "X"}, "routes": {"x": "complete"}'):
            with self.subTest(field=field):
                kind = "gate" if "choices" in field else "work"
                found = self.found(string_spec(Flow("", S("a", field, kind))))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: uses routes (stages."), found)


class FieldsFromLaterEnginesAreLeftToTamma(Base):
    """This port covers engine 5. A spec that also uses a field of engine 6 to 11 is checked by tamma's own
    checker in the product check, so check.py neither refuses nor passes it here, but for the engine it needs."""

    LATER = (' "loops": {"edits": {}} ', ' "inputs": {"size": {"values": ["s", "l"], "from_labels": {"*": "s"}}} ',
             ' "hashes": ["draft"] ')
    STAGE = (' "timeout": "none" ', ' "when": [{"input": "size", "in": ["l"]}] ', ' "output": {"report": {"n": {"count": true}}} ',
             ' "hash": {"lock": "draft"} ', ' "binds": "draft" ', ' "sub_flow": {"workflow_id": "x", "version": "1.0.0"} ',
             ' "for_each": {"from_stage": "a"} ', ' "routes": {"failed": {"ask": {"timeout": "none"}}} ',
             ' "routes": {"failed": {"goto": "a", "loop": "l", "else": {"ask": {"timeout": "none"}}}} ',
             ' "call": {"type": "git_action", "key": "push"} ', ' "after": [{"type": "git_action", "key": "commit"}] ',
             ' "questions_from": {"stage": "a", "field": "q"} ', ' "brief": {"fill": "Fix {input.size}"} ',
             ' "human_approval_question": {"fill": "Fix {a.n}?"} ',
             ' "routes": {"failed": {"ask": {"questions_from": {"stage": "a", "field": "q"}}}} ',
             ' "seats": ["tester", "reviewer"] ', ' "pass": "majority" ',
             ' "routes": {"failed": {"end": "done", "next_flow": "x"}} ',
             ' "routes": {"failed": {"ask": {"choices": {"go": {"end": "done", "next_flow": "x"}}}}} ')

    def test_each_later_field(self):
        for top in self.LATER:
            with self.subTest(top=top):
                self.assertEqual(through_check(string_spec(Flow(top, R("a", ' "pass": "next" ')), ">=10")), [])
                self.assertTrue(routes.later_fields(Flow(top, S("a"))), top)
        for stage in self.STAGE:
            with self.subTest(stage=stage):
                spec = Flow(' "loops": {"l": {"max": 1}} ', S("a", stage), S("b", ' "routes": {"pass": "nope"} '))
                self.assertEqual(through_check(string_spec(spec, ">=10")), [])
                self.assertTrue(routes.later_fields(spec), stage)

    def test_an_ask_the_orchestrator_may_answer_is_checked_here(self):
        # Engine 15 (tamma#826): this module reads `answers`, so it is no later field; timeout and questions_from are.
        spec = Flow("", S("a", ' "routes": {"failed": {"ask": {"answers": "orchestrator", "reason": "stuck"}}} '))
        self.assertEqual(routes.later_fields(spec), [])
        self.assertEqual(through_check(string_spec(spec, ">=15")), [])
        bad = Flow("", S("a", ' "routes": {"needs_approval": {"ask": {"answers": "orchestrator"}}} '))
        self.assertEqual(through_check(string_spec(bad, ">=15")),
                         ["routes: stage 1: routes.needs_approval: only a person approves, so answers must not be orchestrator"])

    def test_a_field_left_null_is_not_used(self):
        spec = Flow(' "inputs": null, "hashes": null ', R("a", ' "pass": "nope" ', '"timeout": null, "when": null'))
        self.assertEqual(routes.later_fields(spec), [])
        self.assertEqual(len(through_check(string_spec(spec))), 1)

    def test_what_tamma_cannot_read(self):
        self.assertEqual(len(through_check(string_spec('{"loops": {"edits": {}}, "stages": ['))), 1, "text that is not JSON")
        spec = '{"loops": {"edits": {}}, "stages": [{' + STAGE_A + ', "max_retries": 1.5}]}'
        self.assertEqual(through_check(string_spec(spec)), [], "a wrong type next to a later field: tamma's checker says so")


class EngineEightNeedsDesktopFeatures(TheRoutesFeatureIsSeenOnlyOnStages):
    """A Brain version whose steps report values, lock a hash or wait without a deadline needs a Desktop that
    sends `report` and `hashes` and shows an open wait. No Desktop release has them yet."""

    def test(self):
        whole = json.loads(self.reg)
        reg, pinned = whole["features"], whole["targets"]["desktop"]["release"]
        for feature, stage, kind in (("step-report", '"result": ["x"], "routes": {"x": "next"}, "output": {"report": {"v": {"enum": ["x"]}}, "result_from": "v"}', "work"),
                                     ("hash-lock", '"routes": {"pass": "next"}, "hash": {"lock": "h"}', "work"),
                                     ("hash-lock", '"choices": {"x": "X"}, "routes": {"x": "complete"}, "binds": "h"', "gate"),
                                     ("open-wait", '"choices": {"x": "X"}, "routes": {"x": "complete"}, "timeout": "none"', "gate")):
            with self.subTest(feature=feature, kind=kind):
                since = reg[feature]["desktop"]
                self.assertTrue(since is None or semver(since) > semver(pinned), "the pinned Desktop must not have %s yet" % feature)
                self.assertEqual(reg[feature]["detect"]["desktop"], [])
                doc = string_spec(Flow("", S("a", stage, kind)), ">=8")
                doc["customProperties"]["tamma:needsEngine"] = ["routes"]
                found = self.found(doc)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: uses %s (stages." % feature), found)
                doc["customProperties"]["tamma:needsEngine"] = ["routes", feature]
                self.assertEqual(self.found(doc), [])
        doc = string_spec(Flow("", S("a", '"routes": {"pass": "next"}, "timeout": null, "output": null')), ">=5")
        doc["customProperties"]["tamma:needsEngine"] = ["routes"]
        self.assertEqual(self.found(doc), [])


class ReportAndHashWaitForDesktop1086(unittest.TestCase):
    """step-report and hash-lock both come with tamma-desktop #1086, which no release has yet (planned for 0.1.71): on
    Desktop main at d7b76f946 nothing fills a receipt's `hashes`, and nothing reads the values a step's `output` declares
    from its reply (the app fills `report` itself only for review progress and a no-remote push). So the table names
    no release for them, and a version that needs either stays held whatever Desktop is pinned. When #1086 ships, set
    the release and take this test out."""

    def test(self):
        reg = json.loads((Path(__file__).resolve().parent.parent / "engine-features.json").read_text("utf-8"))["features"]
        for feature in ("step-report", "hash-lock"):
            with self.subTest(feature=feature):
                self.assertIsNone(reg[feature]["desktop"])


class EngineNineNeedsDesktopFeatures(TheRoutesFeatureIsSeenOnlyOnStages):
    """A Brain version with a call, a text the client fills or questions the client keeps needs a Desktop that
    declares `calls_and_fill`. Desktop 0.1.70 (343b46f) does: client/src/fill.rs, client/tests/calls_and_fill.rs."""

    def test(self):
        reg = json.loads(self.reg)["features"]
        self.assertEqual(reg["calls-and-fill"]["desktop"], "0.1.70")
        self.assertEqual(reg["calls-and-fill"]["detect"]["desktop"], [])
        for stage, kind in (('"routes": {"pass": "next"}, "call": {"type": "git_action", "key": "push"}', "bookkeeping"),
                            ('"routes": {"pass": "next"}, "after": [{"type": "git_action", "key": "commit"}]', "work"),
                            ('"routes": {"pass": "next"}, "brief": {"fill": "Fix {input.size}"}', "work"),
                            ('"routes": {"pass": "next"}, "human_approval_question": {"fill": "Go?"}', "gate"),
                            ('"routes": {"pass": "next"}, "questions_from": {"stage": "a", "field": "q"}', "gate")):
            with self.subTest(stage=stage):
                doc = string_spec(Flow("", S("a", stage, kind)), ">=9")
                doc["customProperties"]["tamma:needsEngine"] = ["routes"]
                found = self.found(doc)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: uses calls-and-fill (stages."), found)
                doc["customProperties"]["tamma:needsEngine"] = ["routes", "calls-and-fill"]
                self.assertEqual(self.found(doc), [])
        doc = string_spec(Flow("", S("a", '"routes": {"pass": "next"}, "brief": "Fix it", "call": null')), ">=5")
        doc["customProperties"]["tamma:needsEngine"] = ["routes"]
        self.assertEqual(self.found(doc), [], "a plain brief and a call left null are not engine 9")


class EnginesTenAndElevenNeedDesktopFeatures(TheRoutesFeatureIsSeenOnlyOnStages):
    """A review by several seats needs a Desktop that declares `seats`; a child flow per target needs one that
    declares `for_each_flows`. Desktop 0.1.70 (343b46f) declares `seats` (client/src/protocol.rs:548), not
    `for_each_flows` (protocol.rs:572-584). `next_flow` needs no capability."""

    def test(self):
        reg = json.loads(self.reg)["features"]
        for feature, stage, kind in (("seats", '"routes": {"pass": "next"}, "seats": ["tester", "reviewer"], "pass": "all"', "review_vote"),
                                     ("for-each-flows", '"routes": {"completed": "next"}, "for_each": {"from_stage": "a", "max": 2}, '
                                                        '"sub_flow": {"workflow_id": "x", "version": "1.0.0"}', "work")):
            with self.subTest(feature=feature):
                self.assertEqual(reg[feature]["desktop"], {"seats": "0.1.70", "for-each-flows": None}[feature])
                self.assertEqual(reg[feature]["detect"]["desktop"], [])
                doc = string_spec(Flow("", S("a", '"routes": {"pass": "next"}'), S("b", stage, kind)), ">=10")
                doc["customProperties"]["tamma:needsEngine"] = ["routes", "for-each-target", "subflow-call"]
                found = self.found(doc)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: uses %s (stages." % feature), found)
                doc["customProperties"]["tamma:needsEngine"] += [feature]
                self.assertEqual(self.found(doc), [])
        doc = string_spec(Flow("", S("a", '"routes": {"pass": "next"}, "for_each": {"from_stage": "a"}')), ">=7")
        doc["customProperties"]["tamma:needsEngine"] = ["routes", "for-each-target"]
        self.assertEqual(self.found(doc), [], "a step of its own per target is not engine 11")


class EngineFifteenNeedsADesktopFeature(TheRoutesFeatureIsSeenOnlyOnStages):
    """An ask the Orchestrator may answer (tamma#826) needs a Desktop that reads `options[].orchestrator`.
    Desktop 0.1.70 (343b46f) does: client/src/protocol.rs:2384-2391, driver.rs:1135-1150. The field sits under a route
    key, so features.py finds it through routes.py."""

    def test(self):
        reg = json.loads(self.reg)["features"]
        self.assertEqual(reg["orchestrator-asks"]["desktop"], "0.1.70")
        self.assertEqual(reg["orchestrator-asks"]["detect"], {"brain": [], "desktop": []})
        for routes_ in (' "failed": {"ask": {"answers": "orchestrator"}} ',
                        ' "failed": {"goto": "a", "loop": "l", "else": {"ask": {"answers": "orchestrator"}}} ',
                        ' "failed": {"ask": {"choices": {"x": {"ask": {"answers": "orchestrator"}}}}} '):
            with self.subTest(routes=routes_):
                doc = string_spec(Flow(' "loops": {"l": {"max": 1}} ', S("a", f' "routes": {{{routes_}}} ')), ">=15")
                doc["customProperties"]["tamma:needsEngine"] = ["routes"]
                found = self.found(doc)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("brain/sample/1.0.0.json: uses orchestrator-asks (stages.routes.ask.answers)"), found)
                doc["customProperties"]["tamma:needsEngine"] += ["orchestrator-asks"]
                self.assertEqual(self.found(doc), [])
        doc = string_spec(Flow("", S("a", ' "routes": {"failed": {"ask": {"reason": "stuck"}}} ')), ">=5")
        doc["customProperties"]["tamma:needsEngine"] = ["routes"]
        self.assertEqual(self.found(doc), [], "an ask only a person answers")

    def test_a_spec_whose_stages_are_not_a_list(self):
        self.assertIsInstance(self.found(string_spec('{"stages": 1}', ">=5")), list)


if __name__ == "__main__":
    unittest.main()


class OfferedFlowsAreFoundOnEveryRoute(unittest.TestCase):
    """check.py's dry run lets requires.flows list a flow an end only offers, which no run starts."""
    def test(self):
        spec = {"stages": [
            {"stage_id": "a", "routes": {"pass": {"end": "done", "next_flow": "one"}}},
            {"stage_id": "b", "routes": {"failed": {"goto": "a", "loop": "l", "else": {"end": "done", "next_flow": "two"}}}},
            {"stage_id": "c", "routes": {"blocked": {"ask": {"choices": {"go": {"end": "done", "next_flow": "three"}}}}}},
            {"stage_id": "d", "routes": {"pass": "next"}},
        ]}
        self.assertEqual(routes.offered_flows(spec), {"one", "two", "three"})
        self.assertEqual(routes.offered_flows({}), set())


class NoValueOfADefinitionIsPrinted(Base):
    """CI logs are public: a message names a stage by its place and a field by its name, never a value it holds."""
    M = "secret-marker"

    def test(self):
        m = self.M
        top = f'"loops": {{"l": {{"max": 2}}}}, "outcomes": {{"{m}": "complete"}}'
        specs = [
            Flow("", S(m, f' "role": "{m}", "kind": "{m}", "proof_kind": "{m}", "recommended_tier": "{m}", "on_revise_stage": "{m}" '), S(m)),
            Flow(top, S(m, f' "result": ["{m}", "failed", "x"], "routes": {{"x": {{"goto": "{m}", "loop": "{m}"}}, "{m}-2": "next", '
                            f'"failed": {{"end": "{m}x"}}}}, "reads_stages": ["{m}", "{m}", "{m}!", "b"], "allowed_tools": ["edit"] '),
                 S("b", f' "reads_stages": ["{m}"], "kind": "gate" '), S("c", f' "reads_stages": ["b"], "finally": true ')),
            Flow("", Gate(m, f' "choices": {{"{m}": "Go", "y": "Y"}}, "routes": {{"{m}": "next"}} '), S("a")),
            Flow("", R("a", f' "failed": "{m}", "pass": {{"goto": "a", "{m}": 1}} '), S("u", f' "only_on_fail": true, "reads_stages": ["a"] ')),
        ]
        for spec in specs:
            with self.subTest(spec=spec):
                found = routes.validate(spec) + through_check(brain_file(spec)) + through_check(string_spec(spec))
                self.assertTrue(found)
                self.assertFalse([f for f in found if m in f], found)


class ASpecRoutedOnlyByNewerFieldsKeepsTheReadsRules(Base):
    """A call, a when, inputs or a fill make a version a routed one (UsesRoutes, CatalogFlowPolicy.cs:290-294 at
    b36f4da7) with no route of its own. findings() then runs reach_problems, which keeps ValidateReadsStages' rules
    and ValidateReplacedFields (CatalogFlowPolicy.Routes.cs:553-561); tamma refuses each of these."""
    CALL = ' "call": {"type": "verify_gate", "checks": ["tests"]} '

    def found(self, top, *stages):
        return routes.findings(brain_file(Flow(top, *stages), ">=15"))

    def test_the_reads_rules(self):
        reads = lambda *ids: ' "reads_stages": ' + json.dumps(list(ids)) + "," + self.CALL
        many = [S(f"s{n}") for n in range(9)]
        for why, stages in (
                ("stage 1: reads_stages 1 names stage 2, which always runs later", (S("a", reads("b")), S("b"))),
                ("stage 2: reads_stages 1 names stage 1, which is a gate and has no output", (Gate("g"), S("b", reads("g")))),
                ("stage 1: reads_stages 1 does not match any stage_id", (S("a", reads("zz")),)),
                ("stage 1: reads_stages must not name the stage itself", (S("a", reads("a")),)),
                ("stage 2: reads_stages 2 repeats an earlier one", (S("a"), S("b", reads("a", "a")))),
                ("stage 10: reads_stages names more than 8 stages", (*many, S("b", reads(*[f"s{n}" for n in range(9)]))))):
            with self.subTest(why):
                self.assertIn("routes: " + why, self.found("", *stages))
        self.assertEqual(self.found("", S("a"), S("b", reads("a"))), [])

    def test_the_replaced_fields(self):
        self.assertIn("routes: stage 1: on_revise_stage cannot be used with routes",
                      self.found("", S("a", self.CALL + ', "on_revise_stage": "a"')))
        self.assertIn("routes: max_revise_rounds cannot be used with routes; name a loop instead",
                      self.found(' "max_revise_rounds": 2 ', S("a", self.CALL)))

    def test_malformed_sources_do_not_crash(self):
        for qf in ('{"stage": {"x": 1}, "field": "q"}', '{"stage": ["a"], "field": "q"}'):
            with self.subTest(qf):
                self.assertIsInstance(self.found("", S("a"), Gate("g", f' "questions_from": {qf} ')), list)
        child = S("c", ' "sub_flow": {"workflow_id": "child", "version": "1.0.0", "reads_stages": [["a"]]} ' + "," + self.CALL)
        self.assertEqual(self.found("", S("a"), child), ["routes: catalog spec JSON is invalid: stages.sub_flow.reads_stages"])

    def test_stages_that_are_not_a_list_are_refused(self):
        for stages in ("true", "1", '"x"', "{}"):
            with self.subTest(stages):
                spec = '{"loops": {"p": {}}, "stages": ' + stages + "}"
                self.assertEqual(routes.later_fields(spec), [])
                found = routes.findings({"definitionId": "x", "requires": {"engine": ">=15"},
                                         "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": spec}})
                self.assertEqual(found, ["routes: catalog spec JSON is invalid: stages"])

    def test_a_call_of_the_wrong_shape_is_refused(self):
        # CatalogCall's type and key are strings (CatalogCalls.cs): anything else does not deserialize.
        for call in ('{"type": {"x": 1}, "key": "push"}', '{"type": "git_action", "key": ["push"]}', '"push"', "[]"):
            for field in ("call", "after"):
                with self.subTest(call=call, field=field):
                    value = f"[{call}]" if field == "after" else call
                    found = self.found("", S("a"), S("b", f' "{field}": {value} '))
                    self.assertEqual(found, [f"routes: catalog spec JSON is invalid: stages.{field}"])

    def test_a_route_nested_past_the_json_depth_is_refused(self):
        # JsonSerializer's default MaxDepth is 64 (CatalogFlowPolicy.cs:516 deserializes with default options).
        # 30 rounds nest 90 levels: past MaxDepth, and well inside the C recursion limit of Python on Windows, which the
        # test's own json.loads in S() runs into at a few thousand levels.
        route = '"next"'
        for _ in range(30):
            route = '{"ask": {"choices": {"a": ' + route + "}}}"
        deep = Flow("", S("a", f' "routes": {{"pass": {route}}} '))
        self.assertTrue(routes.validate(deep)[0].startswith("catalog spec JSON is invalid"))
        found = routes.findings({"definitionId": "x", "requires": {"engine": ">=15"},
                                 "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": deep}})
        self.assertTrue(found and found[0].startswith("routes: catalog spec JSON is invalid"), found)
        self.assertEqual(routes.later_fields(deep), [])

    def test_a_spec_nested_past_pythons_recursion_limit_gives_a_problem(self):
        # Built as a dict, not decoded, so it reaches routes.py however low the platform's recursion limit is.
        route = "next"
        for _ in range(3 * sys.getrecursionlimit()):
            route = {"ask": {"choices": {"a": route}}}
        spec = {"stages": [{"stage_id": "a", "title": "a", "role": "developer", "kind": "work", "routes": {"pass": route}}]}
        found = routes.findings({"definitionId": "x", "requires": {"engine": ">=15"},
                                 "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": spec}})
        self.assertEqual(found, ["routes: catalog spec JSON is invalid: depth"])
        self.assertEqual(routes.later_fields(spec), [])
        self.assertEqual(routes.reach_problems(spec), ["catalog spec JSON is invalid: depth"])

    def test_a_spec_too_deep_for_the_json_parser_is_refused_not_a_crash(self):
        # Built as text, never parsed by the test: routes' own loads may raise RecursionError (Windows) or parse it
        # and find it too deep (elsewhere); either way it is refused.
        deep = '{"stages": [' + '{"a": ' * 5000 + "1" + "}" * 5000 + "]}"
        self.assertTrue(routes.validate(deep)[0].startswith("catalog spec JSON is invalid"))
        found = routes.findings({"definitionId": "x", "requires": {"engine": ">=15"},
                                 "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": deep}})
        self.assertTrue(found and found[0].startswith("routes: catalog spec JSON is invalid"), found)
        self.assertEqual(routes.later_fields(deep), [])


class LoopsAndFills(Base):
    def test_a_loop_may_leave_out_max(self):
        # CatalogLoop (CatalogRoutes.cs:41-47): Max is int?, so {} is a loop with no limit.
        back = R("b", ' "pass": "next", "revise": {"ask": {"choices": {"again": {"goto": "a", "loop": "p"}}}} ')
        limit = f"loops: max is 1 to {routes.MAX_LOOP_COUNT}"
        self.assertNotIn(limit, problems(' "loops": {"p": {}} ', R("a", ' "pass": "next" '), back))
        self.assertIn(limit, problems(' "loops": {"p": {"max": 0}} ', R("a", ' "pass": "next" '), back))

    def test_a_malformed_template_needs_nothing(self):
        # CatalogPlaceholders.Read (CatalogFill.cs:92-102) returns no placeholders for a template it cannot read.
        for text in ("Use {b.items} and {oops", "Use {b.items} and {nodot}", "Use {b.items} and {c.Bad Field}"):
            with self.subTest(text):
                self.assertEqual(routes._needed_by({"brief": {"fill": text}}), set())
        self.assertEqual(routes._needed_by({"brief": {"fill": "Use {b.items} and {input.goal}"}}), {"b"})

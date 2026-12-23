import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import approvals as a  # noqa: E402
import check  # noqa: E402

# A made-up slice of Desktop's action matrix: id -> (level, group).
MATRIX = a.Matrix({
    "forge.pr.create": (65, "source-control-write"),
    "forge.pr.merge.default": (95, "source-control-write"),
    "deploy.dev": (70, "deploy-control"),
    "deploy.staging": (85, "deploy-control"),
    "forge.pr.merge.non_default": (80, "source-control-write"),
    "deploy.production": (101, "deploy-control"),
    "message.send.team": (85, "external-comms"),
    "cloud.read.production": (60, "code-read"),
    "doc.accept.plan": (45, "review-and-acceptance"),
    "orc.answer.scope": (90, "planning-and-analysis"),
    "checks.weaken": (95, "code-write"),
    "git.release.publish": (90, "deploy-control"),
    "web.fetch": (30, "code-read"),
})
MATRIX.aliases = {"release.publish": "git.release.publish"}
MATRIX["release.publish"] = MATRIX["git.release.publish"]


def ai(sid, tools=(), ask=None, title="Do the work", brief=None):
    s = {"stage_id": sid, "title": title, "role": "developer", "kind": "work", "allowed_tools": list(tools)}
    if brief:
        s["brief"] = brief
    if ask:
        s["human_approval_action"] = ask
    return s


def gate(sid, key):
    return {"stage_id": sid, "title": "Approve", "role": "orchestrator", "kind": "gate", "human_approval_action": key}


def bk(sid, key, ask=None):
    s = {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "action_key": key}
    if ask:
        s["human_approval_action"] = ask
    return s


def call(sid, kind, key, ask=None):
    s = {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "call": {"type": kind, "key": key}}
    if ask:
        s["human_approval_action"] = ask
    return s


def flow(*stages, fid="made-up", version="1.0.0"):
    return {"definitionId": fid, "customProperties": {"tamma:flowVersion": version,
                                                      "tamma:catalogSpec": {"workflow_id": fid, "stages": list(stages)}}}


def brain(*stages):
    return a.brain_findings(flow(*stages), MATRIX)


class Rules(unittest.TestCase):
    def test_a_gate_needs_a_later_step_that_does_what_it_approves(self):
        fail, _ = brain(ai("build"), gate("merge_gate", "forge.pr.merge.default"))
        self.assertEqual(fail, ["merge_gate: approves forge.pr.merge.default, and no later step does it"])
        self.assertEqual(brain(gate("merge_gate", "forge.pr.merge.default"), bk("merge", "forge.pr.merge.default")), ([], []))

    def test_an_ai_step_with_the_tool_does_what_a_gate_approved(self):
        self.assertEqual(brain(gate("ok", "deploy.production"), ai("deploy", ["read", "deploy_production"])), ([], []))

    def test_a_step_before_the_gate_does_not_count(self):
        fail, _ = brain(bk("merge", "forge.pr.merge.default"), gate("merge_gate", "forge.pr.merge.default"))
        self.assertIn("merge_gate: approves forge.pr.merge.default, and no later step does it", fail)
        self.assertIn("merge: does forge.pr.merge.default before a later step asks to approve it", fail)

    def test_a_decision_gate_needs_no_step_after_it(self):
        self.assertEqual(brain(ai("plan"), gate("accept", "doc.accept.plan")), ([], []))
        self.assertEqual(brain(ai("assess"), gate("scope", "orc.answer.scope"), bk("record", "forge.pr.create")), ([], []))

    def test_a_gate_on_a_key_desktop_does_not_know_fails(self):
        fail, warn = brain(gate("go", "made.up.key"), bk("merge", "forge.pr.merge.default"))
        self.assertIn("go: made.up.key is not an action in Desktop's action matrix", fail)
        self.assertEqual(warn, [])

    def test_an_unknown_key_on_a_step_fails(self):
        self.assertEqual(brain(ai("wire", ask="made.up.key")),
                         (["wire: made.up.key is not an action in Desktop's action matrix"], []))
        self.assertEqual(brain(bk("book", "made.up.key"))[0], ["book: made.up.key is not an action in Desktop's action matrix"])
        self.assertEqual(brain(bk("book", "made.up.key", ask="made.up.key"))[0],
                         ["book: made.up.key is not an action in Desktop's action matrix"])

    def test_an_ai_step_that_asks_for_an_action_has_the_tool_for_it(self):
        self.assertEqual(brain(ai("restore", ["read"], ask="deploy.dev")),
                         (["restore: asks to approve deploy.dev, but none of its tools does it"], []))
        self.assertEqual(brain(ai("restore", ["read", "deploy_dev"], ask="deploy.dev")), ([], []))
        # A tool of the same kind but another action does not do it.
        self.assertEqual(brain(ai("ship", ["deploy_dev"], ask="deploy.staging"))[0],
                         ["ship: asks to approve deploy.staging, but none of its tools does it"])

    def test_a_decision_needs_no_tool_and_a_file_edit_does_a_code_write_action(self):
        self.assertEqual(brain(ai("plan", ["read"], ask="doc.accept.plan")), ([], []))
        self.assertEqual(brain(ai("prune", ["read", "write"], ask="checks.weaken")), ([], []))
        self.assertEqual(brain(ai("prune", ["read"], ask="checks.weaken"))[0],
                         ["prune: asks to approve checks.weaken, but none of its tools does it"])

    def test_an_alias_is_the_action_it_names(self):
        self.assertEqual(brain(gate("ok", "release.publish"), bk("publish", "git.release.publish")), ([], []))
        self.assertEqual(brain(bk("publish", "release.publish", ask="git.release.publish")), ([], []))
        fail, _ = brain(bk("publish", "git.release.publish"), bk("later", "forge.pr.create", ask="release.publish"))
        self.assertEqual(fail, ["publish: does git.release.publish before a later step asks to approve it"])

    def test_an_ai_step_that_acts_needs_an_approval(self):
        fail, _ = brain(ai("deploy", ["read", "deploy_dev"]))
        self.assertEqual(fail, ["deploy: an AI turn does deploy.dev with no approval for it"])
        self.assertEqual(brain(ai("deploy", ["read", "deploy_dev"], ask="deploy.dev")), ([], []))

    def test_a_read_is_not_an_act(self):
        self.assertEqual(brain(ai("look", ["read", "cloud_read_production", "unknown_tool"])), ([], []))

    def test_an_earlier_gate_only_approves_its_own_action(self):
        fail, _ = brain(gate("ok", "deploy.production"), ai("deploy", ["deploy_production", "message_send_team"]))
        self.assertEqual(fail, ["deploy: an AI turn does message.send.team with no approval for it"])

    def test_an_ai_step_does_not_say_it_publishes_without_doing_it_properly(self):
        fail, _ = brain(ai("notes", ["read", "write"], title="Publish the notes"))
        self.assertEqual(fail, ["notes: an AI turn's title or brief starts with \"publish\"; that is a bookkeeping step with "
                                "its action key, or an approved step"])
        self.assertEqual(len(brain(ai("pr", ["forge_read"], title="Prepare", brief="Opens the pull request."))[0]), 1)
        self.assertEqual(brain(ai("notes", ["read", "write"], title="Write the notes", brief="Openly list what changed.")), ([], []))
        self.assertEqual(brain(bk("post", "message.send.team", ask="message.send.team")), ([], []))

    def test_an_approval_covers_only_its_own_kind_of_action(self):
        fail, _ = brain(ai("deploy", ["deploy_production"], ask="doc.accept.plan"))
        self.assertEqual(fail, ["deploy: an AI turn does deploy.production with no approval for it"])
        self.assertEqual(brain(ai("deploy", ["deploy_dev", "deploy_staging"], ask="deploy.staging")), ([], []))
        fail, _ = brain(ai("deploy", ["deploy_dev", "deploy_staging"], ask="deploy.dev"))
        self.assertEqual(fail, ["deploy: an AI turn does deploy.staging with no approval for it"])

    def test_a_bookkeeping_step_desktop_would_not_run_unasked_has_an_approval(self):
        fail, _ = brain(bk("send", "message.send.team"))
        self.assertEqual(fail, ["send: does message.send.team, which Desktop's matrix keeps from running unasked, with no approval for it"])
        self.assertEqual(brain(bk("pr", "forge.pr.create")), ([], []))
        self.assertEqual(len(brain(bk("ship", "deploy.dev"))[0]), 1)  # deploy control, below the dial too
        self.assertEqual(brain(gate("ok", "deploy.dev"), bk("ship", "deploy.dev")), ([], []))

    def test_a_tool_with_an_underscore_in_its_action_is_found(self):
        fail, _ = brain(ai("merge", ["forge_pr_merge_non_default"]), gate("g", "forge.pr.merge.non_default"),
                        bk("m", "forge.pr.merge.non_default"))
        self.assertIn("merge: does forge.pr.merge.non_default before a later step asks to approve it", fail)

    def test_a_spec_that_cannot_be_read_fails(self):
        self.assertEqual(a.brain_findings({"customProperties": {"tamma:catalogSpec": "{"}}, MATRIX)[0], ["its catalog spec is not JSON"])
        self.assertEqual(a.brain_findings({"customProperties": {"tamma:catalogSpec": {"stages": "x"}}}, MATRIX)[0],
                         ["its catalog spec has no list of stages"])

    def test_an_approval_after_the_act_fails(self):
        fail, _ = brain(bk("send", "message.send.team"), ai("later", ["message_send_team"], ask="message.send.team"))
        self.assertEqual(fail, ["send: does message.send.team before a later step asks to approve it"])

    def test_a_step_that_asks_twice_for_one_action_is_fine(self):
        self.assertEqual(brain(bk("rotate", "deploy.dev", ask="deploy.dev"), ai("verify"), bk("retire", "deploy.dev", ask="deploy.dev")), ([], []))

    def test_a_flow_without_a_catalog_spec_has_its_own_code(self):
        self.assertEqual(a.brain_findings({"definitionId": "x", "customProperties": {}}, MATRIX), ([], []))

    def test_a_lite_ai_turn_does_not_say_it_merges(self):
        doc = {"workflows": [{"workflow_id": "w", "stages": [
            {"stage_id": "work", "kind": "work", "title": "Merge the branch", "exact_calls": [{"type": "provider_turn"}]},
            {"stage_id": "ship", "kind": "deliver", "title": "Merge the branch", "exact_calls": [{"type": "provider_turn"}]},
            {"stage_id": "plan", "kind": "work", "title": "Plan the merge", "exact_calls": [{"type": "provider_turn"}]}]}]}
        fail, _ = a.findings("lite", doc, MATRIX)
        self.assertEqual(len(fail), 1)
        self.assertTrue(fail[0].startswith("w/work: "))

    def test_findings_name_no_brief(self):
        secret = "SECRET-BRIEF-TEXT"
        fail, warn = brain(ai("x", ["deploy_dev"], title="Deploy " + secret, brief=secret), gate("g", "made.up.key"),
                           gate("Some " + secret, "Any " + secret), ai("y", ask="ask " + secret))
        self.assertTrue(fail)
        self.assertNotIn("SECRET", json.dumps([fail, warn]))


class Calls(unittest.TestCase):
    def test_a_git_action_call_does_its_action(self):
        self.assertEqual(a.called(call("pr", "git_action", "open_pull_request"), MATRIX), {"forge.pr.create"})
        self.assertEqual(a.called(call("c", "git_action", "git-commit-push.push"), MATRIX), {"git.push"})

    def test_a_call_that_acts_on_nothing_does_nothing(self):
        self.assertEqual(a.called(call("v", "verify_gate", "tests"), MATRIX), set())
        self.assertEqual(a.called(call("s", "git_action", "stage"), MATRIX), set())
        self.assertEqual(a.called(ai("x"), MATRIX), set())
        self.assertEqual(a.called({"stage_id": "b", "kind": "bookkeeping", "call": "merge"}, MATRIX), set())

    def test_a_tracker_action_call_does_its_key(self):
        self.assertEqual(a.called(call("t", "tracker_action", "message.send.team"), MATRIX), {"message.send.team"})

    def test_a_gate_is_kept_by_a_later_call(self):
        fail, _ = brain(ai("build"), gate("merge_gate", "forge.pr.merge.default"), call("merge", "git_action", "merge"))
        self.assertEqual(fail, [])

    def test_a_call_needs_the_approval_its_action_needs(self):
        fail, _ = brain(ai("build"), call("merge", "git_action", "merge"))
        self.assertEqual(fail, ["merge: does forge.pr.merge.default, which Desktop's matrix keeps from running unasked, "
                                "with no approval for it"])
        self.assertEqual(brain(ai("build"), call("merge", "git_action", "merge", ask="forge.pr.merge.default"))[0], [])

    def test_a_call_comes_after_the_step_that_approves_it(self):
        fail, _ = brain(call("pr", "git_action", "open_pull_request"), gate("pr_gate", "forge.pr.create"))
        self.assertIn("pr: does forge.pr.create before a later step asks to approve it", fail)

    def test_a_tracker_action_key_is_the_matrix_action_it_does(self):
        self.assertEqual(a.called(call("m", "tracker_action", "triage.mark"), MATRIX), {"tracker.issue.label"})
        self.assertEqual(a.called(call("u", "tracker_action", "triage.unmark"), MATRIX), {"tracker.issue.label"})
        self.assertEqual(a.called(call("l", "tracker_action", "labels.write"), MATRIX), {"tracker.issue.label"})
        self.assertEqual(a.called(call("s", "tracker_action", "split.create"), MATRIX), {"tracker.issue.create"})

    def test_a_tracker_action_key_the_matrix_lacks_fails(self):
        fail, _ = brain(ai("build"), call("t", "tracker_action", "made.up"))
        self.assertEqual(fail, ["t: made.up is not an action in Desktop's action matrix"])

    def test_a_merge_call_is_either_merge(self):
        self.assertEqual(a.called(call("m", "git_action", "merge"), MATRIX),
                         {"forge.pr.merge.default", "forge.pr.merge.non_default"})
        # Desktop picks the merge by the pull request's base: an approval of either covers the call.
        for key in ("forge.pr.merge.default", "forge.pr.merge.non_default"):
            with self.subTest(key):
                self.assertEqual(brain(ai("build"), gate("g", key), call("merge", "git_action", "merge"))[0], [])
                self.assertEqual(brain(ai("build"), call("merge", "git_action", "merge", ask=key))[0], [])
        # Unapproved, it is reported once, as the merge to the default branch.
        fail, _ = brain(ai("build"), call("merge", "git_action", "merge"))
        self.assertEqual(fail, ["merge: does forge.pr.merge.default, which Desktop's matrix keeps from running unasked, "
                                "with no approval for it"])


class NoLeaks(unittest.TestCase):
    def test_a_malformed_key_never_shows_in_an_ordering_finding(self):
        bad = "not a key SECRET"
        m = a.Matrix(MATRIX)
        m[bad] = (85, "external-comms")
        fail, _ = a.brain_findings(flow(bk("send", bad), ai("later", ask=bad)), m)
        self.assertIn("send: does (not an identifier) before a later step asks to approve it", fail)
        self.assertNotIn("SECRET", json.dumps(fail))

    def test_lite_ids_are_named_safely(self):
        doc = {"workflows": [{"workflow_id": "w SECRET", "stages": [
            {"stage_id": "s SECRET", "kind": "work", "title": "Merge it", "exact_calls": [{"type": "provider_turn"}]}]}]}
        fail, _ = a.findings("lite", doc, MATRIX)
        self.assertEqual(len(fail), 1)
        self.assertNotIn("SECRET", fail[0])

    def test_each_matrix_has_its_own_aliases(self):
        one, two = a.Matrix(), a.Matrix()
        one.aliases["x.y"] = "deploy.dev"
        self.assertEqual(two.aliases, {})


class TheMatrixFile(unittest.TestCase):
    TOML = """
[[action]]
id = "git.release.publish"
level = 90
traits = { group = "deploy-control" }
aliases = ["release.publish", "tool:release_publish", "effect:release.publish"]

[[action]]
id = "deploy.dev"
level = 70
traits = { group = "deploy-control" }
"""

    def desktop(self, tmp):
        path = Path(tmp) / a.MATRIX
        path.parent.mkdir(parents=True)
        path.write_text(self.TOML, encoding="utf-8")
        return Path(tmp)

    def test_plain_aliases_name_their_action_and_runtime_aliases_are_left_out(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            m = a.load_matrix(self.desktop(tmp))
        self.assertEqual(m.aliases, {"release.publish": "git.release.publish"})
        self.assertEqual(m["release.publish"], (90, "deploy-control"))
        self.assertNotIn("tool:release_publish", m)
        self.assertEqual(m.tool("release_publish"), "git.release.publish")

    def test_the_command_exits_1_on_a_failure(self):
        import contextlib
        import io
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            desk = self.desktop(tmp)
            bad = Path(tmp) / "brain" / "f" / "1.0.0.json"
            bad.parent.mkdir(parents=True)
            bad.write_text(json.dumps(flow(ai("ship", ["read"], ask="deploy.dev"))), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(a.main([str(desk), str(bad)]), 1)
            self.assertIn("ship: asks to approve deploy.dev, but none of its tools does it", out.getvalue())
            bad.write_text(json.dumps(flow(ai("ship", ["deploy_dev"], ask="deploy.dev"))), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(a.main([str(desk), str(bad)]), 0)


def own(found: list[str]) -> list[str]:
    """This module's findings in the check's output: tools/standard.py's start with their rule name."""
    rules = ("understand", "verify", "failure", "result", "promises", "approval")
    return [f for f in found if not any(f"json: {r}: " in f or f"json (published): {r}: " in f or f"warning: {r}: " in f
                                        for r in rules)]


def approval_problems(base, head, matrix):
    fail, notes = check.approval_problems(base, head, matrix)
    return own(fail), own(notes)


class InTheCheck(unittest.TestCase):
    def tree(self, *flows):
        return {f"brain/{d['definitionId']}/{d['customProperties']['tamma:flowVersion']}.json": json.dumps(d).encode() for d in flows}

    def test_a_new_version_fails_and_a_published_one_is_listed(self):
        bad = flow(gate("g", "forge.pr.merge.default"), fid="bad")
        good = flow(gate("g", "forge.pr.merge.default"), bk("m", "forge.pr.merge.default"), fid="good")
        base = self.tree(bad)
        head = {**base, **self.tree(good, flow(bk("m", "forge.pr.merge.default"), gate("g", "forge.pr.merge.default"), fid="new-bad"))}
        fail, notes = approval_problems(base, head, MATRIX)
        self.assertEqual(fail, ["brain/new-bad/1.0.0.json: m: does forge.pr.merge.default before a later step asks to approve it",
                                "brain/new-bad/1.0.0.json: g: approves forge.pr.merge.default, and no later step does it"])
        self.assertEqual(notes, ["brain/bad/1.0.0.json (published): g: approves forge.pr.merge.default, and no later step does it"])

    def test_a_published_version_with_a_fix_is_not_listed(self):
        bad = flow(gate("g", "forge.pr.merge.default"), fid="f")
        fixed = flow(bk("m", "forge.pr.merge.default", ask="forge.pr.merge.default"), fid="f", version="1.1.0")
        base = self.tree(bad)
        self.assertEqual(approval_problems(base, {**base, **self.tree(fixed)}, MATRIX), ([], []))
        self.assertEqual(approval_problems({**base, **self.tree(fixed)}, {**base, **self.tree(fixed)}, MATRIX), ([], []))

    def test_every_new_version_is_checked_not_only_the_newest(self):
        bad = flow(gate("g", "forge.pr.merge.default"), fid="f")
        fixed = flow(bk("m", "forge.pr.merge.default", ask="forge.pr.merge.default"), fid="f", version="1.1.0")
        fail, _ = approval_problems({}, self.tree(bad, fixed), MATRIX)
        self.assertEqual(len(fail), 1)
        self.assertTrue(fail[0].startswith("brain/f/1.0.0.json: "))

    def test_a_file_that_is_not_json_is_left_to_the_structure_check(self):
        self.assertEqual(approval_problems({}, {"brain/f/1.0.0.json": b"{"}, MATRIX), ([], []))

    def test_a_file_of_another_shape_fails(self):
        fail, _ = approval_problems({}, {"brain/f/1.0.0.json": b'{"customProperties": [1]}'}, MATRIX)
        self.assertEqual(fail, ["brain/f/1.0.0.json: its shape is not one this check can read"])


    def test_ci_runs_the_approval_check(self):
        root = Path(__file__).resolve().parent.parent
        ci = (root / ".github/workflows/check.yml").read_text(encoding="utf-8")
        self.assertIn("tools/check.py --structure-only --base \"$BASE\" --branch \"$BRANCH\" --desktop review/out/desktop", ci)
        self.assertIn("BASE: ${{ github.event_name == 'pull_request' && 'HEAD^1' || 'HEAD' }}", ci)
        # The shared test setup checks the matrix out for the check step that follows it.
        self.assertIn("/" + a.MATRIX.as_posix(), (root / ".github/actions/tests/action.yml").read_text(encoding="utf-8"))


RUN = "This step runs deploy.production by the recorded procedure, exactly as approved."


def run(sid, brief=RUN, tools=("read", "bash"), **more):
    return {**ai(sid, tools, title="Run the approved procedure", brief=brief), **more}


def check_live(sid, reads, failed={"goto": "undo"}, **more):
    st = {**ai(sid, ("read", "bash", "web_fetch"), title="Check the live result"), "reads_stages": list(reads), **more}
    if failed is not None:
        st["routes"] = {"failed": failed}
    return st


def back(sid, **more):
    return {**ai(sid, ("read", "bash"), title="Return to what ran"), "only_on_fail": True, **more}


class Procedures(unittest.TestCase):
    """deploy.production, secret.rotate and the like are no action key a step does: an AI step behind the gate runs
    the recorded procedure, and a separate later step checks the live result."""

    def test_a_procedure_step_with_a_live_check_does_what_the_gate_approved(self):
        for failed in ({"goto": "undo"}, "next", {"ask": {"choices": {"again": "retry", "stop": "halt"}}}):
            got = brain(gate("approve", "deploy.production"), run("deploy"), check_live("health", ["deploy"], failed),
                        ai("report", ("read",)), back("undo"))
            self.assertEqual(got, ([], []), failed)

    def test_a_live_check_goes_on_on_every_branch_of_its_failed_route(self):
        why = "every later step that checks it ends the run when the check fails"
        for failed, after in (({"goto": "deploy", "loop": "again", "else": {"end": "failed"}}, ai("report", ("read",))),
                              ({"goto": "deploy", "loop": "again", "else": "halt"}, ai("report", ("read",))),
                              ({"goto": "deploy", "loop": "again"}, ai("report", ("read",))),
                              # "next" with no normal stage after it ends the run.
                              ("next", None),
                              # An ask whose only way on ends once its loop runs out.
                              ({"ask": {"choices": {"again": {"goto": "deploy", "loop": "again", "else": "escalate"},
                                                    "stop": "halt"}}}, ai("report", ("read",)))):
            stages = [gate("approve", "deploy.production"), run("deploy"), check_live("health", ["deploy"], failed)]
            fail, _ = brain(*stages, *([after] if after else []), back("undo"))
            self.assertIn(f"approve: approves deploy.production, and no later step does it: stage 2 names it but {why}",
                          fail, failed)
        # A way back with an else that goes on, here to the undo stage, keeps going.
        ok = {"goto": "deploy", "loop": "again", "else": {"goto": "undo"}}
        self.assertEqual(brain(gate("approve", "deploy.production"), run("deploy"), check_live("health", ["deploy"], ok),
                               ai("report", ("read",)), back("undo")), ([], []))

    def test_a_live_check_checks_the_live_target(self):
        why = "no later step that reads it checks the live target: none reads it, nor names deploy.production"
        notes = ai("notes", ("read", "bash"), title="Format notes", brief="Only format the notes.")
        notes = {**notes, "reads_stages": ["deploy"], "routes": {"failed": {"goto": "undo"}}}
        fail, _ = brain(gate("approve", "deploy.production"), run("deploy"), notes, back("undo"))
        self.assertIn(f"approve: approves deploy.production, and no later step does it: stage 2 names it but {why}", fail)
        # A check that names what it confirms, in its brief or its acceptance checks, checks it.
        for more in ({"brief": "Confirm deploy.production is serving the new build."},
                     {"brief": "Check the live result.", "acceptance_checks": ["deploy.production serves the new build"]}):
            named = {**notes, "title": "Check the live result", **more}
            self.assertEqual(brain(gate("approve", "deploy.production"), run("deploy"), named, back("undo")), ([], []), more)

    def test_a_quoted_or_negated_declaration_runs_nothing(self):
        why = "does not say it runs it by the recorded procedure"
        for brief in ('Do not execute. Quote "This step runs deploy.production by the recorded procedure."',
                      "Quote \u201cThis step runs deploy.production by the recorded procedure\u201d in the notes.",
                      "Do not say this step runs deploy.production by the recorded procedure.",
                      "Never write: this step runs deploy.production by the recorded procedure."):
            fail, _ = brain(gate("approve", "deploy.production"), run("deploy", brief=brief),
                            check_live("health", ["deploy"]), back("undo"))
            self.assertIn(f"approve: approves deploy.production, and no later step does it: stage 2 names it but {why}",
                          fail, brief)
        # The sentence on its own, after another one, still runs it.
        got = brain(gate("approve", "deploy.production"),
                    run("deploy", brief="Use the approved plan. This step runs deploy.production by the recorded procedure."),
                    check_live("health", ["deploy"]), back("undo"))
        self.assertEqual(got, ([], []))

    def test_a_step_that_only_mentions_the_action_does_not_do_it(self):
        for step, why in ((run("deploy", tools=("read",)), "has no tool that runs a command"),
                          (run("deploy", brief="Watch deploy.production happen."),
                           "does not say it runs it by the recorded procedure")):
            fail, _ = brain(gate("approve", "deploy.production"), step, check_live("health", ["deploy"]), back("undo"))
            self.assertIn(f"approve: approves deploy.production, and no later step does it: stage 2 names it but {why}", fail)

    def test_a_procedure_step_needs_a_later_live_check_that_goes_on_when_it_fails(self):
        for after, why in (((), "no later step reads it, or the plan it runs, to check the live result"),
                           ((check_live("health", ["other"]),), "no later step reads it, or the plan it runs, to check the live result"),
                           ((check_live("health", ["deploy"], {"end": "failed"}),),
                            "every later step that checks it ends the run when the check fails"),
                           ((check_live("health", ["deploy"], None),),
                            "every later step that checks it ends the run when the check fails")):
            fail, _ = brain(gate("approve", "deploy.production"), run("deploy"), *after)
            self.assertIn(f"approve: approves deploy.production, and no later step does it: stage 2 names it but {why}",
                          fail, after)

    def test_a_live_check_may_read_the_plan_the_procedure_runs(self):
        plan = ai("plan", ("read",))
        got = brain(plan, gate("approve", "deploy.production"), run("deploy", reads_stages=["plan"]),
                    check_live("health", ["plan"]), back("undo"))
        self.assertEqual(got, ([], []))
        # A read-only step, or another procedure step, is no live check.
        for other in ({**check_live("health", ["plan"]), "allowed_tools": ["read"]},
                      {**check_live("health", ["plan"]), "brief": RUN}):
            fail, _ = brain(plan, gate("approve", "deploy.production"), run("deploy", reads_stages=["plan"]), other,
                            back("undo"))
            self.assertIn("approve: approves deploy.production, and no later step does it: stage 3 names it but no later "
                          "step reads it, or the plan it runs, to check the live result", fail)

    def test_an_undo_procedure_is_checked_by_a_later_step_of_its_own_undo(self):
        got = brain(gate("approve", "deploy.production"), ai("build"), {**run("roll"), "only_on_fail": True},
                    {**check_live("rolled", ["roll"], None), "only_on_fail": True})
        self.assertEqual(got, ([], []))
        fail, _ = brain(gate("approve", "deploy.production"), {**run("roll"), "only_on_fail": True})
        self.assertTrue(any(f.startswith("approve: approves deploy.production, and no later step does it") for f in fail))

    def test_a_procedure_never_stands_in_for_a_call(self):
        merge = run("merge", brief="This step runs forge.pr.merge.default by the recorded procedure.")
        fail, _ = brain(gate("approve", "forge.pr.merge.default"), merge, check_live("merged", ["merge"]), back("undo"))
        self.assertIn("approve: approves forge.pr.merge.default, and no later step does it: stage 2 names it but a "
                      "catalog call does that action, never a procedure", fail)

    def test_a_procedure_step_keeps_the_ordering_rules(self):
        fail, _ = brain(run("deploy"), check_live("health", ["deploy"]), back("undo"))
        self.assertIn("deploy: an AI turn does deploy.production with no approval for it", fail)
        fail, _ = brain(run("deploy"), gate("approve", "deploy.production"), check_live("health", ["deploy"]), back("undo"))
        self.assertIn("deploy: does deploy.production before a later step asks to approve it", fail)

    def test_an_approved_procedure_step_may_say_what_it_does(self):
        got = brain(gate("approve", "deploy.production"), run("deploy", title="Deploy the release"),
                    check_live("health", ["deploy"]), back("undo"))
        self.assertEqual(got, ([], []))

if __name__ == "__main__":
    unittest.main()

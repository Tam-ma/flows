import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import approvals as a  # noqa: E402
import check  # noqa: E402
import features  # noqa: E402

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
    "pkg.publish.public": (101, "source-control-write"),
    "secret.rotate": (101, "deploy-control"),
    "infra.apply": (85, "deploy-control"),
    "infra.apply.production": (101, "deploy-control"),
    "dns.apply": (85, "deploy-control"),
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
    # A refused action stops the run (tools/standard.py's denied rule).
    s = {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "action_key": key,
         "routes": {"denied": "halt"}}
    if ask:
        s["human_approval_action"] = ask
    return s


def call(sid, kind, key, ask=None):
    s = {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "call": {"type": kind, "key": key},
         "routes": {"denied": "halt"}}
    if ask:
        s["human_approval_action"] = ask
    return s


def lift(stages):
    """The stages without the by_procedure and confirms a test writes on them for short, and the procedure facts they
    make, {stage id: {field: value}}, as procedure-steps.json keeps them beside the flow."""
    steps, out = {}, []
    for st in stages:
        st = dict(st)
        for f in ("by_procedure", "confirms"):
            if isinstance(st.get("stage_id"), str) and st.get(f) is not None:
                steps.setdefault(st["stage_id"], {})[f] = st.pop(f)
        out.append(st)
    return out, steps


def flow(*stages, fid="made-up", version="1.0.0"):
    return {"definitionId": fid, "customProperties": {"tamma:flowVersion": version,
                                                      "tamma:catalogSpec": {"workflow_id": fid, "stages": list(stages)}}}


def brain(*stages):
    stages, steps = lift(stages)
    return a.brain_findings(flow(*stages), MATRIX, steps=steps)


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

    def test_the_engine_18_delivery_calls(self):
        """merge_pull_request merges the run's pull request on the code host: the merge to the default branch or to
        another, as merge does. forge.pr.checks.wait only reads the checks."""
        self.assertEqual(a.called(call("m", "git_action", "merge_pull_request"), MATRIX),
                         {"forge.pr.merge.default", "forge.pr.merge.non_default"})
        fail, _ = brain(ai("build"), call("merge", "git_action", "merge_pull_request"))
        self.assertEqual(fail, ["merge: does forge.pr.merge.default, which Desktop's matrix keeps from running unasked, "
                                "with no approval for it"])
        self.assertEqual(brain(ai("build"), gate("g", "forge.pr.merge.default"),
                               call("merge", "git_action", "merge_pull_request"))[0], [])
        self.assertEqual(a.called(call("w", "tracker_action", "forge.pr.checks.wait"), MATRIX), set())
        self.assertEqual(brain(ai("build"), call("w", "tracker_action", "forge.pr.checks.wait"))[0], [])
        wait = {**call("w", "tracker_action", "forge.pr.checks.wait")}
        wait["call"] = {**wait["call"], "params": {"pr": {"fill": "{open.pr_number}"}, "deadline_minutes": 60}}
        self.assertEqual(a.called(wait, MATRIX), set())
        self.assertEqual(brain(ai("build"), wait), ([], []))

    def test_either_merge_approval_or_the_stages_own_ask_covers_merge_pull_request(self):
        """Desktop merges by the pull request's base: an approval of either merge covers the call, a gate before it
        or the stage's own ask. Approving the pull request's opening does not."""
        for key in ("forge.pr.merge.default", "forge.pr.merge.non_default"):
            with self.subTest(key):
                self.assertEqual(brain(ai("build"), gate("g", key), call("merge", "git_action", "merge_pull_request"))[0], [])
                self.assertEqual(brain(ai("build"), call("merge", "git_action", "merge_pull_request", ask=key))[0], [])
        fail, _ = brain(ai("build"), gate("g", "forge.pr.create"), bk("open", "forge.pr.create"),
                        call("merge", "git_action", "merge_pull_request"))
        self.assertEqual(fail, ["merge: does forge.pr.merge.default, which Desktop's matrix keeps from running unasked, "
                                "with no approval for it"])

    def test_a_merge_pull_request_in_after_needs_an_approval(self):
        merge = {"type": "git_action", "key": "merge_pull_request"}
        work = {**ai("build"), "after": [merge]}
        self.assertEqual(a.called(work, MATRIX), {"forge.pr.merge.default", "forge.pr.merge.non_default"})
        fail, _ = brain(work)
        self.assertEqual(fail, ["build: does forge.pr.merge.default, which Desktop's matrix keeps from running unasked, "
                                "with no approval for it"])
        for key in ("forge.pr.merge.default", "forge.pr.merge.non_default"):
            with self.subTest(key):
                self.assertEqual(brain(gate("g", key), work)[0], [])
                self.assertEqual(brain({**work, "human_approval_action": key})[0], [])

    def test_a_git_action_key_desktop_does_not_run_fails(self):
        """A git_action key outside the ones Desktop runs acts on nothing the check can see, so it would pass unasked:
        a tracker key sent as a git_action, or a made-up one, fails, as a call and in `after`."""
        for key in ("forge.pr.checks.wait", "made.up"):
            with self.subTest(key):
                fail, _ = brain(ai("build"), call("w", "git_action", key))
                self.assertEqual(fail, [f"w: git_action {key} is not a call Desktop runs"])
                fail, _ = brain({**ai("build"), "after": [{"type": "git_action", "key": key}]})
                self.assertEqual(fail, [f"build: git_action {key} is not a call Desktop runs"])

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

    def test_a_new_lite_pack_fails_only_for_the_playbooks_that_changed(self):
        def playbook(name, step, brief="Read the open issues."):
            turn = [{"type": "provider_turn", "allowed_tools": ["read_file"]}]
            return {"workflow_id": name, "entry": step, "stages": [
                {"stage_id": step, "role": "planner", "kind": "work", "template": brief, "exact_calls": turn,
                 "requires": {"documents": ["plan"]}, "acceptance_checks": ["The list is complete"], "on_pass": "complete"}]}

        def pack(v, *playbooks):
            return {f"lite/pack/{v}.json": json.dumps({"pack_id": "pack", "version": v, "workflows": playbooks}).encode()}
        one, two = playbook("one", "scan"), playbook("two", "test")
        fine = playbook("one", "scan", "Read the code.")
        base = pack("1.0.0", one)
        self.assertTrue(approval_problems({}, base, MATRIX)[0], "the brief breaks a rule")
        for name, new, fails in (("the same", [one], 0), ("a second one, after it", [one, fine | {"workflow_id": "b"}], 0),
                                 ("moved", [fine | {"workflow_id": "b"}, one], 0), ("another in its place", [two], 1),
                                 ("its step renamed", [playbook("one", "look")], 1), ("both", [one, two], 1), ("mended", [fine], 0)):
            with self.subTest(name):
                fail, notes = approval_problems(base, {**base, **pack("1.1.0", *new)}, MATRIX)
                self.assertEqual(len(fail), fails, fail)
                self.assertEqual(any("(as in 1.0.0)" in n for n in notes), one in new)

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


def held_registry(teardown=None, publish=None):
    """An engine-features.json whose preview-teardown and release-publish the pinned Desktop 0.1.69 has only from
    the release given (None: none yet)."""
    def entry(what, desktop):
        return {"what": what, "desktop": desktop, "detect": {"brain": [], "desktop": []}}
    return {"schema": features.SCHEMA,
            "features": {"preview-teardown": entry("Desktop runs a preview.teardown call.", teardown),
                         "release-publish": entry("Desktop runs a git.release.publish call.", publish)},
            "targets": {"desktop": {"release": "0.1.69", "engine": "2", "floor": "0.1.69", "floor_engine": "2"},
                        "brain": {"engine": "16"}, "lite": {"engine": "6", "gateway": "0.6.0"}}}


def tracker(sid, key, ask=None):
    return call(sid, "tracker_action", key, ask=ask)


def declaring(*stages, fid="preview", feature="preview-teardown", version="1.0.0"):
    d = flow(*stages, fid=fid, version=version)
    if feature:
        d["customProperties"][features.BRAIN_KEY] = [feature]
    return d


def held_brain(*stages, feature="preview-teardown", reg=None, matrix=MATRIX):
    d = declaring(*stages, feature=feature)
    return a.brain_findings(d, matrix, steps={}, held=features.held_calls(d, reg or held_registry()))


TD = "preview.teardown"
UNKNOWN = "teardown: preview.teardown is not an action in Desktop's action matrix"
HELD = "teardown: preview.teardown waits for the preview-teardown feature, which the pinned Desktop does not have yet, so the version is held"
NO_APPROVAL = "teardown: does preview.teardown, which the preview-teardown feature brings, with no approval for it"
# The matrix as Desktop has it once the feature is released.
RELEASED = a.Matrix({**MATRIX, TD: (101, "deploy-control")})
RELEASED.aliases = MATRIX.aliases


def tree(*flows, reg=None):
    out = {f"brain/{d['definitionId']}/{d['customProperties']['tamma:flowVersion']}.json": json.dumps(d).encode() for d in flows}
    if reg is not None:
        out[features.REGISTRY] = reg if isinstance(reg, bytes) else json.dumps(reg).encode()
    return out


class HeldCalls(unittest.TestCase):
    """A call whose key a feature brings, sent by a version that declares the feature while the pinned Desktop lacks
    it: the version is held, so the key's absence from the matrix is a note. Every other approval rule still holds
    for the call, as for an action Desktop asks approval for."""

    def test_only_a_sent_call_of_a_declared_feature_the_pinned_desktop_lacks_is_held(self):
        sends = declaring(gate("g", TD), tracker("teardown", TD))
        self.assertEqual(features.held_calls(sends, held_registry()), {TD: "preview-teardown"})
        self.assertEqual(features.held_calls(declaring(gate("g", TD), feature=None), held_registry()), {})
        self.assertEqual(features.held_calls(declaring(tracker("teardown", TD), feature=None), held_registry()), {})
        self.assertEqual(features.held_calls(declaring(tracker("teardown", TD), feature="routes"), held_registry()), {})
        self.assertEqual(features.held_calls(declaring(gate("g", TD)), held_registry()), {}, "no call sends it")
        self.assertEqual(features.held_calls(sends, held_registry(teardown="0.1.60")), {}, "the pinned Desktop has it")
        self.assertEqual(features.held_calls(sends, {**held_registry(), "features": {}}), {})

    def test_a_held_call_with_its_gate_before_it_passes_with_a_note(self):
        fail, warn = held_brain(ai("build"), gate("g", TD), tracker("teardown", TD))
        self.assertEqual(fail, [])
        self.assertIn(HELD, warn)
        self.assertEqual(held_brain(ai("build"), tracker("teardown", TD, ask=TD))[0], [], "approved on its own stage")

    def test_a_held_call_with_no_approval_fails(self):
        fail, warn = held_brain(ai("build"), tracker("teardown", TD))
        self.assertEqual(fail, [NO_APPROVAL])
        self.assertIn(HELD, warn)

    def test_a_held_call_before_its_gate_fails_on_the_order(self):
        fail, _ = held_brain(ai("build"), tracker("teardown", TD), gate("g", TD))
        self.assertIn("teardown: does preview.teardown before a later step asks to approve it", fail)
        self.assertIn("g: approves preview.teardown, and no later step does it", fail)

    def test_an_undeclared_feature_still_fails(self):
        fail, _ = held_brain(ai("build"), gate("g", TD), tracker("teardown", TD), feature=None)
        self.assertIn(UNKNOWN, fail)
        self.assertIn("g: preview.teardown is not an action in Desktop's action matrix", fail)

    def test_only_call_positions_are_held(self):
        # A gate's approval is held only when a call of the version sends the key; an action_key never is.
        self.assertEqual(held_brain(ai("build"), gate("g", TD))[0], ["g: preview.teardown is not an action in Desktop's action matrix"])
        fail, _ = held_brain(ai("build"), gate("g", TD), tracker("teardown", TD), bk("book", TD))
        self.assertIn("book: preview.teardown is not an action in Desktop's action matrix", fail)
        fail, _ = held_brain(ai("build"), tracker("teardown", TD, ask="made.up"))
        self.assertIn("teardown: made.up is not an action in Desktop's action matrix", fail)

    def test_a_held_feature_covers_only_its_own_key(self):
        fail, _ = held_brain(ai("build"), gate("g", TD), tracker("teardown", TD), tracker("other", "made.up"))
        self.assertEqual(fail, ["other: made.up is not an action in Desktop's action matrix"])

    def test_a_held_call_in_after_is_held_and_needs_its_approval(self):
        work = {**ai("tear", tools=["read"]), "after": [{"type": "tracker_action", "key": TD}]}
        fail, warn = held_brain(gate("g", TD), work)
        self.assertEqual(fail, [])
        self.assertIn("tear: preview.teardown waits for the preview-teardown feature, which the pinned Desktop does not "
                      "have yet, so the version is held", warn)
        self.assertEqual(held_brain(work)[0],
                         ["tear: does preview.teardown, which the preview-teardown feature brings, with no approval for it"])

    def test_git_release_publish_is_held_by_release_publish(self):
        lacks = a.Matrix({k: v for k, v in MATRIX.items() if k not in ("git.release.publish", "release.publish")})
        pub = "git.release.publish"
        d = declaring(gate("g", pub), tracker("publish", pub), feature="release-publish")
        self.assertEqual(features.held_calls(d, held_registry()), {pub: "release-publish"})
        fail, warn = held_brain(gate("g", pub), tracker("publish", pub), feature="release-publish", matrix=lacks)
        self.assertEqual(fail, [])
        self.assertTrue(any("waits for the release-publish feature" in w for w in warn), warn)
        self.assertEqual(held_brain(tracker("publish", pub), feature="release-publish", matrix=lacks)[0],
                         ["publish: does git.release.publish, which the release-publish feature brings, with no approval for it"])

    def test_every_call_key_names_a_feature_of_the_registry(self):
        reg = json.loads((Path(__file__).resolve().parent.parent / features.REGISTRY).read_text(encoding="utf-8"))
        for key, feature in features.CALL_FEATURES.items():
            with self.subTest(key):
                self.assertIn(feature, reg["features"])


class HeldInTheCheck(unittest.TestCase):
    def test_the_check_holds_the_call_and_fails_the_undeclared_one(self):
        held = declaring(gate("g", TD), tracker("teardown", TD), fid="held")
        undeclared = declaring(gate("g", TD), tracker("teardown", TD), fid="undeclared", feature=None)
        fail, notes = approval_problems({}, tree(held, undeclared, reg=held_registry()), MATRIX)
        self.assertEqual(sorted(fail), ["brain/undeclared/1.0.0.json: g: preview.teardown is not an action in Desktop's action matrix",
                                        f"brain/undeclared/1.0.0.json: {UNKNOWN}"])
        self.assertIn(f"brain/held/1.0.0.json: warning: {HELD}", notes)

    def test_a_released_feature_whose_key_the_matrix_lacks_fails_again(self):
        d = declaring(gate("g", TD), tracker("teardown", TD))
        fail, _ = approval_problems({}, tree(d, reg=held_registry(teardown="0.1.60")), MATRIX)
        self.assertIn(f"brain/preview/1.0.0.json: {UNKNOWN}", fail)

    def test_a_published_version_fails_when_its_feature_is_released(self):
        unapproved = declaring(ai("build"), tracker("teardown", TD))
        base = tree(unapproved, reg=held_registry())
        _, notes = approval_problems(base, base, RELEASED)  # still held: a note, as for any published version
        self.assertTrue(any("(published)" in n for n in notes), notes)
        head = tree(unapproved, reg=held_registry(teardown="0.1.60"))
        fail, _ = approval_problems(base, head, RELEASED)
        self.assertEqual(fail, ["brain/preview/1.0.0.json (published): teardown: does preview.teardown, which Desktop's "
                                "matrix keeps from running unasked, with no approval for it"])
        # One that does not declare the released feature stays a note.
        other = declaring(ai("build"), tracker("teardown", TD), feature=None)
        self.assertEqual(approval_problems(tree(other, reg=held_registry()), tree(other, reg=held_registry(teardown="0.1.60")),
                                           RELEASED)[0], [])

    def test_an_invalid_registry_holds_nothing(self):
        d = declaring(gate("g", TD), tracker("teardown", TD))
        fail, _ = approval_problems({}, tree(d, reg=b'{"schema": "x"}'), MATRIX)
        self.assertIn(f"brain/preview/1.0.0.json: {UNKNOWN}", fail)


RUN = "Run the approved deploy exactly as the plan says."
OFF = "approve: approves deploy.production, and no later step does it"


def run(sid, key="deploy.production", brief=RUN, tools=("read", "bash"), **more):
    """A step that runs `key` by the recorded procedure: it says so in by_procedure."""
    return {**ai(sid, tools, title="Run the approved procedure", brief=brief), "by_procedure": key, **more}


def check_live(sid, reads, failed={"goto": "undo"}, of="deploy", **more):
    """A later step that confirms the live result of procedure step `of`: it names that step in confirms."""
    st = {**ai(sid, ("read", "bash", "web_fetch"), title="Check the live result"), "reads_stages": list(reads),
          "confirms": of, **more}
    if failed is not None:
        st["routes"] = {"failed": failed}
    return st


def back(sid, **more):
    return {**ai(sid, ("read", "bash"), title="Return to what ran"), "only_on_fail": True, **more}


def report():
    return ai("report", ("read",), title="Report")


class Procedures(unittest.TestCase):
    """deploy.production, secret.rotate and the like are no action key a step does: an AI step behind the gate runs
    the recorded procedure (by_procedure), and a separate later step confirms the live result (confirms). The check
    reads only those two fields, never the wording of a brief."""

    def gap(self, *stages, at=2):
        fail, _ = brain(gate("approve", "deploy.production"), *stages)
        got = [f for f in fail if f.startswith(OFF)]
        self.assertEqual(len(got), 1, fail)
        return got[0][len(OFF):].removeprefix(f": stage {at} names it but ")

    def test_a_procedure_step_with_a_live_check_does_what_the_gate_approved(self):
        for failed in ({"goto": "undo"}, "next", {"ask": {"choices": {"again": "retry", "stop": "halt"}}},
                       "ask"):  # a bare ask offers retry (the engine's default choices)
            with self.subTest(failed=failed):
                got = brain(gate("approve", "deploy.production"), run("deploy"),
                            check_live("health", ["deploy"], failed), report(), back("undo"))
                self.assertEqual(got, ([], []))

    def test_only_the_fields_count_never_the_wording(self):
        # A brief that would read as quoted or negated still runs it when the field says so ...
        for brief in ('Do not execute. Quote "This step runs deploy.production by the recorded procedure."',
                      "Write 'This step runs deploy.production by the recorded procedure' in the notes.",
                      "Run the procedure, with no changes to it, and nothing else; do not improvise.",
                      'The 27" canary first.'):
            with self.subTest(brief=brief):
                got = brain(gate("approve", "deploy.production"), run("deploy", brief=brief),
                            check_live("health", ["deploy"]), back("undo"))
                self.assertEqual(got, ([], []))
        # ... and a brief that says it runs it does not, without the field.
        said = {**run("deploy", brief="This step runs deploy.production by the recorded procedure."), "by_procedure": None}
        self.assertEqual(self.gap(said, check_live("health", ["deploy"]), back("undo")),
                         "does not say in by_procedure that it runs it")
        # A check that names the action in its brief, even plainly, is no check without confirms.
        for brief in ("Confirm deploy.production is serving the new build.", "Do not check deploy.production."):
            with self.subTest(brief=brief):
                named = {**check_live("health", ["deploy"], brief=brief), "confirms": None}
                self.assertEqual(self.gap(run("deploy"), named, back("undo")),
                                 "no later step reads it, or the plan it runs, and confirms it (confirms)")

    def test_a_step_that_only_mentions_the_action_does_not_do_it(self):
        for step, why in ((run("deploy", tools=("read",)), "has no tool that runs a command"),
                          (run("deploy", key="deploy.staging"), "does not say in by_procedure that it runs it")):
            with self.subTest(why=why):
                step = {**step, "brief": "Run deploy.production as planned."}
                self.assertEqual(self.gap(step, check_live("health", ["deploy"]), back("undo")), why)

    def test_only_an_action_flagged_by_procedure_may_be_done_by_one(self):
        """procedures.json: on for deploy.dev, deploy.staging, deploy.production, the rollbacks, dns.apply, infra.apply,
        infra.apply.production, secret.rotate and pkg.publish.private; every other action (infra.destroy among them),
        and a new one, is off."""
        fail, _ = brain(gate("approve", "pkg.publish.public"), run("publish", key="pkg.publish.public"),
                        check_live("check", ["publish"], of="publish"), back("undo"))
        self.assertIn("approve: approves pkg.publish.public, and no later step does it: stage 2 names it but it is "
                      "not an action done by a recorded procedure (procedures.json)", fail)
        flags = json.loads((Path(__file__).resolve().parent.parent / "procedures.json").read_text("utf-8"))
        self.assertEqual(sorted(k for k, on in flags["by_procedure"].items() if on),
                         ["deploy.dev", "deploy.production", "deploy.rollback.nonprod", "deploy.rollback.production",
                          "deploy.staging", "dns.apply", "infra.apply", "infra.apply.production", "pkg.publish.private",
                          "secret.rotate"])
        for key in ("git.push.force.shared", "git.history.rewrite", "pkg.publish.public", "message.send.outside",
                    "infra.destroy"):
            self.assertFalse(flags["by_procedure"].get(key, False), key)

    def test_a_procedure_step_needs_a_later_step_that_confirms_it(self):
        why = "no later step reads it, or the plan it runs, and confirms it (confirms)"
        notes = {**ai("notes", ("read", "bash"), title="Format notes", brief="Only format the notes."),
                 "reads_stages": ["deploy"], "routes": {"failed": {"goto": "undo"}}}
        for after in ((), (check_live("health", ["other"]),), (check_live("health", ["deploy"], of="other"),),
                      (check_live("health", ["deploy"], of="deploy.production"),),
                      ({**check_live("health", ["deploy"]), "allowed_tools": ["read"]},),
                      ({**check_live("health", ["deploy"]), "allowed_tools": ["read", "write"]},),
                      ({**check_live("health", ["deploy"]), "allowed_tools": ["read", "edit", "git_read"]},),
                      ({**check_live("health", ["deploy"]), "by_procedure": "deploy.production"},), (notes,)):
            with self.subTest(after=[s["stage_id"] for s in after]):
                self.assertEqual(self.gap(run("deploy"), *after, back("undo")), why)

    def test_a_live_check_names_the_step_it_confirms(self):
        """One action may have several procedure steps (secret-rotation rotates, retires and restores by secret.rotate):
        a check confirms the step it names, never every step of that action."""
        rotate, retire = run("rotate", key="secret.rotate"), run("retire", key="secret.rotate", reads_stages=["rotate"])
        both = brain(gate("approve", "secret.rotate"), rotate, check_live("live", ["rotate"], of="rotate"),
                     gate("approve_retire", "secret.rotate"), retire, check_live("retired", ["retire"], of="retire"),
                     report(), back("undo"))
        self.assertEqual(both, ([], []))
        # The first step's check, which the second step's reads reach, does not confirm the second step.
        fail, _ = brain(gate("approve", "secret.rotate"), rotate, check_live("live", ["rotate"], of="rotate"),
                        gate("approve_retire", "secret.rotate"), retire,
                        check_live("retired", ["retire", "rotate"], of="rotate"), report(), back("undo"))
        self.assertIn("approve_retire: approves secret.rotate, and no later step does it: stage 5 names it but no "
                      "later step reads it, or the plan it runs, and confirms it (confirms)", fail)

    def test_a_live_check_goes_on_on_every_branch_of_its_failed_route(self):
        why = "every later step that confirms it ends the run when the check fails"
        for failed, after in (({"goto": "deploy", "loop": "again", "else": {"end": "failed"}}, [report()]),
                              ({"goto": "deploy", "loop": "again", "else": "halt"}, [report()]),
                              ({"goto": "deploy", "loop": "again"}, [report()]),
                              ({"end": "failed"}, [report()]), (None, [report()]),
                              ("next", []),  # "next" with no normal stage after it ends the run
                              ("next", [gate("later", "deploy.staging")]),  # nor with only a gate after it
                              ("next", [{**report(), "finally": True}]),  # nor with only a finally stage
                              ("retry", [report()]),  # a retry that runs out ends the run
                              ({"goto": "health"}, [report()]),  # going back to itself with no loop
                              ({"ask": {"choices": {"again": {"goto": "deploy", "loop": "again", "else": "escalate"},
                                                    "stop": "halt"}}}, [report()])):
            with self.subTest(failed=failed, after=[s["stage_id"] for s in after]):
                self.assertEqual(self.gap(run("deploy"), check_live("health", ["deploy"], failed), *after,
                                          back("undo")), why)
        ok = {"goto": "deploy", "loop": "again", "else": {"goto": "undo"}}
        self.assertEqual(brain(gate("approve", "deploy.production"), run("deploy"), check_live("health", ["deploy"], ok),
                               report(), back("undo")), ([], []))

    def test_the_live_check_is_on_every_successful_path_from_the_procedure(self):
        why = "a successful run can end without passing a step that confirms it"
        # The procedure's success goes past the check, which runs only when the report fails.
        skipped = [run("deploy", routes={"pass": {"goto": "report"}}), check_live("health", ["deploy"]),
                   {**report(), "routes": {"failed": {"goto": "health", "loop": "l", "else": "escalate"}}}, back("undo")]
        self.assertEqual(self.gap(*skipped), why)
        # Reached only after the procedure step failed.
        after_failure = [run("deploy", routes={"pass": {"goto": "report"}, "failed": {"goto": "health"}}),
                         check_live("health", ["deploy"]), report(), back("undo")]
        self.assertEqual(self.gap(*after_failure), why)
        # One declared result goes round the check.
        results = [run("deploy", result=["done", "nothing_to_do"], routes={"nothing_to_do": {"goto": "report"}}),
                   check_live("health", ["deploy"]), report(), back("undo")]
        self.assertEqual(self.gap(*results), why)
        # A changed approval (hash_changed) stops the step before it runs anything: no success, so no check needed.
        changed = [run("deploy", routes={"hash_changed": {"end": "plan_changed"}}), check_live("health", ["deploy"]),
                   report(), back("undo")]
        self.assertEqual(brain(gate("approve", "deploy.production"), *changed), ([], []))
        # Every success route that reaches the check, by any route, counts.
        for routes_ in ({"pass": {"goto": "health"}}, {}, {"pass": {"goto": "wait"}}):
            with self.subTest(routes=routes_):
                stages = [run("deploy", routes=routes_), ai("wait", ("read",), title="Wait"),
                          check_live("health", ["deploy"]), report(), back("undo")]
                self.assertEqual(brain(gate("approve", "deploy.production"), *stages), ([], []))

    def test_odd_shapes_never_crash_the_check(self):
        listed = {**run("deploy"), "stage_id": ["deploy"]}
        fail, _ = brain(gate("approve", "deploy.production"), listed, check_live("health", ["deploy"]), back("undo"))
        self.assertTrue(any(f.startswith(OFF) for f in fail))
        deep = "halt"
        for _ in range(3000):
            deep = {"goto": "deploy", "loop": "again", "else": deep}
        self.assertEqual(self.gap(run("deploy"), check_live("health", ["deploy"], deep), report(), back("undo")),
                         "every later step that confirms it ends the run when the check fails")

    def test_a_live_check_may_read_the_plan_the_procedure_runs(self):
        plan = ai("plan", ("read",))
        got = brain(plan, gate("approve", "deploy.production"), run("deploy", reads_stages=["plan"]),
                    check_live("health", ["plan"]), back("undo"))
        self.assertEqual(got, ([], []))

    def test_an_undo_procedure_is_checked_by_a_later_step_of_its_own_undo(self):
        got = brain(gate("approve", "deploy.production"), ai("build"), {**run("roll"), "only_on_fail": True},
                    {**check_live("rolled", ["roll"], None, of="roll"), "only_on_fail": True})
        self.assertEqual(got, ([], []))
        fail, _ = brain(gate("approve", "deploy.production"), {**run("roll"), "only_on_fail": True})
        self.assertTrue(any(f.startswith(OFF) for f in fail))

    def test_a_procedure_never_stands_in_for_a_call(self):
        merge = run("merge", key="forge.pr.merge.default")
        fail, _ = brain(gate("approve", "forge.pr.merge.default"), merge,
                        check_live("merged", ["merge"], of="merge"), back("undo"))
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


def plan(sid="plan", removes=None, **more):
    """A step that reads the machine-readable plan and says `removes` when anything would be deleted or replaced: its
    removes route is a person-only question by default."""
    if removes is None:
        removes = {"ask": {"choices": {"hand_over": {"goto": "report"}, "stop": "halt"}}}
    st = {**ai(sid, ("read", "bash"), title="Read the plan"), "result": ["no_removes", "removes"], **more}
    st["routes"] = {**({"removes": removes} if removes != "absent" else {}), **st.get("routes", {})}
    return st


APPLY = "{sid}: runs {key} by the recorded procedure, but "


class Removals(unittest.TestCase):
    """infra.apply, infra.apply.production and dns.apply can delete or replace what is live. A step that does one by
    the recorded procedure is reachable only through a plan step whose result `removes` is a question for a person,
    and that question does not lead on to the apply."""

    def flow(self, *before, key="infra.apply", apply=None, rest=None):
        apply = apply or run("apply", key=key)
        rest = rest if rest is not None else (check_live("verify", ["apply"], of="apply"), report(), back("undo"))
        return brain(*before, gate("approve", key), apply, *rest)

    def gap(self, *before, key="infra.apply", sid="apply", **more):
        fail, _ = self.flow(*before, key=key, **more)
        off = APPLY.format(sid=sid, key=key)
        self.assertEqual(len(fail), 1, fail)
        self.assertTrue(fail[0].startswith(off), fail)
        return fail[0][len(off):]

    def test_an_apply_after_a_person_only_removes_question_passes(self):
        for key in ("infra.apply", "infra.apply.production", "dns.apply"):
            for removes in (None, "ask", {"ask": {"choices": {"again": "retry", "stop": "halt"}}}):
                with self.subTest(key=key, removes=removes):
                    self.assertEqual(self.flow(plan(removes=removes), key=key), ([], []))

    def test_an_apply_with_no_plan_step_before_it_fails(self):
        for key in ("infra.apply", "infra.apply.production", "dns.apply"):
            with self.subTest(key=key):
                self.assertEqual(self.gap(key=key),
                                 "no earlier plan step declares result removes and asks a person about it")
        # deploy.production removes nothing by itself: it needs no plan step.
        fail, _ = self.flow(key="deploy.production")
        self.assertEqual(fail, [])

    def test_a_plan_step_that_does_not_ask_a_person_is_no_plan_step(self):
        no = "no earlier plan step declares result removes and asks a person about it"
        orc = {"ask": {"answers": "orchestrator", "choices": {"hand_over": {"goto": "report"}, "fix": {"goto": "plan"}}}}
        for removes in ("next", {"goto": "approve"}, orc, "absent", "halt"):
            with self.subTest(removes=removes):
                self.assertEqual(self.gap(plan(removes=removes)), no)
        # The result has to be declared: a removes route on a step that never says removes is never taken.
        quiet = {**plan(), "result": ["no_removes"]}
        self.assertEqual(self.gap(quiet), no)

    def test_a_removes_question_that_leads_on_to_the_apply_fails(self):
        for choice in ({"goto": "approve"}, {"goto": "apply"}, "next"):
            with self.subTest(choice=choice):
                removes = {"ask": {"choices": {"apply_anyway": choice, "stop": "halt"}}}
                self.assertEqual(self.gap(plan(removes=removes)),
                                 "a person's answer to plan's removes question can lead on to it")

    def test_a_way_round_the_plan_step_fails(self):
        skip = "the run can reach it without passing a plan step that asks a person about removes"
        around = {**ai("intro", ("read",)), "routes": {"pass": {"goto": "approve"}}}
        self.assertEqual(self.gap(around, plan()), skip)
        back_round = {**ai("intro", ("read",)), "routes": {"failed": {"goto": "approve"}}}
        self.assertEqual(self.gap(back_round, plan()), skip)
        # A later step that goes back to the apply runs it again on an old plan ...
        loop = {**report(), "routes": {"pass": {"goto": "apply"}}}
        for removes in (None, {"ask": {"choices": {"hand_over": "halt"}}}):
            with self.subTest(removes=removes):
                self.assertEqual(self.gap(plan(removes=removes),
                                          rest=(check_live("verify", ["apply"], of="apply"), loop, back("undo"))),
                                 "the run can come back to it without passing a plan step again")
        # ... and going back to the plan step does not.
        again = {**report(), "routes": {"pass": {"goto": "plan"}}}
        fail, _ = self.flow(plan(), rest=(check_live("verify", ["apply"], of="apply"), again, back("undo")))
        self.assertEqual(fail, [])

    def test_an_undo_step_does_not_apply_what_can_remove(self):
        fail, _ = brain(plan(), gate("approve", "infra.apply"), run("apply", key="infra.apply"),
                        check_live("verify", ["apply"], of="apply"), report(), back("undo"),
                        run("undo_apply", key="infra.apply", only_on_fail=True),
                        {**check_live("undo_verify", ["undo_apply"], of="undo_apply"), "only_on_fail": True})
        self.assertEqual(fail, [APPLY.format(sid="undo_apply", key="infra.apply") + "an undo step runs only after a "
                               "failure, never through a plan step's removes question"])

    def test_a_plan_steps_own_failures_do_not_lead_on_to_the_apply(self):
        for route, to in (("failed", {"goto": "approve"}), ("failed", "next"), ("revise", {"goto": "approve"}),
                          ("needs_approval", {"goto": "approve"}),
                          ("blocked", {"ask": {"answers": "orchestrator", "choices": {"on": {"goto": "approve"}}}})):
            with self.subTest(route=route):
                st = plan()
                st["routes"] = {**st["routes"], route: to}
                self.assertEqual(self.gap(st), f"plan's {route} route can lead on to it")
        # A failure that plans again is fine.
        st = plan()
        st["routes"] = {**st["routes"], "failed": {"ask": {"choices": {"again": "retry", "stop": "halt"}}}}
        self.assertEqual(self.flow(st), ([], []))

    def test_a_plan_step_that_may_be_skipped_is_no_plan_step(self):
        no = "no earlier plan step declares result removes and asks a person about it"
        for field, value in (("when", {"stage": "intro", "result": ["go"]}), ("for_each", {"stage": "intro"}),
                             ("finally", True), ("only_on_fail", True)):
            with self.subTest(field=field):
                self.assertEqual(self.gap(plan(**{field: value})), no)

    def test_a_stage_that_may_be_skipped_leads_past_itself(self):
        # The removes question goes to a stage whose `when` may not hold, and so on to the apply.
        skip = {**report(), "stage_id": "maybe", "when": {"stage": "plan", "result": ["removes"]}}
        removes = {"ask": {"choices": {"hand_over": {"goto": "maybe"}, "stop": "halt"}}}
        self.assertEqual(self.gap(plan(removes=removes), skip),
                         "a person's answer to plan's removes question can lead on to it")

    def test_a_finally_step_does_not_apply_what_can_remove(self):
        fail, _ = brain(plan(), gate("approve", "infra.apply"), run("apply", key="infra.apply"),
                        check_live("verify", ["apply"], of="apply"), report(),
                        {**run("last", key="dns.apply"), "finally": True}, back("undo"))
        self.assertIn(APPLY.format(sid="last", key="dns.apply") + "a finally step runs at every ending, never only "
                      "through a plan step's removes question", fail)

    def test_each_apply_has_a_plan_step_of_its_own(self):
        fail, _ = brain(plan(), gate("approve", "infra.apply"), run("apply", key="infra.apply"),
                        check_live("verify", ["apply"], of="apply"), gate("approve_dns", "dns.apply"),
                        run("apply_dns", key="dns.apply"), check_live("verify_dns", ["apply_dns"], of="apply_dns"),
                        report(), back("undo"))
        self.assertEqual(fail, [APPLY.format(sid="apply_dns", key="dns.apply") +
                                "the run can reach it after apply's infra.apply without passing a plan step again"])
        # Steps of one change set (lower the TTL, change the record, restore the TTL) share its plan.
        fail, _ = brain(plan(), gate("approve", "dns.apply"), run("lower", key="dns.apply"),
                        check_live("verify_lower", ["lower"], of="lower"), run("apply", key="dns.apply"),
                        check_live("verify", ["apply"], of="apply"), report(), back("undo"))
        self.assertEqual(fail, [])
        fail, _ = brain(plan(), gate("approve", "infra.apply"), run("apply", key="infra.apply"),
                        check_live("verify", ["apply"], of="apply"), plan("plan_dns"), gate("approve_dns", "dns.apply"),
                        run("apply_dns", key="dns.apply"), check_live("verify_dns", ["apply_dns"], of="apply_dns"),
                        report(), back("undo"))
        self.assertEqual(fail, [])

    def test_more_shapes(self):
        # A plan at stage 0 and the apply right after it; a choice whose goto has an else; a nested ask.
        self.assertEqual(self.flow(plan()), ([], []))
        for choice in ({"goto": "report", "else": {"goto": "approve"}},
                       {"ask": {"choices": {"go": {"goto": "approve"}, "stop": "halt"}}}):
            with self.subTest(choice=choice):
                removes = {"ask": {"choices": {"hand_over": choice, "stop": "halt"}}}
                self.assertEqual(self.gap(plan(removes=removes)),
                                 "a person's answer to plan's removes question can lead on to it")
        # Malformed routes or results make no plan step, and never crash.
        no = "no earlier plan step declares result removes and asks a person about it"
        for bad in ({"result": "removes"}, {"routes": ["removes"]}, {"routes": {"removes": 7}}):
            with self.subTest(bad=bad):
                self.assertEqual(self.gap({**plan(), **bad}), no)
        deep = "ask"
        for _ in range(1200):
            deep = {"goto": "plan", "else": deep}
        fail, _ = self.flow(plan(removes=deep))
        self.assertTrue(fail)


if __name__ == "__main__":
    unittest.main()

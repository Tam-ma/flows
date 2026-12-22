import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import approvals as a  # noqa: E402
import check  # noqa: E402
import standard as s  # noqa: E402

# A made-up slice of Desktop's action matrix: id -> (level, group).
MATRIX = a.Matrix({
    "dns.apply": (101, "deploy-control"),
    "deploy.production": (101, "deploy-control"),
    "deploy.dev": (70, "deploy-control"),
    "secret.rotate": (101, "secrets"),
    "pkg.publish.private": (90, "source-control-write"),
    "message.send.team": (85, "external-comms"),
    "tracker.doc.publish": (65, "external-comms"),
    "tracker.issue.create": (65, "issue-tracking"),
    "tracker.read": (3, "issue-tracking"),
    "forge.read": (3, "source-control-read"),
    "forge.pr.create": (65, "source-control-write"),
    "forge.pr.merge.default": (95, "source-control-write"),
    "git.push": (60, "source-control-write"),
    "git.merge.local": (40, "source-control-write"),
    "git.commit": (30, "source-control-write"),
    "cloud.read.production": (60, "code-read"),
    "env.observe.read": (70, "deploy-control"),
    "doc.accept.plan": (45, "review-and-acceptance"),
})


def ai(sid, tools=("read",), ask=None, title="Do the work", brief=None, done=True, **more):
    st = {"stage_id": sid, "title": title, "role": "developer", "kind": "work", "allowed_tools": list(tools), **more}
    if done:
        st.update(proof_kind="document", acceptance_checks=["the document names every record changed"])
    if brief:
        st["brief"] = brief
    if ask:
        st["human_approval_action"] = ask
    return st


def gate(sid, key):
    return {"stage_id": sid, "title": "Approve", "role": "orchestrator", "kind": "gate", "human_approval_action": key}


def bk(sid, key):
    return {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "action_key": key}


def flow(*stages, fid="made-up", version="1.0.0", name="A flow", description="Does a thing."):
    return {"definitionId": fid, "name": name, "description": description,
            "customProperties": {"tamma:flowVersion": version,
                                 "tamma:catalogSpec": {"workflow_id": fid, "stages": list(stages)}}}


def brain(*stages, **kw):
    return s.brain_findings(flow(*stages, **kw), MATRIX)


def rule(found, name):
    return [f for f in found if f.startswith(name + ": ")]


LOOK = ai("inspect_zone", ["read", "cloud_read_production"])
CHECK = ai("verify_records", ["read", "cloud_read_production"])


class Understand(unittest.TestCase):
    def test_an_outside_change_needs_an_earlier_step_that_reads_its_target(self):
        fail, _ = brain(gate("ok", "dns.apply"), ai("apply", ["read", "dns_apply"]), CHECK)
        self.assertEqual(rule(fail, "understand"),
                         ["understand: apply: does dns.apply with no earlier step that identifies and reads its target"])
        self.assertEqual(rule(brain(ai("look", ["read", "cloud_read_production"]), gate("ok", "dns.apply"),
                                    ai("apply", ["read", "dns_apply"]), CHECK)[0], "understand"), [])

    def test_a_step_named_for_identifying_counts_and_a_later_one_does_not(self):
        self.assertEqual(rule(brain(ai("identify_target"), gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0],
                              "understand"), [])
        self.assertEqual(len(rule(brain(gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "understand")), 1)

    def test_a_called_understand_or_preflight_sub_flow_counts(self):
        call = {"stage_id": "learn", "title": "Learn", "kind": "work", "sub_flow": {"workflow_id": "understand-target"}}
        self.assertEqual(rule(brain(call, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "understand"), [])

    def test_a_change_inside_the_repo_or_a_read_needs_none(self):
        self.assertEqual(brain(ai("pr_step", ["forge_read"]), bk("pr", "forge.pr.create")), ([], []))
        self.assertEqual(brain(bk("merge", "git.merge.local")), ([], []))
        self.assertEqual(brain(ai("observe", ["env_observe_read"])), ([], []))

    def test_a_team_doc_or_comment_is_not_outside_and_a_send_reads_the_tracker(self):
        self.assertEqual(rule(brain(bk("store", "tracker.doc.publish"))[0], "understand"), [])
        fail, _ = brain(gate("ok", "message.send.team"), bk("send", "message.send.team"))
        self.assertEqual(rule(fail, "understand"),
                         ["understand: send: does message.send.team with no earlier step that identifies and reads its target"])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), bk("send", "message.send.team")),
                         ([], []))

    def test_a_release_reads_the_forge(self):
        fail, _ = brain(ai("look", ["forge_read"]), gate("ok", "pkg.publish.private"), bk("publish", "pkg.publish.private"),
                        CHECK)
        self.assertEqual(rule(fail, "understand"), [])


class Verify(unittest.TestCase):
    def test_an_outside_change_needs_a_later_step_that_verifies_it(self):
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]))
        self.assertEqual(rule(fail, "verify"), ["verify: apply: does dns.apply with no later step that verifies the result"])
        self.assertEqual(rule(brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "verify"), [])

    def test_a_step_named_for_verifying_counts_and_an_earlier_one_does_not(self):
        self.assertEqual(rule(brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]),
                                    ai("confirm_resolution", ["read"]))[0], "verify"), [])
        self.assertEqual(len(rule(brain(LOOK, ai("check_first"), gate("ok", "dns.apply"), ai("apply", ["dns_apply"]))[0],
                                  "verify")), 1)

    def test_a_word_inside_another_is_no_verification(self):
        fail, _ = brain(ai("look", ["forge_read"]), gate("ok", "pkg.publish.private"), bk("publish", "pkg.publish.private"),
                        ai("write_provenance_record"))
        self.assertEqual(len(rule(fail, "verify")), 1)

    def test_a_send_is_its_own_evidence(self):
        self.assertEqual(rule(brain(gate("ok", "message.send.team"), bk("send", "message.send.team"))[0], "verify"), [])


class Failure(unittest.TestCase):
    def test_full_without_on_fail_is_a_warning_that_needs_the_feature(self):
        fail, warn = brain(LOOK, gate("ok", "deploy.production"), ai("deploy", ["deploy_production"]), CHECK)
        self.assertEqual(rule(fail, "failure"), [])
        self.assertEqual(warn, ["failure: deploy: changes production, data, access, money or releases; with no on_fail a "
                                "failed stage retries and escalates (needs the on-fail feature)"])

    def test_a_dev_deploy_or_a_send_needs_no_failure_route(self):
        self.assertEqual(brain(LOOK, gate("ok", "deploy.dev"), ai("deploy", ["deploy_dev"]), CHECK)[1], [])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), bk("send", "message.send.team"))[1], [])

    def test_an_on_fail_route_goes_forward_to_a_stage(self):
        undo = ai("undo_change", ["dns_apply"], only_on_fail=True)
        ok = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "undo_change"}), CHECK, undo)
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "inspect_zone"}), CHECK)
        self.assertEqual(rule(fail, "failure"), ["failure: apply: its on_fail goes back to inspect_zone; a failure route goes forward"])
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "gone"}), CHECK)
        self.assertEqual(rule(fail, "failure"), ["failure: apply: its on_fail goes to gone, which is no stage"])
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "verify_records"}), CHECK)
        self.assertEqual(rule(fail, "failure"),
                         ["failure: apply: its on_fail goes to verify_records, which is not an undo stage (only_on_fail)"])

    def test_full_has_only_a_goto(self):
        for route in ("halt", "escalate", {"goto": "x", "then": "y"}):
            fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail=route), CHECK)
            self.assertEqual(rule(fail, "failure"), ['failure: apply: its on_fail is not {"goto": <stage>}, the only form Full has'])

    def test_in_lite_a_stop_or_an_escalation_is_a_route(self):
        for route in ("halt", "escalate"):
            self.assertIsNone(s.failure_route({"on_fail": route}, ["a"], 0))
        self.assertEqual(s.failure_route({"on_fail": "complete"}, ["a"], 0),
                         "its on_fail neither stops, escalates nor goes to an undo stage")
        self.assertEqual(s.failure_route({"on_fail": {"goto": "a"}}, ["a", "b"], 1),
                         "its on_fail goes back to a; a failure route goes forward")

    def test_a_retry_counts_by_where_it_ends(self):
        self.assertIsNone(s.failure_route({"on_fail": "retry", "on_exhausted": "escalate"}, ["a"], 0))
        self.assertIsNotNone(s.failure_route({"on_fail": "retry", "on_exhausted": "complete"}, ["a"], 0))
        self.assertIsNotNone(s.failure_route({"on_fail": "retry"}, ["a"], 0))
        self.assertIsNotNone(s.failure_route({"on_fail": "complete", "on_exhausted": {"goto": "b"}}, ["a", "b"], 0))


class Undo(unittest.TestCase):
    """Full's undo stages, engine 4 (Tam-ma/tamma#792)."""

    def apply(self, undo_a, undo_b):
        """Two changes, each with its own undo: one after the first change's check, one at the end."""
        return brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "undo_a"}), CHECK,
                     *undo_a, ai("move", ["dns_apply"], on_fail={"goto": "undo_b"}), CHECK | {"stage_id": "verify_move"},
                     *undo_b)

    def test_an_undo_reads_no_stage_of_another_undo(self):
        a1 = ai("undo_a", only_on_fail=True)
        b1 = ai("undo_b", only_on_fail=True, reads_stages=["move", "undo_a"])
        self.assertEqual(rule(self.apply([a1], [b1])[0], "failure"), ["failure: undo_b: reads undo_a, which belongs to another undo"])
        # Undo stages that follow each other are one undo, as in the engine.
        a2 = ai("undo_a2", only_on_fail=True, reads_stages=["undo_a"])
        self.assertEqual(rule(self.apply([a1, a2], [ai("undo_b", only_on_fail=True)])[0], "failure"), [])

    def test_a_normal_stage_reads_no_undo_stage(self):
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "undo"}),
                        ai("undo", only_on_fail=True), ai("verify_records", ["cloud_read_production"], reads_stages=["undo"]))
        self.assertIn("failure: verify_records: reads undo, which runs only after a failure", fail)

    def test_an_undo_with_an_action_is_proven_done_and_has_no_on_fail(self):
        undo = bk("undo_a", "dns.apply") | {"only_on_fail": True, "on_fail": {"goto": "x"}}
        fail, _ = self.apply([undo], [ai("undo_b", only_on_fail=True)])
        self.assertEqual(rule(fail, "failure"), [
            "failure: undo_a: an undo stage has no on_fail; a failed undo stops the run",
            "failure: undo_a: an undo stage with an action counts only when the action is done; its proof_kind is action_done"])
        undo = bk("undo_a", "dns.apply") | {"only_on_fail": True, "proof_kind": "action_done"}
        self.assertEqual(rule(self.apply([undo], [ai("undo_b", only_on_fail=True)])[0], "failure"), [])

    def test_a_bookkeeping_step_desktop_asks_for_with_no_earlier_gate_is_a_warning(self):
        ask = bk("send", "message.send.team") | {"human_approval_action": "message.send.team", "proof_kind": "action_done"}
        fail, warn = brain(ai("who", ["tracker_read"]), ask)
        self.assertEqual(fail, [])
        self.assertEqual(warn, ["approval: send: does message.send.team, which Desktop asks approval for at run time, with no "
                                "earlier gate for it; an answer still needing approval now ends the run"])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), ask), ([], []))
        self.assertEqual(brain(bk("pr", "forge.pr.create")), ([], []))  # Desktop runs it unasked at the default dial


class Result(unittest.TestCase):
    def test_a_work_step_states_its_proof_and_its_checks(self):
        fail, _ = brain(ai("draft", done=False))
        self.assertEqual(fail, ["result: draft: has no proof_kind (what it produces)",
                                "result: draft: has no acceptance_checks (what counts as done)"])
        self.assertEqual(brain(ai("draft", acceptance_checks=[" "], proof_kind="document", done=False))[0],
                         ["result: draft: has no acceptance_checks (what counts as done)"])

    def test_a_vote_states_its_checks_and_a_gate_or_bookkeeping_step_neither(self):
        vote = {"stage_id": "vote", "title": "Vote", "role": "reviewer", "kind": "review_vote", "allowed_tools": ["read"]}
        self.assertEqual(brain(vote)[0], ["result: vote: has no acceptance_checks (what counts as done)"])
        self.assertEqual(brain(gate("ok", "doc.accept.plan"), bk("pr", "forge.pr.create")), ([], []))

    def test_a_lite_stage_states_its_checks_and_names_a_product(self):
        doc = {"workflows": [{"workflow_id": "w", "title": "Plan", "stages": [
            {"stage_id": "plan", "kind": "work", "title": "Plan", "requires": {"documents": ["plan"]},
             "acceptance_checks": ["the plan names each file"]},
            {"stage_id": "think", "kind": "work", "title": "Think", "requires": {}, "acceptance_checks": []},
            {"stage_id": "ship", "kind": "deliver", "title": "Push the branch", "acceptance_checks": ["reported"],
             "exact_calls": [{"type": "git_action", "action_key": "push"}]}]}]}
        fail, warn = s.findings("lite", doc, MATRIX)
        self.assertEqual(fail, ["result: w/think: has no acceptance_checks (what counts as done)"])
        self.assertEqual(warn, ["result: w/think: names no product the engine checks (requires.documents, tests_pass, "
                                "lint_pass, a verify gate or a changing git action)"])


class Promises(unittest.TestCase):
    def test_a_flow_promise_needs_a_step_that_does_it(self):
        fail, _ = brain(ai("triage", ["tracker_read"]), description="Scan the logs, and file follow-up issues.")
        self.assertEqual(fail, ["promises: the flow's name or description promises to file an issue, and no step does it"])
        self.assertEqual(brain(ai("triage", ["tracker_read"]), bk("file", "tracker.issue.create"),
                               description="Scan the logs, and file follow-up issues."), ([], []))

    def test_a_noun_an_aside_or_a_negation_promises_nothing(self):
        for text in ("Audit deploy keys, post-apply checks.", "Spike: never pushes or merges.",
                     "Phase 2 (Publish): draft the notes.", "Review indexing, and rollback safety."):
            self.assertEqual(s.promises(text), [], text)
        self.assertEqual(s.promises("Sync the branch, re-run tests, and push."), ["push"])

    def test_a_step_that_says_it_publishes_has_the_action(self):
        fail, _ = brain(ai("look", ["forge_read"]), ai("ship", ["read", "forge_read"], ask="pkg.publish.private",
                                                         brief="Check the version. Publishes the package."), CHECK)
        self.assertIn("promises: ship: says it will publish, and none of its own actions does it", fail)
        self.assertFalse(rule(brain(ai("look", ["forge_read"]), ai("ship", ["pkg_publish_private"], ask="pkg.publish.private",
                                                                   brief="Publishes the package."), CHECK)[0], "promises"))

    def test_a_step_approvals_already_names_is_not_named_twice(self):
        fail, _ = a.brain_findings(flow(ai("notes", ["read"], title="Publish the notes")), MATRIX)
        self.assertEqual(len(fail), 1)
        self.assertEqual(rule(brain(ai("notes", ["read"], title="Publish the notes"))[0], "promises"), [])

    def test_a_change_with_only_read_tools_is_a_promise_no_step_keeps(self):
        fail, _ = brain(ai("update_register", ["read", "tracker_read"], title="Update the risk register"))
        self.assertEqual(fail, ["promises: update_register: its title says it will update, and every tool it has only reads"])
        self.assertEqual(brain(ai("update_register", ["read", "write"], title="Update the risk register")), ([], []))
        self.assertEqual(brain(ai("report", ["read"], title="Write the report")), ([], []))

    def test_a_lite_title_promise_needs_its_git_action(self):
        doc = {"workflows": [{"workflow_id": "w", "title": "Fix it, then open a pull request", "stages": [
            {"stage_id": "fix", "kind": "work", "title": "Fix it", "requires": {"documents": ["patch"]},
             "acceptance_checks": ["tests pass"], "exact_calls": [{"type": "provider_turn", "allowed_tools": ["read_file", "edit_file"]}]},
            {"stage_id": "close", "kind": "work", "title": "Close the issue", "requires": {"documents": ["summary"]},
             "acceptance_checks": ["closed"], "exact_calls": [{"type": "provider_turn", "allowed_tools": ["read_file", "search"]}]}]}]}
        fail, _ = s.findings("lite", doc, MATRIX)
        self.assertEqual(fail, ["promises: w/close: its title says it will close, and every tool it has only reads",
                                "promises: w: its title promises to open a pull request, and no stage does it"])
        doc["workflows"][0]["stages"].append({"stage_id": "open_pr", "kind": "deliver", "title": "Open the pull request",
                                              "acceptance_checks": ["reported"],
                                              "exact_calls": [{"type": "git_action", "action_key": "open_pull_request"}]})
        self.assertEqual(len(s.findings("lite", doc, MATRIX)[0]), 1)


class NoLeaks(unittest.TestCase):
    def test_findings_name_no_text_from_the_file(self):
        secret = "SECRET-TEXT"
        fail, warn = brain(ai("x " + secret, ["dns_apply"], title="Update " + secret, brief="Publish " + secret, done=False,
                              on_fail={"goto": "gone " + secret}),
                           ai("y", ["tracker_read"], title="Assign " + secret), name="Deploy " + secret,
                           description=f"{secret}, file {secret} issues, and push.")
        self.assertTrue(fail)
        self.assertNotIn("SECRET", json.dumps([fail, warn]))
        doc = {"workflows": [{"workflow_id": "w " + secret, "title": "Open a PR " + secret, "stages": [
            {"stage_id": "s " + secret, "kind": "work", "title": "Close " + secret}]}]}
        fail, warn = s.findings("lite", doc, MATRIX)
        self.assertTrue(fail)
        self.assertNotIn("SECRET", json.dumps([fail, warn]))

    def test_a_malformed_spec_is_left_to_approvals(self):
        self.assertEqual(s.brain_findings({"customProperties": {"tamma:catalogSpec": "{"}}, MATRIX), ([], []))
        self.assertEqual(s.brain_findings({"customProperties": {"tamma:catalogSpec": {"stages": "x"}}}, MATRIX), ([], []))
        self.assertEqual(s.findings("shared", {}, MATRIX), ([], []))


class InTheCheck(unittest.TestCase):
    def tree(self, *flows):
        return {f"brain/{d['definitionId']}/{d['customProperties']['tamma:flowVersion']}.json": json.dumps(d).encode()
                for d in flows}

    def test_a_new_version_fails_a_published_one_is_a_note_and_so_is_a_warning(self):
        thin = flow(ai("draft", done=False), fid="thin")
        base = self.tree(thin)
        deploy = flow(LOOK, gate("ok", "deploy.production"), ai("deploy", ["deploy_production"]), CHECK, fid="ship")
        head = {**base, **self.tree(flow(ai("draft", done=False), fid="new-thin"), deploy)}
        fail, notes = check.approval_problems(base, head, MATRIX)
        self.assertEqual(fail, ["brain/new-thin/1.0.0.json: result: draft: has no proof_kind (what it produces)",
                                "brain/new-thin/1.0.0.json: result: draft: has no acceptance_checks (what counts as done)"])
        self.assertEqual(notes, ["brain/ship/1.0.0.json: warning: failure: deploy: changes production, data, access, money "
                                 "or releases; with no on_fail a failed stage retries and escalates (needs the on-fail feature)",
                                 "brain/thin/1.0.0.json (published): result: draft: has no proof_kind (what it produces)",
                                 "brain/thin/1.0.0.json (published): result: draft: has no acceptance_checks (what counts as done)"])
        # A published version's warnings are notes too.
        fail, notes = check.approval_problems(head, head, MATRIX)
        self.assertEqual(fail, [])
        self.assertIn("brain/ship/1.0.0.json (published): warning: failure: deploy: changes production, data, access, money "
                      "or releases; with no on_fail a failed stage retries and escalates (needs the on-fail feature)", notes)

    def test_the_command_runs_both_rule_sets(self):
        root = Path(__file__).resolve().parent.parent
        self.assertIn("standard.findings(", (root / "tools/check.py").read_text())


if __name__ == "__main__":
    unittest.main()

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import approvals as a  # noqa: E402
import check  # noqa: E402
import features  # noqa: E402
import standard as s  # noqa: E402

# A made-up slice of Desktop's action matrix: id -> (level, group).
MATRIX = a.Matrix({
    "dns.apply": (101, "deploy-control"),
    "deploy.production": (101, "deploy-control"),
    "deploy.rollback.production": (101, "deploy-control"),
    "deploy.dev": (70, "deploy-control"),
    "secret.rotate": (101, "secrets"),
    "db.migrate.production": (101, "command-execution"),
    "db.read.production": (90, "code-read"),
    "pkg.publish.private": (90, "source-control-write"),
    "message.send.team": (85, "external-comms"),
    "message.read": (40, "code-read"),
    "tracker.doc.publish": (65, "external-comms"),
    "tracker.issue.create": (65, "issue-tracking"),
    "tracker.read": (3, "issue-tracking"),
    "forge.read": (3, "source-control-read"),
    "git.read": (0, "source-control-read"),
    "forge.pr.create": (65, "source-control-write"),
    "forge.pr.merge.default": (95, "source-control-write"),
    "forge.pr.merge.non_default": (80, "source-control-write"),
    "git.push": (60, "source-control-write"),
    "git.merge.local": (40, "source-control-write"),
    "git.commit": (30, "source-control-write"),
    "cloud.read.production": (60, "code-read"),
    "env.observe.read": (70, "deploy-control"),
    "fs.read": (0, "code-read"),
    "web.fetch": (30, "code-read"),
    "web.search": (30, "code-read"),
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


def gate(sid, key, **more):
    return {"stage_id": sid, "title": "Approve", "role": "orchestrator", "kind": "gate", "human_approval_action": key, **more}


def bk(sid, key, **more):
    return {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "action_key": key,
            "proof_kind": "action_done", **more}


def undo(sid, tools=("read",), **more):
    return ai(sid, tools, only_on_fail=True, **more)


def flow(*stages, fid="made-up", version="1.0.0", name="A flow", description="Does a thing.", **spec):
    return {"definitionId": fid, "name": name, "description": description,
            "customProperties": {"tamma:flowVersion": version,
                                 "tamma:catalogSpec": {"workflow_id": fid, "stages": list(stages), **spec}}}


def lift(stages):
    """The stages without the by_procedure and confirms a test writes on them for short, and the procedure facts they
    make, {stage id: {field: value}}, as procedure-steps.json keeps them beside the flow."""
    steps, out = {}, []
    for st in stages:
        st = dict(st)
        for f in ("by_procedure", "confirms", "held"):
            if isinstance(st.get("stage_id"), str) and st.get(f) is not None:
                steps.setdefault(st["stage_id"], {})[f] = st.pop(f)
        out.append(st)
    return out, steps


def brain_all(*stages, **kw):
    stages, steps = lift(stages)
    return s.brain_findings(flow(*stages, **kw), MATRIX, steps=steps)


def brain(*stages, **kw):
    """The findings but the denied rule's, which nearly every acting stage of a short example has: Stops reads it."""
    fail, warn = brain_all(*stages, **kw)
    return [f for f in fail if not f.startswith("stops: ")], warn


def rule(found, name):
    return [f for f in found if f.startswith(name + ": ")]


def lite(*stages, title="A playbook"):
    return s.findings("lite", {"workflows": [{"workflow_id": "w", "title": title, "stages": list(stages)}]}, MATRIX)


def lstage(sid, title="Plan the change", checks=("the plan names each file it changes",), docs=("plan",), **more):
    return {"stage_id": sid, "kind": "work", "title": title, "acceptance_checks": list(checks),
            "requires": {"documents": list(docs)} if docs else {}, **more}


LOOK = ai("inspect_zone", ["read", "cloud_read_production"])
CHECK = ai("verify_records", ["read", "cloud_read_production"])
FORGE = ai("check_merge", ["forge_read"])
READBACK = ai("read_back", ["message_read"])


class Understand(unittest.TestCase):
    def test_an_outside_change_needs_an_earlier_step_that_reads_its_target(self):
        fail, _ = brain(gate("ok", "dns.apply"), ai("apply", ["read", "dns_apply"]), CHECK)
        self.assertEqual(rule(fail, "understand"),
                         ["understand: apply: does dns.apply with no earlier step that reads its target (environment)"])
        self.assertEqual(rule(brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "understand"), [])

    def test_review_6_a_step_on_another_target_or_only_named_for_it_does_not_count(self):
        # A read of local notes, a production deploy, then a spelling check: only the failure warning used to fire.
        notes = ai("identify_target", ["read", "fs_read"])
        spelling = ai("verify_spelling", ["read", "grep"])
        fail, _ = brain(notes, gate("ok", "deploy.production"), ai("deploy", ["deploy_production"]), spelling)
        self.assertEqual(rule(fail, "understand"),
                         ["understand: deploy: does deploy.production with no earlier step that reads its target (environment)"])
        self.assertEqual(rule(fail, "verify"),
                         ["verify: deploy: does deploy.production with no later step that reads its target (environment)"])
        # A database read before a deploy is another target.
        fail, _ = brain(ai("look", ["db_read_production"]), gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"]), CHECK)
        self.assertEqual(len(rule(fail, "understand")), 1)
        # Before a change the web is documentation; after it, a fetch of the live endpoint is evidence.
        fail, _ = brain(ai("docs", ["web_fetch"]), gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), ai("probe", ["web_fetch"]))
        self.assertEqual(len(rule(fail, "understand")), 1)
        self.assertEqual(rule(fail, "verify"), [])

    def test_a_database_change_reads_the_database(self):
        fail, _ = brain(ai("count_rows", ["db_read_production"]), gate("ok", "db.migrate.production"),
                        ai("migrate", ["db_migrate_production"]), ai("recount", ["db_read_production"]))
        self.assertEqual(rule(fail, "understand") + rule(fail, "verify"), [])

    def test_a_called_understand_or_preflight_sub_flow_counts(self):
        call = {"stage_id": "learn", "title": "Learn", "kind": "work", "sub_flow": {"workflow_id": "understand-target"}}
        self.assertEqual(rule(brain(call, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "understand"), [])

    def test_an_undo_stage_does_not_count_as_understanding(self):
        fail, _ = brain(ai("first", ["dns_apply"], on_fail={"goto": "undo_look"}), undo("undo_look", ["cloud_read_production"]),
                        gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)
        self.assertIn("understand: apply: does dns.apply with no earlier step that reads its target (environment)", fail)

    def test_a_change_inside_the_repo_or_a_read_needs_nothing(self):
        self.assertEqual(brain(ai("pr_step", ["forge_read"]), bk("pr", "forge.pr.create")), ([], []))
        self.assertEqual(brain(bk("merge", "git.merge.local")), ([], []))
        self.assertEqual(brain(ai("observe", ["env_observe_read"])), ([], []))

    def test_a_send_reads_the_tracker_or_messages_first(self):
        fail, _ = brain(gate("ok", "message.send.team"), bk("send", "message.send.team"), READBACK)
        self.assertEqual(rule(fail, "understand"),
                         ["understand: send: does message.send.team with no earlier step that reads its target (messages)"])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), bk("send", "message.send.team"),
                               READBACK), ([], []))

    def test_a_release_reads_the_forge(self):
        fail, _ = brain(ai("look", ["forge_read"]), gate("ok", "pkg.publish.private"), bk("publish", "pkg.publish.private"),
                        ai("check_registry", ["web_fetch"]))
        self.assertEqual(rule(fail, "understand") + rule(fail, "verify"), [])


class Verify(unittest.TestCase):
    def test_codex_3_a_web_search_does_not_verify_a_publish(self):
        look = ai("look", ["forge_read"])
        publish = (gate("ok", "pkg.publish.private"), bk("publish", "pkg.publish.private"))
        fail, _ = brain(look, *publish, ai("search_registry", ["web_search"]))
        self.assertEqual(rule(fail, "verify"),
                         ["verify: publish: does pkg.publish.private with no later step that reads its target (release)"])
        fail, _ = brain(look, *publish, ai("fetch_registry", ["web_fetch"]))
        self.assertEqual(rule(fail, "verify"), [])

    def test_an_outside_change_needs_a_later_step_that_reads_its_target(self):
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]))
        self.assertEqual(rule(fail, "verify"),
                         ["verify: apply: does dns.apply with no later step that reads its target (environment)"])
        self.assertEqual(rule(brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]), CHECK)[0], "verify"), [])

    def test_a_step_only_named_for_verifying_and_an_earlier_one_do_not_count(self):
        self.assertEqual(len(rule(brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]),
                                        ai("confirm_resolution", ["read"]))[0], "verify")), 1)
        self.assertEqual(len(rule(brain(LOOK, CHECK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"]))[0], "verify")), 1)

    def test_review_4_a_merge_needs_a_later_check(self):
        fail, _ = brain(gate("ok", "forge.pr.merge.default"), bk("merge", "forge.pr.merge.default"))
        self.assertEqual(fail, ["verify: merge: does forge.pr.merge.default with no later step that reads its target (forge)"])
        self.assertEqual(brain(gate("ok", "forge.pr.merge.default"), bk("merge", "forge.pr.merge.default"), FORGE), ([], []))

    def test_review_4_a_push_needs_a_later_check(self):
        fail, _ = brain(bk("push", "git.push"))
        self.assertEqual(fail, ["verify: push: does git.push with no later step that reads its target (forge)"])
        self.assertEqual(brain(bk("push", "git.push"), FORGE), ([], []))

    def test_review_4_a_send_is_read_back(self):
        fail, _ = brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), bk("send", "message.send.team"))
        self.assertEqual(fail, ["verify: send: does message.send.team with no later step that reads its target (messages)"])
        # A team comment is no outside change, but it is still an acting step.
        fail, _ = brain(bk("store", "tracker.doc.publish"))
        self.assertEqual(fail, ["verify: store: does tracker.doc.publish with no later step that reads its target (messages)"])
        self.assertEqual(brain(bk("store", "tracker.doc.publish"), ai("reread", ["tracker_read"])), ([], []))

    def test_a_step_that_changes_nothing_remote_needs_no_check(self):
        self.assertEqual(brain(bk("pr", "forge.pr.create"), bk("commit", "git.commit")), ([], []))

    def test_an_undo_stage_neither_needs_nor_gives_a_check(self):
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "check_undo"}),
                        undo("check_undo", ["cloud_read_production"]))
        self.assertEqual(rule(fail, "verify"),
                         ["verify: apply: does dns.apply with no later step that reads its target (environment)"])
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "put_back"}), CHECK,
                        bk("put_back", "dns.apply", only_on_fail=True))
        self.assertEqual(rule(fail, "verify"), [])


class Failure(unittest.TestCase):
    def test_full_without_on_fail_is_a_warning_that_needs_the_feature(self):
        fail, warn = brain(LOOK, gate("ok", "deploy.production"), ai("deploy", ["deploy_production"]), CHECK)
        self.assertEqual(rule(fail, "failure"), [])
        self.assertEqual(warn, ["failure: deploy: changes production, data, access, money or releases; with no on_fail a "
                                "failed stage retries and escalates (needs the on-fail feature)"])

    def test_a_dev_deploy_or_a_send_needs_no_failure_route(self):
        self.assertEqual(brain(LOOK, gate("ok", "deploy.dev"), ai("deploy", ["deploy_dev"]), CHECK)[1], [])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), bk("send", "message.send.team"),
                               READBACK)[1], [])

    def test_an_on_fail_route_goes_forward_to_an_undo_stage(self):
        ok = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "undo_change"}), CHECK,
                   undo("undo_change", ["dns_apply"]))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        for to, why in (("gone", "its on_fail.goto names no stage"),
                        ("verify_records", "its on_fail.goto goes to stage 4, which is not an undo stage (only_on_fail)")):
            fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": to}), CHECK)
            self.assertIn(f"failure: apply: {why}", fail)

    def test_a_routed_failure_to_an_undo_stage_is_its_on_fail(self):
        """Engine 5: in a version with routes, routes.failed (or denied, timed_out) to an undo stage is the same route."""
        ok = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], routes={"pass": "next", "failed": {"goto": "undo_change"}}),
                   CHECK, undo("undo_change", ["dns_apply"]))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        for key in ("denied", "timed_out"):
            ok = brain(ai("write", routes={"pass": "next", key: {"goto": "put_back"}}), undo("put_back"))
            self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        # Each failure key reaches its own undo stage, not only the first one routed.
        ok = brain(ai("write", routes={"pass": "next", "failed": {"goto": "tidy_b"}, "denied": {"goto": "tidy_a"}}),
                   undo("tidy_a"), undo("tidy_b"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        # A routed failure to a normal stage is no failure route, and leaves the undo block unreached.
        fail, warn = brain(ai("write", routes={"pass": "next", "failed": {"goto": "tidy"}}), ai("tidy"), undo("put_back"))
        self.assertEqual(fail, ["failure: put_back: an undo stage no on_fail leads to"])

    def test_a_persons_choice_to_an_undo_stage_reaches_it(self):
        """tamma lets failed, denied and timed_out, and the choices of an ask under them, go to a later undo stage
        (ValidateGoto, CatalogFlowPolicy.Routes.cs:731-741), and its graph walk counts an ask's choices as ways on
        (:996), so the stage is reached (:774); UndoOf (:355) is the run-time twin for failed. A choice to the undo stage
        reaches it, however deep the ask sits."""
        person = {"ask": {"timeout": "none", "choices": {"retry": "retry", "restore": {"goto": "put_back"}}}}
        for key, route in (("failed", person),
                           ("denied", person),
                           ("timed_out", person),
                           ("failed", {"ask": {"answers": "orchestrator", "timeout": "none", "choices": {
                               "retry": {"goto": "write", "loop": "retries", "else": person}, "ask_person": person}}})):
            ok = brain(ai("write", routes={"pass": "next", key: route}), undo("put_back"))
            self.assertEqual(rule(ok[0] + ok[1], "failure"), [], (key, route))
        # Deeper than any fixed cap: 25 asks inside one another, and a long else chain.
        deep = {"goto": "put_back"}
        for _ in range(25):
            deep = {"ask": {"timeout": "none", "choices": {"retry": "retry", "on": deep}}}
        ok = brain(ai("write", routes={"pass": "next", "failed": deep}), undo("put_back"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        chain = {"goto": "put_back"}
        for _ in range(30):
            chain = {"goto": "write", "loop": "retries", "else": chain}
        ok = brain(ai("write", routes={"pass": "next", "failed": chain}), undo("put_back"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        # A route with both an else and an ask: both are followed, as the engine's walk does.
        both = {"ask": {"timeout": "none", "choices": {"retry": "retry"}}, "else": {"goto": "put_back"}}
        ok = brain(ai("write", routes={"pass": "next", "failed": both}), undo("put_back"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        # A choice that accepts open findings (engine 23) is a goto like any other.
        accepts = {"ask": {"timeout": "none", "choices": {"retry": "retry", "restore": {"goto": "put_back", "accepts_open_findings": True}}}}
        ok = brain(ai("write", routes={"pass": "next", "failed": accepts}), undo("put_back"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        # A malformed goto reaches nothing and is no error, in a choice or in the route itself: a goto that is not a
        # stage name, or one with a field a goto does not have.
        for bad in ({"goto": {"x": 1}}, {"goto": ["put_back"]}, {"goto": 3}, {"goto": None}, {"goto": "put_back", "bogus": 1}):
            for route in ({"ask": {"timeout": "none", "choices": {"retry": "retry", "restore": bad}}}, bad):
                fail, _ = brain(ai("write", routes={"pass": "next", "failed": route}), undo("put_back"))
                self.assertIn("failure: put_back: an undo stage no on_fail leads to", fail, route)
        # An ask with no choices reaches nothing.
        fail, _ = brain(ai("write", routes={"pass": "next", "failed": {"ask": {"timeout": "none"}}}), undo("put_back"))
        self.assertIn("failure: put_back: an undo stage no on_fail leads to", fail)
        # An undo stage before the stage whose choice names it is not reached by it (the engine: "must come later").
        fail, _ = brain(ai("first"), undo("put_back"), ai("write", routes={"pass": "next", "failed": person}))
        self.assertIn("failure: put_back: an undo stage no on_fail leads to", fail)
        # The routes of an undo stage lead nowhere else (the engine allows only next, escalate or halt there).
        fail, _ = brain(ai("write", routes={"pass": "next", "failed": {"goto": "put_back"}}),
                        undo("put_back", routes={"pass": "next", "failed": {"ask": {"timeout": "none", "choices": {
                            "retry": "retry", "more": {"goto": "tidy_more"}}}}}), ai("between"), undo("tidy_more"))
        self.assertIn("failure: tidy_more: an undo stage no on_fail leads to", fail)
        # A choice that goes elsewhere still leaves the undo block unreached.
        fail, _ = brain(ai("write", routes={"pass": "next", "failed": {"ask": {"timeout": "none", "choices": {
            "retry": "retry", "on": {"goto": "tidy"}}}}}), ai("tidy"), undo("put_back"))
        self.assertEqual(fail, ["failure: put_back: an undo stage no on_fail leads to"])

    def test_a_production_change_whose_failed_ask_reaches_undo_keeps_the_warning(self):
        """The undo stage is reached (undo_routes), but the failed route is an ask, not a goto to it, so the stage has
        no on_fail of its own (fail_route): the production warning stays."""
        person = {"ask": {"timeout": "none", "choices": {"retry": "retry", "roll_back": {"goto": "roll_back"}}}}
        fail, warn = brain(LOOK, gate("ok", "deploy.production"),
                           ai("deploy", ["deploy_production"], routes={"pass": "next", "failed": person}),
                           CHECK, undo("roll_back", ["deploy_production"]))
        self.assertEqual(rule(fail, "failure"), [])
        self.assertEqual(len(rule(warn, "failure")), 1)

    def test_only_a_routed_failed_is_the_on_fail_of_a_production_change(self):
        """tamma's RouteFor aliases only failed to on_fail: a denial routed to an undo stage leaves a failed one that
        retries and escalates, so the production warning stays."""
        _, warn = brain(LOOK, gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"], routes={"pass": "next", "denied": {"goto": "roll_back"}}),
                        CHECK, undo("roll_back", ["deploy_production"]))
        self.assertEqual(rule(warn, "failure"), ["failure: deploy: changes production, data, access, money or releases; "
                                                 "with no on_fail a failed stage retries and escalates (needs the on-fail feature)"])
        _, warn = brain(LOOK, gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"], routes={"pass": "next", "failed": {"goto": "roll_back"}}),
                        CHECK, undo("roll_back", ["deploy_production"]))
        self.assertEqual(rule(warn, "failure"), [])

    def test_review_109_a_loop_counted_failure_to_an_undo_stage_is_its_on_fail(self):
        """routes.py and tamma's Routes read {"goto", "loop"} as a goto that also counts a declared loop."""
        ok = brain(LOOK, gate("ok", "dns.apply"),
                   ai("apply", ["dns_apply"], routes={"pass": "next", "failed": {"goto": "undo_change", "loop": "redo"}}),
                   CHECK, undo("undo_change", ["dns_apply"]))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        ok = brain(ai("write", routes={"pass": "next", "timed_out": {"goto": "put_back", "loop": "redo"}}), undo("put_back"))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])

    def test_review_109_an_else_branch_is_followed_to_its_undo_stage(self):
        """routes.py follows both branches of {"goto", "loop", "else"}: each undo stage either names is reached."""
        ok = brain(LOOK, gate("ok", "dns.apply"),
                   ai("apply", ["dns_apply"], routes={"pass": "next", "failed": {"goto": "rollback", "loop": "redo",
                                                                                "else": "escalate"}}),
                   CHECK, undo("rollback", ["dns_apply"]))
        self.assertEqual(rule(ok[0] + ok[1], "failure"), [])
        ok = brain(ai("write", routes={"pass": "next", "failed": {"goto": "write", "loop": "redo",
                                                                  "else": {"goto": "put_back"}}}), undo("put_back"))
        self.assertEqual(rule(ok[0], "failure"), [])

    def test_review_109_an_explicit_routes_failed_wins_over_on_fail(self):
        """At run time an explicit routes.failed is taken before on_fail, so a halt there keeps the production warning."""
        _, warn = brain(LOOK, gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"], on_fail={"goto": "roll_back"},
                           routes={"pass": "next", "failed": "halt"}),
                        CHECK, undo("roll_back", ["deploy_production"]))
        self.assertEqual(rule(warn, "failure"), ["failure: deploy: changes production, data, access, money or releases; "
                                                 "with no on_fail a failed stage retries and escalates (needs the on-fail feature)"])

    def test_review_109_a_routed_failure_to_a_missing_stage_is_no_failure_route(self):
        _, warn = brain(LOOK, gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"], routes={"pass": "next", "failed": {"goto": "gone"}}), CHECK)
        self.assertEqual(rule(warn, "failure"), ["failure: deploy: changes production, data, access, money or releases; "
                                                 "with no on_fail a failed stage retries and escalates (needs the on-fail feature)"])

    def test_review_109_a_production_timed_out_to_undo_keeps_the_warning(self):
        _, warn = brain(LOOK, gate("ok", "deploy.production"),
                        ai("deploy", ["deploy_production"], routes={"pass": "next", "timed_out": {"goto": "roll_back"}}),
                        CHECK, undo("roll_back", ["deploy_production"]))
        self.assertEqual(len(rule(warn, "failure")), 1)

    def test_full_has_only_a_goto(self):
        for route in ("halt", "escalate", {"goto": "x", "then": "y"}):
            fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail=route), CHECK)
            self.assertEqual(rule(fail, "failure"), ['failure: apply: its on_fail is not {"goto": <stage>}, the only form Full has'])

    def test_review_2_every_route_is_checked_not_only_production_ones(self):
        # A normal stage that changes nothing, routed to itself.
        fail, _ = brain(ai("draft", on_fail={"goto": "draft"}))
        self.assertEqual(fail, ["failure: draft: its on_fail.goto goes back to stage 1; a failure route goes forward"])
        # A gate routed to a normal stage.
        fail, _ = brain(gate("ok", "doc.accept.plan", on_fail={"goto": "write"}), ai("write"))
        self.assertEqual(rule(fail, "failure"), ["failure: ok: its on_fail.goto goes to stage 2, which is not an undo stage (only_on_fail)"])
        # A gate after a change, routed to an undo stage, is fine.
        self.assertEqual(brain(ai("write"), gate("ok", "doc.accept.plan", on_fail={"goto": "put_back"}), undo("put_back")),
                         ([], []))

    def test_review_2_an_undo_block_nothing_leads_to_is_refused(self):
        fail, _ = brain(ai("write"), undo("orphan"), undo("orphan_too"))
        self.assertEqual(fail, ["failure: orphan: an undo stage no on_fail leads to",
                                "failure: orphan_too: an undo stage no on_fail leads to"])
        # A block entered in its middle: the stages before the target are unreachable, those after it run.
        fail, _ = brain(ai("write", on_fail={"goto": "second"}), undo("first"), undo("second"), undo("third"))
        self.assertEqual(fail, ["failure: first: an undo stage no on_fail leads to"])

    def test_review_2_a_revise_route_does_not_cross_between_normal_and_undo(self):
        fail, _ = brain(ai("write", on_fail={"goto": "put_back"}), undo("put_back", on_revise_stage="write"))
        self.assertEqual(fail, ["failure: put_back: its on_revise_stage crosses between normal and undo stages"])
        fail, _ = brain(ai("write", on_fail={"goto": "put_back"}), ai("review", on_revise_stage="put_back"), undo("put_back"))
        self.assertEqual(fail, ["failure: review: its on_revise_stage crosses between normal and undo stages"])

    def test_a_flow_of_only_undo_stages_is_refused(self):
        self.assertIn("failure: the flow is only undo stages; it needs one that runs when nothing failed",
                      brain(undo("a"))[0])

    def test_in_lite_a_stop_or_an_escalation_is_a_route(self):
        for route in ("halt", "escalate"):
            self.assertIsNone(s.failure_route({"on_fail": route}, ["a"], 0))
        self.assertEqual(s.failure_route({"on_fail": "complete"}, ["a"], 0),
                         "its on_fail neither stops, escalates nor goes to an undo stage")
        self.assertEqual(s.failure_route({"on_fail": {"goto": "a"}}, ["a", "b"], 1),
                         "its on_fail.goto goes back to stage 1; a failure route goes forward")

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
        a1 = undo("undo_a")
        b1 = undo("undo_b", reads_stages=["move", "undo_a"])
        self.assertEqual(rule(self.apply([a1], [b1])[0], "failure"), ["failure: undo_b: its reads_stages names stage 5, which belongs to another undo"])
        # Undo stages that follow each other are one undo, as in the engine.
        a2 = undo("undo_a2", reads_stages=["undo_a"])
        self.assertEqual(rule(self.apply([a1, a2], [undo("undo_b")])[0], "failure"), [])

    def test_a_normal_stage_reads_no_undo_stage(self):
        fail, _ = brain(LOOK, gate("ok", "dns.apply"), ai("apply", ["dns_apply"], on_fail={"goto": "put_back"}),
                        undo("put_back"), ai("verify_records", ["cloud_read_production"], reads_stages=["put_back"]))
        self.assertIn("failure: verify_records: its reads_stages names stage 4, which runs only after a failure", fail)

    def test_an_undo_stage_has_no_on_fail(self):
        fail, _ = self.apply([undo("undo_a", on_fail={"goto": "undo_b"})], [undo("undo_b")])
        self.assertEqual(rule(fail, "failure"), ["failure: undo_a: an undo stage has no on_fail; a failed undo stops the run"])

    def test_review_5_our_standard_proves_an_undo_action_done(self):
        put_back = bk("undo_a", "dns.apply", only_on_fail=True)
        del put_back["proof_kind"]
        fail, _ = self.apply([put_back], [undo("undo_b")])
        self.assertEqual(rule(fail, "failure"), [
            "failure: undo_a: our standard gives an undo stage with an action proof_kind action_done (the engine counts "
            "its action only when done either way)"])
        self.assertEqual(rule(self.apply([bk("undo_a", "dns.apply", only_on_fail=True)], [undo("undo_b")])[0], "failure"), [])

    def test_a_bookkeeping_step_desktop_asks_for_with_no_earlier_gate_is_a_warning(self):
        ask = bk("send", "message.send.team", human_approval_action="message.send.team")
        fail, warn = brain(ai("who", ["tracker_read"]), ask, READBACK)
        self.assertEqual(fail, [])
        self.assertEqual(warn, ["approval: send: does message.send.team, which Desktop asks approval for at run time, with no "
                                "earlier gate for it; an answer still needing approval now ends the run"])
        self.assertEqual(brain(ai("who", ["tracker_read"]), gate("ok", "message.send.team"), ask, READBACK), ([], []))
        self.assertEqual(brain(bk("pr", "forge.pr.create")), ([], []))  # Desktop runs it unasked at the default dial


class Result(unittest.TestCase):
    def test_a_work_step_states_its_proof_and_its_checks(self):
        fail, _ = brain(ai("draft", done=False))
        self.assertEqual(fail, ["result: draft: has no proof_kind (what it produces)",
                                "result: draft: has no acceptance_checks (what counts as done)"])
        self.assertEqual(brain(ai("draft", acceptance_checks=[" "], proof_kind="document", done=False))[0],
                         ["result: draft: has no acceptance_checks (what counts as done)"])

    def test_review_7_a_check_that_is_one_word_or_the_title_says_nothing(self):
        for checks in (["done"], ["Do the work."], ["ok", "do the work"]):
            fail, _ = brain(ai("draft", acceptance_checks=checks, proof_kind="document", done=False))
            self.assertEqual(fail, ["result: draft: its acceptance_checks say nothing: one word, or the step's title again"],
                             checks)
        self.assertEqual(brain(ai("draft", acceptance_checks=["done", "the plan lists each host"], proof_kind="document",
                                  done=False)), ([], []))

    def test_a_vote_states_its_checks_and_a_gate_or_bookkeeping_step_neither(self):
        vote = {"stage_id": "vote", "title": "Vote", "role": "reviewer", "kind": "review_vote", "allowed_tools": ["read"]}
        self.assertEqual(brain(vote)[0], ["result: vote: has no acceptance_checks (what counts as done)"])
        self.assertEqual(brain(gate("ok", "doc.accept.plan"), bk("pr", "forge.pr.create")), ([], []))

    def test_lite_triage_is_checked_by_its_typed_receipt(self):
        def found(wid):
            return rule(s.findings("lite", {"workflows": [{"workflow_id": wid, "title": "Triage", "stages": [
                lstage("decide", docs=())]}]}, MATRIX)[0], "result")
        self.assertEqual(found("lite-triage"), [])
        self.assertEqual(len(found("lite-triage-2")), 1)

    def test_review_7_a_lite_stage_names_a_checked_product_or_fails(self):
        fail, warn = lite(lstage("plan"), lstage("think", checks=["done"], docs=()))
        self.assertEqual(fail, ["result: w/think: its acceptance_checks say nothing: one word, or the step's title again",
                                "result: w/think: names no product the engine checks (requires.documents, tests_pass, "
                                "lint_pass, a verify gate, spawned children or a changing git action)"])
        self.assertEqual(warn, [])
        # Tests, a verify gate, children or a git action are products too.
        for more in ({"requires": {"tests_pass": True}}, {"exact_calls": [{"type": "verify_gate"}]},
                     {"kind": "fanout", "spawn": [{"workflow_id": "x"}]},
                     {"kind": "deliver", "exact_calls": [{"type": "git_action", "action_key": "push"}]}):
            self.assertEqual(lite(lstage("s", docs=(), **more)), ([], []), more)
        # A read-only git action is not.
        self.assertEqual(len(lite(lstage("s", docs=(), exact_calls=[{"type": "git_action", "action_key": "status"}]))[0]), 1)

    def test_codex_4_a_lite_sync_is_a_changing_git_action(self):
        sync = lstage("sync_base", title="Bring in the base branch", docs=(),
                      exact_calls=[{"type": "git_action", "action_key": "sync"}])
        self.assertEqual(rule(lite(sync)[0], "result"), [])
        self.assertEqual(s.lite_actions(sync), {"git.merge.local"})

    def test_codex_4_the_published_branch_sync_playbook_states_its_result(self):
        root = Path(__file__).resolve().parent.parent
        pack = json.loads((root / "lite/reference/1.4.0.json").read_text("utf-8"))
        fail, _ = s.findings("lite", pack, MATRIX)
        self.assertEqual([f for f in fail if f.startswith("result: lite-branch-sync/sync_base:")], [])

    def test_codex_2_a_stage_that_only_calls_a_sub_flow_states_no_result(self):
        call = {"stage_id": "understand", "title": "Understand the change", "role": "developer", "kind": "work",
                "sub_flow": {"workflow_id": "understand-change", "version": "^1.0.0", "inputs": {}}}
        self.assertEqual(rule(brain(call, ai("write"))[0], "result"), [])
        # A work stage with no sub_flow still has to state both.
        own = {k: v for k, v in call.items() if k != "sub_flow"}
        self.assertEqual(rule(brain(own)[0], "result"), ["result: understand: has no proof_kind (what it produces)",
                                                        "result: understand: has no acceptance_checks (what counts as done)"])

    def test_a_lite_stage_states_its_checks(self):
        fail, _ = lite(lstage("think", checks=[]))
        self.assertEqual(fail, ["result: w/think: has no acceptance_checks (what counts as done)"])


class Promises(unittest.TestCase):
    def test_a_flow_promise_needs_a_step_that_does_it(self):
        fail, _ = brain(ai("triage", ["tracker_read"]), description="Scan the logs, and file follow-up issues.")
        self.assertEqual(fail, ["promises: the flow's name or description promises to file an issue, and no step does it"])
        self.assertEqual(brain(ai("triage", ["tracker_read"]), bk("file", "tracker.issue.create"),
                               description="Scan the logs, and file follow-up issues."), ([], []))

    def test_a_bookkeeping_call_keeps_the_promise_of_its_action(self):
        def call(sid, type_, key):
            return {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping",
                    "call": {"type": type_, "key": key}}
        text = "Build it, then a commit, push, pull request and merge."
        fail, _ = brain(ai("write"), call("commit", "git_action", "commit"), call("push", "git_action", "push"),
                        call("pr", "git_action", "open_pull_request"), call("merge", "git_action", "merge"),
                        FORGE, description=text)
        self.assertEqual(fail, [])  # a push and a merge are verified like their action_key (see DeliveryCalls)
        fail, _ = brain(ai("write"), call("file", "tracker_action", "tracker.issue.create"),
                        description="Scan the logs, and file follow-up issues.")
        self.assertEqual(rule(fail, "promises"), [])
        # A check changes nothing, so it keeps no promise.
        fail, _ = brain(ai("write"), {"stage_id": "verify", "title": "Check", "role": "orchestrator",
                                      "kind": "bookkeeping", "call": {"type": "verify_gate", "checks": ["tests"]}},
                        description="Write it, then push.")
        self.assertEqual(rule(fail, "promises"), ["promises: the flow's name or description promises to push, and no step does it"])

    def test_each_call_keeps_its_own_promise_and_no_other(self):
        def call(sid, key):
            return {"stage_id": sid, "title": "Book", "role": "orchestrator", "kind": "bookkeeping",
                    "call": {"type": "git_action", "key": key}}
        cases = [("Write it, then push.", "push", "push"),
                 ("Write it, then open a pull request.", "open_pull_request", "open a pull request"),
                 ("Write it, then merge it.", "merge", "merge")]
        for text, key, verb in cases:
            with self.subTest(text):
                self.assertEqual(rule(brain(ai("write"), call("do", key), description=text)[0], "promises"), [])
                others = [call(f"other{i}", k) for i, (_, k, _) in enumerate(cases) if k != key]
                self.assertEqual(rule(brain(ai("write"), *others, description=text)[0], "promises"),
                                 [f"promises: the flow's name or description promises to {verb}, and no step does it"])

    def test_review_3_an_undo_stage_does_not_keep_a_promise(self):
        fail, _ = brain(ai("write", on_fail={"goto": "open_pr"}), bk("open_pr", "forge.pr.create", only_on_fail=True),
                        name="Open a pull request")
        self.assertEqual(fail, ["promises: the flow's name or description promises to open a pull request, and no step does it"])
        self.assertEqual(brain(ai("write"), bk("open_pr", "forge.pr.create"), name="Open a pull request"), ([], []))

    def test_a_noun_an_aside_or_a_negation_promises_nothing(self):
        for text in ("Audit deploy keys, post-apply checks.", "Spike: never pushes or merges.",
                     "Phase 2 (Publish): draft the notes.", "Review indexing, and rollback safety."):
            self.assertEqual(s.promises(text), [], text)
        self.assertEqual(s.promises("Sync the branch, re-run tests, and push."), ["push"])

    def test_a_step_that_says_it_publishes_has_the_action(self):
        fail, _ = brain(ai("look", ["forge_read"]), ai("ship", ["read", "forge_read"], ask="pkg.publish.private",
                                                         brief="Check the version. Publishes the package."), FORGE)
        self.assertIn("promises: ship: says it will publish, and none of its own actions does it", fail)
        self.assertFalse(rule(brain(ai("look", ["forge_read"]), ai("ship", ["pkg_publish_private"], ask="pkg.publish.private",
                                                                   brief="Publishes the package."), FORGE)[0], "promises"))

    def test_a_step_approvals_already_names_is_not_named_twice(self):
        fail, _ = a.brain_findings(flow(ai("notes", ["read"], title="Publish the notes")), MATRIX)
        self.assertEqual(len(fail), 1)
        self.assertEqual(rule(brain(ai("notes", ["read"], title="Publish the notes"))[0], "promises"), [])

    def test_review_1_a_step_whose_only_output_is_a_document_changes_nothing(self):
        for title in ("Create a report", "Assign owners, priorities and due dates", "Update the risk register"):
            self.assertEqual(brain(ai("doc", ["read", "tracker_read"], title=title)), ([], []), title)

    def test_a_lite_title_promise_needs_its_git_action(self):
        turn = [{"type": "provider_turn", "allowed_tools": ["read_file", "search"]}]
        fail, _ = lite(lstage("fix", title="Fix it", exact_calls=turn), title="Fix it, then open a pull request")
        self.assertEqual(fail, ["promises: w: its title promises to open a pull request, and no stage does it"])
        deliver = {"stage_id": "open_pr", "kind": "deliver", "title": "Open the pull request",
                   "acceptance_checks": ["action_key and outcome are reported"],
                   "exact_calls": [{"type": "git_action", "action_key": "open_pull_request"}]}
        self.assertEqual(lite(lstage("fix", title="Fix it", exact_calls=turn), deliver, title="Fix it, then open a pull request"),
                         ([], []))


class Procedures(unittest.TestCase):
    """A step behind the gate that runs the recorded procedure, with a later live check, does the action it names."""

    @staticmethod
    def steps(key="deploy.production", title="Deploy the release", failed={"goto": "back"}):
        brief = "Run it exactly as approved."
        return (ai("read_live", ["read", "bash"]), gate("approve", key),
                ai("go", ["read", "bash"], title=title, brief=brief, proof_kind="action_done", by_procedure=key),
                ai("check", ["read", "bash", "web_fetch"], title="Check the live result", reads_stages=["go"],
                   routes={"failed": failed}, confirms="go"),
                undo("back", ["read", "bash"], title="Roll back the deploy", brief="Roll back as approved.",
                     by_procedure="deploy.rollback.production"),
                undo("checked", ["read", "bash", "web_fetch"], title="Check the live result", reads_stages=["back"],
                     confirms="back"))

    def test_it_keeps_the_flows_promise_and_its_own(self):
        fail, _ = brain(*self.steps(), description="Deploy the release, and watch it.")
        self.assertEqual(rule(fail, "promises"), [])
        fail, _ = brain(*self.steps("secret.rotate", "Rotate the secret"), description="Rotate a secret.")
        self.assertEqual(rule(fail, "promises"), [])

    def test_a_declared_complete_end_that_skips_the_live_check_keeps_no_promise(self):
        # The procedure step's own success ends the run before the check: as complete only when the spec says so.
        steps = list(self.steps())
        steps[2] = {**steps[2], "routes": {"pass": {"end": "done_early"}, "denied": "halt"}}
        for end, kept in (("complete", False), ("escalate", True)):
            with self.subTest(end=end):
                stages, facts = lift(steps)
                doc = flow(*stages, description="Deploy the release.", outcomes={"done_early": end})
                fail, _ = s.brain_findings(doc, MATRIX, steps=facts)
                self.assertEqual(rule(fail, "promises") == [], kept, fail)
                fail, _ = a.findings("brain", doc, MATRIX, facts)
                self.assertEqual(any("a successful run can end without passing a step that confirms it" in f for f in fail),
                                 not kept, fail)

    def test_without_a_live_check_that_goes_on_it_keeps_no_promise(self):
        fail, _ = brain(*self.steps(failed={"end": "failed"}), description="Deploy the release.")
        # The step's own wording is tools/approvals.py's to name (an AI turn that starts with "deploy").
        self.assertEqual(rule(fail, "promises"),
                         ["promises: the flow's name or description promises to deploy, and no step does it"])


def stops(fail):
    return rule(fail, "stops")


class Stops(unittest.TestCase):
    """In a flow with an approved action, each procedure step, live check, call stage and step whose `after` makes a
    call routes denied itself: the engine's default retries a refused step, then escalates. An unrouted blocked
    waits for the person, and an unrouted needs_approval for the approval."""

    WHY = "routes no denied; in a flow with an approved action it routes a refused tool itself"

    def test_each_procedure_step_live_check_and_call_routes_denied(self):
        fail, _ = brain_all(*Procedures.steps(), bk("note", "tracker.issue.create", call={"type": "tracker_action", "key": "file_issue"}))
        self.assertEqual(stops(fail), [f"stops: {sid}: {self.WHY}" for sid in ("go", "check", "back", "checked", "note")])

    def test_blocked_and_needs_approval_may_go_unrouted(self):
        steps = [dict(st) for st in Procedures.steps()]
        for st in steps[2:]:
            st["routes"] = {**(st.get("routes") or {}), "denied": "next" if st.get("only_on_fail") else {"goto": "back"}}
        self.assertEqual(stops(brain_all(*steps)[0]), [])
        steps[2] = {**steps[2], "routes": {"blocked": "halt", "needs_approval": "halt"}}
        self.assertEqual(stops(brain_all(*steps)[0]), [f"stops: go: {self.WHY}"])

    def test_a_step_whose_after_calls_commit_routes_denied(self):
        after = [{"type": "verify_gate", "checks": ["tests"]}, {"type": "git_action", "key": "commit"}]
        tests_only = [{"type": "verify_gate", "checks": ["tests"]}]
        steps = (ai("fix", ["read", "write", "test_run"], after=after),
                 ai("tidy", ["read", "write", "test_run"], after=tests_only),
                 gate("approve", "deploy.production"))
        self.assertEqual(stops(brain_all(*steps)[0]), [f"stops: fix: {self.WHY}"])
        routed = ({**steps[0], "routes": {"denied": {"goto": "tidy"}}},) + steps[1:]
        self.assertEqual(stops(brain_all(*routed)[0]), [])
        # The commit asks the person itself: with no gate in the flow, or only a decision gate, it is still held.
        self.assertEqual(stops(brain_all(*steps[:2])[0]), [f"stops: fix: {self.WHY}"])
        self.assertEqual(stops(brain_all(ai("plan"), gate("accept", "doc.accept.plan"), *steps[:2])[0]),
                         [f"stops: fix: {self.WHY}"])

    def test_a_call_stage_is_held_in_any_flow_and_a_procedure_step_only_with_an_approved_action(self):
        note = bk("note", "tracker.issue.create", call={"type": "tracker_action", "key": "file_issue"})
        fail, _ = brain_all(ai("plan"), gate("accept", "doc.accept.plan"), note)
        self.assertEqual(stops(fail), [f"stops: note: {self.WHY}"])
        steps = [dict(st) for st in Procedures.steps()]
        held = {"go", "check", "back", "checked"}
        # A gate whose action asks, though it does not act, is an approved action too.
        steps[1] = gate("approve", "env.observe.read")
        self.assertEqual({f.split(": ")[1] for f in stops(brain_all(*steps)[0])}, held)
        steps[1] = gate("approve", "doc.accept.plan")
        self.assertEqual(stops(brain_all(*steps)[0]), [])

    def test_an_action_key_an_acting_tool_or_a_changing_after_call_is_held(self):
        for st in (bk("push", "git.push"), ai("ship", ["read", "deploy_dev"]),
                   ai("fix", ["read", "write"], after=[{"type": "tracker_action", "key": "file_issue"}])):
            with self.subTest(sid=st["stage_id"]):
                self.assertEqual(stops(brain_all(ai("plan"), st, ai("report"))[0]), [f"stops: {st['stage_id']}: {self.WHY}"])
        quiet = ai("fix", ["read", "write"], after=[{"type": "git_action", "key": "hygiene-check"}])
        self.assertEqual(stops(brain_all(ai("plan"), quiet, ai("report"))[0]), [])

    def test_the_denied_route_goes_on_or_stops(self):
        for raw, want in ((7, "its denied route is not a route the engine reads"),
                          ("escalate", "its denied route escalates, as an unrouted denied does; a refused action goes "
                                       "on, to the report or a person's ask, or stops the run")):
            with self.subTest(raw=raw):
                st = bk("push", "git.push", routes={"denied": raw})
                self.assertEqual(stops(brain_all(ai("plan"), st, ai("report"))[0]), [f"stops: push: {want}"])
        for raw in ({"goto": "report"}, "next", "halt", {"ask": {"timeout": "none"}}):
            with self.subTest(raw=raw):
                st = bk("push", "git.push", routes={"denied": raw})
                self.assertEqual(stops(brain_all(ai("plan"), st, ai("report"))[0]), [])


def outcome(fail):
    return rule(fail, "acceptance")


class AcceptanceGate(unittest.TestCase):
    """In a flow with an acceptance gate, no way to a successful end goes round that gate. A report reached any other
    way ends as declined, stopped or escalated."""

    REPORT = {"ask": {"choices": {"report": {"goto": "report"}, "stop": "halt"}}}

    def test_a_path_through_the_gate_passes(self):
        fail, _ = brain(ai("work"), gate("accept", "doc.accept.plan", routes={"revise": {"goto": "work", "loop": "r", "else": "escalate"}}),
                        ai("report"))
        self.assertEqual(outcome(fail), [])

    def test_a_report_choice_that_skips_the_gate_is_refused(self):
        fail, _ = brain(ai("work", routes={"failed": self.REPORT}), gate("accept", "doc.accept.plan"), ai("report"))
        self.assertEqual(outcome(fail), ["acceptance: accept: a run can end well without passing it: work (failed) → "
                                         "report (pass) → a successful end"])

    def test_a_gate_turned_down_has_not_passed(self):
        fail, _ = brain(ai("work"), gate("accept", "doc.accept.plan", routes={"denied": {"goto": "report"}}), ai("ship"),
                        ai("report"))
        self.assertTrue(outcome(fail))

    def test_a_report_that_ends_as_escalate_passes(self):
        report_ = ai("report", routes={"pass": {"end": "unfinished"}})
        fail, _ = brain(ai("work", routes={"failed": {"ask": {"choices": {"report": {"goto": "report"}, "stop": "halt"}}}}),
                        gate("accept", "doc.accept.plan", routes={"pass": {"goto": "done"}}), report_, ai("done"),
                        outcomes={"unfinished": "escalate"})
        self.assertEqual(outcome(fail), [])

    def test_a_report_that_ends_as_declined_passes(self):
        report_ = ai("report", routes={"pass": {"end": "declined"}})
        stages = (ai("work", routes={"failed": self.REPORT}), gate("accept", "doc.accept.plan", routes={"pass": {"goto": "done"}}),
                  report_, ai("done"))
        self.assertEqual(outcome(brain(*stages, outcomes={"declined": "complete"})[0]), [])
        done = {**report_, "routes": {"pass": {"end": "done_early"}}}
        self.assertTrue(outcome(brain(*stages[:2], done, stages[3], outcomes={"done_early": "complete"})[0]))

    def test_a_gate_of_another_action_is_not_held_to_it(self):
        fail, _ = brain(ai("work", routes={"failed": self.REPORT}), gate("approve", "deploy.dev"), ai("report"))
        self.assertEqual(outcome(fail), [])

    def test_a_declined_end_after_a_change_that_skips_the_gate_is_refused(self):
        # The work changed files, failed, and the run ends as declined: no person declined anything.
        stages = (ai("work", ["read", "write"], routes={"failed": {"goto": "report_declined"}}),
                  gate("accept", "doc.accept.plan", routes={"pass": {"goto": "done"}, "denied": {"goto": "report_declined"}}),
                  ai("done", routes={"pass": "complete"}), ai("report_declined", routes={"pass": {"end": "declined"}}))
        self.assertEqual(outcome(brain(*stages, outcomes={"declined": "complete"})[0]),
                         ["acceptance: accept: a run can end as declined without passing it, after a step that changed "
                          "something: work (failed) → report_declined (pass) → declined"])
        # Turned down at the gate, it may: a person declined.
        quiet = ai("work", ["read"], routes={"failed": {"goto": "report_declined"}})
        self.assertEqual(outcome(brain(quiet, *stages[1:], outcomes={"declined": "complete"})[0]), [])

    def test_failed_and_revise_of_the_gate_have_not_passed_it(self):
        for key in ("failed", "revise"):
            with self.subTest(key=key):
                fail, _ = brain(ai("work"), gate("accept", "doc.accept.plan", routes={key: {"goto": "report"}}), ai("ship"),
                                ai("report", routes={"pass": "complete"}))
                self.assertTrue(outcome(fail))
        # Written the old way, as on_revise_stage, too.
        fail, _ = brain(ai("work"), gate("accept", "doc.accept.plan", on_revise_stage="report"), ai("ship"),
                        ai("report", routes={"pass": "complete"}))
        self.assertTrue(outcome(fail))

    def test_two_gates_on_two_branches_each_cover_their_own(self):
        pick = ai("pick", result=["small", "large"], routes={"small": {"goto": "accept_small"}, "large": {"goto": "accept_large"}})
        stages = (pick, gate("accept_small", "doc.accept.plan", routes={"pass": {"goto": "ship"}}),
                  gate("accept_large", "doc.accept.plan"), ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"}))
        self.assertEqual(outcome(brain(*stages)[0]), [])
        # A third way round both is still found, at each gate.
        pick3 = {**pick, "result": ["small", "large", "none"], "routes": {**pick["routes"], "none": {"goto": "report"}}}
        self.assertEqual(len(outcome(brain(pick3, *stages[1:])[0])), 2)

    def test_a_gate_with_when_may_be_skipped(self):
        fail, _ = brain(ai("work"), gate("accept", "doc.accept.plan", when={"input": "check"}), ai("report"))
        self.assertTrue(outcome(fail))

    def test_which_choices_pass_a_gate(self):
        st = [ai("plan"), gate("accept", "doc.accept.plan", choices={"a": "A", "b": "B", "c": "C", "d": "D", "decline": "No"},
                               routes={"a": "next", "b": {"goto": "ship"}, "c": {"goto": "plan", "loop": "l"},
                                       "d": {"goto": "accept", "loop": "l"}, "decline": "next"}), ai("ship")]
        self.assertEqual({k: s._approves(st, 1, k) for k in ("a", "b", "c", "d", "decline", "none")},
                         {"a": True, "b": True, "c": False, "d": False, "decline": False, "none": False})
        plain = [ai("plan"), gate("accept", "doc.accept.plan"), ai("ship")]
        self.assertEqual({k: s._approves(plain, 1, k) for k in ("pass", "denied", "failed")},
                         {"pass": True, "denied": False, "failed": False})
        # A shape that is no object approves nothing.
        odd = [ai("plan"), {**st[1], "routes": ["a"]}, ai("ship")]
        self.assertFalse(s._approves(odd, 1, "a"))

    CHOICES = {"approve": "Approve and go on", "change": "Change the plan", "decline": "Decline: change nothing"}

    def test_a_choice_that_goes_on_passes_the_gate_and_one_that_goes_back_does_not(self):
        # As tamma's Approves (CatalogFlowPolicy.Hashes.cs:93): a choice that goes to the next or a later stage.
        accept = gate("accept", "doc.accept.plan", choices=self.CHOICES,
                      routes={"approve": "next", "change": {"goto": "plan", "loop": "edits"},
                              "decline": {"goto": "report_declined"}})
        stages = (ai("plan"), accept, ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"}),
                  ai("report_declined", routes={"pass": {"end": "declined"}}))
        spec = dict(outcomes={"declined": "complete"}, loops={"edits": {}})
        self.assertEqual(outcome(brain(*stages, **spec)[0]), [])
        # Declining has not passed it, though it goes to a later stage: a report that ends well is refused.
        declined_well = {**accept, "routes": {**accept["routes"], "decline": {"goto": "report"}}}
        self.assertTrue(outcome(brain(stages[0], declined_well, *stages[2:], **spec)[0]))
        # Going back to the plan has not passed it: a way from there round the gate still fails.
        plan = ai("plan", routes={"failed": {"goto": "report"}})
        self.assertTrue(outcome(brain(plan, *stages[1:], **spec)[0]))


def nothing(fail):
    return rule(fail, "nothing")


class NothingToDo(unittest.TestCase):
    """nothing_to_do ends a run well without its acceptance gate only when no step on the way changed anything."""

    def stages(self, look=("read", "git_read", "web_fetch")):
        return (ai("look", list(look), result=["found", "none"], routes={"found": "next", "none": {"goto": "report_nothing"}}),
                gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"}),
                ai("report_nothing", routes={"pass": {"end": "nothing_to_do"}}))

    def test_a_look_that_changed_nothing_may_end_so(self):
        fail, _ = brain(*self.stages(), outcomes={"nothing_to_do": "complete"})
        self.assertEqual(outcome(fail) + nothing(fail), [])

    def test_a_way_that_changed_something_may_not(self):
        for look in (["read", "write"], ["read", "bash"]):
            fail, _ = brain(*self.stages(look), outcomes={"nothing_to_do": "complete"})
            self.assertEqual(outcome(fail), [])
            self.assertEqual(nothing(fail), ["nothing: report_nothing: a run can end as nothing_to_do after a step that "
                                             "changed something: look (none) → report_nothing (pass)"])
        after = [{"type": "verify_gate", "checks": ["tests"]}, {"type": "git_action", "key": "commit"}]
        st = list(self.stages())
        st[2] = ai("fix", ["read"], after=after, routes={"pass": {"goto": "report_nothing"}, "denied": {"goto": "report"}})
        fail, _ = brain(*st, outcomes={"nothing_to_do": "complete"})
        self.assertEqual(nothing(fail), ["nothing: report_nothing: a run can end as nothing_to_do after a step that "
                                         "changed something: fix (pass) → report_nothing (pass)"])

    def test_a_read_only_look_with_a_shell_changed_nothing(self):
        fail, _ = brain(*self.stages(["read", "bash"]), outcomes={"nothing_to_do": "complete"})
        self.assertTrue(nothing(fail))
        st = list(self.stages(["read", "bash"]))
        st[0] = {**st[0], "read_only": True}
        fail, _ = brain(*st, outcomes={"nothing_to_do": "complete"})
        self.assertEqual(nothing(fail), [])

    def test_a_read_only_call_changes_nothing_and_a_push_or_a_delivery_does(self):
        def with_(st):
            stages = list(self.stages())
            stages[2] = {**st, "routes": {**(st.get("routes") or {}), "pass": {"goto": "report_nothing"}, "denied": {"goto": "report"}}}
            return nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0])
        self.assertEqual(with_(ai("fix", ["read"], after=[{"type": "git_action", "key": "hygiene-check"}])), [])
        self.assertEqual(with_(bk("fix", "git.push")), ["nothing: report_nothing: a run can end as nothing_to_do after a "
                                                        "step that changed something: fix (pass) → report_nothing (pass)"])
        own = {"stage_id": "fix", "title": "Commit", "role": "developer", "kind": "bookkeeping",
               "call": {"type": "git_action", "key": "commit"}}
        self.assertTrue(with_(own))
        child = ai("fix", sub_flow={"workflow_id": "deliver-pull-request", "version": "=1.0.0"}, done=False,
                   routes={"completed": {"goto": "report_nothing"}})
        stages = list(self.stages())
        stages[2] = child
        self.assertTrue(nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0]))

    def with_sub(self):
        st = list(self.stages())
        st[2] = ai("learn", sub_flow={"workflow_id": "gather-facts", "version": "=1.0.0"}, done=False,
                   routes={"completed": {"goto": "report_nothing"}})
        return st

    def test_a_sub_flow_whose_pinned_version_changes_nothing_changed_nothing(self):
        """The rule is this repository's, not the engine's (which counts every sub-flow as a change): a sub-flow call
        changed something only when the version subflows/lock.json pins has a stage that changes something."""
        found = lambda subs: nothing(s.brain_findings(flow(*self.with_sub(), outcomes={"nothing_to_do": "complete"}),
                                                       MATRIX, steps={}, subs=subs)[0])
        changed = ["nothing: report_nothing: a run can end as nothing_to_do after a step that changed something: "
                   "learn (completed) → report_nothing (pass)"]
        self.assertEqual(found({"gather-facts": False}), [])
        self.assertEqual(found({"gather-facts": True}), changed)
        self.assertEqual(found({}), changed, "a sub-flow with no pin read counts as a change, as the engine reads it")
        self.assertEqual(found(None), changed)

    def test_a_declined_end_after_a_sub_flow_that_changes_nothing_is_not_refused(self):
        st = [ai("learn", sub_flow={"workflow_id": "gather-facts", "version": "=1.0.0"}, done=False,
                 routes={"completed": "next"}),
              gate("accept", "doc.accept.plan", routes={"denied": {"end": "declined"}}),
              ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"})]
        for subs, n in (({"gather-facts": False}, 0), ({"gather-facts": True}, 0)):
            with self.subTest(subs=subs):
                fail, _ = s.brain_findings(flow(*st, outcomes={"declined": "complete"}), MATRIX, steps={}, subs=subs)
                self.assertEqual(len(rule(fail, "acceptance")), n)
        early = [st[0], ai("skip", routes={"pass": {"end": "declined"}}), *st[1:]]
        for subs, n in (({"gather-facts": False}, 0), ({"gather-facts": True}, 1)):
            with self.subTest(early=subs):
                fail, _ = s.brain_findings(flow(*early, outcomes={"declined": "complete"}), MATRIX, steps={}, subs=subs)
                self.assertEqual(len([f for f in rule(fail, "acceptance") if "declined" in f]), n)

    def denied_flow(self, push_routes, before=None):
        """A look, an approved push (a step that changes something) and a report that decides whether there was nothing
        to do, as published flows have it (iac-drift 1.1.0, docs-drift-scan 1.1.0)."""
        report = ai("report", result=["done", "nothing_to_do"],
                    routes={"done": "complete", "nothing_to_do": {"end": "nothing_to_do"}})
        stages = [ai("look", ["read"], result=["found", "none"], routes={"found": "next", "none": {"goto": "report"}}),
                  *([before] if before else []), bk("push", "git.push", routes=push_routes),
                  ai("ship", routes={"pass": "complete"}), report]
        return nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0])

    def test_a_step_whose_denied_route_ends_as_nothing_to_do_changed_nothing(self):
        """A denied step's action never ran: on its own denied route it changed nothing."""
        self.assertEqual(self.denied_flow({"pass": "next", "denied": {"goto": "report"}}), [])

    def test_the_same_steps_success_route_to_nothing_to_do_is_still_refused(self):
        self.assertEqual(self.denied_flow({"pass": {"goto": "report"}, "denied": {"goto": "report"}}),
                         ["nothing: report: a run can end as nothing_to_do after a step that changed something: "
                          "push (pass) → report (nothing_to_do)"])

    def test_a_step_that_ends_as_nothing_to_do_itself_on_its_denied_route_changed_nothing(self):
        stages = [ai("look", ["read"], result=["found", "none"], routes={"found": "next", "none": {"end": "nothing_to_do"}}),
                  bk("push", "git.push", routes={"denied": {"end": "nothing_to_do"}}), ai("ship", routes={"pass": "complete"})]
        # It did not look either, which the look rule says; it changed nothing.
        self.assertEqual([f for f in nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0])
                          if "changed something" in f], [])
        stages[1] = bk("push", "git.push", routes={"pass": {"end": "nothing_to_do"}, "denied": "halt"})
        self.assertEqual(nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0]),
                         ["nothing: push: a run can end as nothing_to_do after a step that changed something: "
                          "push (pass)"])

    def changed(self, *stages, subs=None):
        """The nothing rule's "changed something" findings."""
        fail, _ = s.brain_findings(flow(*stages, outcomes={"nothing_to_do": "complete"}), MATRIX, steps={}, subs=subs)
        return [f for f in nothing(fail) if "changed something" in f]

    def look(self):
        return ai("look", ["read"], result=["found", "none"], routes={"found": "next", "none": {"goto": "report"}})

    def report(self):
        return ai("report", result=["done", "nothing_to_do"], routes={"done": "complete", "nothing_to_do": {"end": "nothing_to_do"}})

    def test_a_step_run_again_after_its_change_counts_on_its_denied_route(self):
        """Only the first way out of a step is exempt: when the run comes back to it after it changed something, by a
        loop or a retry, its denied route then follows a change."""
        check = ai("check", ["read"], result=["ok", "again"], routes={"ok": "complete", "again": {"goto": "push", "loop": "again"}})
        push = bk("push", "git.push", routes={"pass": "next", "denied": {"goto": "report"}})
        self.assertEqual(self.changed(self.look(), push, check, self.report()),
                         ["nothing: report: a run can end as nothing_to_do after a step that changed something: "
                          "push (pass) → check (again) → push (denied) → report (nothing_to_do)"])
        retry = bk("push", "git.push", routes={"failed": "retry", "denied": {"goto": "report"}})
        self.assertEqual(self.changed(self.look(), retry, ai("ship", routes={"pass": "complete"}), self.report()),
                         ["nothing: report: a run can end as nothing_to_do after a step that changed something: "
                          "push (failed) → push (denied) → report (nothing_to_do)"])
        ends = bk("push", "git.push", routes={"pass": "next", "denied": {"end": "nothing_to_do"}})
        self.assertEqual(self.changed(self.look(), ends, check, self.report()),
                         ["nothing: push: a run can end as nothing_to_do after a step that changed something: "
                          "push (pass) → check (again) → push (denied)"])

    def test_a_denied_ask_with_choices_is_exempt(self):
        push = bk("push", "git.push", routes={"pass": "next", "denied": {"ask": {"choices": {"report": {"goto": "report"}, "stop": "halt"}}}})
        self.assertEqual(self.changed(self.look(), push, ai("ship", routes={"pass": "complete"}), self.report()), [])

    def test_a_failed_route_beside_the_denied_one_still_counts(self):
        push = bk("push", "git.push", routes={"pass": "next", "failed": {"goto": "report"}, "denied": {"goto": "report"}})
        self.assertEqual(self.changed(self.look(), push, ai("ship", routes={"pass": "complete"}), self.report()),
                         ["nothing: report: a run can end as nothing_to_do after a step that changed something: "
                          "push (failed) → report (nothing_to_do)"])

    def test_only_a_single_action_step_is_exempt(self):
        """A denial means nothing ran only for a step that is one action: an AI step that writes may be refused after
        its edits, a for_each stage after earlier items, and a sub-flow after its own stages changed something."""
        ship = ai("ship", routes={"pass": "complete"})
        denied = {"pass": "next", "denied": {"goto": "report"}}
        for st, subs in ((ai("edit", ["read", "write"], routes=denied), None),
                         (bk("push", "git.push", routes=denied, for_each={"items": "look.found"}), None),
                         (ai("deliver", sub_flow={"workflow_id": "writer", "version": "=1.0.0"}, done=False,
                             routes={"completed": "next", "denied": {"goto": "report"}}), {"writer": True})):
            with self.subTest(stage=st["stage_id"]):
                got = self.changed(self.look(), st, ship, self.report(), subs=subs)
                self.assertEqual(len(got), 1, got)
                self.assertIn(f"{st['stage_id']} (denied) → report (nothing_to_do)", got[0])
        for st in (bk("push", "git.push", routes=denied),
                   {"stage_id": "book", "title": "Book", "role": "orchestrator", "kind": "bookkeeping",
                    "call": {"type": "git_action", "key": "push"}, "routes": denied},
                   bk("approved", "git.push", routes=denied, human_approval_action="git.push")):
            with self.subTest(exempt=st["stage_id"]):
                self.assertEqual(self.changed(self.look(), st, ship, self.report()), [])

    def test_the_finding_names_the_key_that_counts(self):
        """When a step's pass and denied routes both end as nothing_to_do, the finding names pass."""
        push = bk("push", "git.push", routes={"pass": {"end": "nothing_to_do"}, "denied": {"end": "nothing_to_do"}})
        self.assertEqual(self.changed(self.look(), push, self.report()),
                         ["nothing: push: a run can end as nothing_to_do after a step that changed something: push (pass)"])
        edit = ai("edit", ["read", "write"], routes={"pass": {"end": "nothing_to_do"}, "denied": {"end": "nothing_to_do"}})
        self.assertEqual(self.changed(self.look(), edit, self.report()),
                         ["nothing: edit: a run can end as nothing_to_do after a step that changed something: edit (pass)"])

    def test_an_earlier_change_before_a_denied_step_is_still_refused(self):
        """Only the denied step itself changed nothing: a step before it on the way that changed something counts."""
        self.assertEqual(self.denied_flow({"pass": "next", "denied": {"goto": "report"}}, before=ai("edit", ["read", "write"])),
                         ["nothing: report: a run can end as nothing_to_do after a step that changed something: "
                          "edit (pass) → push (denied) → report (nothing_to_do)"])

    def test_another_complete_end_round_the_gate_is_still_refused(self):
        st = list(self.stages())
        st[4] = ai("report_nothing", routes={"pass": {"end": "done_early"}})
        fail, _ = brain(*st, outcomes={"done_early": "complete"})
        self.assertTrue(outcome(fail))


class SubFlowChanges(unittest.TestCase):
    """standard.sub_flow_changes: {sub-flow: whether the version subflows/lock.json pins for a caller has a stage that
    changes something}, through the sub-flows it calls in turn."""

    def tree(self, **flows):
        lock = {"schema": "flows.subflows-lock.v1", "calls": {}}
        out = {}
        for fid, (stages, calls) in flows.items():
            path = f"brain/{fid}/1.0.0.json"
            out[path] = json.dumps(flow(*stages, fid=fid)).encode()
            if calls:
                lock["calls"][path] = {c: "1.0.0" for c in calls}
        out["subflows/lock.json"] = json.dumps(lock).encode()
        return out

    def test_a_pinned_version_with_only_reading_steps_changes_nothing(self):
        t = self.tree(caller=([ai("a")], ["reader", "writer"]), reader=([ai("r", ["read", "git_read", "web_fetch"])], []),
                      writer=([ai("w", ["read", "write"])], []))
        self.assertEqual(s.sub_flow_changes(t, "brain/caller/1.0.0.json", MATRIX), {"reader": False, "writer": True})

    def test_a_sub_flow_that_calls_a_changing_one_changes_something(self):
        sub = ai("s", sub_flow={"workflow_id": "writer", "version": "=1.0.0"}, done=False)
        t = self.tree(caller=([ai("a")], ["middle"]), middle=([ai("m"), sub], ["writer"]),
                      writer=([ai("w", ["read", "write"])], []))
        self.assertEqual(s.sub_flow_changes(t, "brain/caller/1.0.0.json", MATRIX), {"middle": True})
        t = self.tree(caller=([ai("a")], ["middle"]), middle=([ai("m"), sub], ["writer"]), writer=([ai("w")], []))
        self.assertEqual(s.sub_flow_changes(t, "brain/caller/1.0.0.json", MATRIX), {"middle": False})

    def test_what_cannot_be_read_is_left_out(self):
        """A pin with no file, a file that is not JSON, a caller the lock does not list, or no lock: left out, so the
        call counts as a change. A cycle counts as a change too."""
        t = self.tree(caller=([ai("a")], ["gone", "broken"]))
        t["brain/broken/1.0.0.json"] = b"{"
        self.assertEqual(s.sub_flow_changes(t, "brain/caller/1.0.0.json", MATRIX), {})
        self.assertEqual(s.sub_flow_changes(t, "brain/other/1.0.0.json", MATRIX), {})
        self.assertEqual(s.sub_flow_changes({}, "brain/caller/1.0.0.json", MATRIX), {})
        loop = ai("s", sub_flow={"workflow_id": "b", "version": "=1.0.0"}, done=False)
        back = ai("s", sub_flow={"workflow_id": "a", "version": "=1.0.0"}, done=False)
        t = self.tree(caller=([ai("c")], ["a"]), a=([loop], ["b"]), b=([back], ["a"]))
        self.assertEqual(s.sub_flow_changes(t, "brain/caller/1.0.0.json", MATRIX), {"a": True})


class NothingLooked(unittest.TestCase):
    """Only a step that really looked leads to nothing_to_do: a failure, a source it could not read, a step that could
    not run or is not sure never does. Going back to a step that looks again is no finding."""

    END = {"pass": {"end": "nothing_to_do"}}

    def run_(self, look_routes, result=("found", "none")):
        look = ai("look", ["read", "git_read"], result=list(result), routes={"found": "next", "none": {"goto": "report_nothing"},
                                                                       **look_routes})
        stages = (look, gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]),
                  ai("report", routes={"pass": "complete"}), ai("report_nothing", routes=self.END))
        return nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0])

    def test_a_failure_that_reports_nothing_to_do_is_refused(self):
        self.assertEqual(self.run_({"failed": {"goto": "report_nothing"}}),
                         ["nothing: report_nothing: a run can end as nothing_to_do from a step that did not look: "
                          "look (failed) → report_nothing (pass)"])

    def test_a_choice_after_a_failure_that_reports_nothing_to_do_is_refused(self):
        found = self.run_({"failed": {"ask": {"timeout": "none", "choices": {"report": {"goto": "report_nothing"},
                                                                           "stop": "halt"}}}})
        self.assertEqual(len(found), 1)
        self.assertIn("look (failed)", found[0])

    def test_an_unknown_result_that_reports_nothing_to_do_is_refused(self):
        found = self.run_({"unknown": {"goto": "report_nothing"}}, result=("found", "none", "unknown"))
        self.assertEqual(found, ["nothing: report_nothing: a run can end as nothing_to_do from a step that did not "
                                 "look: look (unknown) → report_nothing (pass)"])

    def test_every_key_that_did_not_look_counts(self):
        for key in ("source_unreadable", "error", "skipped", "not_checked"):
            with self.subTest(key=key):
                found = self.run_({key: {"goto": "report_nothing"}}, result=("found", "none", key))
                self.assertEqual(found, [f"nothing: report_nothing: a run can end as nothing_to_do from a step that did "
                                         f"not look: look ({key}) → report_nothing (pass)"])

    def test_a_way_with_no_step_that_decided_is_refused(self):
        look = ai("look", ["read"], routes={"pass": {"goto": "report_nothing"}})
        stages = (look, gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]),
                  ai("report", routes={"pass": "complete"}), ai("report_nothing", routes=self.END))
        self.assertEqual(nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0]),
                         ["nothing: report_nothing: a run can end as nothing_to_do with no step on the way that decided "
                          "it (declared results): look (pass) → report_nothing (pass)"])

    def test_a_failure_that_goes_to_a_step_that_looks_and_decides_passes(self):
        # The step it goes to looks itself, and decides: it ends as nothing_to_do only by a result of its own.
        fetch = ai("fetch", ["read"], routes={"failed": {"goto": "look", "loop": "again", "else": "halt"}})
        look = ai("look", ["read", "git_read"], result=["found", "none"], routes={"found": "next", "none": {"end": "nothing_to_do"}})
        stages = (fetch, look, gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]),
                  ai("report", routes={"pass": "complete"}))
        self.assertEqual(nothing(brain(*stages, loops={"again": {"max": 2}}, outcomes={"nothing_to_do": "complete"})[0]), [])
        # Its own failure that looks again is no finding either.
        look2 = {**look, "routes": {**look["routes"], "failed": {"goto": "look", "loop": "again", "else": "halt"}}}
        self.assertEqual(nothing(brain(ai("start"), look2, *stages[2:], loops={"again": {"max": 2}},
                                       outcomes={"nothing_to_do": "complete"})[0]), [])

    def test_a_failure_that_looks_again_passes(self):
        self.assertEqual(self.run_({"failed": {"ask": {"timeout": "none", "choices": {
            "again": {"goto": "look", "loop": "person"}, "stop": "halt"}}}}), [])

    def test_a_report_that_retries_itself_passes(self):
        again = {"ask": {"timeout": "none", "answers": "orchestrator", "choices": {"again": "retry", "stop": "halt"}}}
        look = ai("look", ["read"], result=["found", "none"], routes={"found": "next", "none": {"goto": "report_nothing"}})
        stages = (look, gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"}),
                  ai("report_nothing", routes={**self.END, "failed": again, "blocked": again}))
        self.assertEqual(nothing(brain(*stages, outcomes={"nothing_to_do": "complete"})[0]), [])

    def test_cause_elsewhere_is_never_a_success(self):
        stages = (ai("look", result=["change", "no_local_change"], routes={"no_local_change": {"goto": "report_elsewhere"}}),
                  gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]), ai("report", routes={"pass": "complete"}),
                  ai("report_elsewhere", routes={"pass": {"end": "cause_elsewhere"}}))
        self.assertEqual(nothing(brain(*stages, outcomes={"cause_elsewhere": "escalate"})[0]), [])
        self.assertEqual(nothing(brain(*stages, outcomes={"cause_elsewhere": "complete"})[0]),
                         ["nothing: cause_elsewhere: is declared 'complete'; a cause outside the repository is reported "
                          "to a person (escalate), never as done"])
        # Ended as complete, it also goes round the acceptance gate.
        self.assertTrue(outcome(brain(*stages, outcomes={"cause_elsewhere": "complete"})[0]))


class OnMain(unittest.TestCase):
    """The newest version of each flow on this branch, as the checks read it."""

    # container-image 1.1.0, published since, is listed in known-findings.json too.
    FIVE = ["api-migration/1.1.0", "ci-health/1.2.0", "container-image/1.1.0", "feature-flag/1.1.0", "golden-update/1.1.0",
            "refactor/1.1.0"]

    def test_the_acceptance_findings_are_the_five_flows_being_rewritten(self):
        # Each can end well round its acceptance gate: a decline or a "no change" result that reports as done. New
        # versions of these five are being written; until they land, these are the expected findings.
        root = Path(__file__).resolve().parent.parent
        newest = {}
        for path in root.glob("brain/*/*.json"):
            v = tuple(int(x) for x in path.stem.split("."))
            if path.parent.name not in newest or v > newest[path.parent.name][0]:
                newest[path.parent.name] = (v, path)
        found = []
        for fid, (_, path) in sorted(newest.items()):
            doc = json.loads(path.read_text("utf-8"))
            if "tamma:catalogSpec" in doc.get("customProperties", {}):
                if rule(s.brain_findings(doc, MATRIX)[0], "acceptance"):
                    found.append(f"{fid}/{path.stem}")
        self.assertEqual(found, self.FIVE)


def post(sid="post", key="tracker.issue.comment", **routes):
    return {"stage_id": sid, "title": "Post the note", "role": "orchestrator", "kind": "bookkeeping",
            "call": {"type": "tracker_action", "key": key}, "routes": routes}


class TrackerDraft(unittest.TestCase):
    """Desktop 0.1.70 runs only file_issue of tracker_action: a post it cannot make ends at the report, as a draft."""

    def head(self, sid="post", key="tracker.issue.comment"):
        return f"draft: {sid}: posts {key}, which Desktop cannot do yet, and its blocked result "

    def test_blocked_goes_straight_to_the_report(self):
        self.assertEqual(s.draft_findings([ai("write"), post(blocked={"goto": "report"}), ai("report")]), [])

    def test_an_unrouted_blocked_post_is_named(self):
        self.assertEqual(s.draft_findings([ai("write"), post(denied="halt"), ai("report")]),
                         [self.head() + "has no route: route it to the report, which keeps the text as a draft"])

    def test_no_ask_retry_or_loop_on_it(self):
        plain = self.head() + "must go straight to the report by a plain goto, with no ask, retry or loop"
        for route in ("halt", "retry", "ask", {"retry": {"attempts": 1}}, {"ask": {"choices": {"again": {"goto": "post"}}}},
                      {"goto": "report", "loop": "rounds"}, {"goto": "report", "else": "halt"}, "next"):
            with self.subTest(route=route):
                self.assertEqual(s.draft_findings([ai("write"), post(blocked=route), ai("report")]), [plain])
        self.assertEqual(s.draft_findings([ai("write"), post(blocked={"goto": 3}), ai("report")]),
                         [self.head() + "has a route this rule cannot read"])

    def test_it_goes_forward_to_a_stage_that_neither_reads_back_nor_posts(self):
        self.assertEqual(s.draft_findings([ai("write"), post(blocked={"goto": "write"}), ai("report")]),
                         [self.head() + "must go to a later stage, the report"])
        may = "which may post, read back or run a sub-flow; it goes to the report"
        self.assertEqual(s.draft_findings([post(blocked={"goto": "verify"}), ai("verify", ["read", "tracker_read"]), ai("report")]),
                         [self.head() + f"goes to verify {may}"])
        two = [post(blocked={"goto": "again"}), post("again", blocked={"goto": "report"}), ai("report")]
        self.assertEqual(s.draft_findings(two), [self.head() + f"goes to again {may}"])

    def test_nothing_after_the_report_posts_or_reads_back_either(self):
        may = "which may post, read back or run a sub-flow; it goes to the report"
        # backlog-refinement 1.1.0's shape: a gate with no call of its own, then another post and a read-back.
        gate_ = {"stage_id": "approve", "title": "Approve", "role": "orchestrator", "kind": "gate"}
        stages = [post(blocked={"goto": "approve"}), gate_, post("post_more", blocked={"goto": "report"}), ai("report")]
        self.assertEqual(s.draft_findings(stages)[0], self.head() + f"goes to approve, from which a way reaches post_more, {may}")
        later = [post(blocked={"goto": "report"}), ai("report"), ai("check", ["read", "forge_read"])]
        self.assertEqual(s.draft_findings(later), [self.head() + f"goes to report, from which a way reaches check, {may}"])
        for target in ({"stage_id": "report", "sub_flow": {"flow": "file-tracker-issues"}},
                       ai("report", after=[{"type": "tracker_action", "key": "tracker.issue.comment"}]),
                       {"stage_id": "report", "kind": "bookkeeping", "action_key": "forge.pr.comment"},
                       ai("report", ["read", "tracker_doc_publish"])):
            with self.subTest(target=target):
                self.assertEqual(s.draft_findings([post(blocked={"goto": "report"}), target]), [self.head() + f"goes to report {may}"])
        self.assertEqual(s.draft_findings([post(blocked={"goto": "report"}), ai("report", ["read", "git_read"])]), [])

    def test_no_way_from_the_report_leads_back_to_the_post(self):
        report = ai("report", routes={"pass": {"ask": {"choices": {"repost": {"goto": "post"}, "stop": "halt"}}}})
        self.assertEqual(s.draft_findings([post(blocked={"goto": "report"}), report]),
                         [self.head() + "goes to report, from which a way leads back to the post"])

    def test_which_calls_it_covers(self):
        for key in ("tracker.issue.create", "tracker.issue.label", "tracker.doc.publish", "tracker.iteration.create",
                    "forge.pr.comment", "forge.pr.review.comment", "labels.write", "triage.mark", "split.create"):
            with self.subTest(key=key):
                self.assertEqual(len(s.draft_findings([post(key=key), ai("report")])), 1)
        for key in ("file_issue", "forge.pr.checks.wait", "git.release.publish"):
            with self.subTest(key=key):
                self.assertEqual(s.draft_findings([post(key=key), ai("report")]), [])
        git = {**post(), "call": {"type": "git_action", "key": "tracker.issue.comment"}}
        self.assertEqual(s.draft_findings([git, ai("report")]), [], "only a tracker_action call is Desktop's tracker")

    def test_it_is_a_walker_rule_of_every_brain_flow(self):
        fail, _ = brain_all(ai("write"), post(denied="halt"), ai("report"))
        self.assertIn(self.head() + "has no route: route it to the report, which keeps the text as a draft", fail)


def unknown(fail):
    return rule(fail, "unknown")


class UnknownResult(unittest.TestCase):
    """A step that checks something (a live check, or one procedure-steps.json marks held) declares an unknown (or
    unreadable) result with its own route: a source it could not read is never changed, passed or verified."""

    NONE = ("unknown: check: checks something and declares no unknown (or unreadable) result; a source it could not "
            "read is never a verdict")

    def check_(self, result, routes=None, **more):
        return ai("check", result=list(result), routes=routes or {}, **more)

    def test_a_verdict_without_unknown_is_refused(self):
        for result, held in ((["same", "changed"], "same"), (["ok", "bad"], "ok"), (["valid", "invalid"], "valid"),
                             (["fixed", "still_failing"], "fixed"), (["proven", "not_proven"], "proven")):
            with self.subTest(result=result):
                self.assertEqual(unknown(brain(self.check_(result, held=held), ai("go"))[0]), [self.NONE])

    def test_an_unknown_routed_on_its_own_way_passes(self):
        st = self.check_(["same", "changed", "unknown"], {"changed": "halt", "unknown": {"goto": "ask_person"}}, held="same")
        self.assertEqual(unknown(brain(st, ai("go"), ai("ask_person"))[0]), [])
        st = self.check_(["ready", "rollout_unknown"], {"rollout_unknown": "escalate"}, held="ready")
        self.assertEqual(unknown(brain(st, ai("go"))[0]), [])
        st = self.check_(["ok", "bad", "source_unreadable"], {"bad": "halt", "source_unreadable": "escalate"}, held="ok")
        self.assertEqual(unknown(brain(st, ai("go"))[0]), [])

    def test_an_unknown_left_unrouted_or_routed_as_held_is_refused(self):
        self.assertEqual(unknown(brain(self.check_(["passed", "failing", "unreadable"], {"failing": "halt"}, held="passed"),
                                       ai("go"))[0]),
                         ["unknown: check: does not route unreadable itself"])
        st = self.check_(["passed", "failing", "unknown"], {"passed": "next", "failing": "halt", "unknown": "next"}, held="passed")
        self.assertEqual(unknown(brain(st, ai("go"))[0]),
                         ["unknown: check: routes unknown as it routes a verdict that the check held"])
        # Where the routes go counts, not how they are written.
        st = self.check_(["passed", "failing", "unknown"], {"passed": "next", "failing": "halt", "unknown": {"goto": "go"}},
                         held="passed")
        self.assertEqual(unknown(brain(st, ai("go"))[0]),
                         ["unknown: check: routes unknown as it routes a verdict that the check held"])

    def test_a_live_check_named_by_confirms_is_a_checking_step(self):
        fail, _ = brain(*Procedures.steps())
        self.assertEqual(unknown(fail), [self.NONE.replace("check:", f"{sid}:", 1) for sid in ("check", "checked")])

    def test_only_a_marked_step_is_held_to_it(self):
        # A planner, a picker and a result that starts with not_ are no check unless marked.
        for result in (["same", "changed"], ["some", "none"], ["small", "large"], ["not_needed", "needed"]):
            with self.subTest(result=result):
                self.assertEqual(unknown(brain(self.check_(result), ai("go"))[0]), [])
        self.assertEqual(unknown(brain(ai("plan"), ai("go"))[0]), [])


def question(fill):
    return {"fill": fill}


def source(sid, field="target", cap=80, **more):
    return ai(sid, output={"local": {field: {"type": "string", "max_chars": cap}}}, **more)


def ask(sid="approve", q=None, reads=("plan",), **more):
    return gate(sid, "deploy.dev", human_approval_question=q if q is not None else question("Deploy {plan.target}?"),
                reads_stages=list(reads), **more)


class Questions(unittest.TestCase):
    """A filled gate question fits the client's cap (1000 characters) at the caps its fields declare, and fills only
    top-level fields of a step that has run on every way to it."""

    def found(self, *stages, **spec):
        return rule(brain(*stages, **spec)[0], "question")

    def test_a_question_within_its_caps_passes(self):
        self.assertEqual(self.found(source("plan"), ask(), ai("do", ["read", "deploy_dev"])), [])

    def test_the_longest_filled_text_is_at_most_1000(self):
        long = question("x" * 900 + " {plan.target}")
        self.assertEqual(self.found(source("plan", cap=150), ask(q=long), ai("do", ["read", "deploy_dev"])),
                         ["question: approve: filled at its caps it can be 1051 characters; the client shows at most 1000"])

    def test_a_field_with_no_cap_is_refused(self):
        plan = ai("plan", output={"local": {"target": {"type": "string"}}})
        self.assertEqual(self.found(plan, ask(), ai("do", ["read", "deploy_dev"])),
                         ["question: approve: {plan.target} has no cap (max_chars, or an enum in report)"])

    def test_a_report_enum_is_a_cap(self):
        plan = ai("plan", output={"report": {"target": {"type": "string", "enum": ["staging", "dev"]}}})
        self.assertEqual(self.found(plan, ask(), ai("do", ["read", "deploy_dev"])), [])

    def test_only_a_top_level_field_fills(self):
        plan = ai("plan", output={"local": {"sections": ["target"]}})
        self.assertEqual(self.found(plan, ask(), ai("do", ["read", "deploy_dev"])),
                         ["question: approve: {plan.target} is no top-level field of plan's output.local or report"])

    def test_the_step_runs_on_every_way_to_the_question(self):
        start = ai("start", routes={"pass": {"goto": "approve"}, "failed": "halt"})
        self.assertEqual(self.found(start, source("plan"), ask(), ai("do", ["read", "deploy_dev"])),
                         ["question: approve: {plan.target} is filled from plan, which a way to the question skips"])
        later = [source("plan2"), ask(reads=("plan2",), q=question("Deploy {plan2.target}?"))]
        self.assertEqual(self.found(ai("start"), *later, ai("do", ["read", "deploy_dev"])), [])

    def test_a_plain_question_is_at_most_1000(self):
        self.assertEqual(self.found(ai("plan"), ask(q="y" * 1001), ai("do", ["read", "deploy_dev"])),
                         ["question: approve: is 1001 characters; the client shows at most 1000"])

    def test_an_input_needs_a_cap_too(self):
        q = question("Deploy {input.target}?")
        self.assertEqual(self.found(ai("plan"), ask(q=q, reads=()), ai("do", ["read", "deploy_dev"]),
                                    inputs={"target": {"type": "string", "max_chars": 60}}), [])
        self.assertEqual(self.found(ai("plan"), ask(q=q, reads=()), ai("do", ["read", "deploy_dev"]),
                                    inputs={"target": {"type": "string"}}),
                         ["question: approve: {input.target} has no cap (max_chars)"])


ORC = {"timeout": "none", "answers": "orchestrator"}


def picks(fail):
    return rule(fail, "orchestrator")


def limit_(sid, choice, loop="rounds"):
    return (f"orchestrator: {sid}: the Orchestrator may pick {choice} (routes.revise) on the ask once loop {loop} has "
            "run out; only a person may decide past a cap")


def reset_(sid, choice, loops, key="revise"):
    return (f"orchestrator: {sid}: the Orchestrator may pick {choice} (routes.{key}), which resets {loops} without a "
            "cap of its own; only a person may reset a cap")


def no_max_(sid, choice, loop, key="revise"):
    return (f"orchestrator: {sid}: the Orchestrator may pick {choice} (routes.{key}), which goes by loop {loop}, which "
            "has no max; only a person may go round a loop with no cap")


def ends_(sid, choice, to, key):
    return f"orchestrator: {sid}: the Orchestrator may pick {choice} (routes.{key}), which goes to {to} and ends the run; only a person may"


def retry_(sid, key):
    return (f"orchestrator: {sid}: the Orchestrator may pick retry (routes.{key}): an ask with no choices offers retry, "
            "which goes round with no cap; only a person may")


class OrchestratorChoices(unittest.TestCase):
    """Only what the engine lets the Orchestrator pick is held: AskWaitOf (CatalogFlowPolicy.Routes.cs:451-455 at
    74cb1fb) marks a choice only when KeepsGoing (:463-474) holds, which leaves halt, end, escalate, a goto to an
    undo stage or one that may run nothing, and a capped goto whose else does not keep going to a person. Of the
    rest, a person's are a reset of a cap without a cap of its own, a loop with no max, a goto or next that ends
    well or goes round acceptance, any choice past a cap, and a plain ask's retry."""

    @staticmethod
    def report_():
        return ai("report", title="Report what was done and what is left", role="tech_writer", routes={"pass": "complete"})

    def test_a_choice_to_the_report_is_refused(self):
        # adr 1.1.0, check_redraft: the worktree changed, and "stop" goes to the report.
        check = ai("check_redraft", routes={"as_left": {"goto": "draft"}, "changed": {"ask": {
            **ORC, "reason": "worktree_changed",
            "choices": {"resolved_it": {"goto": "check_redraft", "loop": "person"}, "stop": {"goto": "report"}}}}},
                   result=["as_left", "changed"])
        fail, _ = brain(check, ai("draft", ["read", "edit"]), self.report_(), loops={"person": {}})
        self.assertEqual(picks(fail), [no_max_("check_redraft", "resolved_it", "person", "changed"),
                                       ends_("check_redraft", "stop", "report", "changed")])

    def test_a_choice_to_a_stage_off_the_runs_own_way_that_ends_it_is_refused(self):
        # branch-sync 1.1.0, run_checks: the loop ran out, and "abandon" undoes the merge. Whatever the stage is
        # called: a stage the run reaches only by a choice, that then ends it, ends the run.
        for sid, title, tools in (("abandon_sync", "Undo the merge", ["read", "bash"]),
                                  ("restore_branch", "Put the branch back as it was", ["read", "bash"]),
                                  ("reset_branch", "Tidy", ["read", "edit"])):
            with self.subTest(sid=sid):
                limit = {"ask": {**ORC, "reason": "loop_limit", "choices": {"abandon": {"goto": sid}, "abort": "halt"}}}
                stages = (ai("resolve", ["read", "edit"]),
                          ai("run_checks", routes={"revise": {"goto": "resolve", "loop": "rounds", "else": limit}}),
                          self.report_(), ai(sid, tools, title=title, routes={"pass": "complete"}))
                fail, _ = brain(*stages, loops={"rounds": {"max": 3}})
                self.assertEqual(picks(fail), [limit_("run_checks", "abandon"), ends_("run_checks", "abandon", sid, "revise")])

    def test_a_choice_to_a_call_stage_or_a_sub_flow_that_then_completes_is_refused(self):
        close = {"stage_id": "close_pull_request", "title": "Close", "role": "developer", "kind": "bookkeeping",
                 "call": {"type": "git_action", "key": "close_pull_request"}, "routes": {"pass": "complete", "denied": "halt"}}
        child = ai("deliver_anyway", sub_flow={"workflow_id": "deliver-pull-request", "version": "=1.0.0"}, done=False,
                   routes={"completed": "complete"})
        for target in (close, child):
            with self.subTest(target=target["stage_id"]):
                check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {
                    "give_up": {"goto": target["stage_id"]}, "again": {"goto": "work", "loop": "fix", "else": {
                        "ask": {"timeout": "none", "choices": {"stop": "halt"}}}}}}}})
                fail, _ = brain(ai("work", ["read", "edit"]), check, self.report_(), target, loops={"fix": {"max": 2}})
                self.assertEqual(picks(fail), [ends_("check", "give_up", target["stage_id"], "bad")])

    LIMIT_STAGES = staticmethod(lambda limit: (ai("resolve", ["read", "edit"]),
                                               ai("run_checks", routes={"revise": {"goto": "resolve", "loop": "rounds", "else": limit}}),
                                               ai("report", routes={"pass": "complete"})))

    def test_a_choice_on_a_caps_limit_is_refused(self):
        # C3's loop_limit asks: retry goes by person, which has no max, and resets the cap.
        limit = {"ask": {**ORC, "reason": "loop_limit", "choices": {
            "retry": {"goto": "resolve", "loop": "person", "reset": ["rounds"]}, "stop": "halt"}}}
        fail, _ = brain(*self.LIMIT_STAGES(limit), loops={"rounds": {"max": 3}, "person": {}})
        self.assertEqual(picks(fail), [limit_("run_checks", "retry"), reset_("run_checks", "retry", "rounds"),
                                       no_max_("run_checks", "retry", "person")])
        # Without the reset, still on the limit and by a loop with no max.
        limit["ask"]["choices"]["retry"] = {"goto": "resolve", "loop": "person"}
        fail, _ = brain(*self.LIMIT_STAGES(limit), loops={"rounds": {"max": 3}, "person": {}})
        self.assertEqual(picks(fail), [limit_("run_checks", "retry"), no_max_("run_checks", "retry", "person")])
        # A cap of its own, with a person's else, is still past the first cap.
        person = {"ask": {"choices": {"retry": {"goto": "resolve", "loop": "person", "reset": ["rounds", "again"]},
                                      "stop": "halt"}, "timeout": "none"}}
        limit["ask"]["choices"]["retry"] = {"goto": "resolve", "loop": "again", "reset": ["rounds"], "else": person}
        fail, _ = brain(*self.LIMIT_STAGES(limit), loops={"rounds": {"max": 3}, "again": {"max": 2}, "person": {}})
        self.assertEqual(picks(fail), [limit_("run_checks", "retry")])
        # A person-only ask may reset a cap by any loop: a person decides each time.
        fail, _ = brain(*self.LIMIT_STAGES(person), loops={"rounds": {"max": 3}, "again": {"max": 2}, "person": {}})
        self.assertEqual(picks(fail), [])

    def test_the_else_of_a_capped_goto_is_the_orchestrators_too(self):
        # keeps_going holds this one: its else goes on to the report, and the run ends with no one asked.
        check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {
            "retry": {"goto": "apply", "loop": "extra", "else": {"goto": "report"}}, "stop": "halt"}}}})
        stages = lambda: (ai("apply", ["read", "edit"]), check, self.report_())  # noqa: E731
        self.assertEqual(picks(brain(*stages(), loops={"extra": {"max": 2}})[0]), [ends_("check", "retry", "report", "bad")])
        check["routes"]["bad"]["ask"]["choices"]["retry"]["else"] = "next"
        self.assertEqual(picks(brain(*stages(), loops={"extra": {"max": 2}})[0]), [ends_("check", "retry", "report", "bad")])
        # An else the Orchestrator answers is on the cap's limit: its choices it may pick are refused.
        check["routes"]["bad"]["ask"]["choices"]["retry"]["else"] = {"ask": {**ORC, "choices": {"again": {"goto": "apply"}}}}
        self.assertEqual(picks(brain(*stages(), loops={"extra": {"max": 2}})[0]),
                         [limit_("check", "again", "extra").replace("routes.revise", "routes.bad")])
        # Its else a person's ask, or one that stops (not the Orchestrator's to pick at all), passes.
        for other in ({"ask": {"timeout": "none", "choices": {"stop": "halt"}}}, "escalate", {"ask": {**ORC, "choices": {"stop": "halt"}}}):
            with self.subTest(other=other):
                check["routes"]["bad"]["ask"]["choices"]["retry"]["else"] = other
                self.assertEqual(picks(brain(*stages(), loops={"extra": {"max": 2}})[0]), [])

    def test_a_nested_orchestrator_ask_is_held_too(self):
        inner = {"ask": {**ORC, "choices": {"stop": {"goto": "report"}, "again": "retry"}}}
        check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {"timeout": "none", "choices": {"more": inner, "stop": "halt"}}}})
        fail, _ = brain(check, ai("work", ["read", "edit"]), self.report_())
        self.assertEqual(picks(fail), [ends_("check", "stop", "report", "bad")])

    def test_a_plain_orchestrator_ask_offers_an_uncapped_retry(self):
        # It offers retry and abort; abort escalates, which KeepsGoing leaves to a person.
        plain = ai("check", result=["ok", "bad"], routes={"bad": {"ask": dict(ORC)}})
        self.assertEqual(picks(brain(plain, ai("work", ["read", "edit"]), self.report_())[0]), [retry_("check", "bad")])
        person = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {"timeout": "none"}}})
        self.assertEqual(picks(brain(person, ai("work", ["read", "edit"]), self.report_())[0]), [])
        # With choices, only those are judged.
        chosen = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {"again": "retry", "stop": "halt"}}}})
        self.assertEqual(picks(brain(chosen, ai("work", ["read", "edit"]), self.report_())[0]), [])

    def test_a_choice_the_engine_offers_a_person_only_passes(self):
        # KeepsGoing (Routes.cs:463-474 at 74cb1fb) is false for these: the Orchestrator cannot pick them.
        undo_ = undo("back", ["read", "bash"], routes={"pass": "next"})
        for raw in ("escalate", "complete", {"end": "completed"}, {"end": "unfinished"}, {"goto": "back"},
                    {"goto": "report", "loop": "l", "else": "escalate"}):
            with self.subTest(raw=raw):
                check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {"again": "retry", "give_up": raw}}},
                                                              "failed": {"goto": "back"}})
                fail, _ = brain(check, ai("work", ["read", "edit"]), self.report_(), undo_, outcomes={"unfinished": "escalate"},
                                loops={"l": {"max": 2}})
                self.assertEqual(picks(fail), [])

    def test_a_choice_that_halts_passes(self):
        # The Orchestrator cannot pick a halt (KeepsGoing); the flow offers it to a person.
        check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {"again": "retry", "stop": "halt"}}}})
        self.assertEqual(picks(brain(check, ai("work", ["read", "edit"]), self.report_())[0]), [])

    def test_a_choice_round_the_acceptance_gate_is_refused(self):
        check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {"skip": {"goto": "ship"}, "stop": "halt"}}}})
        stages = (ai("plan"), check, gate("accept", "doc.accept.plan"), ai("ship", ["read", "write"]), ai("tidy", ["read", "write"]),
                  self.report_())
        self.assertEqual(picks(brain(*stages)[0]), ["orchestrator: check: the Orchestrator may pick skip (routes.bad), which "
                                                    "goes to ship and goes round the acceptance gate to a successful end; only a person may"])
        # Past the gate, a choice forward that goes on is no finding.
        after = ai("after", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {"skip": {"goto": "tidy"}, "stop": "halt"}}}})
        self.assertEqual(picks(brain(ai("plan"), gate("accept", "doc.accept.plan"), after, ai("ship", ["read", "write"]),
                                     ai("tidy", ["read", "write"]), self.report_())[0]), [])

    def callers_delivery(self, verify, deliver_routes, extra=()):
        """The tail of revert, dependency-updates and toolchain-upgrade: deliver through the shared sub-flow, fix
        its checks, verify on the default branch, fix what it lacks, report."""
        deliver = ai("deliver", routes=deliver_routes, sub_flow={"workflow_id": "deliver-pull-request", "version": "=1.0.0"},
                     done=False)
        return (ai("apply", ["read", "edit"]), deliver, ai("fix_checks", ["read", "edit"]),
                ai(verify, result=["verified", "not_fully_delivered"], routes={"verified": {"goto": "report"}}),
                ai("fix_delivered", ["read", "edit"]), self.report_(), *extra)

    def test_a_delivery_that_stopped_reported_by_the_orchestrator_is_refused(self):
        # revert 1.2.0, dependency-updates 1.2.0, toolchain-upgrade 1.1.0 as first written: when the delivery
        # escalated or was halted, the Orchestrator could pick "report", and the run ended as if done.
        old = {"ask": {**ORC, "choices": {"report": {"goto": "report"}, "stop": "halt"}}}
        for verify in ("verify_reverted", "verify_updates", "verify_upgrade"):
            with self.subTest(flow=verify):
                stages = self.callers_delivery(verify, {"completed": {"goto": verify}, "checks_failing": "next",
                                                        "escalated": old, "halted": old})
                self.assertEqual(picks(brain(*stages)[0]), [ends_("deliver", "report", "report", key)
                                                            for key in ("escalated", "halted")])

    def test_a_delivery_that_stopped_goes_round_or_to_a_person(self):
        # As they are now: the Orchestrator may only deliver again, a capped number of times; to report the change
        # as not delivered (an escalate outcome) is a person's choice.
        nd = {"goto": "report_not_delivered"}
        person = {"ask": {"timeout": "none", "choices": {"report": nd, "stop": "halt"}}}
        again = {"ask": {**ORC, "choices": {"redeliver": {"goto": "deliver", "loop": "fix_rounds", "else": person},
                                            "person": person, "stop": "halt"}}}
        ending = ai("report_not_delivered", title="Report the change that was not delivered", role="tech_writer",
                    routes={"pass": {"end": "not_delivered"}})
        for verify in ("verify_reverted", "verify_updates", "verify_upgrade"):
            with self.subTest(flow=verify):
                stages = self.callers_delivery(verify, {"completed": {"goto": verify}, "checks_failing": "next",
                                                        "not_delivered": nd, "escalated": again, "halted": again},
                                               extra=(ending,))
                fail, _ = brain(*stages, loops={"fix_rounds": {"max": 3}}, outcomes={"not_delivered": "escalate"})
                self.assertEqual(picks(fail), [])

    def test_a_persons_choice_and_a_choice_that_goes_on_pass(self):
        person = ai("check", routes={"changed": {"ask": {"timeout": "none", "choices": {"stop": {"goto": "report"}}}}},
                    result=["ok", "changed"])
        self.assertEqual(picks(brain(person, ai("work", ["read", "edit"]), self.report_())[0]), [])
        going = ai("check", routes={"changed": {"ask": {**ORC, "choices": {"skip": {"goto": "work"}, "stop": "halt"}}}},
                   result=["ok", "changed"])
        self.assertEqual(picks(brain(going, ai("other", ["read", "edit"]), ai("work", ["read", "edit"]), self.report_())[0]), [])

    def test_go_on_to_a_read_only_step_that_then_reports_passes(self):
        # The read-only step is the run's own work: only a stage that goes straight to the end winds it up.
        check = ai("check", result=["ok", "changed"], routes={"changed": {"ask": {**ORC, "choices": {"go_on": "next", "stop": "halt"}}}})
        audit = ai("audit", ["read", "grep"], title="Write the audit")
        self.assertEqual(picks(brain(check, audit, self.report_())[0]), [])
        # Straight to the report, it ends the run.
        self.assertEqual(picks(brain(check, self.report_())[0]), [ends_("check", "go_on", "report", "changed")])

    def test_a_choice_back_round_or_to_a_child_flow_passes(self):
        person = {"ask": {"timeout": "none", "choices": {"stop": "halt"}}}
        child = ai("verify", routes={"completed": "next", "halted": {"ask": {**ORC, "choices": {
            "retry": {"goto": "verify", "loop": "again", "else": person}, "stop": "halt"}}}},
                   sub_flow={"workflow_id": "verify-citations", "version": "=1.0.0"}, done=False)
        report_ = self.report_()
        self.assertEqual(picks(brain(ai("work", ["read", "edit"]), child, report_, loops={"again": {"max": 2}})[0]), [])
        deliver = ai("deliver", routes={"completed": "next", "halted": {"ask": {**ORC, "choices": {"skip": {"goto": "verify2"}}}}},
                     sub_flow={"workflow_id": "deliver", "version": "=1.0.0"}, done=False)
        verify2 = {**child, "stage_id": "verify2", "routes": {"completed": "next"}}
        self.assertEqual(picks(brain(deliver, verify2, report_)[0]), [])

    def test_a_choice_to_check_again_passes(self):
        # artifact-publish: when the publish fails, the Orchestrator may have the registry read again.
        run = ai("publish", ["read", "bash"], routes={"failed": {"ask": {**ORC, "choices": {"check": {"goto": "verify"},
                                                                                         "stop": "halt"}}}})
        for verify in (ai("verify", ["read", "bash"], read_only=True, confirms="publish"),
                       ai("verify", ["read", "bash"], read_only=True, result=["published", "missing", "unknown"]),
                       ai("verify", ["read", "bash"], read_only=True)):
            with self.subTest(verify=verify):
                self.assertEqual(picks(brain(run, verify, self.report_())[0]), [])
        # A check that goes straight to the end decides nothing on the way: it winds the run up.
        plain = ai("verify", ["read", "bash"], read_only=True, routes={"pass": "complete"})
        self.assertEqual(picks(brain(run, plain, self.report_())[0]), [ends_("publish", "check", "verify", "failed")])

    def test_a_choice_through_a_last_stage_before_a_finally_stage_is_refused(self):
        # Past the last normal stage only finally stages run, and the run ends.
        tidy = {**ai("tidy", ["read", "bash"], title="Tidy up"), "finally": True}
        check = ai("check", routes={"failed": {"ask": {**ORC, "choices": {"wrap": {"goto": "wrap"}, "again": "retry"}}}})
        fail, _ = brain(check, ai("work", ["read", "edit"]), ai("wrap", title="Sum up"), tidy)
        self.assertEqual(picks(fail), [ends_("check", "wrap", "wrap", "failed")])

    def test_a_cycle_of_reports_does_not_end_the_run(self):
        # Two stages that send the run to each other never reach the end: neither winds it up, whichever is read first.
        check = ai("check", result=["ok", "bad"], routes={"bad": {"ask": {**ORC, "choices": {
            "a": {"goto": "one"}, "b": {"goto": "two"}, "stop": "halt"}}}})
        one = ai("one", routes={"pass": {"goto": "two", "loop": "l", "else": {"ask": {"timeout": "none"}}}})
        two = ai("two", routes={"pass": {"goto": "one", "loop": "l2", "else": {"ask": {"timeout": "none"}}}})
        self.assertEqual(picks(brain(check, one, two, loops={"l": {"max": 2}, "l2": {"max": 2}})[0]), [])


class ProcedureFacts(unittest.TestCase):
    """The checks read by_procedure and confirms from procedure-steps.json, never from a stage: tamma's engine 17
    refuses a stage field it does not know (tools/stage_fields.py)."""

    def test_a_stage_field_does_not_count(self):
        doc = flow(*Procedures.steps(), description="Deploy the release, and watch it.")
        fail, _ = s.brain_findings(doc, MATRIX, steps={})
        self.assertIn("promises: the flow's name or description promises to deploy, and no step does it", rule(fail, "promises"))
        stages, steps = lift(Procedures.steps())
        fail, _ = s.brain_findings(flow(*stages, description="Deploy the release, and watch it."), MATRIX, steps=steps)
        self.assertEqual(rule(fail, "promises"), [])

    def test_without_steps_the_repository_file_is_read(self):
        stages, _ = lift(Procedures.steps())
        doc = flow(*stages, fid="no-such-flow", description="Deploy the release, and watch it.")
        fail, _ = s.brain_findings(doc, MATRIX)
        self.assertIn("promises: the flow's name or description promises to deploy, and no step does it", rule(fail, "promises"))


class Reach(unittest.TestCase):
    """A step that names an earlier step's output gets it: reads_stages in Brain, an earlier document in Lite."""

    def test_a_brief_naming_an_earlier_stage_has_it_in_reads_stages(self):
        plan = ai("draft_plan", brief="Write the plan")
        use = ai("apply", brief="Apply what draft_plan wrote")
        self.assertEqual(rule(brain(plan, use)[0], "reach"), ["reach: stage 2: its brief names stage 1, which is not in its reads_stages"])
        self.assertEqual(rule(brain(plan, ai("apply", brief="Apply what draft_plan wrote", reads_stages=["draft_plan"]))[0], "reach"), [])

    def test_a_one_word_id_counts_only_in_backticks_or_quotes(self):
        plan = ai("plan", brief="Write it")
        self.assertEqual(rule(brain(plan, ai("apply", brief="Apply the plan"))[0], "reach"), [])
        self.assertEqual(rule(brain(plan, ai("apply", brief="Apply the output of `plan`"))[0], "reach"),
                         ["reach: stage 2: its brief names stage 1, which is not in its reads_stages"])
        # A longer id that only contains an earlier stage's id does not name it.
        self.assertEqual(rule(brain(ai("draft_plan"), ai("apply", brief="Apply draft_plan_v2"))[0], "reach"), [])
        self.assertEqual(rule(brain(ai("draft_plan"), ai("apply", brief="Apply draft_plan"))[0], "reach"),
                         ["reach: stage 2: its brief names stage 1, which is not in its reads_stages"])
        # A later stage is not an earlier step's output.
        self.assertEqual(rule(brain(ai("apply", brief="Apply draft_plan"), ai("draft_plan"))[0], "reach"), [])

    def test_a_lite_step_that_reads_a_document_needs_one_made_before_it(self):
        plan = lstage("plan", docs=("plan",), on_pass={"goto": "code"})
        code = lstage("code", docs=("patch",), template="You get the plan. Write the change.")
        wf = lambda *st: {"workflows": [{"workflow_id": "w", "title": "Code", "entry": st[0]["stage_id"], "stages": list(st)}]}
        self.assertEqual(rule(s.findings("lite", wf(plan, code), MATRIX)[0], "reach"), [])
        made_after = lstage("plan", docs=("plan",))
        first = lstage("code", docs=("patch",), template="You get the plan. Write the change.", on_pass={"goto": "plan"})
        self.assertEqual(rule(s.findings("lite", wf(first, made_after), MATRIX)[0], "reach"), [
            "reach: playbook 1, stage 1: its template reads the plan, and no stage that can run before it produces one "
            "(requires.documents)"])
        # A summary requirement is met by a plan, so it counts as one; a sentence that says not asks for nothing.
        self.assertEqual(rule(s.findings("lite", wf(lstage("plan", docs=("summary",), on_pass={"goto": "code"}), code), MATRIX)[0], "reach"), [])
        alone = lambda template: rule(s.findings("lite", wf(lstage("code", docs=("patch",), template=template)), MATRIX)[0], "reach")
        self.assertEqual(alone("Use the plan."), ["reach: playbook 1, stage 1: its template reads the plan, and no stage that can "
                                                  "run before it produces one (requires.documents)"])
        self.assertEqual(alone("Do not use the plan."), [])

    def test_codex_3_each_document_after_a_read_verb_is_checked(self):
        plan = lstage("plan", docs=("plan",), on_pass={"goto": "code"})
        wf = lambda template: {"workflows": [{"workflow_id": "w", "title": "Code", "entry": "plan", "stages": [
            plan, lstage("code", docs=("patch",), template=template)]}]}
        for template in ("Use the plan and the patch.", "Use the plan, the patch.", "Use the plan or the latest patch."):
            self.assertEqual(rule(s.findings("lite", wf(template), MATRIX)[0], "reach"), [
                "reach: playbook 1, stage 2: its template reads the patch, and no stage that can run before it produces one "
                "(requires.documents)"], template)
        self.assertEqual(rule(s.findings("lite", wf("Use the plan and the issue."), MATRIX)[0], "reach"), [])

    def test_codex_64_a_compound_noun_is_no_document_and_a_list_shares_its_the(self):
        plan = lstage("plan", docs=("plan",), on_pass={"goto": "code"})
        wf = lambda template: {"workflows": [{"workflow_id": "w", "title": "Code", "entry": "plan", "stages": [
            plan, lstage("code", docs=("patch",), template=template)]}]}
        patch = ["reach: playbook 1, stage 2: its template reads the patch, and no stage that can run before it produces one "
                 "(requires.documents)"]
        self.assertEqual(rule(s.findings("lite", wf("Use the plan and patch."), MATRIX)[0], "reach"), patch)
        self.assertEqual(rule(s.findings("lite", wf("Use the plan and patch the fix."), MATRIX)[0], "reach"), [])
        alone = lambda template: rule(s.findings("lite", {"workflows": [{"workflow_id": "w", "title": "Code", "entry": "code",
                                                  "stages": [lstage("code", docs=("patch",), template=template)]}]}, MATRIX)[0], "reach")
        for template in ("Read the review comments.", "Use the plan template."):
            self.assertEqual(alone(template), [], template)
        # A "no" later in the sentence does not take the read back.
        self.assertEqual(len(alone("Use the plan to ensure no errors.")), 1)

    def test_a_lite_step_naming_an_earlier_stage_needs_its_document(self):
        wf = {"workflows": [{"workflow_id": "w", "title": "Docs", "entry": "draft_diagram", "stages": [
            lstage("draft_diagram", docs=(), on_pass={"goto": "check"}),
            lstage("check", template="Check what draft_diagram drew.")]}]}
        self.assertEqual(rule(s.findings("lite", wf, MATRIX)[0], "reach"),
                         ["reach: playbook 1, stage 2: its template names stage 1, whose requires.documents is empty"])
        # Declared in its reads_stages, the stage's output reaches it without a document; another stage's does not.
        check = wf["workflows"][0]["stages"][1]
        check["reads_stages"] = ["draft_diagram"]
        self.assertEqual(rule(s.findings("lite", wf, MATRIX)[0], "reach"), [])
        check["reads_stages"] = ["other"]
        self.assertEqual(len(rule(s.findings("lite", wf, MATRIX)[0], "reach")), 1)


class ReadTools(unittest.TestCase):
    """A step asked to read pull requests, issues or web links has forge_read, tracker_read or web_fetch."""

    def test_each_ask_needs_its_tool(self):
        for brief, tool in (("Read the open pull requests on this repository", "forge_read"),
                            ("Fetch all unresolved review comments", "forge_read"),
                            ("Inspect git history, related PRs/issues and owners", "tracker_read"),
                            ("Look at the linked issues for context", "tracker_read"),
                            ("Fetch the documentation pages the issue cites", "web_fetch")):
            fail, _ = brain(ai("look", ["read"], brief=brief))
            self.assertIn(f"its allowed_tools has no {tool}", " ".join(rule(fail, "read_tools")), brief)
            self.assertTrue(all(f.startswith("read_tools: stage 1: its brief asks it to read ") for f in rule(fail, "read_tools")))
            self.assertEqual(rule(brain(ai("look", ["read", "forge_read", "tracker_read", "web_fetch"], brief=brief))[0], "read_tools"), [])

    def test_making_one_or_saying_not_is_no_read(self):
        for brief in ("Open a pull request with the change", "Never push or open a PR", "This step cannot read the pull request",
                      "Review the drafted child issues", "File the drafted issues", "Read the issue and plan the change"):
            self.assertEqual(rule(brain(ai("x", ["read"], brief=brief))[0], "read_tools"), [], brief)

    def test_codex_1_pull_as_a_noun_and_feedback_the_step_is_given_are_no_ask(self):
        for brief in ("Answer the pull request review comments one by one",
                      "Address each pull request review thread"):
            self.assertEqual(rule(brain(ai("x", ["read"], brief=brief))[0], "read_tools"), [], brief)
        # Comments an earlier step collected, or that the step is given, are not read from the forge.
        self.assertEqual(rule(brain(ai("x", ["read"], brief="Read the collected PR review comments and fix each"))[0], "read_tools"), [])
        given = lstage("fix", template="Read the PR review comments in {{prior.summary}} and fix each.")
        self.assertEqual(rule(lite(given)[0], "read_tools"), [])
        # Without either, reading them is an ask; pull as a verb still is.
        self.assertEqual(len(rule(brain(ai("x", ["read"], brief="Read the PR review comments and fix each"))[0], "read_tools")), 1)
        self.assertEqual(len(rule(brain(ai("x", ["read"], brief="Pull the open PRs on this repository"))[0], "read_tools")), 1)
        # Collecting or gathering them is reading them.
        self.assertEqual(len(rule(brain(ai("x", ["read"], brief="Collect all unresolved pull request review comments"))[0], "read_tools")), 1)
        self.assertEqual(len(rule(brain(ai("x", ["read"], brief="Gather the related issues"))[0], "read_tools")), 1)

    def test_codex_2_a_literal_url_or_a_numbered_issue_is_an_ask(self):
        for brief, tool in (("Fetch https://example.org/docs and summarise it", "web_fetch"),
                            ("Open https://example.org/docs/page.html. Note what it says", "web_fetch"),
                            ("Read issue #42 before you start", "tracker_read"),
                            ("Read issues 42 and 43", "tracker_read"),
                            ("Read PR #7 for context", "forge_read")):
            fail = rule(brain(ai("look", ["read"], brief=brief))[0], "read_tools")
            self.assertEqual(len(fail), 1, (brief, fail))
            self.assertTrue(fail[0].endswith(f"no {tool}"), (brief, fail))
            self.assertNotIn("example.org", fail[0])
        self.assertEqual(rule(brain(ai("look", ["read", "web_fetch"], brief="Fetch https://example.org/docs"))[0], "read_tools"), [])

    def test_codex_64_negation_is_scoped_to_its_ask(self):
        ask = lambda brief, tools=("read",): rule(brain(ai("x", list(tools), brief=brief))[0], "read_tools")
        self.assertEqual(len(ask("Read PRs with no approvals")), 1)
        for brief in ("Don\u2019t read the PR", "Don't read the PR", "Never read or fetch the URL"):
            self.assertEqual(ask(brief), [], brief)
        self.assertEqual(len(ask("Do not edit files and read the open PRs")), 1)
        self.assertEqual(len(ask("Do not read files, then fetch PRs")), 1)
        self.assertEqual(ask("Read files, don\u2019t fetch PRs"), [])

    def test_codex_64_another_action_ends_the_ask(self):
        ask = lambda brief: rule(brain(ai("x", ["read"], brief=brief))[0], "read_tools")
        self.assertEqual(ask("Read files and open a PR"), [])
        self.assertEqual(len(ask("Read issues and PRs")), 2)

    def test_codex_64_a_provided_link_is_still_read_and_a_url_keeps_its_full_stop(self):
        for brief, tool in (("Open the provided URL", "web_fetch"),
                            ("Fetch https://example.org. Do not edit files.", "web_fetch"),
                            ("Read the pull request comments", "forge_read"),
                            ("Read the tracker", "tracker_read"),
                            ("Gather remote docs", "web_fetch")):
            fail = rule(brain(ai("x", ["read"], brief=brief))[0], "read_tools")
            self.assertEqual(len(fail), 1, (brief, fail))
            self.assertTrue(fail[0].endswith(f"no {tool}"), (brief, fail))

    def test_a_lite_template_and_its_provider_turn_tools(self):
        st = lstage("look", template="Read the open pull requests.",
                    exact_calls=[{"type": "provider_turn", "role": "researcher", "tier": "fast", "allowed_tools": ["read_file", "search"]}])
        self.assertEqual(rule(lite(st)[0], "read_tools"),
                         ["read_tools: playbook 1, stage 1: its template asks it to read pull requests, and its allowed_tools has no forge_read"])
        st["exact_calls"][0]["allowed_tools"].append("forge_read")
        self.assertEqual(rule(lite(st)[0], "read_tools"), [])

    def test_the_messages_hold_no_value_from_the_file(self):
        marker = "MARKER-tool-1"
        fail, _ = brain(ai("draft_" + marker), ai("look", [marker], brief=f"Read the pull requests of {marker}; apply draft_{marker}"))
        found = rule(fail, "read_tools") + rule(fail, "reach")
        self.assertEqual(len(found), 2, found)
        self.assertNotIn("MARKER", json.dumps(found))

    HANDED = "read_tools: stage 2: it reads earlier stages' output (reads_stages), which Desktop hands over as files, and its allowed_tools has no read"

    def test_a_step_that_reads_earlier_stages_has_the_read_tool(self):
        # From Desktop 0.1.70 an AI step's result is a file in the run's folder; a later step gets its path and opens it.
        self.assertEqual(rule(brain(ai("draft"), ai("check", ["web_fetch"], reads_stages=["draft"]))[0], "read_tools"), [self.HANDED])
        self.assertEqual(rule(brain(ai("draft"), ai("check", [], reads_stages=["draft"]))[0], "read_tools"), [self.HANDED])
        self.assertEqual(rule(brain(ai("draft"), ai("check", ["read"], reads_stages=["draft"]))[0], "read_tools"), [])
        self.assertEqual(rule(brain(ai("draft"), ai("check", ["web_fetch"], reads_stages=[]))[0], "read_tools"), [])
        self.assertEqual(rule(brain(ai("draft"), ai("check", ["web_fetch"]))[0], "read_tools"), [])
        vote = {**ai("check", ["forge_read"], reads_stages=["draft"]), "kind": "review_vote"}
        self.assertEqual(rule(brain(ai("draft"), vote)[0], "read_tools"), [self.HANDED])

    def test_a_step_no_model_runs_needs_no_read_tool(self):
        # A gate shows a person the text it reads, and a bookkeeping or action stage runs no model.
        gate = {"stage_id": "clarify", "title": "Ask", "role": "orchestrator", "kind": "gate", "reads_stages": ["draft"]}
        book = {"stage_id": "book", "title": "Book", "role": "orchestrator", "kind": "bookkeeping", "reads_stages": ["draft"],
                "call": {"type": "git_action", "key": "commit"}}
        self.assertEqual(rule(brain(ai("draft"), gate)[0], "read_tools"), [])
        self.assertEqual(rule(brain(ai("draft"), book)[0], "read_tools"), [])
        doc = {"id": "x", "stages": [ai("draft"), {"kind": "action", "stage_id": "check", "action": "verify_gate",
                                                    "reads_stages": ["draft"]}]}
        self.assertEqual(rule(s.findings("local", doc, MATRIX)[0], "read_tools"), [])

    def test_a_local_model_stage_reads_with_either_tool_set(self):
        # Local engine 3 (Desktop 0.1.70): a model stage's tools are read_only or edit, and both can read.
        for tools in ("read_only", "edit"):
            doc = {"id": "x", "stages": [{"kind": "model", "stage_id": "draft", "role": "developer", "tools": "edit"},
                                         {"kind": "model", "stage_id": "check", "role": "reviewer", "tools": tools,
                                          "reads_stages": ["draft"]}]}
            self.assertEqual(rule(s.findings("local", doc, MATRIX)[0], "read_tools"), [], tools)
        doc["stages"][1].pop("tools")  # read_only is the default
        self.assertEqual(rule(s.findings("local", doc, MATRIX)[0], "read_tools"), [])

    def test_shared_and_local_steps_too_and_lite_has_no_reads_stages(self):
        for tier in ("shared", "local"):
            doc = {"id": "x", "stages": [ai("draft"), ai("check", ["web_fetch"], reads_stages=["draft"])]}
            self.assertEqual(rule(s.findings(tier, doc, MATRIX)[0], "read_tools"), [self.HANDED], tier)
            doc["stages"][1]["allowed_tools"].append("read")
            self.assertEqual(rule(s.findings(tier, doc, MATRIX)[0], "read_tools"), [], tier)
        # Lite has no reads_stages: a key there is not one, and nothing is asked of its tools.
        self.assertEqual(rule(lite(lstage("plan"), lstage("check", reads_stages=["plan"]))[0], "read_tools"), [])


class NoLeaks(unittest.TestCase):
    def test_findings_name_no_text_from_the_file(self):
        secret = "SECRET-TEXT"
        fail, warn = brain(ai("x " + secret, ["dns_apply"], title="Update " + secret, brief="Publish " + secret, done=False,
                              on_fail={"goto": "gone " + secret}, acceptance_checks=[secret]),
                           ai("y", ["tracker_read"], title="Assign " + secret, on_revise_stage="z " + secret),
                           undo("u " + secret, reads_stages=["x " + secret]), name="Deploy " + secret,
                           description=f"{secret}, file {secret} issues, and push.")
        self.assertTrue(fail)
        self.assertNotIn("SECRET", json.dumps([fail, warn]))
        doc = {"workflows": [{"workflow_id": "w " + secret, "title": "Open a PR " + secret, "stages": [
            {"stage_id": "s " + secret, "kind": "work", "title": "Close " + secret, "acceptance_checks": [secret]}]}]}
        fail, warn = s.findings("lite", doc, MATRIX)
        self.assertTrue(fail)
        self.assertNotIn("SECRET", json.dumps([fail, warn]))

    def test_codex_5_a_route_or_a_read_names_a_stage_by_position_never_by_its_text(self):
        marker = "MARKER-goto-1"  # an identifier, so name() would let it through
        fail, _ = brain(ai("draft", on_fail={"goto": marker}))
        self.assertEqual(fail, ["failure: draft: its on_fail.goto names no stage"])
        fail, _ = brain(ai("write", on_fail={"goto": "put_back"}), undo("put_back"),
                        ai("check", reads_stages=["put_back", marker]))
        self.assertNotIn("MARKER", json.dumps(fail))
        self.assertNotIn("put_back,", json.dumps(fail))
        self.assertEqual(s.failure_route({"on_fail": {"goto": marker}}, ["a"], 0), "its on_fail.goto names no stage")

    def test_a_walker_rule_that_cannot_read_a_shape_says_so_on_its_own(self):
        self.assertEqual(s.stops_findings([ai("a", allowed_tools=3)], MATRIX), [])
        for f, v in (("human_approval_action", []), ("routes", ["a"]), ("result", "x"),
                     ("choices", ["a"]), ("call", "x"), ("after", {"a": 1})):
            with self.subTest(field=f):
                stages = [ai("a", ["read", "write"]), {**gate("g", "doc.accept.plan"), f: v}, ai("c", **{f: v})]
                fail, _ = brain_all(*stages)
                self.assertFalse([x for x in fail if s.WALKER_UNREADABLE in x], fail)
        for rule_ in ("stops", "acceptance", "question", "nothing", "unknown", "orchestrator", "merge", "draft"):
            with self.subTest(rule=rule_):
                self.assertEqual(s.walker_rule(rule_, lambda: [][0]), [f"{rule_}: spec: {s.WALKER_UNREADABLE}"])
        real = s.merge_findings
        try:
            s.merge_findings = lambda stages: None.get("x")
            self.assertIn(f"merge: spec: {s.WALKER_UNREADABLE}", brain_all(ai("a"))[0])
        finally:
            s.merge_findings = real

    def test_a_malformed_spec_is_left_to_approvals(self):
        self.assertEqual(s.brain_findings({"customProperties": {"tamma:catalogSpec": "{"}}, MATRIX), ([], []))
        self.assertEqual(s.brain_findings({"customProperties": {"tamma:catalogSpec": {"stages": "x"}}}, MATRIX), ([], []))
        self.assertEqual(s.findings("shared", {}, MATRIX), ([], []))


class Specs(unittest.TestCase):
    """A Brain spec is read where tamma reads it: customProperties or an InitCatalogFlow activity's specJson."""

    def activity(self, spec):
        return {"definitionId": "f", "customProperties": {"tamma:flowVersion": "1.0.0"},
                "root": {"type": "Elsa.Flowchart", "activities": [
                    {"type": features.INIT_CATALOG_FLOW,
                     "specJson": {"typeName": "String", "expression": {"type": "Literal", "value": spec}}}]}}

    def test_codex_1_a_spec_on_an_init_catalog_flow_activity_is_checked(self):
        spec = {"workflow_id": "f", "stages": [ai("draft", done=False)]}
        want = ["result: draft: has no proof_kind (what it produces)",
                "result: draft: has no acceptance_checks (what counts as done)"]
        self.assertEqual(s.brain_findings(self.activity(json.dumps(spec)), MATRIX)[0], want)
        self.assertEqual(s.brain_findings(self.activity(spec), MATRIX)[0], want)

    def test_a_spec_written_as_a_json_string_in_custom_properties_is_checked(self):
        doc = flow(ai("draft", done=False))
        doc["customProperties"]["tamma:catalogSpec"] = json.dumps(doc["customProperties"]["tamma:catalogSpec"])
        self.assertEqual(len(rule(s.brain_findings(doc, MATRIX)[0], "result")), 2)


class InTheCheck(unittest.TestCase):
    def tree(self, *flows):
        return {f"brain/{d['definitionId']}/{d['customProperties']['tamma:flowVersion']}.json": json.dumps(d).encode()
                for d in flows}

    def test_a_new_version_fails_a_published_one_is_a_note_and_so_is_a_warning(self):
        thin = flow(ai("draft", done=False), fid="thin")
        base = self.tree(thin)
        deploy = flow(LOOK, gate("ok", "deploy.production"), ai("deploy", ["deploy_production"], routes={"denied": "halt"}),
                      CHECK, fid="ship")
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
        self.assertIn("standard.findings(", (root / "tools/check.py").read_text(encoding="utf-8"))


def deliver(sid, key, **more):
    return {"stage_id": sid, "title": "Deliver", "role": "orchestrator", "kind": "bookkeeping",
            "call": {"type": "git_action", "key": key}, "proof_kind": "action_done", **more}


FAILED = {"failed": {"ask": {"timeout": "none", "answers": "orchestrator"}}}


def reader(sid, reads, brief, routes=FAILED, tools=("read",)):
    return ai(sid, tools, brief=brief, reads_stages=list(reads), **({"routes": routes} if routes else {}))


class DeliveryCalls(unittest.TestCase):
    """A git_action push or merge call acts as its action_key did, so a later step verifies it. Desktop saves the
    call's result as the stage's result (delivery-result): commit, branch, remote (null with none), pull_request
    {number, url}, merged. A later step that reads it, names the fields it checks in its brief and has a failed route
    is evidence, as a forge or git read is."""

    PUSHED = "Check the push: commit is set and remote names where it went; with remote null, say it was not pushed."

    def test_a_push_or_merge_call_needs_a_later_check(self):
        for key, action in (("push", "git.push"), ("merge", "forge.pr.merge.default"), ("open_pull_request", "forge.pr.create")):
            with self.subTest(key=key):
                fail, _ = brain(gate("ok", "forge.pr.merge.default"), deliver("ship", key))
                self.assertEqual(rule(fail, "verify"), [f"verify: ship: does {action} with no later step that reads its target (forge)"])
                self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", key), FORGE)[0], "verify"), [])
                self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", key), ai("look", ["git_read"]))[0], "verify"), [])
        # A commit changes nothing a later step has to read back. A pull request call is a delivery: whatever its
        # level, a later step checks it (its action_key, below the acting level, still needs none).
        self.assertEqual(rule(brain(deliver("commit", "commit"))[0], "verify"), [])
        self.assertEqual(rule(brain(deliver("pr", "open_pull_request"))[0], "verify"),
                         ["verify: pr: does forge.pr.create with no later step that reads its target (forge)"])
        self.assertEqual(rule(brain(bk("pr", "forge.pr.create"))[0], "verify"), [])

    def test_a_step_that_reads_the_delivery_result_verifies_it(self):
        brief = {"push": self.PUSHED, "merge": "Check commit is set and merged is true.",
                 "open_pull_request": self.PUSHED + " Check pull_request has its number and its url."}
        for key in ("push", "merge", "open_pull_request"):
            with self.subTest(key=key):
                ok = reader("confirm", ["ship"], brief[key])
                self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", key), ok)[0], "verify"), [])

    def test_the_reading_step_names_the_fields_and_can_fail(self):
        miss = ["verify: ship: does git.push with no later step that reads its target (forge)"]
        for why, later in (("does not read it", reader("confirm", ["other"], self.PUSHED)),
                           ("no commit", reader("confirm", ["ship"], "Check remote names where it went.")),
                           ("no remote", reader("confirm", ["ship"], "Check the commit is set.")),
                           ("no failed route", reader("confirm", ["ship"], self.PUSHED, routes=None)),
                           ("committed is not commit", reader("confirm", ["ship"], "Check it committed; check the remotes.")),
                           ("an undo stage", {**reader("confirm", ["ship"], self.PUSHED), "only_on_fail": True})):
            with self.subTest(why=why):
                self.assertEqual(rule(brain(ai("other"), deliver("ship", "push"), later)[0], "verify"), miss)
        merged = ["verify: ship: does forge.pr.merge.default with no later step that reads its target (forge)"]
        self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", "merge"),
                                    reader("confirm", ["ship"], self.PUSHED))[0], "verify"), merged, "a merge is checked by merged")
        # Only the whole field name counts.
        for text in ("Check commit and mergedAt.", "Check commit and merged_at.", "Check commit and merged2.", "Check commit and Merged.",
                     "Check commit and merged\u00c9.", "Check commit and \u00e9merged.",
                     "Check commit and merged\u0307.", "Check commit and \u0301merged.", "Check commit and merged\u20d7."):
            with self.subTest(text=text):
                self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", "merge"),
                                            reader("confirm", ["ship"], text))[0], "verify"), merged)
        self.assertEqual(rule(brain(gate("ok", "forge.pr.merge.default"), deliver("ship", "merge"),
                                    reader("confirm", ["ship"], "Check `commit` and `merged`."))[0], "verify"), [])
        # A pull request's reader checks pull_request, its number and its url: which pull request was opened.
        pr_miss = ["verify: pr: does forge.pr.create with no later step that reads its target (forge)"]
        for text in (self.PUSHED, self.PUSHED + " Check pull_request is set.", self.PUSHED + " Check pull_request and its number."):
            with self.subTest(text=text):
                self.assertEqual(rule(brain(deliver("pr", "open_pull_request"), reader("confirm", ["pr"], text))[0], "verify"), pr_miss)
        # on_fail is the failed route spelled the other way (tamma's RouteFor): it counts when routes.failed is absent.
        later = {**reader("confirm", ["ship"], self.PUSHED, routes=None), "on_fail": {"goto": "put_back"}}
        self.assertEqual(rule(brain(deliver("ship", "push"), later, undo("put_back"))[0], "verify"), [])
        later = {**reader("confirm", ["ship"], self.PUSHED, routes={"failed": None}), "on_fail": {"goto": "put_back"}}
        self.assertEqual(rule(brain(deliver("ship", "push"), later, undo("put_back"))[0], "verify"), [], "a null failed is absent")
        # An explicit routes.failed wins (CatalogFlowPolicy.Routes.cs RouteFor, tamma b36f4da): one that only ends the
        # run checks nothing, whatever on_fail says.
        for failed in ("halt", {"end": "stopped"}, "complete", "escalate", "next", "retry"):
            with self.subTest(failed=failed):
                later = {**reader("confirm", ["ship"], self.PUSHED, routes={"failed": failed}), "on_fail": {"goto": "put_back"}}
                self.assertEqual(rule(brain(deliver("ship", "push"), later, undo("put_back"))[0], "verify"), miss)
        # A goto, also with a loop and its else, is a way on, as routes.py reads it; so is an ask.
        for failed in ({"goto": "put_back"}, {"goto": "other", "loop": "l", "else": {"ask": {"reason": "stuck"}}}, "ask"):
            with self.subTest(failed=failed):
                later = reader("confirm", ["ship"], self.PUSHED, routes={"failed": failed})
                self.assertEqual(rule(brain(ai("other"), deliver("ship", "push"), later, undo("put_back"))[0], "verify"), [])
        # The fields may be in its acceptance checks instead.
        later = {**reader("confirm", ["ship"], "Check the push."), "acceptance_checks": ["commit is a full hash", "remote is named, or null and said"]}
        self.assertEqual(rule(brain(deliver("ship", "push"), later)[0], "verify"), [])


def call_stage(sid, kind, key, result=None, routes=None, **params):
    st = {"stage_id": sid, "title": "Send it", "role": "orchestrator", "kind": "bookkeeping",
          "call": {"type": kind, "key": key, **({"params": params} if params else {})}}
    if result:
        st["result"] = list(result)
    if routes:
        st["routes"] = routes
    return st


def merges(*stages):
    return rule(brain(*stages)[0], "merge")


class MergeAfterChecks(unittest.TestCase):
    """A merge is reached only by the passed route of a wait for the run's own pull request's checks, after the
    pull request is opened, with nothing that can push or change files between the wait and the merge."""

    WAIT_ROUTES = {"passed": "next", "checks_failed": {"goto": "fix"}, "still_running": "retry"}

    def open_(self, **routes):
        return call_stage("open", "git_action", "open_pull_request", routes=routes or None)

    def wait(self, routes=None, **params):
        return call_stage("wait", "tracker_action", "forge.pr.checks.wait", ["passed", "checks_failed", "still_running"],
                          routes or self.WAIT_ROUTES, deadline_minutes=60, **params)

    def tail(self):
        return [call_stage("merge", "git_action", "merge_pull_request"), ai("done", routes={"pass": {"end": "completed"}}),
                ai("fix", tools=("read", "edit", "bash")),
                call_stage("push", "git_action", "push", routes={"pass": {"goto": "wait"}})]

    def test_a_merge_after_a_passed_wait_with_a_fix_and_a_new_wait_passes(self):
        self.assertEqual(merges(self.open_(), self.wait(), ai("check", tools=("read", "forge_read")), *self.tail()), [])

    def test_a_merge_reached_from_checks_failed_is_refused(self):
        wait = self.wait({**self.WAIT_ROUTES, "checks_failed": "next"})
        self.assertEqual(merges(self.open_(), wait, ai("check", tools=("read", "forge_read")), *self.tail()),
                         ["merge: merge: wait's checks_failed leads to it with no new wait for checks between: only passed may"])

    def test_a_wait_that_names_a_pr_is_refused(self):
        self.assertEqual(merges(self.open_(), self.wait(pr="{open.pr}"), *self.tail()),
                         ["merge: merge: the wait at wait names a pr; only a wait for the run's own pull request (no pr) "
                          "may lead to the merge"])

    def test_a_push_between_the_wait_and_the_merge_is_refused(self):
        self.assertEqual(merges(self.open_(), self.wait(), call_stage("again", "git_action", "push"), *self.tail()),
                         ["merge: merge: again can push or change files after the wait for checks and before the merge"])
        self.assertEqual(merges(self.open_(), self.wait(), ai("tidy", tools=("read", "edit")), *self.tail()),
                         ["merge: merge: tidy can push or change files after the wait for checks and before the merge"])

    def test_a_second_way_that_skips_the_wait_is_refused(self):
        found = merges(self.open_(denied={"goto": "merge"}), self.wait(), *self.tail())
        self.assertEqual(found, ["merge: merge: a way reaches it with no wait for the run's own pull request's checks before it"])

    def test_a_wait_before_the_pull_request_is_opened_is_refused(self):
        found = merges(self.wait(), self.open_(), *self.tail())
        self.assertIn("merge: wait: waits for checks on a way that has not opened the pull request (open_pull_request) yet",
                      found)


if __name__ == "__main__":
    unittest.main()

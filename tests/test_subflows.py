import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
import deploy as dp  # noqa: E402
import subflows as sf  # noqa: E402
import features  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"

IFACE = {"inputs": [{"name": "checklist", "meaning": "What the reviewer checks", "required": True},
                    {"name": "max_rounds", "meaning": "How often it may send the work back", "required": False}],
         "outputs": [{"name": "review", "meaning": "The review document"},
                     {"name": "status", "meaning": "How it ended", "codes": ["succeeded", "failed", "approval_denied"]}]}


def j(doc) -> bytes:
    return json.dumps(doc, indent=2).encode() + b"\n"


def stage(sid, role="reviewer", tools=("read", "grep"), brief="Review the diff and the proof for the change", **more):
    return {"stage_id": sid, "title": sid, "role": role, "kind": "work", "allowed_tools": list(tools),
            "recommended_tier": "balanced", "proof_kind": "review_approved", "max_retries": 1, "brief": brief, **more}


def call_stage(sid, sub, **more):
    """A stage that runs another flow: no step of its own, so none of a step's fields (tamma#798)."""
    return {"stage_id": sid, "title": sid, "role": "orchestrator", "kind": "work", "max_retries": 0, "sub_flow": sub, **more}


def brain(id, v="1.0.0", stages=(), flows=None, iface=None):
    props = {"tamma:flowVersion": v, "tamma:pools": ["desktop"],
             "tamma:catalogSpec": {"workflow_id": id, "stages": list(stages) or [stage("work", role="developer")]}}
    if iface is not None:
        props["tamma:subflow"] = iface
    return j({"definitionId": id, "version": 1, "requires": {"engine": ">=1", **({"flows": flows} if flows else {})},
              "customProperties": props, "variables": [], "root": {}})


def call(child="review-and-fix", version="^1.0.0", **inputs):
    return {"workflow_id": child, "version": version, **({"inputs": inputs} if inputs else {})}


def caller(v="1.0.0", sub=None, flows=None, id="add-logging"):
    sub = sub if sub is not None else call(checklist="Logging")
    return brain(id, v, [stage("instrument", role="developer", brief="Instrument the blind spot"),
                         call_stage("review", sub)],
                 flows if flows is not None else {sub["workflow_id"]: sub["version"]})


CHILD = {"brain/review-and-fix/1.0.0.json": brain("review-and-fix", iface=IFACE,
                                                  stages=[stage("review", brief="Independent reviewer reads the diff and proof and sets review_approved")]),
         "brain/review-and-fix/1.1.0.json": brain("review-and-fix", "1.1.0", iface=IFACE,
                                                  stages=[stage("review", brief="Independent reviewer reads the diff and proof and sets review_approved")])}


def lite_pinned(engine="4") -> bytes:
    """This repository's feature registry with targets.lite.engine moved to `engine`."""
    r = json.loads((ROOT / "engine-features.json").read_text("utf-8"))
    r["targets"]["lite"]["engine"] = engine
    return json.dumps(r).encode()


def with_lock(tree, base=None):
    tree = {"engine-features.json": lite_pinned(), **tree}
    tree[sf.LOCK] = sf.lock_bytes(sf.lock_for(base or {}, tree))
    return tree


def fails(base, head):
    return sf.problems(base, head)[0]


class Ranges(unittest.TestCase):
    """The same ranges tamma-brain's semver::Range takes."""

    def test_ranges(self):
        r = sf.Range.parse
        for text, yes, no in (("^1.2", ["1.2.0", "1.9.3"], ["1.1.9", "2.0.0"]), ("^0.3", ["0.3.7"], ["0.4.0"]),
                              ("~1.2", ["1.2.9"], ["1.3.0"]), ("1.2.3", ["1.2.3"], ["1.2.4"]), ("=1.2.3", ["1.2.3"], ["1.2.4"]),
                              ("^1.0.0", ["1.0.0", "1.4.0"], ["2.0.0", "0.9.0"]), ("^0.0.3", ["0.0.3"], ["0.0.4"])):
            for v in yes:
                self.assertTrue(r(text).matches(v), (text, v))
            for v in no:
                self.assertFalse(r(text).matches(v), (text, v))
        for bad in ("^", "^1.x", ">=1", "^1..2", "1.2", "", "latest", 3, None):
            self.assertIsNone(r(bad), bad)
        self.assertTrue(r("1.2.3").exact and not r("^1.2.3").exact)

    def test_newest_that_fits(self):
        self.assertEqual(sf.Range.parse("^1.2").best(["1.1.0", "1.2.0", "1.4.1", "2.0.0"]), "1.4.1")
        self.assertIsNone(sf.Range.parse("^3").best(["1.1.0"]))


class Pins(unittest.TestCase):
    def ok(self, head, base=None):
        head = with_lock(head, base)
        self.assertEqual(fails(base or {}, head), [])

    def bad(self, head, text, base=None, lock=True):
        head = with_lock(head, base) if lock else head
        found = fails(base or {}, head)
        self.assertTrue(any(text in p for p in found), found)

    def test_a_good_call(self):
        self.ok({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        self.ok({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="1.1.0", checklist="x"))})

    def test_the_called_flow_must_be_here(self):
        self.bad({"brain/add-logging/1.0.0.json": caller()}, "review-and-fix, which is not a brain flow here")

    def test_the_version_must_fit(self):
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="^2.0.0", checklist="x"))},
                 "no version of review-and-fix fits ^2.0.0")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="1.0.1", checklist="x"))},
                 "no version of review-and-fix fits 1.0.1")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="latest", checklist="x"))},
                 "not an exact version or a range")

    def test_the_call_and_requires_flows_agree(self):
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(flows={"other": "^1.0.0"})}, "not in requires.flows")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(flows={"review-and-fix": "^1.1.0"})},
                 "other than requires.flows lists")

    def test_inputs_match_the_declaration(self):
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(checklist="x", colour="red"))},
                 "passes input colour, which review-and-fix@1.1.0 does not declare")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(max_rounds=2))},
                 "leaves out input checklist, which review-and-fix@1.1.0 requires")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(checklist="{{prior.summary}}"))},
                 "input checklist is not a fixed value")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub={**call(), "inputs": ["checklist"]})},
                 "inputs is not an object")

    def test_fixed_values(self):
        for v in ("Logging", 3, 2.5, True, False, [], ["a", 1, True]):
            self.assertTrue(sf.fixed(v), v)
        for v in ("{{issue.title}}", "x {{ y }}", None, {"a": 1}, {"{{issue.title}}": 1}, {"from_stage": "plan"},
                  [["a"]], [{"a": 1}], ["{{x}}"], [None]):
            self.assertFalse(sf.fixed(v), v)
        for value in ({"{{issue.title}}": 1}, {"from_stage": "plan"}, ["{{prior.summary}}"]):
            self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(checklist=value))},
                     "input checklist is not a fixed value")
        self.bad({**CHILD, "brain/add-logging/1.0.0.json": caller(sub={**call(), "inputs": {"{{x}}": "a", "checklist": "x"}})},
                 "passes an input review-and-fix@1.1.0 does not declare")

    def test_a_called_flow_declares_its_inputs_and_outputs(self):
        child = {"brain/review-and-fix/1.0.0.json": brain("review-and-fix")}
        self.bad({**child, "brain/add-logging/1.0.0.json": caller()}, "review-and-fix@1.0.0 declares no inputs and outputs")

    def test_requires_flows_alone_needs_no_declaration(self):
        doc = brain("cycle", flows={"review-and-fix": "^1.0.0"})
        self.ok({"brain/review-and-fix/1.0.0.json": brain("review-and-fix"), "brain/cycle/1.0.0.json": doc})
        self.bad({"brain/cycle/1.0.0.json": doc}, "review-and-fix, which is not a brain flow here")

    def test_a_published_caller_is_a_note(self):
        base = with_lock({"brain/add-logging/1.0.0.json": caller(sub=call(checklist="x", colour="red")), **CHILD})
        head = dict(base)
        self.assertEqual(fails(base, head), [])
        self.assertTrue(any("colour" in n for n in sf.problems(base, head)[1]))

    def test_messages_hold_no_content(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(checklist="SECRET {{x}}"))})
        found = fails({}, head)
        self.assertTrue(found)
        self.assertFalse(any("SECRET" in p for p in found), found)

    def test_desktop_calls_a_shared_flow(self):
        shared = j({"id": "review.fix", "version": "1.0.0", "requires": {"engine": ">=1"}, "stages": []})
        side = j({"id": "review.fix", "version": "1.0.0", **IFACE})
        doc = j({"id": "project.do", "version": "1.0.0", "requires": {"engine": ">=1", "flows": {"review.fix": "^1.0.0"}},
                 "stages": [{"kind": "flow", "stage_id": "s", "sub_flow": call("review.fix", checklist="x")}]})
        self.ok({"shared/review.fix/1.0.0.json": shared, "subflows/shared/review.fix/1.0.0.json": side,
                 "local/project.do/1.0.0.json": doc})
        self.bad({"shared/review.fix/1.0.0.json": shared, "local/project.do/1.0.0.json": doc},
                 "review.fix@1.0.0 declares no inputs and outputs")


class Declarations(unittest.TestCase):
    def test_well_formed(self):
        self.assertEqual(sf.interface_problems(IFACE), [])
        self.assertEqual(sf.interface_problems({"inputs": [], "outputs": [{"name": "status", "meaning": "m", "codes": ["unknown_state"]}]}), [])

    def test_badly_formed(self):
        cases = [
            ([], "not an object"),
            ({"inputs": []}, "needs inputs and outputs"),
            ({**IFACE, "notes": "x"}, "unknown key notes"),
            ({**IFACE, "inputs": [{"name": "a", "meaning": "m"}]}, "input 0 needs name, meaning and required"),
            ({**IFACE, "inputs": [{"name": "a", "meaning": "", "required": True}]}, "input 0: meaning is empty"),
            ({**IFACE, "inputs": [{"name": "A b", "meaning": "m", "required": True}]}, "input 0: name is not an id"),
            ({**IFACE, "inputs": [{"name": "a", "meaning": "m", "required": "yes"}]}, "input 0: required is not true or false"),
            ({**IFACE, "inputs": IFACE["inputs"] * 2}, "input checklist is declared twice"),
            ({**IFACE, "outputs": []}, "declares no outputs"),
            ({**IFACE, "outputs": [{"name": "review", "meaning": "m"}]}, "no output has codes"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": ["done"]}]}, "output 0: code done is not in the closed set"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": []}]}, "output 0: codes is empty"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": None}]}, "output 0: codes is not a list"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": None}]}, "no output has codes"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": "failed"}]}, "output 0: codes is not a list"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": ["done"]}]}, "no output has codes"),
            ({**IFACE, "outputs": [{"name": "s", "meaning": "m", "codes": ["failed", "failed"]}]}, "output 0: code failed is listed twice"),
        ]
        for decl, text in cases:
            with self.subTest(text=text):
                found = sf.interface_problems(decl)
                self.assertTrue(any(text in p for p in found), found)

    def test_closed_codes_are_the_agreed_ones(self):
        self.assertEqual(set(sf.REASON_CODES), {
            "failed", "skipped_after_failure", "approval_denied", "plan_changed", "missing_stage_output",
            "truncated_stage_output", "cancelled", "interrupted", "timed_out", "unreachable", "governance_denied",
            "unknown_state", "too_many_items"})
        self.assertEqual(set(sf.STATUSES), {"succeeded", "failed", "skipped", "unknown", "failed_and_undone"})

    def test_checked_where_each_tier_carries_it(self):
        bad = {**IFACE, "outputs": []}
        found = fails({}, with_lock({"brain/review-and-fix/1.0.0.json": brain("review-and-fix", iface=bad)}))
        self.assertTrue(any("brain/review-and-fix/1.0.0.json: declares no outputs" in p for p in found), found)
        shared = j({"id": "review.fix", "version": "1.0.0", "requires": {"engine": ">=1"}, "stages": []})
        found = fails({}, {"shared/review.fix/1.0.0.json": shared,
                           "subflows/shared/review.fix/1.0.0.json": j({"id": "review.fix", "version": "1.0.0", **bad})})
        self.assertTrue(any("subflows/shared/review.fix/1.0.0.json: declares no outputs" in p for p in found), found)

    def test_side_files(self):
        side = j({"id": "review.fix", "version": "1.0.0", **IFACE})
        self.assertTrue(any("names no flow version here" in p for p in fails({}, {"subflows/shared/review.fix/1.0.0.json": side})))
        shared = {"shared/review.fix/1.0.0.json": j({"id": "review.fix", "version": "1.0.0"})}
        self.assertTrue(any("does not match the path" in p for p in fails({}, {**shared, "subflows/shared/review.fix/1.0.0.json": j({"id": "x.y", "version": "1.0.0", **IFACE})})))
        for path in ("subflows/brain/a/1.0.0.json", "subflows/shared/a/v1.json", "subflows/notes.txt"):
            self.assertTrue(any("only" in p for p in fails({}, {path: b"{}"})), path)
        base = {**shared, "subflows/shared/review.fix/1.0.0.json": side}
        self.assertTrue(any("was published and must not change" in p
                            for p in fails(base, {**base, "subflows/shared/review.fix/1.0.0.json": side + b" "})))
        self.assertTrue(any("was published and must not be removed" in p for p in fails(base, shared)))


class Lock(unittest.TestCase):
    def test_built_from_the_newest_fitting_version(self):
        head = {**CHILD, "brain/add-logging/1.0.0.json": caller()}
        self.assertEqual(sf.lock_for({}, head), {"brain/add-logging/1.0.0.json": {"review-and-fix": "1.1.0"}})

    def test_byte_stable(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        self.assertEqual(sf.lock_bytes(sf.lock_for({}, head)), head[sf.LOCK])
        self.assertEqual(json.loads(head[sf.LOCK])["schema"], "tamma.subflow-lock.v1")

    def test_every_caller_has_an_entry(self):
        head = {**CHILD, "brain/add-logging/1.0.0.json": caller()}
        self.assertTrue(any("not in subflows/lock.json" in p for p in fails({}, head)))

    def test_a_new_entry_is_the_newest_fitting_version(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        lock = json.loads(head[sf.LOCK])
        lock["calls"]["brain/add-logging/1.0.0.json"]["review-and-fix"] = "1.0.0"
        found = fails({}, {**head, sf.LOCK: sf.lock_bytes(lock["calls"])})
        self.assertTrue(any("pins review-and-fix@1.0.0, but the newest that fits is 1.1.0" in p for p in found), found)

    def test_a_published_entry_never_changes(self):
        base = with_lock({"brain/review-and-fix/1.0.0.json": CHILD["brain/review-and-fix/1.0.0.json"],
                          "brain/add-logging/1.0.0.json": caller()})
        head = {**base, "brain/review-and-fix/1.1.0.json": CHILD["brain/review-and-fix/1.1.0.json"]}
        self.assertEqual(fails(base, head), [])  # the published caller stays on 1.0.0
        self.assertEqual(sf.lock_for(base, head), json.loads(base[sf.LOCK])["calls"])
        moved = {**head, sf.LOCK: sf.lock_bytes(sf.lock_for({}, head))}
        self.assertTrue(any("was published with review-and-fix@1.0.0" in p for p in fails(base, moved)))

    def test_a_published_entry_gains_no_pin(self):
        base = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        lock = json.loads(base[sf.LOCK])["calls"]
        for bad in ({**lock["brain/add-logging/1.0.0.json"], "ghost": "9.0.0"}, {}, {"review-and-fix": 1},
                    {"review-and-fix": "1.1.0", "Bad Id": "1.0.0"}, "1.1.0"):
            with self.subTest(bad=bad):
                head = {**base, sf.LOCK: sf.lock_bytes({**lock, "brain/add-logging/1.0.0.json": bad})}
                found = fails(base, head)
                self.assertTrue(any("brain/add-logging/1.0.0.json" in p and "pins never change" in p for p in found), found)

    def test_the_real_published_lite_pack_gains_no_pin(self):
        tree = cr.work_tree(ROOT)
        lock = json.loads(tree[sf.LOCK])["calls"]
        lock["lite/reference/1.0.0.json"] = {**lock["lite/reference/1.0.0.json"], "ghost": "9.0.0"}
        found = fails(tree, {**tree, sf.LOCK: sf.lock_bytes(lock)})
        self.assertTrue(any("lite/reference/1.0.0.json" in p and "ghost" in p for p in found), found)

    def test_a_new_entry_pins_exactly_what_it_calls(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        lock = json.loads(head[sf.LOCK])["calls"]
        lock["brain/add-logging/1.0.0.json"]["ghost"] = "9.0.0"
        found = fails({}, {**head, sf.LOCK: sf.lock_bytes(lock)})
        self.assertTrue(any("pins ghost, which it does not call" in p for p in found), found)

    def test_two_publications_at_once(self):
        """Each branch locked its own caller against the same main. The second to merge has to lock again."""
        main = with_lock(dict(CHILD))
        a = with_lock({**main, "brain/add-logging/1.0.0.json": caller()}, main)
        b = with_lock({**main, "brain/docs-task/1.0.0.json": caller(id="docs-task")}, main)
        self.assertEqual(fails(main, a), [])
        self.assertEqual(fails(main, b), [])
        merged = {**a, "brain/docs-task/1.0.0.json": b["brain/docs-task/1.0.0.json"]}  # b on top of main after a, lock from a
        self.assertTrue(any("brain/docs-task/1.0.0.json is not in subflows/lock.json" in p for p in fails(a, merged)))
        merged[sf.LOCK] = b[sf.LOCK]  # or the lock from b, which drops a's entry
        self.assertTrue(any("brain/add-logging/1.0.0.json is not in subflows/lock.json" in p for p in fails(a, merged)))
        merged = with_lock(merged, a)
        self.assertEqual(fails(a, merged), [])
        # A newer child published meanwhile: the second caller's old pin is stale.
        newer = {**a, "brain/review-and-fix/1.2.0.json": brain("review-and-fix", "1.2.0", iface=IFACE)}
        stale = {**newer, "brain/docs-task/1.0.0.json": b["brain/docs-task/1.0.0.json"],
                 sf.LOCK: sf.lock_bytes({**json.loads(a[sf.LOCK])["calls"], **json.loads(b[sf.LOCK])["calls"]})}
        self.assertTrue(any("pins review-and-fix@1.1.0, but the newest that fits is 1.2.0" in p for p in fails(newer, stale)))

    def test_no_entry_for_what_calls_nothing(self):
        head = {**CHILD, sf.LOCK: sf.lock_bytes({"brain/gone/1.0.0.json": {"x": "1.0.0"}})}
        self.assertTrue(any("brain/gone/1.0.0.json is in subflows/lock.json but calls nothing" in p for p in fails({}, head)))

    def test_written_as_the_tool_writes_it(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        head[sf.LOCK] = json.dumps(json.loads(head[sf.LOCK])).encode()
        self.assertTrue(any("is not as tools/subflows.py lock writes it" in p for p in fails({}, head)))

    def test_the_repository_lock_is_current(self):
        tree = cr.work_tree(ROOT)
        self.assertEqual(tree.get(sf.LOCK), sf.lock_bytes(sf.lock_for(tree, tree)))


class Deploy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = dp.FolderStore(Path(tmp.name))
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def test_the_index_has_the_exact_versions_a_version_calls(self):
        tree = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        flows, _, _ = dp.build_flows(tree, ("brain",))
        self.assertEqual(flows["add-logging"]["versions"]["1.0.0"]["calls"], {"review-and-fix": "1.1.0"})
        self.assertNotIn("calls", flows["review-and-fix"]["versions"]["1.0.0"])

    def test_a_caller_without_a_lock_entry_is_not_deployed(self):
        tree = {**CHILD, "brain/add-logging/1.0.0.json": caller()}
        got = dp.deploy_target("brain", ("brain",), tree, self.store, 1, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["failed", "skipped"])
        self.assertIn("add-logging@1.0.0 calls flows that subflows/lock.json does not pin", got[0]["reason"])

    def test_a_lock_entry_that_does_not_fit_is_not_deployed(self):
        tree = {**CHILD, "brain/add-logging/1.0.0.json": caller(),
                sf.LOCK: sf.lock_bytes({"brain/add-logging/1.0.0.json": {"review-and-fix": "2.0.0"}})}
        got = dp.deploy_target("brain", ("brain",), tree, self.store, 1, "c" * 40, KEYS)
        self.assertIn("add-logging@1.0.0: subflows/lock.json pins review-and-fix@2.0.0", got[0]["reason"])

    def test_a_pin_for_a_flow_it_does_not_call_is_not_deployed(self):
        tree = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        lock = json.loads(tree[sf.LOCK])["calls"]
        lock["brain/add-logging/1.0.0.json"]["ghost"] = "9.0.0"
        with self.assertRaisesRegex(dp.Failed, "add-logging@1.0.0: subflows/lock.json pins ghost, which it does not call"):
            dp.build_flows({**tree, sf.LOCK: sf.lock_bytes(lock)}, ("brain",))

    def test_the_first_deploy_with_calls_over_an_index_without_them(self):
        tree = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        with unittest.mock.patch.object(dp, "pinned_calls", lambda *a: {}):  # what the deploy did before pins
            self.assertEqual([r["status"] for r in dp.deploy_target("brain", ("brain",), tree, self.store, 1, "c" * 40, KEYS)],
                             ["deployed", "deployed"])
        got = dp.deploy_target("brain", ("brain",), tree, self.store, 2, "d" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        index = dp.open_index((self.store.root / "production/index.json").read_bytes(), KEYS)
        self.assertEqual(index["flows"]["add-logging"]["versions"]["1.0.0"]["calls"], {"review-and-fix": "1.1.0"})
        moved = {**tree, sf.LOCK: sf.lock_bytes({"brain/add-logging/1.0.0.json": {"review-and-fix": "1.0.0"}})}
        self.assertEqual(dp.deploy_target("brain", ("brain",), moved, self.store, 3, "e" * 40, KEYS)[0]["status"], "failed")

    def test_published_calls_never_change(self):
        tree = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        self.assertEqual([r["status"] for r in dp.deploy_target("brain", ("brain",), tree, self.store, 1, "c" * 40, KEYS)],
                         ["deployed", "deployed"])
        moved = {**tree, sf.LOCK: sf.lock_bytes({"brain/add-logging/1.0.0.json": {"review-and-fix": "1.0.0"}})}
        got = dp.deploy_target("brain", ("brain",), moved, self.store, 2, "d" * 40, KEYS)
        self.assertEqual(got[0]["status"], "failed")
        self.assertIn("add-logging@1.0.0 is in the store and changed", got[0]["reason"])


# The released Lite engine (4) takes no spawn inputs, so a Lite sub-flow declares none yet.
SOURCE_IFACE = {"inputs": [],
                "outputs": [{"name": "status", "meaning": "How it ended", "codes": ["succeeded", "failed"]}]}


def lite_child(v="1.0.0", child_only=True, spawn=()):
    st = {"stage_id": "review", "title": "Review", "role": "reviewer", "tier": "frontier", "kind": "review",
          "template": "Review the diff. Do not modify code.", "acceptance_checks": ["review_approved is set"],
          "max_retries": 1, "requires": {}, "on_pass": "complete", "on_fail": "retry", "on_exhausted": "escalate"}
    if spawn:
        st = {**st, "kind": "fanout", "spawn": list(spawn)}
    return {"workflow_id": "lite-review-and-fix", "version": v, "title": "Review and fix", "child_only": child_only,
            "min_protocol": 2, "entry": "review", "limits": {"max_total_steps": 10, "max_loops": 2, "run_ttl_ms": 0, "step_ttl_ms": 0},
            "gates": {}, "stages": [st], "requires": {"engine": ">=2"}, "subflow": SOURCE_IFACE}


def lite_parent(spawn_version="^1.0"):
    return {"workflow_id": "lite-coding", "version": "1.0.0", "title": "Coding", "min_protocol": 2, "entry": "code",
            "limits": {"max_total_steps": 10, "max_loops": 2, "run_ttl_ms": 0, "step_ttl_ms": 0}, "gates": {},
            "requires": {"engine": ">=2"},
            "stages": [{"stage_id": "code", "title": "Code", "role": "implementer", "tier": "balanced", "kind": "work",
                        "template": "Write the change.", "max_retries": 1, "on_pass": {"goto": "review"}, "on_fail": "retry"},
                       {"stage_id": "review", "title": "Review", "role": "reviewer", "tier": "balanced", "kind": "fanout",
                        "max_retries": 0, "on_pass": "complete", "on_fail": "escalate",
                        "spawn": [{"workflow_id": "lite-review-and-fix", "role": "reviewer", "label": "review",
                                   "version": spawn_version}]}]}


def pack(v="1.5.0", workflows=None):
    return {"pack_id": "reference", "version": v, "orc": {}, "workflows": workflows or [lite_parent()]}


SOURCES = {"subflows/lite/lite-review-and-fix/1.0.0.json": j(lite_child()),
           "subflows/lite/lite-review-and-fix/1.1.0.json": j(lite_child("1.1.0")),
           "subflows/lite/lite-review-and-fix/2.0.0.json": j(lite_child("2.0.0"))}


class Assembly(unittest.TestCase):
    def assembled(self, doc=None, sources=SOURCES):
        return sf.assemble(doc or pack(), sources)

    def test_the_pinned_child_is_in_the_pack(self):
        out = json.loads(self.assembled())
        self.assertEqual([(w["workflow_id"], w["version"]) for w in out["workflows"]],
                         [("lite-coding", "1.0.0"), ("lite-review-and-fix", "1.1.0")])
        self.assertNotIn("subflow", out["workflows"][1])
        self.assertEqual({k: v for k, v in lite_child("1.1.0").items() if k != "subflow"}, out["workflows"][1])

    def test_byte_stable(self):
        once = self.assembled()
        self.assertEqual(once, self.assembled())
        self.assertEqual(sf.assemble(json.loads(once), SOURCES), once)  # an assembled pack assembles to itself
        self.assertTrue(once.endswith(b"}\n"))
        self.assertEqual(once, json.dumps(json.loads(once), indent=2).encode() + b"\n")

    def test_an_exact_pin(self):
        out = json.loads(self.assembled(pack(workflows=[lite_parent("1.0.0")])))
        self.assertEqual(out["workflows"][1]["version"], "1.0.0")

    def test_it_tries_older_versions_before_giving_up(self):
        """A newer child can call what the pack cannot take; an older child that fits everything is then chosen."""
        inner = {**lite_child(), "workflow_id": "lite-inner"}
        sources = {**SOURCES,
                   "subflows/lite/lite-review-and-fix/1.1.0.json": j(lite_child("1.1.0", spawn=[
                       {"workflow_id": "lite-inner", "role": "reviewer", "label": "inner", "version": "^2"}])),
                   "subflows/lite/lite-inner/1.0.0.json": j(inner),
                   "subflows/lite/lite-inner/2.0.0.json": j({**inner, "version": "2.0.0"})}
        other = {**lite_parent(), "workflow_id": "lite-other"}
        other["stages"][1]["spawn"] = [{"workflow_id": "lite-inner", "role": "reviewer", "label": "i", "version": "^1"}]
        out = json.loads(sf.assemble(pack(workflows=[lite_parent("^1.0"), other]), sources))
        self.assertEqual([(w["workflow_id"], w["version"]) for w in out["workflows"]][2:],
                         [("lite-inner", "1.0.0"), ("lite-review-and-fix", "1.0.0")])

    def test_a_transitive_conflict_is_refused(self):
        inner = {**lite_child(), "workflow_id": "lite-inner"}
        sources = {"subflows/lite/lite-review-and-fix/1.1.0.json": j(lite_child("1.1.0", spawn=[
                       {"workflow_id": "lite-inner", "role": "reviewer", "label": "inner", "version": "^2"}])),
                   "subflows/lite/lite-inner/1.0.0.json": j(inner),
                   "subflows/lite/lite-inner/2.0.0.json": j({**inner, "version": "2.0.0"})}
        other = {**lite_parent(), "workflow_id": "lite-other"}
        other["stages"][1]["spawn"] = [{"workflow_id": "lite-inner", "role": "reviewer", "label": "i", "version": "^1"}]
        with self.assertRaisesRegex(sf.Problem, "the calls in the pack fit no one version of each sub-flow"):
            sf.assemble(pack(workflows=[lite_parent("^1.0"), other]), sources)

    def test_assemble_refuses_a_published_pack(self):
        base = {"lite/reference/1.5.0.json": b"{}"}
        with self.assertRaisesRegex(sf.Problem, "lite/reference/1.5.0.json is published"):
            sf.assemble_paths(["lite/reference/1.5.0.json"], base, {**SOURCES, "lite/reference/1.5.0.json": j(pack())})
        self.assertEqual(sf.assemble_paths(["lite/reference/1.6.0.json"], base, {**SOURCES, "lite/reference/1.6.0.json": j(pack("1.6.0"))}),
                         {"lite/reference/1.6.0.json": sf.assemble(pack("1.6.0"), SOURCES)})
        with self.assertRaisesRegex(sf.Problem, "not a Lite pack"):
            sf.assemble_paths(["brain/x/1.0.0.json"], {}, {"brain/x/1.0.0.json": b"{}"})

    def test_every_caller_in_the_pack_must_fit_one_version(self):
        other = {**lite_parent("~1.0"), "workflow_id": "lite-other"}
        out = json.loads(self.assembled(pack(workflows=[lite_parent(), other])))
        self.assertEqual(out["workflows"][2]["version"], "1.0.0")
        with self.assertRaisesRegex(sf.Problem, "no version of lite-review-and-fix fits every call"):
            self.assembled(pack(workflows=[lite_parent("^2"), other]))

    def test_children_of_children(self):
        inner = {**lite_child(), "workflow_id": "lite-inner"}
        sources = {**SOURCES, "subflows/lite/lite-review-and-fix/1.1.0.json": j(lite_child("1.1.0", spawn=[
            {"workflow_id": "lite-inner", "role": "reviewer", "label": "inner", "version": "^1"}])),
                   "subflows/lite/lite-inner/1.0.0.json": j(inner)}
        out = json.loads(self.assembled(sources=sources))
        self.assertEqual([w["workflow_id"] for w in out["workflows"]], ["lite-coding", "lite-inner", "lite-review-and-fix"])

    def test_a_child_starts_only_from_a_caller(self):
        sources = {"subflows/lite/lite-review-and-fix/1.0.0.json": j(lite_child(child_only=False))}
        found = fails({}, sources)
        self.assertTrue(any("child_only" in p for p in found), found)

    def test_the_check_wants_new_packs_assembled(self):
        raw = j(pack())  # without the child
        head = {**SOURCES, "lite/reference/1.5.0.json": raw}
        head = with_lock(head)
        self.assertTrue(any("lite/reference/1.5.0.json is not assembled" in p for p in fails({}, head)))
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled()})
        self.assertEqual(fails({}, head), [])
        self.assertEqual(json.loads(head[sf.LOCK])["calls"], {"lite/reference/1.5.0.json": {"lite-review-and-fix": "1.1.0"}})

    def test_a_published_pack_is_not_assembled_again(self):
        base = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled()})
        newer = {"subflows/lite/lite-review-and-fix/1.2.0.json": j(lite_child("1.2.0"))}
        self.assertEqual(fails(base, {**base, **newer}), [])

    def test_the_lite_checks_here_pass_on_an_assembled_pack(self):
        head = {**SOURCES, "lite/reference/1.5.0.json": self.assembled()}
        self.assertEqual(cr.problems({}, head), [])
        self.assertEqual(cr.requires("lite", json.loads(head["lite/reference/1.5.0.json"])), {"engine": ">=2"})
        flows, objects, _ = dp.build_flows(with_lock(head), ("lite",))
        self.assertEqual(list(objects), ["flows/reference/1.5.0.json"])  # a pack stays one file
        self.assertEqual(objects["flows/reference/1.5.0.json"], head["lite/reference/1.5.0.json"])

    def test_spawn_inputs_wait_for_lite_engine_6(self):
        """tamma-brain's SpawnDef takes workflow_id, role, label and version only, and refuses any other key."""
        parent = lite_parent()
        parent["stages"][1]["spawn"][0]["inputs"] = {"colour": "red"}
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled(pack(workflows=[parent]))})
        found = fails({}, head)
        self.assertTrue(any("spawn key inputs needs Lite engine 6; the released engine is 4" in p for p in found), found)
        parent["stages"][1]["spawn"][0] = {**parent["stages"][1]["spawn"][0], "reads_stages": ["code"]}
        del parent["stages"][1]["spawn"][0]["inputs"]
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled(pack(workflows=[parent]))})
        self.assertTrue(any("spawn key reads_stages needs Lite engine 5" in p for p in fails({}, head)))
        parent["stages"][1]["spawn"][0] = {**parent["stages"][1]["spawn"][0], "colour": 1}
        del parent["stages"][1]["spawn"][0]["reads_stages"]
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled(pack(workflows=[parent]))})
        self.assertTrue(any("colour is not a spawn key" in p for p in fails({}, head)))

    def test_once_engine_6_is_released_inputs_are_checked(self):
        iface = {**SOURCE_IFACE, "inputs": [{"name": "checklist", "meaning": "What to check", "required": True}]}
        sources = {"subflows/lite/lite-review-and-fix/1.0.0.json": j({**lite_child(), "subflow": iface})}
        parent = lite_parent()
        parent["stages"][1]["spawn"][0]["inputs"] = {"colour": "red"}
        head = with_lock({**sources, "lite/reference/1.5.0.json": sf.assemble(pack(workflows=[parent]), sources)})
        self.assertTrue(any("a Lite sub-flow declares no inputs until Lite engine 6" in p for p in fails({}, head)))
        found = fails({}, {**head, "engine-features.json": lite_pinned("6")})
        self.assertEqual(sorted(p.split(": ", 2)[-1] for p in found),
                         ["leaves out input checklist, which lite-review-and-fix@1.0.0 requires",
                          "passes input colour, which lite-review-and-fix@1.0.0 does not declare"])

    def test_the_lite_engine_is_the_pin_in_engine_features(self):
        """Moving targets.lite.engine moves every Lite check with it: nothing in tools/subflows.py names an engine."""
        parent = lite_parent()
        parent["stages"][1]["spawn"][0]["reads_stages"] = ["code"]
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled(pack(workflows=[parent]))})
        self.assertEqual(sf.lite_engine(head), 4)
        self.assertTrue(any("spawn key reads_stages needs Lite engine 5; the released engine is 4" in p for p in fails({}, head)))
        moved = {**head, "engine-features.json": lite_pinned("5")}
        self.assertEqual(sf.lite_engine(moved), 5)
        self.assertEqual(fails({}, moved), [])
        unpinned = {k: v for k, v in head.items() if k != "engine-features.json"}
        self.assertIsNone(sf.lite_engine(unpinned))
        self.assertTrue(any("engine-features.json pins no Lite engine" in p for p in fails({}, unpinned)))
        self.assertFalse(hasattr(sf, "LITE_ENGINE"))

    def test_a_lite_step_calls_through_spawn(self):
        parent = lite_parent()
        parent["stages"][0]["sub_flow"] = {"workflow_id": "lite-review-and-fix", "version": "^1"}
        head = with_lock({**SOURCES, "lite/reference/1.5.0.json": self.assembled(pack(workflows=[parent]))})
        self.assertTrue(any("Lite calls a sub-flow through spawn" in p for p in fails({}, head)))

    def test_the_released_engine_is_the_one_in_flows_json(self):
        for catalog in (LITE_CATALOG_14ABE3B, LITE_CATALOG_0B1E191):
            self.assertEqual(sf.lite_catalog_problems(catalog), [])
        moved = lite_catalog(5, **{"field:SpawnDef.inputs": 4})
        self.assertTrue(any("SpawnDef.inputs" in p for p in sf.lite_catalog_problems(moved)))

    def test_the_lite_catalog_check_reads_engine_features(self):
        # the old reading looked for a top-level features map, found none, and called every field removed
        flat = {"engine": {"current": 5}, "features": LITE_CATALOG_14ABE3B["engine"]["features"]}
        self.assertEqual(sf.lite_catalog_problems(flat),
                         ["Lite's catalog has no engine.features, where tools/subflows.py reads the SpawnDef fields"])

def lite_catalog(current: int, **extra) -> dict:
    """tamma-brain's schemas/flows/v1/lite-catalog.json, cut to its engine block: the SpawnDef fields sit in
    engine.features next to the stage and step fields, as at the released commits below."""
    features = {"field:SpawnDef.label": 1, "field:SpawnDef.role": 1, "field:SpawnDef.version": 2,
                "field:SpawnDef.workflow_id": 1, "field:StageDef.reads_stages": 5, **extra}
    return {"format": 1, "engine": {"baseline": 1, "current": current, "features": features}, "stage_kinds": []}


LITE_CATALOG_14ABE3B = lite_catalog(5)  # tamma-brain 14abe3b, Lite engine 5 / gateway 0.5.1
LITE_CATALOG_0B1E191 = lite_catalog(6)  # tamma-brain 0b1e191, Lite engine 6 / gateway 0.6.0


def semver_le(a, b):
    return tuple(map(int, a.split("."))) <= tuple(map(int, b.split(".")))


def flow_with(id, stages):
    return brain(id, stages=stages)


class Copies(unittest.TestCase):
    BRIEF = "Independent reviewer reads the diff and proof and sets review_approved"

    def test_a_step_that_copies_a_sub_flow_is_a_warning(self):
        head = with_lock({**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [
            stage("write", role="developer", brief="Write the docs"),
            stage("review", brief="An independent reviewer reads the diff and proof and sets review_approved")])})
        fail, notes = sf.problems({}, head)
        self.assertEqual(fail, [])
        warn = sf.copies(head)
        self.assertEqual(len(warn), 1, warn)
        self.assertIn("brain/docs-task@1.0.0 step review is like sub-flow review-and-fix@1.1.0 step review", warn[0])

    def test_role_tools_and_brief_all_have_to_match(self):
        for st in (stage("review", role="tester", brief=self.BRIEF), stage("review", tools=("read", "write"), brief=self.BRIEF),
                   stage("review", brief="Check that the migration keeps every old column readable during rollout")):
            head = {**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [st])}
            self.assertEqual(sf.copies(head), [], st)

    def test_a_brief_written_as_a_fill_is_compared_by_its_text(self):
        st = stage("review", brief=self.BRIEF)
        st["brief"] = {"fill": "An independent reviewer reads the diff and proof and sets review_approved"}
        head = {**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [st])}
        warn = sf.copies(head)
        self.assertEqual(len(warn), 1, warn)
        st["brief"] = {"fill": 3}
        self.assertEqual(sf.copies({**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [st])}), [])

    def test_a_local_model_stage_is_compared_by_its_role_tools_and_brief(self):
        self.assertEqual(sf.step_of("local", {"kind": "model", "role": "reviewer", "tools": "read_only", "brief": "Review it."}),
                         (("model", "reviewer", "read_only"), "Review it.", None))
        self.assertEqual(sf.step_of("local", {"kind": "model", "role": "reviewer", "brief": {"x": 1}})[1], "")

    def test_a_call_is_not_a_copy(self):
        head = {**CHILD, "brain/add-logging/1.0.0.json": caller(), "brain/x/1.0.0.json": flow_with("x", [
            call_stage("review", call(checklist="x"))])}
        self.assertEqual(sf.copies(head), [])

    def test_only_the_newest_versions(self):
        old = flow_with("docs-task", [stage("review", brief=self.BRIEF)])
        new = brain("docs-task", "1.1.0", stages=[stage("other", role="developer", brief="Write docs")])
        self.assertEqual(sf.copies({**CHILD, "brain/docs-task/1.0.0.json": old, "brain/docs-task/1.1.0.json": new}), [])

    def test_codex_4_a_copy_with_another_approval_is_still_a_copy_and_says_so(self):
        same = stage("review", brief="An independent reviewer reads the diff and proof and sets review_approved",
                     human_approval_action="forge.pr.merge.default")
        warn = sf.copies(with_lock({**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [same])}))
        self.assertEqual(len(warn), 1, warn)
        self.assertTrue(warn[0].endswith("call the sub-flow instead; its human_approval_action differs from the sub-flow step's"),
                        warn[0])
        self.assertNotIn("forge.pr.merge", warn[0])  # what the file wrote there is not printed
        plain = stage("review", brief="An independent reviewer reads the diff and proof and sets review_approved")
        warn = sf.copies(with_lock({**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [plain])}))
        self.assertNotIn("differs", warn[0])

    def test_the_threshold(self):
        self.assertEqual(sf.THRESHOLD, 0.85)
        self.assertGreaterEqual(sf.similarity("Run the full test suite and linters on the synced branch. Do not modify code.",
                                              "Run the full test suite and linters on the backported branch. Do not modify code."), 0.85)
        self.assertLess(sf.similarity("Merge the verified revert pull request", "Merge the verified CI optimization pull request"), 0.85)
        self.assertEqual(sf.similarity("Send {{issue.title}} now please", "Send {{prior.summary}} now please"), 1.0)

    def test_lite_steps(self):
        sources = {"subflows/lite/lite-review-and-fix/1.0.0.json": j(lite_child())}
        st = {**lite_child()["stages"][0], "stage_id": "check"}
        other = {**lite_parent(), "workflow_id": "lite-docs", "stages": [st]}
        head = {**sources, "lite/reference/1.5.0.json": sf.assemble(pack(workflows=[lite_parent(), other]), sources)}
        warn = sf.copies(head)
        self.assertEqual(len(warn), 1, warn)
        self.assertIn("lite/reference@1.5.0 lite-docs step check is like sub-flow lite-review-and-fix@1.0.0 step review", warn[0])

    def test_lite_negative(self):
        sources = {"subflows/lite/lite-review-and-fix/1.0.0.json": j(lite_child())}
        for st in ({**lite_child()["stages"][0], "stage_id": "check", "role": "tester"},
                   {**lite_child()["stages"][0], "stage_id": "check", "template": "Write the migration plan and its rollback."}):
            other = {**lite_parent(), "workflow_id": "lite-docs", "stages": [st]}
            head = {**sources, "lite/reference/1.5.0.json": sf.assemble(pack(workflows=[lite_parent(), other]), sources)}
            self.assertEqual(sf.copies(head), [], st)

    def desktop(self, action="repos.find", params=None):
        doc = lambda id, st: j({"id": id, "version": "1.0.0", "requires": {"engine": ">=1"}, "stages": st})
        shared = [{"kind": "action", "stage_id": "find", "action": "repos.find", "params": {}},
                  {"kind": "action", "stage_id": "record", "action": "repos.record", "params": {"on_gone": "mark_missing"}}]
        return {"shared/repos.sync/1.0.0.json": doc("repos.sync", shared),
                "subflows/shared/repos.sync/1.0.0.json": j({"id": "repos.sync", "version": "1.0.0", **IFACE}),
                "local/project.scan/1.0.0.json": doc("project.scan", [
                    {"kind": "action", "stage_id": "look", "action": action, "params": params if params is not None else {}}])}

    def test_desktop_same_action_and_parameters(self):
        warn = sf.copies(self.desktop())
        self.assertEqual(len(warn), 1, warn)  # {} has no words, but the same action with the same parameters is a copy
        self.assertIn("local/project.scan@1.0.0 step look is like sub-flow repos.sync@1.0.0 step find (1.00)", warn[0])
        self.assertEqual(len(sf.copies(self.desktop("repos.record", {"on_gone": "mark_missing"}))), 1)

    def test_desktop_negative(self):
        self.assertEqual(sf.copies(self.desktop("repos.report")), [])
        self.assertEqual(sf.copies(self.desktop(params={"max_depth": 9})), [])
        self.assertEqual(sf.copies(self.desktop("repos.record", {"on_gone": "delete"})), [])

    def test_a_flipped_meaning_is_not_caught(self):
        """Word overlap cannot see that one "not" turns a step around; a person reads every warning."""
        self.assertGreaterEqual(sf.similarity("Run the full test suite and linters and modify the code to fix failures",
                                              "Run the full test suite and linters and do not modify the code to fix failures"), sf.THRESHOLD)

    def test_the_check_prints_them_and_still_passes(self):
        head = with_lock({**CHILD, "brain/docs-task/1.0.0.json": flow_with("docs-task", [stage("review", brief=self.BRIEF)])})
        self.assertEqual(fails({}, head), [])
        self.assertEqual(len(sf.copies(head)), 1)


class Branches(unittest.TestCase):
    def test_a_flow_branch_may_add_lock_entries_and_sources(self):
        head = {sf.LOCK: b"{}", "subflows/lite/a/1.0.0.json": b"{}", "subflows/shared/a.b/1.0.0.json": b"{}"}
        self.assertEqual(cr.beyond_a_publish("flow/lite-reference-1.5.0", {}, head, {}), [])
        self.assertTrue(cr.beyond_a_publish("flow/x", {}, {"subflows/other.json": b"{}"}, {}))


if __name__ == "__main__":
    unittest.main()


REGISTRY = json.loads((ROOT / "engine-features.json").read_text("utf-8"))


def registry(desktop="0.1.68") -> bytes:
    """This repository's feature registry, pinned to a Desktop with or without step-outputs (0.1.69)."""
    r = json.loads(json.dumps(REGISTRY))
    r["targets"] = {"desktop": {"release": desktop, "engine": "1", "floor": desktop, "floor_engine": "1"}, "brain": {"engine": "9"},
                    "lite": {"engine": "4", "gateway": "0.4.0"}}
    return json.dumps(r).encode()


def needing(data: bytes, *needs) -> bytes:
    doc = json.loads(data)
    doc["customProperties"]["tamma:needsEngine"] = list(needs)
    return j(doc)


class Activation(unittest.TestCase):
    """A caller is active only when every sub-flow version it pins, and theirs, can be active in that target."""

    def build(self, tree, desktop="0.1.68"):
        return dp.build_flows(with_lock({**tree, "engine-features.json": registry(desktop)}), ("brain",), "brain")

    def test_a_held_child_holds_its_caller(self):
        tree = {**CHILD, "brain/review-and-fix/1.1.0.json": needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs"),
                "brain/add-logging/1.0.0.json": caller()}
        flows, objects, held = self.build(tree)
        self.assertEqual(flows["review-and-fix"]["active"], "1.0.0")  # 1.1.0 waits; the caller is not moved onto 1.0.0
        self.assertNotIn("add-logging", flows)
        self.assertIn("flows/add-logging/1.0.0.json", objects)
        self.assertEqual(held, [
            {"flow": "add-logging", "version": "1.0.0", "waiting_for": [], "requires": {}, "sub_flows": ["review-and-fix@1.1.0"]},
            {"flow": "review-and-fix", "version": "1.1.0", "waiting_for": ["step-outputs"], "requires": {}}])
        flows, _, held = self.build(tree, desktop="0.1.69")
        self.assertEqual((flows["add-logging"]["active"], flows["review-and-fix"]["active"], held), ("1.0.0", "1.1.0", []))

    def test_an_older_caller_on_a_child_that_runs_stays_active(self):
        old = {**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="1.0.0", checklist="x"))}
        tree = {**with_lock(old), "brain/review-and-fix/1.1.0.json": needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs"),
                "brain/add-logging/1.1.0.json": caller("1.1.0", sub=call(version="1.1.0", checklist="x"))}
        tree = with_lock(tree, with_lock(old))
        flows, _, held = self.build(tree)
        self.assertEqual(flows["add-logging"]["active"], "1.0.0")
        self.assertEqual(flows["add-logging"]["versions"]["1.0.0"]["calls"], {"review-and-fix": "1.0.0"})
        self.assertEqual([(h["flow"], h["version"], h.get("sub_flows")) for h in held],
                         [("add-logging", "1.1.0", ["review-and-fix@1.1.0"]), ("review-and-fix", "1.1.0", None)])

    def test_a_held_grandchild_holds_both(self):
        inner = brain("inner-check", iface=IFACE, stages=[stage("check", brief="Check it")])
        middle = brain("review-and-fix", iface=IFACE, stages=[stage("review"), call_stage("check", call("inner-check", "1.0.0", checklist="x"))],
                       flows={"inner-check": "1.0.0"})
        tree = {"brain/inner-check/1.0.0.json": needing(inner, "step-outputs"), "brain/review-and-fix/1.0.0.json": middle,
                "brain/add-logging/1.0.0.json": caller(sub=call(version="1.0.0", checklist="x"))}
        flows, _, held = self.build(tree)
        self.assertEqual(flows, {})
        self.assertEqual([(h["flow"], h.get("sub_flows")) for h in held],
                         [("add-logging", ["review-and-fix@1.0.0"]), ("inner-check", None), ("review-and-fix", ["inner-check@1.0.0"])])
        self.assertEqual(sorted(self.build(tree, desktop="0.1.69")[0]), ["add-logging", "inner-check", "review-and-fix"])

    def test_a_caller_held_for_its_own_reason_says_both(self):
        doc = json.loads(caller())
        doc["requires"]["engine"] = ">=10"  # the pinned tamma is engine 9
        tree = {**CHILD, "brain/review-and-fix/1.1.0.json": needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs"),
                "brain/add-logging/1.0.0.json": j(doc)}
        held = self.build(tree, desktop="0.1.69")[2]
        self.assertEqual(held, [{"flow": "add-logging", "version": "1.0.0", "waiting_for": [], "requires": {"engine": ">=10"}}])
        held = self.build(tree)[2]
        self.assertEqual(held[0], {"flow": "add-logging", "version": "1.0.0", "waiting_for": [], "requires": {"engine": ">=10"},
                                   "sub_flows": ["review-and-fix@1.1.0"]})

    def test_codex_2_a_cycle_is_settled_as_a_whole(self):
        """Desktop deps A->B,C; B->A; D->B; C held: A and B are held, so D is too."""
        def entry(**calls):
            return {"source": "shared", "active": None, "versions": {"1.0.0": {"calls": {c: "1.0.0" for c in calls}} if calls else {}}}
        flows = {"a": entry(b=1, c=1), "b": entry(a=1), "c": entry(), "d": entry(b=1)}
        own = {("a", "1.0.0"): None, ("b", "1.0.0"): None, ("c", "1.0.0"): {"waiting_for": ["x"], "requires": {}},
               ("d", "1.0.0"): None}
        self.assertEqual(dp.held_sub_flows(flows, own),
                         {("a", "1.0.0"): ["b@1.0.0", "c@1.0.0"], ("b", "1.0.0"): ["a@1.0.0"], ("d", "1.0.0"): ["b@1.0.0"]})
        # The same in any order the flows come in.
        flows = dict(reversed(list(flows.items())))
        self.assertIn(("d", "1.0.0"), dp.held_sub_flows(flows, own))
        # A cycle with nothing held holds nothing.
        own[("c", "1.0.0")] = None
        self.assertEqual(dp.held_sub_flows(flows, own), {})

    def test_codex_3_an_older_caller_on_a_held_child_is_never_chosen_without_its_feature(self):
        """Caller 1.0 pins a child that is wholly held; 1.1 pins nothing. 1.0 declares the child's feature (the floor
        rule), so a product without that feature never chooses it, even when 1.1 does not load."""
        held_child = needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs")
        old = needing(caller(sub=call(version="1.1.0", checklist="x")), "step-outputs")
        tree = {"brain/review-and-fix/1.1.0.json": held_child, "brain/add-logging/1.0.0.json": old}
        tree = with_lock({**tree, "brain/add-logging/1.1.0.json": brain("add-logging", "1.1.0")}, with_lock(tree))
        self.assertEqual(fails({}, tree), [])
        flows, _, held = self.build(tree)
        self.assertEqual(flows["add-logging"]["active"], "1.1.0")
        self.assertNotIn("review-and-fix", flows)
        self.assertEqual(flows["add-logging"]["versions"]["1.0.0"]["features"], ["step-outputs"])
        for refused in (set(), {"1.1.0"}):
            self.assertNotEqual(dp.choose(flows["add-logging"], {"engine": "9"}, refused=refused), "1.0.0")
        self.assertIsNone(dp.choose(flows["add-logging"], {"engine": "9"}, refused={"1.1.0"}))

    def test_rule_1_a_version_pinning_a_held_one_is_held_with_it(self):
        held_child = needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs")
        tree = {"brain/review-and-fix/1.1.0.json": held_child,
                "brain/add-logging/1.0.0.json": needing(caller(sub=call(version="1.1.0", checklist="x")), "step-outputs")}
        flows, _, held = self.build(with_lock(tree))
        self.assertEqual(flows, {})
        self.assertEqual([(h["flow"], h["waiting_for"], h.get("sub_flows")) for h in held],
                         [("add-logging", ["step-outputs"], ["review-and-fix@1.1.0"]), ("review-and-fix", ["step-outputs"], None)])

    def test_rule_3_the_deploy_refuses_an_active_version_that_pins_one_not_active(self):
        tree = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller(sub=call(version="1.0.0", checklist="x"))})
        with unittest.mock.patch.object(dp, "held_sub_flows", return_value={}):
            tree["brain/review-and-fix/1.0.0.json"] = needing(CHILD["brain/review-and-fix/1.0.0.json"], "step-outputs")
            with self.assertRaisesRegex(dp.Failed, "add-logging@1.0.0 is active and pins review-and-fix@1.0.0, which is not active"):
                self.build(tree)

    def off(self, tree, *off, desktop="0.1.69"):
        """With the lock the tree has and these flows switched off: {flow: its active version}, {version: the flows it waits for}."""
        flags = {"brain": dict.fromkeys(off, False)}
        tree = {**tree, "engine-features.json": registry(desktop), "enabled.json": json.dumps(flags).encode()}
        flows, _, held = dp.build_flows(tree, ("brain",), "brain")
        return {f: e["active"] for f, e in flows.items()}, {f"{h['flow']}@{h['version']}": h.get("switched_off") for h in held}

    def test_a_version_waits_while_a_flow_it_starts_is_switched_off(self):
        """tamma refuses to start a flow while one it lists is off (BrainCellBridgeService.SwitchedOffBelowAsync)."""
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        for how, new in (("a stage", caller("1.1.0")), ("listed only", brain("add-logging", "1.1.0", flows={"review-and-fix": "^1.0.0"}))):
            with self.subTest(how=how):
                tree = with_lock({**plain, "brain/add-logging/1.1.0.json": new}, with_lock(plain))
                self.assertEqual(self.off(tree, "review-and-fix"),
                                 ({"add-logging": "1.0.0", "review-and-fix": "1.1.0"}, {"add-logging@1.1.0": ["review-and-fix"]}))
                self.assertEqual(self.off(tree)[0]["add-logging"], "1.1.0")

    def named(self, tree, before, after, messages="", desktop="0.1.69"):
        """cr.activation_problems for a change that moves enabled.json from `before` off to `after` off."""
        def flags(off):
            return json.dumps({"brain": dict.fromkeys(off, False)}).encode()
        tree = {**tree, "engine-features.json": registry(desktop)}
        return cr.activation_problems({**tree, "enabled.json": flags(before)}, {**tree, "enabled.json": flags(after)}, messages)

    def test_a_flag_that_lets_another_flows_version_in_names_it(self):
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": caller("1.1.0")}, with_lock(plain))
        found = self.named(tree, ("review-and-fix",), ())
        self.assertEqual(len(found), 1, found)
        self.assertIn("Activates: brain/add-logging@1.1.0", found[0])
        for said in ("Switch it on\n\nActivates: brain/add-logging@1.1.0\n", "Activates: brain/add-logging@1.1.0"):
            self.assertEqual(self.named(tree, ("review-and-fix",), (), said), [])
        for said in ("Activates: brain/add-logging@1.0.0", "this activates brain/add-logging@1.1.0", "Activates: brain/add-logging@1.1.0-no"):
            self.assertEqual(len(self.named(tree, ("review-and-fix",), (), said)), 1, said)

    def test_only_the_flag_that_lets_it_in_asks_for_the_name(self):
        both = {**CHILD, "brain/other/1.0.0.json": brain("other"), "brain/add-logging/1.0.0.json": brain("add-logging")}
        flows = {"review-and-fix": "^1.0.0", "other": "^1.0.0"}
        tree = with_lock({**both, "brain/add-logging/1.1.0.json": brain("add-logging", "1.1.0", flows=flows)}, with_lock(both))
        off = ("other", "review-and-fix")
        self.assertEqual(self.named(tree, off, ("other",)), [])
        self.assertEqual(self.named(tree, off, ("review-and-fix",)), [])
        self.assertEqual(len(self.named(tree, ("other",), ())), 1)
        self.assertEqual(self.named(tree, (), off), [])  # switching off releases nothing
        self.assertEqual(self.named(tree, off, off), [])

    def test_the_flow_switched_on_needs_no_name_for_its_own_versions(self):
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": caller("1.1.0")}, with_lock(plain))
        self.assertEqual(self.named(tree, ("add-logging", "review-and-fix"), ()), [])

    def test_a_version_that_also_waits_for_a_feature_is_named_at_the_flag(self):
        """The flag is the last change in this repo before a Desktop release activates the version."""
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        new = needing(caller("1.1.0"), "step-outputs")
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": new}, with_lock(plain))
        found = self.named(tree, ("review-and-fix",), (), desktop="0.1.68")  # before step-outputs
        self.assertEqual(len(found), 1, found)
        self.assertIn("Activates: brain/add-logging@1.1.0", found[0])

    def test_each_version_that_can_activate_is_named(self):
        """1.1.0 activates with the flag, 1.2.0 only with a later Desktop release."""
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        new = {"brain/add-logging/1.1.0.json": caller("1.1.0"),
               "brain/add-logging/1.2.0.json": needing(caller("1.2.0"), "step-outputs")}
        tree = with_lock({**plain, **new}, with_lock(plain))
        found = self.named(tree, ("review-and-fix",), (), desktop="0.1.68")
        self.assertEqual([f.rsplit("Activates: ", 1)[1] for f in found], ["brain/add-logging@1.1.0", "brain/add-logging@1.2.0"])

    def test_a_version_below_the_active_one_is_not_asked_for(self):
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": caller("1.1.0")}, with_lock(plain))
        tree["brain/add-logging/1.1.1.json"] = brain("add-logging", "1.1.1")  # rolled back: no call
        self.assertEqual(self.named(tree, ("review-and-fix",), ()), [])

    def test_switching_off_never_asks_for_a_name(self):
        """Also when it leaves a flow with no version to go back to, which switched_off then no longer reports."""
        both = {**CHILD, "brain/other/1.0.0.json": brain("other"),
                "brain/add-logging/1.0.0.json": brain("add-logging", flows={"other": "^1.0.0"})}
        flows = {"review-and-fix": "^1.0.0", "other": "^1.0.0"}
        tree = with_lock({**both, "brain/add-logging/1.1.0.json": brain("add-logging", "1.1.0", flows=flows)}, with_lock(both))
        self.assertEqual(self.named(tree, ("review-and-fix",), ("review-and-fix", "other")), [])

    def test_a_flow_switched_off_holds_at_any_depth(self):
        def top(v, listed):
            return brain("top", v, flows={"middle": "^1.0.0"} if listed else None)
        middle = brain("middle", "1.0.0", flows={"review-and-fix": "^1.0.0"})
        before = with_lock({**CHILD, "brain/top/1.0.0.json": top("1.0.0", False), "brain/middle/1.0.0.json": middle})
        tree = with_lock({**before, "brain/top/1.1.0.json": top("1.1.0", True)}, before)
        active, held = self.off(tree, "review-and-fix")
        self.assertEqual((active["top"], held), ("1.0.0", {"top@1.1.0": ["review-and-fix"]}))
        # middle has no version without the flow. It stays in the index as it is: tamma refuses its starts by itself.
        self.assertEqual(active["middle"], "1.0.0")
        self.assertEqual(self.off(tree)[0]["top"], "1.1.0")

    def test_a_flow_no_stage_starts_runs_at_the_newest_version_that_may(self):
        """The cell pins only the flow of a `sub_flow` stage by the lock. Any other listed flow is the newest in range,
        so an older caller waits when that one lists a flow that is off, whatever the lock says."""
        first = with_lock({**CHILD, "brain/middle/1.0.0.json": brain("middle"), "brain/top/1.0.0.json": brain("top"),
                           "brain/top/1.1.0.json": brain("top", "1.1.0", flows={"middle": "^1.0.0"})})
        tree = with_lock({**first, "brain/middle/1.1.0.json": brain("middle", "1.1.0", flows={"review-and-fix": "^1.0.0"})}, first)
        self.assertEqual(sf.read_lock(tree[sf.LOCK])["brain/top/1.1.0.json"], {"middle": "1.0.0"})
        # middle 1.1.0 waits, so the cell does not have it as its newest and takes 1.0.0, which lists nothing.
        self.assertEqual(self.off(tree, "review-and-fix"),
                         ({"middle": "1.0.0", "review-and-fix": "1.1.0", "top": "1.1.0"}, {"middle@1.1.0": ["review-and-fix"]}))
        # Under an active 2.0.0 it is there again, and the newest in range.
        tree = with_lock({**tree, "brain/middle/2.0.0.json": brain("middle", "2.0.0")}, tree)
        self.assertEqual(self.off(tree, "review-and-fix"),
                         ({"middle": "2.0.0", "review-and-fix": "1.1.0", "top": "1.0.0"},
                          {"middle@1.1.0": ["review-and-fix"], "top@1.1.0": ["review-and-fix"]}))
        # The cell never takes a version of another pool.
        doc = json.loads(tree["brain/middle/1.1.0.json"])
        doc["customProperties"]["tamma:pools"] = ["saas"]
        self.assertEqual(self.off({**tree, "brain/middle/1.1.0.json": j(doc)}, "review-and-fix")[0]["top"], "1.1.0")

    def test_a_flow_only_offered_may_be_off(self):
        doc = json.loads(brain("add-logging", "1.1.0", flows={"review-and-fix": "^1.0.0"}))
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": j(doc)}, with_lock(plain))
        with unittest.mock.patch.object(sf.routes, "offered_flows", lambda spec: {"review-and-fix"}):
            self.assertEqual(self.off(tree, "review-and-fix"), ({"add-logging": "1.1.0", "review-and-fix": "1.1.0"}, {}))

    def test_a_flow_that_is_off_itself_is_not_held_for_another(self):
        """Nobody can start it, so its active version stays the one a person gets when it opens."""
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": caller("1.1.0")}, with_lock(plain))
        self.assertEqual(self.off(tree, "review-and-fix", "add-logging"), ({"add-logging": "1.1.0", "review-and-fix": "1.1.0"}, {}))

    def test_a_version_waiting_for_a_feature_too_says_both(self):
        plain = {**CHILD, "brain/add-logging/1.0.0.json": brain("add-logging")}
        tree = with_lock({**plain, "brain/add-logging/1.1.0.json": needing(caller("1.1.0"), "step-outputs"),
                          "enabled.json": b'{"brain": {"review-and-fix": false}}'}, with_lock(plain))
        self.assertEqual(self.build(tree)[2], [{"flow": "add-logging", "version": "1.1.0", "waiting_for": ["step-outputs"],
                                                "requires": {}, "switched_off": ["review-and-fix"]}])

    def test_flows_that_list_each_other_and_one_that_is_off(self):
        a = brain("a-flow", "1.1.0", flows={"b-flow": "^1.0.0"})
        b = brain("b-flow", "1.1.0", flows={"a-flow": "^1.0.0", "review-and-fix": "^1.0.0"})
        old = {**CHILD, "brain/a-flow/1.0.0.json": brain("a-flow"), "brain/b-flow/1.0.0.json": brain("b-flow")}
        tree = with_lock({**old, "brain/a-flow/1.1.0.json": a, "brain/b-flow/1.1.0.json": b}, with_lock(old))
        self.assertEqual(self.off(tree, "review-and-fix")[0]["b-flow"], "1.0.0")
        self.assertEqual(self.off(tree)[0], {"a-flow": "1.1.0", "b-flow": "1.1.0", "review-and-fix": "1.1.0"})

    def test_a_flow_that_calls_itself(self):
        # tamma refuses this (a cycle, see BrainRules); the deploy only must not loop on it.
        tree = {"brain/loop/1.0.0.json": brain("loop", iface=IFACE, stages=[stage("work"), call_stage("again", call("loop", "1.0.0", checklist="x"))],
                                               flows={"loop": "1.0.0"})}
        flows, _, held = self.build(tree)
        self.assertEqual((flows["loop"]["active"], held), ("1.0.0", []))

    def test_a_sub_flow_runs_its_exact_pin_or_not_at_all(self):
        tree = {**CHILD, "brain/add-logging/1.0.0.json": caller()}
        flows = self.build(tree, desktop="0.1.69")[0]
        self.assertEqual(dp.sub_flow_version(flows, "add-logging", "1.0.0", "review-and-fix", {"engine": "1"}), "1.1.0")
        flows["review-and-fix"]["versions"]["1.1.0"]["requires"] = {"engine": ">=3"}
        # 1.0.0 would run, but a sub-flow is never swapped for another version: the product refuses the run.
        self.assertIsNone(dp.sub_flow_version(flows, "add-logging", "1.0.0", "review-and-fix", {"engine": "2"}))
        self.assertIsNone(dp.sub_flow_version(flows, "add-logging", "1.0.0", "review-and-fix", {"engine": "3"}, refused={"1.1.0"}))
        self.assertIsNone(dp.sub_flow_version(flows, "add-logging", "1.0.0", "other", {"engine": "3"}))
        flows["review-and-fix"]["versions"]["1.1.0"]["features"] = ["step-outputs"]
        self.assertIsNone(dp.sub_flow_version(flows, "add-logging", "1.0.0", "review-and-fix", {"engine": "3"}))
        self.assertEqual(dp.sub_flow_version(flows, "add-logging", "1.0.0", "review-and-fix", {"engine": "3"}, has={"step-outputs"}), "1.1.0")

    def test_the_deploy_report_says_why(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))
        tree = with_lock({**CHILD, "brain/review-and-fix/1.1.0.json": needing(CHILD["brain/review-and-fix/1.1.0.json"], "step-outputs"),
                          "brain/add-logging/1.0.0.json": caller(), "engine-features.json": registry()})
        got = dp.deploy_target("brain", ("brain",), tree, dp.FolderStore(Path(tmp.name)), 1, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        self.assertEqual(got[1]["held"][0]["sub_flows"], ["review-and-fix@1.1.0"])
        self.assertEqual(got[1]["active"], {"review-and-fix": "1.0.0"})

    def test_a_lite_pack_never_waits_for_another_flow(self):
        sources = {"subflows/lite/lite-review-and-fix/1.0.0.json": j(lite_child())}
        tree = with_lock({**sources, "lite/reference/1.5.0.json": sf.assemble(pack(), sources), "engine-features.json": registry()})
        flows, _, held = dp.build_flows(tree, ("lite",), "lite")
        self.assertEqual((flows["reference"]["active"], held), ("1.5.0", []))

    def test_the_published_lite_reference_2_0_0_is_never_assembled(self):
        tree = cr.work_tree(ROOT)
        self.assertIn("lite/reference/2.0.0.json", tree)
        base = {p: d for p, d in tree.items() if p.startswith(("lite/", "subflows/"))}  # as on main
        with self.assertRaisesRegex(sf.Problem, "lite/reference/2.0.0.json is published"):
            sf.assemble_paths(["lite/reference/2.0.0.json"], base, tree)
        self.assertFalse(any("lite/reference/2.0.0.json" in p for p in sf.problems(base, tree)[0]))


class Floors(unittest.TestCase):
    """A caller declares at least the engine, Desktop features and (Lite) min_protocol of everything it pins, nested."""

    def tree(self, child_engine=">=1", child_needs=(), grand_needs=(), caller_engine=">=1", caller_needs=()):
        grand = brain("inner-check", iface=IFACE, stages=[stage("check", brief="Check it")])
        middle = brain("review-and-fix", iface=IFACE, stages=[stage("review"), call_stage("check", call("inner-check", "1.0.0", checklist="x"))],
                       flows={"inner-check": "1.0.0"})
        doc = json.loads(caller(sub=call(version="1.0.0", checklist="x")))
        doc["requires"]["engine"] = caller_engine
        mid = json.loads(middle)
        mid["requires"]["engine"] = child_engine
        tree = {"brain/inner-check/1.0.0.json": needing(grand, *grand_needs) if grand_needs else grand,
                "brain/review-and-fix/1.0.0.json": needing(j(mid), *child_needs) if child_needs else j(mid),
                "brain/add-logging/1.0.0.json": needing(j(doc), *caller_needs) if caller_needs else j(doc)}
        return with_lock(tree)

    def floors(self, tree):
        return [p for p in fails({}, tree) if "lower than" in p or "lacks a Desktop feature" in p]

    def test_rule_2_the_engine_is_at_least_what_it_pins(self):
        self.assertEqual(self.floors(self.tree()), [])
        self.assertEqual(self.floors(self.tree(child_engine=">=3")), [
            "brain/add-logging/1.0.0.json: requires.engine is lower than a flow it starts, offers or routes to needs: "
            "add-logging@1.0.0 declares >=1, review-and-fix@1.0.0 needs >=3"])
        self.assertEqual(self.floors(self.tree(child_engine=">=3", caller_engine=">=3")), [])

    def test_rule_2_features_are_at_least_what_it_pins_nested_included(self):
        self.assertEqual(self.floors(self.tree(grand_needs=("step-outputs",))), [
            'brain/add-logging/1.0.0.json: customProperties["tamma:needsEngine"] lacks a Desktop feature a sub-flow it pins needs, '
            "nested pins included",
            'brain/review-and-fix/1.0.0.json: customProperties["tamma:needsEngine"] lacks a Desktop feature a sub-flow it pins needs, '
            "nested pins included"])
        both = self.tree(grand_needs=("step-outputs",), child_needs=("step-outputs",), caller_needs=("step-outputs",))
        self.assertEqual(self.floors(both), [])

    def test_rule_2_a_published_caller_is_a_note(self):
        tree = self.tree(child_engine=">=3")
        self.assertTrue(any("requires.engine is lower" in n for n in sf.problems(tree, tree)[1]))
        self.assertFalse(any("requires.engine is lower" in f for f in sf.problems(tree, tree)[0]))

    def test_rule_2_a_lite_playbook_spawning_another_needs_its_protocol_and_requires(self):
        parent, child = lite_parent(), {**lite_child(), "min_protocol": 3, "requires": {"engine": ">=5"}}
        child.pop("subflow", None)
        doc = {"workflows": [{**parent, "min_protocol": 2, "requires": {"engine": ">=4"}}, child]}
        self.assertEqual(sf.lite_floor_problems(doc), [f"{parent['workflow_id']}: min_protocol is lower than a playbook it spawns needs",
                                                       f"{parent['workflow_id']}: requires.engine is lower than a playbook it spawns needs: "
                                                       f"{parent['workflow_id']}@{parent['version']} declares >=4, "
                                                       f"{child['workflow_id']}@{child['version']} needs >=5"])
        doc["workflows"][0].update(min_protocol=3, requires={"engine": ">=5"})
        self.assertEqual(sf.lite_floor_problems(doc), [])


class CalleeEngines(unittest.TestCase):
    """requires.engine is at least that of every flow version it starts, offers or routes to: the cell applies a coded
    flow's rules by the engine the caller itself declares."""

    CODING_INIT = "Tamma.BrainCell.DesktopCodingInitActivity"

    def at(self, data: bytes, engine) -> bytes:
        doc = json.loads(data)
        doc["requires"].pop("engine")
        if engine is not None:
            doc["requires"]["engine"] = engine
        return j(doc)

    def helper(self, *versions, id="helper") -> dict:
        """{path: file} of helper versions, each (version, engine)."""
        return {f"brain/{id}/{v}.json": self.at(brain(id, v, iface=IFACE), e) for v, e in versions}

    def main(self, engine, flows=None, stages=(), routes=None, id="main-flow") -> dict:
        """A flow; `routes` is refusalRoutes, as the literal text on tamma's coding activity."""
        doc = json.loads(self.at(brain(id, stages=stages, flows=flows), engine))
        if routes is not None:
            text = routes if isinstance(routes, str) else json.dumps(routes)
            doc["root"] = {"activities": [{"type": self.CODING_INIT, "refusalRoutes": {
                "typeName": "String", "expression": {"type": "Literal", "value": text}}}]}
        return {f"brain/{id}/1.0.0.json": j(doc)}

    def found(self, *trees, base=None) -> list[str]:
        tree = with_lock({p: d for t in trees for p, d in t.items()})
        return [p.split(": ", 2)[2] for p in sf.problems(base or {}, tree)[0] if "requires.engine is lower" in p]

    def low(self, have, callee, need) -> list[str]:
        return [f"main-flow@1.0.0 declares {have}, {callee} needs {need}"]

    def test_a_step_that_starts_a_flow(self):
        for more in ({}, {"for_each": {"stage": "plan"}}):
            step = call_stage("help", call("helper", "1.0.0", checklist="x"), **more)
            for have, want in ((">=22", self.low(">=22", "helper@1.0.0", ">=23")), (">=23", []), (">=24", [])):
                with self.subTest(have=have, more=more):
                    self.assertEqual(self.found(self.helper(("1.0.0", ">=23")),
                                                self.main(have, {"helper": "1.0.0"}, [stage("plan"), step])), want)

    def test_a_flow_listed_in_requires_flows_alone(self):
        helper = self.helper(("1.0.0", ">=23"))
        self.assertEqual(self.found(helper, self.main(">=22", {"helper": "1.0.0"})), self.low(">=22", "helper@1.0.0", ">=23"))
        self.assertEqual(self.found(helper, self.main(">=23", {"helper": "1.0.0"})), [])

    def test_a_flow_an_end_only_offers(self):
        for route in ({"end": "done", "next_flow": "helper"}, {"stage": "x", "else": {"end": "done", "next_flow": "helper"}},
                      {"ask": {"choices": {"go": {"end": "done", "next_flow": "helper"}}}}):
            steps = [stage("finish", routes={"pass": route})]
            with self.subTest(route=route):
                self.assertEqual(self.found(self.helper(("1.0.0", ">=23")), self.main(">=22", {"helper": "^1.0.0"}, steps)),
                                 self.low(">=22", "helper@1.0.0", ">=23"))
                self.assertEqual(self.found(self.helper(("1.0.0", ">=23")), self.main(">=23", {"helper": "^1.0.0"}, steps)), [])

    def test_a_target_of_refusal_routes(self):
        routes = {"tool_missing": "flow:tool-availability", "refusal_agreed": "same_stage", "unsettled": "person"}
        tool = self.helper(("1.0.0", ">=23"), id="tool-availability")
        flows = {"tool-availability": "^1.0.0"}
        self.assertEqual(self.found(tool, self.main(">=22", flows, routes=routes)), self.low(">=22", "tool-availability@1.0.0", ">=23"))
        self.assertEqual(self.found(tool, self.main(">=23", flows, routes=routes)), [])
        self.assertEqual(self.found(tool, self.main(">=22", routes={"tool_missing": "person"})), [])

    def test_refusal_routes_in_every_shape_it_can_be_written(self):
        self.assertEqual(sf.refusal_flows(json.loads(self.main(">=1", routes="not json")["brain/main-flow/1.0.0.json"])), set())
        routes = {"tool_missing": "flow:tool-availability", "tests_change": "stage:red_review", "real_bug": 3}
        for doc in ({"root": {"refusalRoutes": routes}}, {"root": {"RefusalRoutes": json.dumps(routes)}},
                    {"inputs": [{"name": "refusalRoutes", "defaultValue": json.dumps(routes)}]},
                    {"variables": [{"name": "RefusalRoutes", "value": routes}]},
                    {"customProperties": {"tamma:catalogSpec": json.dumps({"inputs": {"refusalRoutes": {"default": routes}}})}}):
            with self.subTest(doc=doc):
                self.assertEqual(sf.refusal_flows(doc), {"tool-availability"})

    def test_a_range_counts_the_highest_engine_it_may_pick(self):
        # The highest engine is not the newest version's, and 2.0.0 is out of the range.
        helper = self.helper(("1.0.0", ">=5"), ("1.1.0", ">=23"), ("1.2.0", ">=8"), ("2.0.0", ">=30"))
        offers = [stage("finish", routes={"pass": {"end": "done", "next_flow": "helper"}})]
        self.assertEqual(self.found(helper, self.main(">=22", {"helper": "^1.0.0"}, offers)), self.low(">=22", "helper@1.1.0", ">=23"))
        self.assertEqual(self.found(helper, self.main(">=23", {"helper": "^1.0.0"}, offers)), [])

    def pooled(self, tree: dict, *pools) -> dict:
        out = {}
        for p, data in tree.items():
            doc = json.loads(data)
            doc["customProperties"]["tamma:pools"] = list(pools)
            out[p] = j(doc)
        return out

    def test_the_lock_pin_counts_only_for_a_step_that_starts_the_flow(self):
        """tamma runs the pin of a sub_flow stage; any other child is the newest in range that runs in the cell's pool."""
        helper = {**self.helper(("1.1.0", ">=23")), **self.pooled(self.helper(("1.2.0", ">=8")), "saas")}
        step = [stage("plan"), call_stage("help", call("helper", "^1.0.0", checklist="x"))]
        for have, want in ((">=8", []), (">=7", self.low(">=7", "helper@1.2.0", ">=8"))):
            caller = self.pooled(self.main(have, {"helper": "^1.0.0"}, step), "desktop", "saas")
            self.assertEqual(self.found(helper, caller), want)
        for routes in (None, {"tool_missing": "flow:helper"}):  # a desktop cell picks 1.1.0
            with self.subTest(routes=routes):
                self.assertEqual(self.found(helper, self.main(">=8", {"helper": "^1.0.0"}, routes=routes)),
                                 self.low(">=8", "helper@1.1.0", ">=23"))

    def test_a_step_in_a_spec_the_run_does_not_use_pins_nothing(self):
        tree = self.main(">=8", {"helper": "^1.0.0"}, [stage("plan"), call_stage("help", call("helper", "^1.0.0", checklist="x"))])
        doc = json.loads(tree["brain/main-flow/1.0.0.json"])
        doc["root"] = {"activities": [{"type": features.INIT_CATALOG_FLOW, "specJson": {"expression": {
            "type": "Literal", "value": json.dumps({"stages": [stage("plan")]})}}}]}
        self.assertEqual(self.found(self.helper(("1.1.0", ">=23"), ("1.2.0", ">=8")), {"brain/main-flow/1.0.0.json": j(doc)}),
                         self.low(">=8", "helper@1.1.0", ">=23"))

    def added(self, caller, *versions) -> tuple[list[str], list[str]]:
        """(failures, notes) about engines, of a change that adds `versions` of helper to a published 1.0.0 and caller."""
        base = with_lock({**self.helper(("1.0.0", ">=22")), **caller})
        head = with_lock({**base, **self.helper(*versions)}, base)
        failed, notes = sf.problems(base, head)
        return [f for f in failed if "requires.engine" in f], [n for n in notes if "requires.engine" in n]

    def test_a_new_version_in_a_published_callers_range_needs_no_higher_engine(self):
        flows, said = {"helper": "^1.0.0"}, (
            "brain/helper/1.1.0.json: requires.engine is higher than a published flow that may pick it declares: "
            "helper@1.1.0 needs >=23, main-flow@1.0.0 declares >=22; publish it outside that range")
        offers = [stage("finish", routes={"pass": {"end": "done", "next_flow": "helper"}})]
        for how in ({"routes": {"tool_missing": "flow:helper"}}, {}, {"stages": offers}):
            with self.subTest(how=how):
                failed, notes = self.added(self.main(">=22", flows, **how), ("1.1.0", ">=23"))
                self.assertEqual(failed, [said])
                self.assertEqual(notes, ["brain/main-flow/1.0.0.json: requires.engine is lower than a flow it starts, offers or "
                                         "routes to needs: main-flow@1.0.0 declares >=22, helper@1.1.0 needs >=23 (published)"])
        # Not only the highest one, and one that another version in the change outdoes in number.
        failed, _ = self.added(self.main(">=22", flows), ("1.1.0", ">=23"), ("1.2.0", ">=24"), ("1.3.0", ">=8"))
        self.assertEqual([f.split(": ")[0] for f in failed], ["brain/helper/1.1.0.json", "brain/helper/1.2.0.json"])

    def test_a_new_version_no_published_caller_may_pick(self):
        flows = {"helper": "^1.0.0"}
        for caller, version in ((self.main(">=22", flows), ("2.0.0", ">=23")), (self.main(">=22", flows), ("1.1.0", ">=22")),
                                (self.main(">=22", {"helper": "1.0.0"}), ("1.1.0", ">=23")),
                                # the step runs the version the lock pinned when the caller was published
                                (self.main(">=22", flows, [stage("plan"), call_stage("help", call("helper", "^1.0.0", checklist="x"))]),
                                 ("1.1.0", ">=23"))):
            with self.subTest(version=version, caller=caller):
                self.assertEqual(self.added(caller, version), ([], []))

    def test_a_route_to_debugging_starts_no_flow(self):
        """DesktopRefusals.FlowOf: debugging is the parent's or the client's to start."""
        debug = self.helper(("1.0.0", ">=30"), id="desktop-debug")
        self.assertEqual(self.found(debug, self.main(">=22", routes={"real_bug": "flow:desktop-debug"})), [])

    def test_a_target_that_is_not_here_is_a_note(self):
        offers = [stage("finish", routes={"pass": {"end": "done", "next_flow": "gone"}})]
        self.assertEqual(self.notes(self.main(">=22", {"gone": "^1.0.0"}, offers)), [
            "brain/main-flow/1.0.0.json: offers or routes to gone, and no version of it that fits is here: its engine is not checked"])

    def notes(self, *trees) -> list[str]:
        """The notes about engines, where nothing about engines fails."""
        failed, notes = sf.problems({}, with_lock({p: d for t in trees for p, d in t.items()}))
        self.assertEqual([f for f in failed if "engine" in f], [])
        return [n for n in notes if "engine" in n]

    def test_a_target_requires_flows_does_not_list_is_a_note(self):
        """tamma pins only what requires.flows lists, and refuses a version that routes to or offers another flow."""
        said = ["brain/main-flow/1.0.0.json: offers or routes to helper, which requires.flows does not list: its engine is not checked"]
        helper = self.helper(("1.0.0", ">=22"), ("2.0.0", ">=30"))
        offers = [stage("finish", routes={"pass": {"end": "done", "next_flow": "helper"}})]
        for how in ({"routes": {"tool_missing": "flow:helper"}}, {"stages": offers}):
            for there in (helper, {}):
                with self.subTest(how=how, there=bool(there)):
                    self.assertEqual(self.notes(there, self.main(">=22", **how)), said)

    def test_only_versions_that_run_in_a_pool_of_the_caller_count(self):
        """A cell runs in one pool and picks only versions for it (BrainFlowFile.RunsIn)."""
        flows = {"helper": "^1.0.0"}
        old, new = self.helper(("1.0.0", ">=22")), self.pooled(self.helper(("1.1.0", ">=23")), "saas")
        for pools, counts in ((["desktop"], False), (["desktop", "saas"], True), (["saas"], True)):
            caller = self.pooled(self.main(">=22", flows), *pools)
            with self.subTest(pools=pools):
                self.assertEqual(bool(self.found(old, new, caller)), counts)
                base = with_lock({**old, **caller})
                failed, _ = sf.problems(base, with_lock({**base, **new}, base))
                self.assertEqual([f.split(":")[0] for f in failed if "requires.engine" in f], ["brain/helper/1.1.0.json"] * counts)

    def test_a_flow_below_counts_in_the_pool_the_whole_run_is_in(self):
        """A desktop cell starts middle and no saas helper; a saas cell never runs this caller."""
        helper = self.pooled(self.helper(("1.0.0", ">=23")), "saas")
        middle = self.pooled(self.main(">=2", {"helper": "1.0.0"}, id="middle"), "desktop", "saas")
        step = [stage("plan"), call_stage("mid", call("middle", "1.0.0"))]
        top = self.main(">=22", {"middle": "1.0.0"}, step)
        for pools, want in ((["desktop"], []), (["desktop", "saas"], self.low(">=22", "helper@1.0.0", ">=23"))):
            with self.subTest(pools=pools):
                self.assertEqual(self.found(helper, middle, self.pooled(top, *pools), base={**helper, **middle}), want)

    def test_no_version_in_the_callers_pools_is_a_note(self):
        helper = self.pooled(self.helper(("1.0.0", ">=23")), "saas")
        self.assertEqual(self.notes(helper, self.main(">=22", {"helper": "^1.0.0"})), [
            "brain/main-flow/1.0.0.json: starts, offers or routes to helper, and no version of it that fits runs in its pools: "
            "its engine is not checked"])

    def test_engines_compare_as_numbers(self):
        self.assertEqual(self.found(self.helper(("1.0.0", ">=9")), self.main(">=10", {"helper": "1.0.0"})), [])
        self.assertEqual(self.found(self.helper(("1.0.0", ">=9.0")), self.main(">=9", {"helper": "1.0.0"})), [])

    def test_no_declared_engine_is_the_lowest(self):
        self.assertEqual(self.found(self.helper(("1.0.0", None)), self.main(">=1", {"helper": "1.0.0"})), [])
        self.assertEqual(self.found(self.helper(("1.0.0", None)), self.main(None, {"helper": "1.0.0"})), [])
        self.assertEqual(self.found(self.helper(("1.0.0", ">=2")), self.main(None, {"helper": "1.0.0"})),
                         self.low("no engine", "helper@1.0.0", ">=2"))

    def test_a_callee_engine_that_cannot_be_read_is_no_low_one(self):
        helper, caller = self.helper(("1.0.0", "secret")), self.main(">=22", {"helper": "1.0.0"})
        said = "brain/helper/1.0.0.json: requires.engine of helper@1.0.0 cannot be read, so main-flow@1.0.0 cannot be checked against it"
        failed, _ = sf.problems({}, with_lock({**helper, **caller}))
        self.assertIn(said, failed)
        failed, notes = sf.problems(helper, with_lock({**helper, **caller}))
        self.assertNotIn(said, failed)
        self.assertIn(said + " (published)", notes)

    def test_an_engine_that_cannot_be_read_is_not_repeated(self):
        got = self.found(self.helper(("1.0.0", ">=2")), self.main("secret", {"helper": "1.0.0"}))
        self.assertEqual(got, self.low("no engine", "helper@1.0.0", ">=2"))

    def test_a_flow_below_the_one_it_starts(self):
        middle = self.main(">=2", {"helper": "1.0.0"}, id="middle")
        step = [stage("plan"), call_stage("mid", call("middle", "1.0.0"))]
        got = self.found(self.helper(("1.0.0", ">=23")), middle, self.main(">=22", {"middle": "1.0.0"}, step))
        self.assertEqual(sorted(got), ["main-flow@1.0.0 declares >=22, helper@1.0.0 needs >=23",
                                       "middle@1.0.0 declares >=2, helper@1.0.0 needs >=23"])

    def test_below_a_flow_no_step_starts_only_its_refusal_routes_count(self):
        """PinSubflowsAsync, refusalFlowsOnly: of a child without an exact pin the cell pins only the flows of its
        refusalRoutes, and of those all they start."""
        deep = self.helper(("1.0.0", ">=23"), id="deep")
        middle = self.main(">=2", {"deep": "1.0.0"}, id="middle")
        self.assertEqual(self.found(deep, middle, self.main(">=22", {"middle": "1.0.0"}), base={**deep, **middle}), [])
        asked = self.main(">=22", {"middle": "1.0.0"}, routes={"tool_missing": "flow:middle"})
        self.assertEqual(self.found(deep, middle, asked, base={**deep, **middle}), self.low(">=22", "deep@1.0.0", ">=23"))

    def test_a_refusal_route_counts_from_below_a_published_flow_and_an_offer_does_not(self):
        """What a flow below may start is part of the run; what it only offers is a new run, after this one."""
        helper = self.helper(("1.0.0", ">=23"))
        offers = [stage("finish", routes={"pass": {"end": "done", "next_flow": "helper"}})]
        for how, want in (({"routes": {"tool_missing": "flow:helper"}}, self.low(">=22", "helper@1.0.0", ">=23")), ({"stages": offers}, [])):
            middle = self.main(">=2", {"helper": "^1.0.0"}, id="middle", **how)
            with self.subTest(how=how):
                self.assertEqual(self.found(helper, middle, self.main(">=22", {"middle": "1.0.0"}), base={**helper, **middle}), want)

    def test_a_desktop_flow(self):
        def flow(id, engine, flows=None):
            return j({"id": id, "version": "1.0.0", "requires": {"engine": engine, **({"flows": flows} if flows else {})}, "stages": []})
        tree = with_lock({"shared/a.b/1.0.0.json": flow("a.b", ">=4"), "local/c.d/1.0.0.json": flow("c.d", ">=3", {"a.b": "1.0.0"})})
        self.assertIn("local/c.d/1.0.0.json: requires.engine is lower than a flow it starts, offers or routes to needs: "
                      "c.d@1.0.0 declares >=3, a.b@1.0.0 needs >=4", sf.problems({}, tree)[0])

    def test_a_published_caller_is_a_note(self):
        tree = with_lock({**self.helper(("1.0.0", ">=23")), **self.main(">=22", {"helper": "^1.0.0"}, routes={"tool_missing": "flow:helper"})})
        failed, notes = sf.problems(tree, tree)
        self.assertEqual([f for f in failed if "requires.engine" in f], [])
        self.assertEqual([n for n in notes if "requires.engine" in n], [
            "brain/main-flow/1.0.0.json: requires.engine is lower than a flow it starts, offers or routes to needs: "
            "main-flow@1.0.0 declares >=22, helper@1.0.0 needs >=23 (published)"])


class SpecForms(unittest.TestCase):
    """A Brain spec is read where tamma reads it (features.catalog_specs): customProperties, as an object or a JSON
    string, or a literal specJson on an InitCatalogFlow activity."""

    def on_activity(self, data: bytes, as_string=True) -> bytes:
        doc = json.loads(data)
        spec = doc["customProperties"].pop("tamma:catalogSpec")
        doc["root"] = {"type": "Elsa.Flowchart", "activities": [{"type": features.INIT_CATALOG_FLOW, "specJson": {
            "typeName": "String", "expression": {"type": "Literal", "value": json.dumps(spec) if as_string else spec}}}]}
        return j(doc)

    def as_string(self, data: bytes) -> bytes:
        doc = json.loads(data)
        doc["customProperties"]["tamma:catalogSpec"] = json.dumps(doc["customProperties"]["tamma:catalogSpec"])
        return j(doc)

    def test_codex_1_a_call_on_an_init_catalog_flow_activity_is_seen(self):
        for doc in (self.on_activity(caller()), self.on_activity(caller(), as_string=False), self.as_string(caller())):
            found = sf.calls("brain", json.loads(doc))
            self.assertEqual([(c.key, c.workflow_id) for c in found], [("sub_flow", "review-and-fix"), ("requires", "review-and-fix")])
            head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": doc})
            self.assertEqual(fails({}, head), [])
            flows = dp.build_flows(head, ("brain",))[0]
            self.assertEqual(flows["add-logging"]["versions"]["1.0.0"]["calls"], {"review-and-fix": "1.1.0"})
        # A call the lock does not pin is refused, in that form too.
        with self.assertRaisesRegex(dp.Failed, "calls flows that subflows/lock.json does not pin"):
            dp.build_flows({**CHILD, "brain/add-logging/1.0.0.json": self.on_activity(caller()), sf.LOCK: b"{}"}, ("brain",))

    def test_codex_1_a_rule_breaking_call_stage_on_an_activity_fails(self):
        doc = json.loads(caller())
        doc["customProperties"]["tamma:catalogSpec"]["stages"][1]["brief"] = "Review"
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": self.on_activity(j(doc))})
        self.assertTrue(any("brief cannot be used with sub_flow" in p for p in fails({}, head)), fails({}, head))

    def test_codex_1_a_child_outcome_is_read_from_a_json_string_spec(self):
        child = json.loads(CHILD["brain/review-and-fix/1.1.0.json"])
        child["customProperties"]["tamma:catalogSpec"]["outcomes"] = {"escalated": {}}
        head = with_lock({**CHILD, "brain/review-and-fix/1.1.0.json": self.as_string(j(child)), "brain/add-logging/1.0.0.json": caller()})
        self.assertTrue(any("declares the outcome escalated" in p for p in fails({}, head)), fails({}, head))


class BrainRules(unittest.TestCase):
    """What tamma's engine 6 refuses in a Brain sub_flow (Tam-ma/tamma#798: CatalogFlowPolicy.SubFlows.cs and
    BrainFlowSubflows.cs). The same here, so it fails this repository's check before a product's."""

    def found(self, caller_doc, extra=None, base=None):
        head = with_lock({**CHILD, **(extra or {}), "brain/add-logging/1.0.0.json": caller_doc})
        return fails(base or {}, head)

    def bad(self, caller_doc, text, extra=None):
        found = self.found(caller_doc, extra)
        self.assertTrue(any(text in p for p in found), (text, found))

    def doc(self, *stages, flows=None):
        return brain("add-logging", stages=[stage("instrument", role="developer", brief="Instrument it"), *stages],
                     flows=flows if flows is not None else {"review-and-fix": "^1.0.0"})

    def test_the_fixture_call_is_good(self):
        self.assertEqual(self.found(caller()), [])

    def test_a_call_stage_runs_no_step_of_its_own(self):
        for field, value in (("skill", "x"), ("allowed_tools", ["read"]), ("recommended_tier", "fast"), ("brief", "Review"),
                             ("acceptance_checks", ["a"]), ("output_schema", {}), ("proof_kind", "review_approved"),
                             ("action_key", "forge.pr.create"), ("human_approval_action", "x"), ("human_approval_question", "Ok?"),
                             ("on_revise_stage", "instrument"), ("result", "x"), ("choices", ["a"])):
            with self.subTest(field=field):
                self.bad(self.doc(call_stage("review", call(checklist="x"), **{field: value})),
                         f"step review: {field} cannot be used with sub_flow: the stage runs no step of its own")
        self.bad(self.doc(call_stage("review", call(checklist="x"), reads_stages=["instrument"])),
                 "reads_stages cannot be used with sub_flow; use sub_flow.reads_stages")
        self.bad(self.doc(call_stage("review", call(checklist="x"), kind="gate")), "with sub_flow, kind must be work or bookkeeping")
        self.bad(self.doc(call_stage("review", call(checklist="x"), only_on_fail=True)), "an only_on_fail stage cannot run another flow yet")
        self.bad(self.doc(call_stage("review", call(checklist="x"), **{"finally": True})), "a finally stage cannot run another flow yet")
        self.assertEqual(self.found(self.doc(call_stage("review", call(checklist="x"), kind="bookkeeping"))), [])

    def test_versions_are_whole(self):
        for version in ("^1.0", "^1", "=1.0.0"):
            with self.subTest(version=version):
                self.bad(self.doc(call_stage("review", call(version=version, checklist="x")), flows={"review-and-fix": version}),
                         "sub_flow.version is x.y.z, ^x.y.z or ~x.y.z")

    def test_inputs_are_one_line_of_text(self):
        for value, text in ((2, "a value is fixed text of one line"), ("a\nb", "a value is fixed text of one line"),
                            ("x" * 501, "at most 500 characters"), ("{x}", "a value may not hold { or }")):
            with self.subTest(value=value):
                self.bad(self.doc(call_stage("review", call(checklist=value))), text)
        many = {f"in_{n}": "x" for n in range(17)}
        self.bad(self.doc(call_stage("review", call(checklist="x", **many))), "sub_flow.inputs holds at most 16")

    def test_a_child_starts_with_a_step_of_its_own(self):
        for first in ({"stage_id": "ask", "title": "Ask", "role": "orchestrator", "kind": "gate", "max_retries": 0,
                       "human_approval_action": "x", "human_approval_question": "Ok?"},
                      {**stage("review"), "human_approval_action": "x"},
                      call_stage("deeper", call("other", "1.0.0"))):
            child = brain("review-and-fix", "1.2.0", iface=IFACE, stages=[first, stage("review2")],
                          flows={"other": "1.0.0"} if "sub_flow" in first else None)
            extra = {"brain/review-and-fix/1.2.0.json": child, "brain/other/1.0.0.json": brain("other", iface=IFACE)}
            with self.subTest(first=first["stage_id"]):
                self.bad(caller(), "review-and-fix@1.2.0 must start with a step of its own, not with an approval or another flow", extra)
        # an undo or finally stage before it does not count
        child = brain("review-and-fix", "1.2.0", iface=IFACE, stages=[{**stage("undo"), "only_on_fail": True}, stage("review")])
        self.assertEqual(self.found(caller(), {"brain/review-and-fix/1.2.0.json": child}), [])

    def test_a_child_declares_no_outcome_that_means_it_did_not_finish(self):
        doc = json.loads(brain("review-and-fix", "1.2.0", iface=IFACE, stages=[stage("review")]))
        doc["customProperties"]["tamma:catalogSpec"]["outcomes"] = {"escalated": "x"}
        self.bad(caller(), "review-and-fix@1.2.0 declares the outcome escalated", {"brain/review-and-fix/1.2.0.json": j(doc)})

    def test_no_cycle_and_at_most_three_levels(self):
        loop = brain("loop", iface=IFACE, stages=[stage("work"), call_stage("again", call("loop", "1.0.0", checklist="x"))],
                     flows={"loop": "1.0.0"})
        found = fails({}, with_lock({"brain/loop/1.0.0.json": loop}))
        self.assertTrue(any("step again: a cycle back to loop" in p for p in found), found)

        def level(id, child=None):
            stages = [stage("work")] + ([call_stage("next", call(child, "1.0.0", checklist="x"))] if child else [])
            return brain(id, iface=IFACE, stages=stages, flows={child: "1.0.0"} if child else None)
        three = {"brain/a/1.0.0.json": level("a", "b"), "brain/b/1.0.0.json": level("b", "c"), "brain/c/1.0.0.json": level("c")}
        self.assertEqual(fails({}, with_lock(three)), [])
        four = {**three, "brain/c/1.0.0.json": level("c", "d"), "brain/d/1.0.0.json": level("d")}
        found = fails({}, with_lock(four))
        self.assertTrue(any(p.startswith("brain/a/1.0.0.json") and "a run has at most 3 levels" in p for p in found), found)


class RevisionsAndChildApprovals(unittest.TestCase):
    """Two more rules of tamma#798 (e38aeca8)."""

    def flow(self, *stages):
        return brain("add-logging", stages=list(stages), flows={"review-and-fix": "^1.0.0"})

    def found(self, doc):
        return fails({}, with_lock({**CHILD, "brain/add-logging/1.0.0.json": doc}))

    def test_a_revision_never_goes_back_over_a_child(self):
        run = call_stage("run", call(checklist="x"))
        text = "stage 'check': on_revise_stage cannot go back over a stage with sub_flow"
        for doc in (self.flow(stage("a", role="developer"), run, stage("check", on_revise_stage="a")),
                    self.flow(run, stage("check", on_revise_stage="run"))):
            found = self.found(doc)
            self.assertTrue(any(f"brain/add-logging/1.0.0.json: {text}" in p for p in found), found)
        self.assertEqual(self.found(self.flow(run, stage("a", role="developer"), stage("check", on_revise_stage="a"))), [])

    def test_who_may_answer_an_approval(self):
        """CatalogAnswerRules: in a child, only a person approves; an automatic answer may only decline."""
        self.assertEqual(sf.answer_rule(routes=False, depth=1, choices=False), "unrouted")
        self.assertEqual(sf.answer_rule(routes=False, depth=2, choices=False), "plain_approval")
        self.assertEqual(sf.answer_rule(routes=False, depth=2, choices=True), "person_only")
        self.assertEqual(sf.answer_rule(routes=True, depth=1, choices=False), "plain_approval")
        for rule, by, choice, ok in (("unrouted", "auto", "approve", False), ("unrouted", "auto", "decline", True),
                                     ("unrouted", None, "approve", True), ("plain_approval", "auto", "approve", False),
                                     ("plain_approval", "auto", "decline", True), ("plain_approval", None, "approve", False),
                                     ("plain_approval", "user", "approve", True), ("person_only", "auto", "decline", False),
                                     ("person_only", "user", "x", True)):
            self.assertEqual(sf.answer_allowed(rule, by, choice), ok, (rule, by, choice))

    def test_an_approval_in_a_child_is_a_note(self):
        gate = {"stage_id": "approve_fix", "title": "Approve", "role": "orchestrator", "kind": "gate", "max_retries": 0,
                "human_approval_action": "forge.pr.merge", "human_approval_question": "Merge?"}
        child = brain("review-and-fix", "1.2.0", iface=IFACE, stages=[stage("review"), gate])
        head = with_lock({**CHILD, "brain/review-and-fix/1.2.0.json": child, "brain/add-logging/1.0.0.json": caller()})
        fail, notes = sf.problems({}, head)
        self.assertEqual(fail, [])
        self.assertIn("brain/add-logging/1.0.0.json: step review: review-and-fix@1.2.0 asks for approval at stage approve_fix; "
                      "as a sub-flow only a person's explicit answer approves it (an automatic answer may only decline)", notes)
        self.assertFalse(any("approve_fix" in n for n in sf.problems({}, with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()}))[1]))


class ReviewOf37(unittest.TestCase):
    """Regressions from the review of the merged sub-flow tooling."""

    def test_a_packs_own_playbook_with_a_shared_id_is_refused_not_dropped(self):
        own = {**lite_child(child_only=False), "title": "The pack's own review", "subflow": None}
        own.pop("subflow")
        doc = pack(workflows=[lite_parent(), own])
        with self.assertRaises(sf.Problem) as e:
            sf.assemble(doc, SOURCES)
        self.assertIn("own workflow lite-review-and-fix", str(e.exception))
        path = "lite/reference/1.5.0.json"
        self.assertTrue(any("own workflow lite-review-and-fix" in p for p in sf.assembly_problems(path, j(doc), SOURCES)))
        with self.assertRaises(sf.Problem):  # the in-place command writes nothing for it
            sf.assemble_paths([path], {}, {**SOURCES, path: j(doc)})

    def test_an_earlier_assemblys_copy_is_still_chosen_again(self):
        once = sf.assemble(pack(), SOURCES)
        self.assertEqual(sf.assemble(json.loads(once), SOURCES), once)

    def test_a_null_extra_pin_is_a_difference(self):
        head = with_lock({**CHILD, "brain/add-logging/1.0.0.json": caller()})
        lock = json.loads(head[sf.LOCK])["calls"]
        lock["brain/add-logging/1.0.0.json"]["other-flow"] = None
        found = fails({}, {**head, sf.LOCK: sf.lock_bytes(lock)})
        self.assertTrue(any("pins other-flow, which it does not call" in p for p in found), found)
        base = head
        found = fails(base, {**head, sf.LOCK: sf.lock_bytes(lock)})
        self.assertTrue(any("was published without other-flow; its pins never change" in p for p in found), found)

    def test_an_offer_only_next_flow_is_no_call(self):
        offered = {"stage_id": "finish", "title": "finish", "role": "developer", "kind": "work", "max_retries": 0,
                   "routes": {"pass": {"end": "done", "next_flow": "later-flow"}}}
        flows = {"review-and-fix": "^1.0.0", "later-flow": "^1.0.0"}
        doc = json.loads(brain("add-logging", stages=[call_stage("review", call(checklist="Logging")), offered], flows=flows))
        self.assertEqual({c.workflow_id for c in sf.calls("brain", doc)}, {"review-and-fix"})
        # one that a step also starts stays a call
        started = json.loads(brain("add-logging", stages=[call_stage("review", call(checklist="Logging")),
                                                          call_stage("later", call("later-flow", checklist="x")),
                                                          offered], flows=flows))
        self.assertEqual({c.workflow_id for c in sf.calls("brain", started)}, {"review-and-fix", "later-flow"})
        self.assertEqual(sf.offer_only("lite", doc, set()), set())

    def test_the_lite_catalog_check_sees_a_removed_spawn_field(self):
        for catalog in (LITE_CATALOG_14ABE3B, LITE_CATALOG_0B1E191):
            features = {k: v for k, v in catalog["engine"]["features"].items() if k != "field:SpawnDef.label"}
            gone = {**catalog, "engine": {**catalog["engine"], "features": features}}
            self.assertTrue(any("no longer lists SpawnDef.label" in p for p in sf.lite_catalog_problems(gone)))
            # reads_stages and inputs are agreed for later engines and not in the catalog yet, so their absence is no problem
            self.assertFalse(any("reads_stages" in p or "inputs" in p for p in sf.lite_catalog_problems(catalog)))

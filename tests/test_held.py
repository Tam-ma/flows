import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
import deploy as dp  # noqa: E402
import held  # noqa: E402
from layout import commit_tree, load_layout, work_tree  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"
REASON = "Being rewritten so it checks what it changes."


def brain(id, v):
    return json.dumps({"definitionId": id, "customProperties": {"tamma:flowVersion": v}, "note": "secret-definition"}).encode()


def pack(v, workflows):
    return json.dumps({"pack_id": "reference", "version": v, "note": "secret-definition",
                       "workflows": [{"workflow_id": w, "version": wv, "requires": {"engine": ">=3"}} for w, wv in workflows]}).encode()


def hold(until=None, reason=REASON):
    return {"reason": reason, **({"until_version": until} if until else {})}


def layout(brain_reads=False, lite_reads=True):
    """This repository's flows.json, with each target's read_by_product set."""
    doc = load_layout(ROOT)
    for t, reads in (("brain", brain_reads), ("lite", lite_reads)):
        doc["targets"][t].update(read_by_product=reads, note=None if reads else "does not read")
    return doc


def flows_json(**reads):
    return {"flows.json": json.dumps(layout(**reads)).encode()}


TREE = {"brain/db/1.0.0.json": brain("db", "1.0.0"),
        "brain/hotfix/1.2.0.json": brain("hotfix", "1.2.0"),
        "lite/reference/1.0.0.json": pack("1.0.0", [("lite-research", "1.0.0"), ("old-one", "1.0.0")]),
        "lite/reference/1.1.0.json": pack("1.1.0", [("lite-research", "1.0.0"), ("issue-to-pr", "1.1.1")])}
HELD = {"brain": {"db": hold("1.1.0"), "hotfix": hold("1.3.0"), "hold-check": hold()},
        "lite": {"lite-research": hold("1.1.0"), "hold-check": hold()}}
LITE_NEW = {"lite/reference/1.2.0.json": pack("1.2.0", [("lite-research", "1.1.0"), ("issue-to-pr", "1.1.1")])}


def with_held(tree=TREE, held_list=None):
    return {**tree, "held.json": json.dumps(HELD if held_list is None else held_list).encode()}


def only(tier, flow, entry):
    return {"held.json": json.dumps({tier: {flow: entry}}).encode()}


class HeldList(unittest.TestCase):
    def test_the_repository_list_keeps_the_rules(self):
        """The live list only against the rules: entries come and go."""
        head = work_tree(ROOT)
        self.assertEqual(held.problems(head, commit_tree(ROOT, "HEAD")), [])
        got = held.holding(head, {}, held.reads_store(head))
        self.assertTrue(set(got["brain"]) | set(got["lite"]))
        self.assertTrue(set(held.CHECK_IDS).isdisjoint(held.every_id(head)))
        self.assertTrue({"issue-to-pr", "bugfix-fast", "lite-research"}.isdisjoint(got["lite"]))

    def test_active_versions(self):
        self.assertEqual(held.active_versions(TREE), {("brain", "db"): "1.0.0", ("brain", "hotfix"): "1.2.0",
                                                      ("lite", "lite-research"): "1.0.0", ("lite", "issue-to-pr"): "1.1.1"})

    def test_the_clearing_rule(self):
        self.assertFalse(held.cleared("1.1.0", "1.0.9"))
        self.assertTrue(held.cleared("1.1.0", "1.1.0"))
        self.assertTrue(held.cleared("1.1.0", "1.10.0"))

    def test_holds_lift_only_by_what_the_store_published_where_the_product_reads_it(self):
        tree = with_held()
        everything = {("brain", "db"): "1.1.0", ("brain", "hotfix"): "1.2.0", ("lite", "lite-research"): "1.1.0"}
        full = {"db": {"until_version": "1.1.0"}, "hotfix": {"until_version": "1.3.0"}, "hold-check": {}}
        self.assertEqual(held.holding(tree, everything, {"brain", "lite"}),
                         {"brain": {"hotfix": {"until_version": "1.3.0"}, "hold-check": {}}, "lite": {"hold-check": {}}})
        # Brain's servers run a pinned image: a rewritten version in its store is not what they run.
        self.assertEqual(held.holding(tree, everything, {"lite"}), {"brain": full, "lite": {"hold-check": {}}})
        # Nothing published (that tier's deploy failed): everything stays.
        self.assertEqual(held.holding(tree, {}, {"brain", "lite"}),
                         {"brain": full, "lite": {"lite-research": {"until_version": "1.1.0"}, "hold-check": {}}})

    def test_notes_on_rewritten_versions(self):
        tree = with_held({**TREE, **LITE_NEW, "brain/db/1.1.0.json": brain("db", "1.1.0")})
        self.assertEqual(held.problems(tree, with_held()), [])
        self.assertEqual(held.stale({**tree, **flows_json(brain_reads=False)}), [
            "held.json: db: rewritten version 1.1.0 is active in the store; remove from held.json once Brain runs it",
            "held.json: lite-research is stale and can be deleted: its active version 1.1.0 is at until_version 1.1.0"])
        self.assertIn("db is stale and can be deleted", held.stale({**tree, **flows_json(brain_reads=True)})[0])
        self.assertEqual(held.stale(with_held()), [])

    def test_what_fails(self):
        cases = {
            "no Full flow has this id": ("brain", "nope", hold("1.0.0")),
            "no workflow in the newest Lite pack": ("lite", "old-one", hold("2.0.0")),
            "no Full flow has this id ": ("brain", "lite-research", hold("2.0.0")),
            "reason is empty": ("brain", "db", hold("1.1.0", " ")),
            "at most 200": ("brain", "db", hold("1.1.0", "x" * 201)),
            "one line": ("brain", "db", hold("1.1.0", "a\nb")),
            "until_version is major.minor.patch": ("brain", "db", hold("1.1")),
            "an entry has a reason": ("brain", "db", {"until_version": "1.1.0"}),
            "an entry has a reason ": ("brain", "db", {**hold(), "tier": "brain"}),
            "not above the active 1.2.0": ("brain", "hotfix", hold("1.1.0")),
            "not above the active 1.2.0 ": ("brain", "hotfix", hold("1.2.0")),
            "not an id the gateway reads": ("brain", "a b", hold()),
        }
        for want, (tier, flow, e) in cases.items():
            got = held.problems({**TREE, **only(tier, flow, e)}, TREE)
            self.assertTrue(any(want.strip() in p for p in got), (want, got))
        for bad in (b'{"brain": {"db": {}, "db": {}}}', b'{"full": {}}', b'[]', b'{"brain": []}'):
            self.assertIn("held.json:", held.problems({**TREE, "held.json": bad})[0])
        with self.assertRaises(held.Invalid):
            held.holding({**TREE, **only("brain", "nope", hold())}, {}, set())

    def test_an_entry_already_on_main_may_fall_behind_without_failing(self):
        """Below the active version fails only on entry; after that it is a note."""
        tree = with_held({**TREE, "brain/hotfix/1.4.0.json": brain("hotfix", "1.4.0")})
        self.assertEqual(held.problems(tree, with_held()), [])
        self.assertIn("hotfix", held.stale(tree)[0])
        self.assertTrue(held.problems(tree, TREE))  # a new entry like it fails

    def test_a_full_hold_never_holds_a_lite_id(self):
        both = {**TREE, "brain/issue-to-pr/1.0.0.json": brain("issue-to-pr", "1.0.0")}
        self.assertIn("also a lite id", held.problems({**both, **only("brain", "issue-to-pr", hold())})[0])
        self.assertIn("also a brain id", held.problems({**both, **only("lite", "issue-to-pr", hold())})[0])
        tree = {**TREE, **only("brain", "db", hold("1.1.0"))}
        self.assertEqual(held.holding(tree, {}, set()), {"brain": {"db": {"until_version": "1.1.0"}}, "lite": {}})

    def test_check_ids(self):
        """Allowed in both tiers because no flow has them; exempt from nothing else."""
        self.assertEqual(held.problems(with_held(), TREE), [])
        self.assertEqual(held.holding(with_held(), {}, set())["lite"]["hold-check"], {})
        for path, data in (("brain/hold-check/1.0.0.json", brain("hold-check", "1.0.0")),
                           ("lite/hold-check/1.0.0.json", pack("1.0.0", [("x", "1.0.0")])),
                           ("lite/reference/1.2.0.json", pack("1.2.0", [("hold-check", "1.0.0")])),
                           ("lite/reference/1.0.1.json", pack("1.0.1", [("hold-check", "1.0.0")])),
                           ("shared/hold-check/1.0.0.json", b"{}")):
            got = held.problems(with_held({**TREE, path: data}), TREE)
            self.assertIn("a check id must not be a real flow id", " ".join(got), path)
        self.assertIn("reason is empty", held.problems({**TREE, **only("lite", "hold-check", hold(reason=""))})[0])
        self.assertIn("major.minor.patch", held.problems({**TREE, **only("lite", "hold-check", hold("x"))})[0])
        self.assertIn("no workflow in the newest Lite pack", held.problems({**TREE, **only("lite", "other-check", hold())})[0])

    def test_no_list_holds_nothing(self):
        self.assertEqual((held.problems(TREE, TREE), held.stale(TREE)), ([], []))
        self.assertEqual(held.holding(TREE, {}, set()), {"brain": {}, "lite": {}})

    def test_the_gateways_limits_on_the_document(self):
        ok = held.payload({"brain": {"db": {"until_version": "1.1.0"}}, "lite": {"x": {}}}, "production", 7, "c" * 40)
        self.assertEqual(held.payload_problems(ok), [])
        self.assertEqual(held.payload_problems({**ok, "held": {}}), [])
        bad = [{**ok, "channel": "dev"}, {**ok, "reason": "x" * 65}, {**ok, "reason": ""}, {**ok, "commit": "c"},
               {**ok, "held": {"full": {}}}, {**ok, "held": {"lite": {"a b": {}}}}, {**ok, "held": {"lite": {"x" * 129: {}}}},
               {**ok, "held": {"lite": {"x": {"reason": "no"}}}}, {**ok, "held": {"lite": {"x": {"until_version": "1"}}}},
               {**ok, "held": {"lite": {f"x{i}": {} for i in range(257)}}}, {**ok, "extra": 1}, {**ok, "schema": "x"}]
        for doc in bad:
            self.assertTrue(held.payload_problems(doc), doc)
        old, held.MAX_HOLDS = held.MAX_HOLDS, 100
        self.addCleanup(setattr, held, "MAX_HOLDS", old)
        self.assertIn("over 100 bytes", held.payload_problems(ok)[0])

    def test_a_change_to_the_list_runs_the_lite_store_check(self):
        self.assertEqual(cr.changed_tiers(TREE, with_held()), ["lite"])


class HoldsDocument(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.stores = {t: dp.FolderStore(self.dir / t) for t in ("lite", "brain")}
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def deploy(self, tree, seq=1, brain_reads=False, stores=None):
        """What deploy.py's main does with the Lite and Brain targets, then the holds."""
        stores = {**self.stores, **(stores or {})}
        results = []
        for target in ("lite", "brain"):
            results += dp.deploy_target(target, (target,), tree, stores[target], seq, f"{seq:040d}", KEYS)
        got = dp.deploy_holds(tree, layout(brain_reads), stores, results, seq, f"{seq:040d}", KEYS)
        text = json.dumps([results, got])
        self.assertNotIn("secret-definition", text)
        self.assertNotIn("Being rewritten so", text)
        return got

    def read(self, channel="production", name="holds.json", target="lite"):
        return dp.open_index((self.dir / target / channel / name).read_bytes(), KEYS, "holds" if name == "holds.json" else "index")

    def held_ids(self, channel="production"):
        return {t: sorted(ids) for t, ids in self.read(channel)["held"].items()}

    def test_written_read_back_and_reported_on_both_channels(self):
        got = self.deploy(with_held())
        self.assertEqual([(r["channel"], r["status"], r["seq"]) for r in got], [("staging", "deployed", 1), ("production", "deployed", 1)])
        for channel in dp.CHANNELS:
            self.assertEqual(self.read(channel), {
                "schema": "tamma.flow-holds.v1", "channel": channel, "seq": 1, "commit": f"{1:040d}", "reason": "being rewritten",
                "held": {"brain": {"db": {"until_version": "1.1.0"}, "hold-check": {}, "hotfix": {"until_version": "1.3.0"}},
                         "lite": {"hold-check": {}, "lite-research": {"until_version": "1.1.0"}}}})
            envelope = json.loads((self.dir / "lite" / channel / "holds.json").read_bytes())
            self.assertEqual(envelope["schema"], "tamma.signed-flow-holds.v1")
        self.assertEqual(got[1]["held"], {"brain": ["db", "hold-check", "hotfix"], "lite": ["hold-check", "lite-research"]})
        self.assertNotIn(b"Being rewritten so", b"".join(p.read_bytes() for p in self.dir.rglob("*.json")))

    def test_the_indexes_do_not_change(self):
        self.deploy(TREE)
        plain = {(t, c): self.read(c, "index.json", t) for t in ("lite", "brain") for c in dp.CHANNELS}
        self.deploy(with_held(), seq=2)
        self.assertEqual({(t, c): self.read(c, "index.json", t) for t in ("lite", "brain") for c in dp.CHANNELS}, plain)
        self.assertFalse(list((self.dir / "brain").rglob("holds.json")))

    def test_a_lite_hold_lifts_once_the_lite_store_has_the_rewritten_version(self):
        self.deploy(with_held(), seq=1)
        self.deploy(with_held({**TREE, **LITE_NEW}), seq=2)
        self.assertEqual(self.held_ids()["lite"], ["hold-check"])

    def test_a_lite_hold_stays_where_the_lite_deploy_failed(self):
        class NoProductionIndex(dp.FolderStore):
            def create(self, key, data):
                if key == "production/index.json":
                    raise dp.Failed("down")
                return super().create(key, data)
        self.deploy(with_held(), seq=1, stores={"lite": NoProductionIndex(self.dir / "lite")})
        self.deploy(with_held({**TREE, **LITE_NEW}), seq=2, stores={"lite": NoProductionIndex(self.dir / "lite")})
        self.assertEqual(self.held_ids("staging")["lite"], ["hold-check"])
        self.assertEqual(self.held_ids("production")["lite"], ["hold-check", "lite-research"])

    def test_a_full_hold_stays_while_brain_does_not_read_its_store(self):
        self.deploy(with_held(), seq=1)
        self.deploy(with_held({**TREE, "brain/db/1.1.0.json": brain("db", "1.1.0")}), seq=2, brain_reads=False)
        self.assertEqual(self.held_ids()["brain"], ["db", "hold-check", "hotfix"])

    def test_a_full_hold_lifts_once_brain_reads_and_its_store_has_the_rewritten_version(self):
        self.deploy(with_held(), seq=1)
        self.deploy(with_held({**TREE, "brain/db/1.1.0.json": brain("db", "1.1.0")}), seq=2, brain_reads=True)
        self.assertEqual(self.held_ids()["brain"], ["hold-check", "hotfix"])

    def test_a_brain_deploy_that_partly_fails_keeps_the_hold_where_it_failed(self):
        class NoProduction(dp.FolderStore):
            def create(self, key, data):
                if key.startswith("production/"):
                    raise dp.Failed("down")
                return super().create(key, data)
        self.deploy(with_held(), seq=1)
        tree = with_held({**TREE, "brain/db/1.1.0.json": brain("db", "1.1.0")})
        got = self.deploy(tree, seq=2, brain_reads=True, stores={"brain": NoProduction(self.dir / "brain")})
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        self.assertEqual(self.held_ids("staging")["brain"], ["hold-check", "hotfix"])
        self.assertEqual(self.held_ids("production")["brain"], ["db", "hold-check", "hotfix"])

    def test_a_brain_store_that_cannot_be_read_keeps_every_brain_hold(self):
        class Down(dp.FolderStore):
            def get(self, key):
                raise dp.Failed("store not reachable")
        tree = with_held({**TREE, "brain/db/1.1.0.json": brain("db", "1.1.0")})
        got = self.deploy(tree, brain_reads=True, stores={"brain": Down(self.dir / "brain")})
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        self.assertEqual(self.held_ids("staging")["brain"], ["db", "hold-check", "hotfix"])

    def test_emptying_or_deleting_the_list_publishes_empty_tiers_with_a_higher_seq(self):
        """Readers keep the last copy they verified, so a missing document would lift nothing."""
        for n, tree in enumerate(({**TREE, "held.json": b"{}"}, TREE)):
            self.deploy(with_held(), seq=10 * n + 1)
            got = self.deploy(tree, seq=10 * n + 2)
            self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
            for channel in dp.CHANNELS:
                doc = self.read(channel)
                self.assertEqual((doc["seq"], doc["held"]), (10 * n + 2, {"brain": {}, "lite": {}}))

    def test_seq_moves_with_every_commit_and_skips_freely(self):
        self.deploy(with_held(), seq=5)
        got = self.deploy(with_held(), seq=9)  # 6 to 8 never deployed; nothing changed
        self.assertEqual([(r["status"], r["seq"]) for r in got], [("deployed", 9)] * 2)
        self.assertEqual(self.read()["seq"], 9)

    def test_an_older_commit_cannot_undo_a_newer_decision(self):
        """10 holds db; 11 lifts it but never deploys; 12 holds it again; then 11 is re-run."""
        holds_db, lifted = with_held(), with_held(held_list={"brain": {"hotfix": hold("1.3.0")}})
        self.deploy(holds_db, seq=10)
        self.deploy(holds_db, seq=12)
        got = self.deploy(lifted, seq=11)
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertIn("holds only move forward", got[0]["reason"])
        self.assertEqual((self.read()["seq"], self.held_ids()["brain"]), (12, ["db", "hold-check", "hotfix"]))

    def test_the_report_says_what_each_write_lifts(self):
        self.assertEqual([r["lifted"] for r in self.deploy(with_held(), seq=1)], [{}, {}])
        got = self.deploy(with_held(held_list={"brain": {"hotfix": hold("1.3.0")}, "lite": HELD["lite"]}), seq=2)
        self.assertEqual([r["lifted"] for r in got], [{"brain": ["db", "hold-check"]}] * 2)

    def test_a_re_run_of_the_same_commit_writes_nothing(self):
        self.deploy(with_held(), seq=3)
        before = (self.dir / "lite/production/holds.json").read_bytes()
        got = self.deploy(with_held(), seq=3)
        self.assertEqual([(r["status"], r["seq"]) for r in got], [("unchanged", 3)] * 2)
        self.assertEqual((self.dir / "lite/production/holds.json").read_bytes(), before)

    def test_the_same_seq_with_other_content_is_refused(self):
        self.deploy(with_held(), seq=3)
        got = self.deploy(with_held(held_list={}), seq=3)
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertIn("say something else", got[0]["reason"])
        self.assertIn("db", self.held_ids()["brain"])

    def test_an_oversized_envelope_is_not_written(self):
        payload = len(held.encode(held.payload(held.holding(with_held(), {}, set()), "staging", 1, "0" * 40)))
        old, held.MAX_HOLDS = held.MAX_HOLDS, payload + 10  # the payload fits, its envelope does not
        self.addCleanup(setattr, held, "MAX_HOLDS", old)
        got = self.deploy(with_held())
        self.assertEqual(got[0]["status"], "failed")
        self.assertIn("signed holds document is over", got[0]["reason"])
        self.assertFalse((self.dir / "lite/staging/holds.json").exists())

    def test_the_first_write_racing_another_fails(self):
        class Race(dp.FolderStore):
            def create(self, key, data):
                if key.endswith("holds.json"):
                    super().create(key, b"other")
                return super().create(key, data)
        got = self.deploy(with_held(), stores={"lite": Race(self.dir / "lite")})
        self.assertEqual((got[0]["status"], got[0]["reason"]), ("failed", "the holds document changed in the store while deploying"))

    def test_a_later_write_racing_another_or_another_channels_document_fails(self):
        self.deploy(with_held())
        (self.dir / "lite/production/holds.json").write_bytes((self.dir / "lite/staging/holds.json").read_bytes())
        got = self.deploy(with_held(), seq=2)
        self.assertEqual((got[1]["status"], got[1]["reason"]), ("failed", "the holds document in the store is not one for production"))

        class Race(dp.FolderStore):
            def replace(self, key, data, tag):
                if key.endswith("holds.json"):
                    (self.root / key).write_bytes(b"other")
                return super().replace(key, data, tag)
        got = self.deploy(with_held(), seq=3, stores={"lite": Race(self.dir / "lite")})
        self.assertEqual((got[0]["status"], got[0]["reason"]), ("failed", "the holds document changed in the store while deploying"))

    def test_a_bad_list_writes_no_holds(self):
        got = self.deploy({**TREE, "held.json": b"{"})
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertFalse((self.dir / "lite/staging/holds.json").exists())

    def test_a_full_hold_on_an_id_lite_also_has_writes_no_holds(self):
        both = {**TREE, "brain/issue-to-pr/1.0.0.json": brain("issue-to-pr", "1.0.0"), **only("brain", "issue-to-pr", hold())}
        self.assertEqual(self.deploy(both)[0]["status"], "failed")
        self.assertFalse((self.dir / "lite/staging/holds.json").exists())

    def test_an_index_signature_never_passes_as_a_holds_signature(self):
        self.deploy(with_held())
        index = (self.dir / "lite/production/index.json").read_bytes()
        holds = (self.dir / "lite/production/holds.json").read_bytes()
        for data, kind in ((index, "holds"), (holds, "index")):
            with self.assertRaises(dp.Failed):
                dp.open_index(data, KEYS, kind)
            doc = json.loads(data)
            doc["schema"] = dp.SIGNED[kind]  # the right envelope name does not help: the domain differs
            with self.assertRaises(dp.Failed):
                dp.open_index(json.dumps(doc).encode(), KEYS, kind)

    def test_the_holds_and_the_list_agree(self):
        self.deploy(with_held())
        self.assertEqual({t: set(ids) for t, ids in self.read()["held"].items()}, {t: set(ids) for t, ids in HELD.items()})

    def test_the_report_has_the_holds(self):
        report = self.dir / "report.json"
        code = dp.main(["--report", str(report), "--folder", str(self.dir / "s"), "--keys", str(KEYS)])
        got = json.loads(report.read_text())
        self.assertEqual([h["channel"] for h in got["holds"]], ["staging", "production"])
        self.assertEqual(code, 0 if got["ok"] else 1)


if __name__ == "__main__":
    unittest.main()


# --- Full holds by rule ---------------------------------------------------------------

import copy  # noqa: E402
import features as ft  # noqa: E402

REAL = json.loads((ROOT / ft.REGISTRY).read_text("utf-8"))
PINNED = json.loads((ROOT / "tests/fixtures/held-by-rule.json").read_text("utf-8"))["held"]


def registry(brain_engine="2", gateway="0.4.0", tools=None, git_keys=None, **since):
    r = copy.deepcopy(REAL)
    r["targets"]["brain"]["engine"] = brain_engine
    r["targets"]["lite"]["gateway"] = gateway
    if tools is not None:
        r["targets"]["desktop"]["tools"] = tools
    if git_keys is not None:
        r["targets"]["desktop"]["git_action_keys"] = git_keys
    for f, v in since.items():
        r["features"][f.replace("_", "-")].update(v)
    return json.dumps(r).encode()


def stage(id, kind="work", role="planner", tools=("read",), **more):
    return {"stage_id": id, "title": id, "role": role, "kind": kind, "max_retries": 1, "brief": "Do it.",
            **({"allowed_tools": list(tools)} if kind in ("work", "review_vote") else {}), **more}


def catalog(id, v="1.0.0", stages=(), engine=2, needs=None):
    props = {"tamma:flowVersion": v, "tamma:catalogSpec": {"workflow_id": id, "max_steps": 10, "stages": list(stages)}}
    if needs:
        props[ft.BRAIN_KEY] = needs
    return json.dumps({"definitionId": id, "requires": {"engine": f">={engine}"}, "customProperties": props}).encode()


def coded(id, v="1.0.0"):
    return json.dumps({"definitionId": id, "requires": {"engine": ">=1"}, "customProperties": {"tamma:flowVersion": v}}).encode()


def rule_tree(flows: dict, reg=None, side=None, readings=None, held_list=None):
    tree = {ft.REGISTRY: reg or registry(), **{f"brain/{f}/{v}.json": d for (f, v), d in flows.items()}}
    if side is not None:
        tree[ft.NEEDS] = json.dumps(side).encode()
    if readings is not None:
        tree[held.READINGS] = json.dumps({"versions": readings}).encode()
    if held_list is not None:
        tree[held.FILE] = json.dumps(held_list).encode()
    return tree


CLEAN = stage("look")  # needs nothing the released app or cell lacks


class HeldByRule(unittest.TestCase):
    def parts(self, tree, flow="alpha"):
        return held.rule(tree).get(flow, [])

    def test_a_flow_that_needs_nothing_missing_is_not_held(self):
        self.assertEqual(held.rule(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[CLEAN])})), {})

    def test_tools(self):
        tree = rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[stage("a", tools=["read", "tracker_read"])])})
        self.assertEqual(self.parts(tree), ["tools"])
        self.assertEqual(self.parts({**tree, ft.REGISTRY: registry(tools=REAL["targets"]["desktop"]["tools"] + ["tracker_read"])}), [])
        # A gate or bookkeeping stage has no AI turn to give tools to.
        self.assertEqual(self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[stage("g", kind="gate")])})), [])

    def test_unpassed_outputs_hold_only_a_flow_that_acts_on_production_data_access_money_or_releases(self):
        reads = {"brain/alpha/1.0.0": {"apply": ["inventory"]}}
        acting = [stage("inventory", role="sre"), stage("apply", role="sre", human_approval_action="deploy.production")]
        self.assertEqual(self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=acting)}, readings=reads)), ["unpassed-outputs"])
        quiet = [stage("inventory", role="sre"), stage("apply", role="sre", human_approval_action="doc.write.local")]
        self.assertEqual(self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=quiet)}, readings=reads)), [])
        # The same steps, with the output passed (a planner's plan reaches a reviewer): nothing to hold.
        passed = [stage("inventory", role="planner"), stage("apply", kind="review_vote", role="reviewer", human_approval_action="deploy.production")]
        self.assertEqual(self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=passed)}, readings=reads)), [])
        for key in ("db.write.production", "env.userdata.read", "secret.rotate", "access.change", "git.release.publish",
                    "pkg.publish.private", "infra.destroy", "billing.charge"):
            self.assertTrue(held.ACTS_ON.search(key), key)
        for key in ("db.migrate.local", "fs.read", "tracker.read", "doc.write.local"):
            self.assertFalse(held.ACTS_ON.search(key), key)

    def test_engine_from_the_cells_pinned_engine(self):
        tree = rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[CLEAN], engine=3)})
        self.assertEqual(self.parts(tree), ["engine"])
        self.assertEqual(self.parts({**tree, ft.REGISTRY: registry(brain_engine="3")}), [])

    def test_engine_features_the_pinned_desktop_or_gateway_lacks(self):
        cases = [
            ([stage("t", kind="bookkeeping", action_key="tracker.issue.create")], "tracker-action"),
            ([stage("s", role="architect", skill="design-principles")], "step-skill"),
            ([stage("a"), stage("b", reads_stages=["a"])], "step-outputs"),
            ([{**CLEAN, "on_fail": {"goto": "look"}}], "on-fail-route"),
        ]
        for stages, part in cases:
            with self.subTest(part=part):
                self.assertIn(part, self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=stages)})))
        # Declared and not used shows too.
        self.assertEqual(self.parts(rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[CLEAN], needs=["plan-approval"])})),
                         ["plan-approval"])

    def test_step_skill_lifts_once_the_pinned_gateway_relays_it(self):
        tree = rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[stage("s", role="architect", skill="design-principles")])})
        self.assertEqual(self.parts(tree), ["step-skill"])
        self.assertEqual(self.parts({**tree, ft.REGISTRY: registry(step_skill={"gateway": "0.5.0"})}), ["step-skill"])
        self.assertEqual(self.parts({**tree, ft.REGISTRY: registry(gateway="0.5.0", step_skill={"gateway": "0.5.0"})}), [])

    def test_coded_flows_say_what_their_cell_code_sends_in_the_side_list(self):
        flows = {("git-commit-push", "1.0.0"): coded("git-commit-push"), ("other", "1.0.0"): coded("other")}
        side = {"brain/git-commit-push@1.0.0": ["git-action-keys"], "brain/other@1.0.0": ["file-issue"]}
        self.assertEqual(held.rule(rule_tree(flows, side=side)), {"git-commit-push": ["git-action-keys"], "other": ["file-issue"]})
        self.assertEqual(held.rule(rule_tree(flows)), {})
        lifted = registry(git_action_keys={"desktop": "0.1.68"}, file_issue={"gateway": "0.4.0"})
        self.assertEqual(held.rule(rule_tree(flows, side=side, reg=lifted)), {})

    def test_the_rule_reads_the_active_version(self):
        flows = {("alpha", "1.0.0"): catalog("alpha", stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")]),
                 ("alpha", "1.1.0"): catalog("alpha", "1.1.0", stages=[CLEAN])}
        self.assertEqual(held.rule(rule_tree(flows)), {})

    def test_exceptions_not_held(self):
        side = {f"brain/{f}@1.0.0": ["file-issue"] for f in held.NOT_HELD}
        tree = rule_tree({(f, "1.0.0"): coded(f) for f in held.NOT_HELD}, side=side)
        self.assertEqual(sorted(held.rule(tree)), sorted(held.NOT_HELD))
        self.assertEqual(held.computed(tree), {})
        self.assertEqual(held.NOT_HELD.keys(), {"desktop-coding", "desktop-issue-cycle", "desktop-debug"})

    def test_a_child_only_flow_is_never_held_nor_listed(self):
        tree = rule_tree({("desktop-subtask", "1.0.0"): coded("desktop-subtask")}, side={"brain/desktop-subtask@1.0.0": ["git-action-keys"]})
        self.assertEqual(held.computed(tree), {})
        self.assertEqual([e for e in held.entries(tree)], [])
        by_hand = {**tree, held.FILE: json.dumps({"brain": {"desktop-subtask": hold()}}).encode()}
        self.assertIn("only another flow starts it", " ".join(held.problems(by_hand)))

    def test_a_flow_in_use_the_rule_would_hold_fails_until_a_person_decides(self):
        self.assertEqual(held.IN_USE, ("desktop-requirements", "desktop-triage"))
        for flow in held.IN_USE:
            with self.subTest(flow=flow):
                tree = rule_tree({(flow, "1.0.0"): coded(flow)}, side={f"brain/{flow}@1.0.0": ["git-action-keys"]})
                self.assertEqual(held.computed(tree), {})  # never a silent hold
                found = held.problems(tree)
                self.assertEqual(len(found), 1)
                self.assertIn(f"brain {flow}: live and in use, but the rule would hold it (git-action-keys)", found[0])
                decided = {**tree, held.FILE: json.dumps({"brain": {flow: hold()}}).encode()}
                self.assertEqual(held.problems(decided), [])
                self.assertEqual([(t, f) for t, f, _ in held.entries(decided)], [("brain", flow)])

    def test_the_released_desktop_and_triage_are_not_held_today(self):
        tree = work_tree(ROOT)
        self.assertEqual(held.in_use_problems(tree), [])
        self.assertTrue(set(held.IN_USE).isdisjoint(held.rule(tree)))

    def test_a_hand_entry_wins_for_its_reason_and_until_version(self):
        flows = {("alpha", "1.0.0"): catalog("alpha", stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")]),
                 ("beta", "1.0.0"): catalog("beta", stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")])}
        tree = rule_tree(flows, held_list={"brain": {"alpha": hold("1.1.0")}})
        got = {f: e for t, f, e in held.entries(tree)}
        self.assertEqual(got["alpha"], hold("1.1.0"))
        self.assertEqual(got["beta"], {"reason": held.COMPUTED.format(parts="tracker-action"), "rule": ["tracker-action"]})
        self.assertEqual(held.holding(tree, {}, set()), {"brain": {"alpha": {"until_version": "1.1.0"}, "beta": {}}, "lite": {}})

    def test_moving_a_pin_lifts_exactly_the_holds_it_makes_ready_and_says_so(self):
        flows = {("engine-only", "1.0.0"): catalog("engine-only", stages=[CLEAN], engine=3),
                 ("engine-and-bookkeeping", "1.0.0"): catalog("engine-and-bookkeeping", engine=3,
                                                              stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")]),
                 ("tools-only", "1.0.0"): catalog("tools-only", stages=[stage("a", tools=["tracker_read"])]),
                 ("clean", "1.0.0"): catalog("clean", stages=[CLEAN])}
        base = rule_tree(flows)
        self.assertEqual(sorted(held.computed(base)), ["engine-and-bookkeeping", "engine-only", "tools-only"])
        head = {**base, ft.REGISTRY: registry(brain_engine="3")}
        self.assertEqual(sorted(held.computed(head)), ["engine-and-bookkeeping", "tools-only"])
        self.assertEqual(held.lifts(base, head), [f"{held.FILE}: brain engine-only lifts: the rule no longer holds it (it held it for "
                                                  "engine). Brain's servers don't read the store: confirm they run what this change "
                                                  "says before it deploys"])
        # The cell moving back down holds every catalog flow above it, and lifts nothing.
        self.assertEqual(held.lifts(base, {**base, ft.REGISTRY: registry(brain_engine="1")}), [])
        self.assertEqual(len(held.computed({**base, ft.REGISTRY: registry(brain_engine="1")})), 4)
        wider = {**base, ft.REGISTRY: registry(tools=REAL["targets"]["desktop"]["tools"] + ["tracker_read"])}
        self.assertEqual([n.split(":")[1].strip().split()[1] for n in held.lifts(base, wider)], ["tools-only"])
        # A hold a hand entry keeps does not lift.
        kept = {**head, held.FILE: json.dumps({"brain": {"engine-only": hold()}}).encode()}
        self.assertEqual(held.lifts(base, kept), [])

    def test_a_new_version_that_drops_the_need_lifts_and_says_so(self):
        base = rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")])})
        head = {**base, "brain/alpha/1.1.0.json": catalog("alpha", "1.1.0", stages=[CLEAN])}
        self.assertEqual(len(held.lifts(base, head)), 1)

    def test_the_computed_set_on_this_tree(self):
        tree = work_tree(ROOT)
        self.assertEqual(held.computed(tree), PINNED)
        self.assertEqual(held.problems(tree), [])
        hand = set(held.read(tree)["brain"]) - set(held.CHECK_IDS)
        self.assertTrue(hand <= set(PINNED), sorted(hand - set(PINNED)))  # every hand hold also matches the rule today
        self.assertTrue({"git-commit-push", "repo-hygiene"} <= set(PINNED))
        self.assertTrue(set(held.NOT_HELD).isdisjoint(PINNED) and set(held.CHILD_ONLY).isdisjoint(PINNED))
        self.assertTrue(set(held.IN_USE).isdisjoint(PINNED))
        # The document stays within the gateway's limits.
        got = held.holding(tree, {}, held.reads_store(tree))
        self.assertLessEqual(len(got["brain"]), held.MAX_PER_TIER)
        self.assertEqual(held.payload_problems(held.payload(got, "production", 1, "a" * 40)), [])
        self.assertTrue(all(e == {} for f, e in got["brain"].items() if f in PINNED and f not in hand))

    def test_the_check_prints_what_a_change_lifts(self):
        base = rule_tree({("alpha", "1.0.0"): catalog("alpha", stages=[stage("t", kind="bookkeeping", action_key="tracker.issue.create")])})
        head = {**base, ft.REGISTRY: registry(tracker_action={"desktop": "0.1.68", "gateway": "0.4.0"})}
        self.assertEqual(held.computed(head), {})
        self.assertIn("alpha lifts", held.lifts(base, head)[0])

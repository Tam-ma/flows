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

    def test_production_holds_wait_for_every_targets_staging(self):
        got = dp.deploy_holds(with_held(), layout(False), self.stores, [], 1, f"{1:040d}", KEYS,
                              production_stop="staging failed for brain")
        self.assertEqual([(r["channel"], r["status"]) for r in got], [("staging", "deployed"), ("production", "skipped")])
        self.assertIn("staging failed for brain", got[1]["reason"])
        self.assertFalse((self.dir / "lite/production/holds.json").exists())

    def test_a_retried_write_that_had_gone_through_is_done(self):
        class Retried(dp.FolderStore):
            def create(self, key, data):
                super().create(key, data)
                return False  # the first try landed; the retry met its own object
        got = self.deploy(with_held(), stores={"lite": Retried(self.dir / "lite")})
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])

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

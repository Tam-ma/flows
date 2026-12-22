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
import enabled  # noqa: E402
from layout import work_tree  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"

# The first flags: Full flows that need what the released app or cell lacks, and Lite playbooks Desktop runs
# standalone that edit, run commands or need an earlier step's output. enabled.json moves on from here.
INITIAL = json.loads((ROOT / "tests/fixtures/enabled-initial.json").read_text("utf-8"))["enabled"]


def brain(id, v="1.0.0"):
    return json.dumps({"definitionId": id, "customProperties": {"tamma:flowVersion": v}}).encode()


def pack(v, workflows, gateway=None):
    needs = {"requires": {"engine": ">=1", "gateway": f">={gateway}"}} if gateway else {}
    return json.dumps({"pack_id": "reference", "version": v,
                       "workflows": [{"workflow_id": w, "version": v, **needs} for w in workflows]}).encode()


def shared(id="a.b", v="1.0.0"):
    return json.dumps({"id": id, "version": v, "requires": {"engine": ">=1"}, "stages": [{"stage_id": "s"}]}).encode()


TREE = {"brain/db/1.0.0.json": brain("db"), "brain/plan/1.0.0.json": brain("plan"),
        "lite/reference/1.0.0.json": pack("1.0.0", ["old-one", "lite-coding"]),
        "lite/reference/1.1.0.json": pack("1.1.0", ["lite-coding", "issue-to-pr"]),
        "shared/a.b/1.0.0.json": shared()}


def flags(doc):
    return {**TREE, enabled.FILE: json.dumps(doc).encode()}


class Flags(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def index(self, tree, target, channel="production"):
        results = dp.deploy_target(target, enabled.TARGETS[target], tree, dp.FolderStore(self.dir / target), 1, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in results], ["deployed", "deployed"], results)
        return dp.open_index((self.dir / target / channel / "index.json").read_bytes(), KEYS)["flows"], results

    def test_the_flag_lands_in_the_signed_index_entry_for_both_tiers(self):
        tree = flags({"brain": {"db": False}, "lite": {"lite-coding": False}, "desktop": {"a.b": False}})
        got, results = self.index(tree, "brain")
        self.assertEqual({f: e["enabled"] for f, e in got.items()}, {"db": False, "plan": True})
        self.assertEqual(got["db"]["active"], "1.0.0")
        self.assertEqual(results[1]["disabled"], ["db"])
        got, results = self.index(tree, "lite")
        # Per workflow of the active pack version, one level down; never on the pack entry.
        self.assertEqual(got["reference"]["workflows"], {"lite-coding": {"enabled": False}, "issue-to-pr": {"enabled": True}})
        self.assertNotIn("enabled", got["reference"])
        self.assertEqual(results[1]["disabled"], ["lite-coding"])
        got, _ = self.index(tree, "desktop")
        self.assertIs(got["a.b"]["enabled"], False)

    def test_a_missing_flag_is_true(self):
        for tree in (TREE, flags({}), flags({"brain": {}}), flags({"brain": {"plan": False}})):
            got, _ = self.index(tree, "brain")
            self.assertIs(got["db"]["enabled"], True)
            got, _ = self.index(tree, "lite")
            self.assertEqual(got["reference"]["workflows"], {"lite-coding": {"enabled": True}, "issue-to-pr": {"enabled": True}})
            for d in (self.dir / "brain", self.dir / "lite"):
                for f in d.rglob("index.json"):
                    f.unlink()

    def test_a_flag_is_a_boolean(self):
        for bad in ("false", 0, None, {"enabled": False}):
            with self.subTest(bad=bad):
                tree = flags({"lite": {"lite-coding": bad}})
                self.assertIn("a flag is true or false", enabled.problems(tree)[0])
                results = dp.deploy_target("lite", ("lite",), tree, dp.FolderStore(self.dir / "lite"), 1, "c" * 40, KEYS)
                self.assertEqual(results[0]["status"], "failed")
        # What the readers take, at both levels: a non-boolean anywhere makes Lite refuse the whole index.
        self.assertEqual(enabled.entry_problems("brain", {"db": {"enabled": "no"}}), ["db: enabled is true or false"])
        self.assertTrue(enabled.entry_problems("lite", {"reference": {"workflows": {"lite-coding": {"enabled": 1}}}}))
        self.assertEqual(enabled.entry_problems("lite", {"reference": {"enabled": False, "workflows": {}}}),
                         ["reference: a Lite pack entry has no enabled; its workflows have"])

    def test_an_id_no_one_starts_fails(self):
        cases = [({"lite": {"old-one": False}}, "lite old-one: no workflow in the newest or active Lite pack"),  # only in an older pack
                 ({"lite": {"reference": False}}, "lite reference: no workflow"),  # a pack id is not a workflow id
                 ({"brain": {"lite-coding": False}}, "brain lite-coding: no brain flow"),
                 ({"desktop": {"db": False}}, "desktop db: no desktop flow"),
                 ({"shared": {"a.b": False}}, "an object with the targets"),
                 ([], "an object with the targets")]
        for doc, text in cases:
            with self.subTest(doc=doc):
                self.assertIn(text, " ".join(enabled.problems(flags(doc))))
        self.assertIn("not valid JSON", enabled.problems({**TREE, enabled.FILE: b'{"brain": {"db": false, "db": true}}'})[0])
        self.assertEqual(enabled.problems(flags({"brain": {"db": True}, "lite": {"issue-to-pr": False}})), [])

    def test_a_flow_branch_cannot_flip_a_flag(self):
        base = flags({"brain": {"db": False}})
        head = flags({"brain": {"db": True}})
        self.assertEqual(cr.beyond_a_publish("flow/db-1.1.0", base, head, {}),
                         [f"{enabled.FILE}: a flow/* branch changes only flow versions, their sub-flow sources and pins, their expected results "
                          "and own cases, and engine-needs.json, as plain files"])
        self.assertEqual(cr.beyond_a_publish("t3/open-db", base, head, {}), [])

    def test_a_change_to_the_flags_runs_the_lite_store_check(self):
        self.assertIn("lite", cr.changed_tiers(TREE, flags({"lite": {"lite-coding": False}}), ("brain", "lite")))

    def test_the_initial_snapshot(self):
        """The first flags, on their own: a later pull request that opens a flow changes enabled.json, not this."""
        doc = INITIAL
        self.assertEqual(sorted(doc), ["brain", "lite"])
        self.assertTrue(all(v is False for ids in doc.values() for v in ids.values()))
        self.assertEqual((len(doc["brain"]), len(doc["lite"])), (115, 37))
        real = enabled.startable(work_tree(ROOT))
        self.assertTrue(set(doc["brain"]) <= real["brain"] and set(doc["lite"]) <= real["lite"])
        live = {"desktop-requirements", "desktop-triage", "desktop-coding", "desktop-issue-cycle", "desktop-debug", "desktop-subtask"}
        self.assertTrue(live.isdisjoint(doc["brain"]))
        self.assertTrue({"issue-to-pr", "bugfix-fast", "lite-triage"}.isdisjoint(doc["lite"]))
        self.assertIn("lite-coding", doc["lite"])  # the live check uses it

    def test_this_repositorys_flags_keep_the_rules(self):
        self.assertEqual(enabled.problems(work_tree(ROOT)), [])

    def test_opening_a_flow_passes_and_runs_its_tiers_checks(self):
        base = flags({"brain": {"db": False}, "lite": {"lite-coding": False}, "desktop": {"a.b": False}})
        for section, flow, tier in (("brain", "db", "brain"), ("lite", "lite-coding", "lite"), ("desktop", "a.b", "shared")):
            with self.subTest(section=section):
                opened = json.loads(base[enabled.FILE])
                opened[section][flow] = True
                head = {**base, enabled.FILE: json.dumps(opened).encode()}
                self.assertEqual(enabled.problems(head), [])
                self.assertEqual(enabled.transitions(base, head), {section: {flow: True}})
                self.assertIn(tier, cr.changed_tiers(base, head, ("brain", "lite", "shared", "local")))
                self.assertIsNone(cr.brain_versions(base, head))  # every Brain version: the flags are the checker's
                removed = json.loads(base[enabled.FILE])
                del removed[section][flow]  # a missing flag is true: the same opening
                self.assertEqual(enabled.transitions(base, {**base, enabled.FILE: json.dumps(removed).encode()}), {section: {flow: True}})
        # Closing one is a transition too; rewriting the same flags is none.
        self.assertEqual(enabled.transitions(TREE, base), {"brain": {"db": False}, "lite": {"lite-coding": False}, "desktop": {"a.b": False}})
        self.assertEqual(enabled.transitions(base, flags({"desktop": {"a.b": False}, "lite": {"lite-coding": False}, "brain": {"db": False, "plan": True}})), {})
        self.assertNotIn("brain", cr.changed_tiers(base, flags({"brain": {"db": False}, "lite": {"lite-coding": False},
                                                                  "desktop": {"a.b": False}, }) | {"x.md": b""}, ("brain", "lite")))

    def test_a_held_back_pack_keeps_the_flags_of_the_active_one(self):
        """2.1.0 drops lite-coding but needs a newer gateway, so 2.0.0 stays active: lite-coding's false flag stays
        valid, and the index keeps it false."""
        tree = {**TREE, "engine-features.json": (ROOT / "engine-features.json").read_bytes(),
                "lite/reference/2.0.0.json": pack("2.0.0", ["lite-coding", "issue-to-pr"]),
                "lite/reference/2.1.0.json": pack("2.1.0", ["issue-to-pr"], gateway="99.0.0")}
        del tree["lite/reference/1.0.0.json"], tree["lite/reference/1.1.0.json"]
        tree = {**tree, enabled.FILE: json.dumps({"lite": {"lite-coding": False}}).encode()}
        self.assertEqual(enabled.active_packs(tree), {"reference": "lite/reference/2.0.0.json"})
        self.assertEqual(enabled.problems(tree), [])
        got, _ = self.index(tree, "lite")
        self.assertEqual(got["reference"]["active"], "2.0.0")
        self.assertEqual(got["reference"]["workflows"], {"lite-coding": {"enabled": False}, "issue-to-pr": {"enabled": True}})
        # Once 2.1.0 can be active, the flag names a workflow no pack starts, and the check says so.
        runnable = {**tree, "lite/reference/2.1.0.json": pack("2.1.0", ["issue-to-pr"])}
        self.assertIn("lite lite-coding: no workflow", " ".join(enabled.problems(runnable)))

    def test_the_lite_index_names_exactly_the_active_versions_workflows(self):
        packs = {"reference": pack("1.1.0", ["lite-coding", "issue-to-pr"])}
        good = {"lite-coding": {"enabled": False}, "issue-to-pr": {"enabled": True}}
        self.assertEqual(enabled.entry_problems("lite", {"reference": {"workflows": good}}, packs), [])
        cases = {"missing map": {}, "empty map": {"workflows": {}},
                 "one left out": {"workflows": {"issue-to-pr": {"enabled": True}}},
                 "an extra one": {"workflows": {**good, "old-one": {"enabled": True}}},
                 "wrong type": {"workflows": {**good, "lite-coding": {"enabled": "false"}}},
                 "extra key": {"workflows": {**good, "lite-coding": {"enabled": False, "why": "x"}}},
                 "not an object": {"workflows": {**good, "lite-coding": False}}}
        for name, entry in cases.items():
            with self.subTest(name=name):
                self.assertTrue(enabled.entry_problems("lite", {"reference": entry}, packs))

    def test_holds_json_is_never_replaced_by_one_no_reader_trusts(self):
        store = dp.FolderStore(self.dir / "lite")
        tree = flags({"brain": {"db": False}})
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {"lite": store}, 5, "c" * 40, KEYS)], ["deployed"] * 2)
        good = (self.dir / "lite/production/holds.json").read_bytes()
        other = self.dir / "other-keys.json"  # a key the readers don't trust
        other.write_text(json.dumps({"keys": []}))
        got = dp.deploy_holds(flags({}), {"lite": store}, 6, "d" * 40, other)
        self.assertEqual([r["status"] for r in got], ["failed", "skipped"])
        self.assertEqual((self.dir / "lite/production/holds.json").read_bytes(), good)

        class Lossy(dp.FolderStore):  # takes the write, but keeps other bytes
            def create(self, key, data):
                return super().create(key, data[:-2] + b"\n\n")
        got = dp.deploy_holds(tree, {"lite": Lossy(self.dir / "lossy")}, 5, "c" * 40, KEYS)
        self.assertEqual(got[0]["status"], "failed")
        self.assertIn("read back", got[0]["reason"])

    def test_holds_json_is_still_published_from_the_flags_until_tamma_brains_reader_goes(self):
        store = dp.FolderStore(self.dir / "lite")
        tree = flags({"brain": {"db": False}, "lite": {"lite-coding": False, "issue-to-pr": True}})
        got = dp.deploy_holds(tree, {"lite": store}, 5, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        doc = dp.open_index((self.dir / "lite/production/holds.json").read_bytes(), KEYS, "holds")
        self.assertEqual(doc, {"schema": "tamma.flow-holds.v1", "channel": "production", "seq": 5, "commit": "c" * 40,
                               "reason": "being rewritten", "held": {"brain": {"db": {}}, "lite": {"lite-coding": {}}}})
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {"lite": store}, 5, "c" * 40, KEYS)], ["unchanged"] * 2)
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {"lite": store}, 4, "b" * 40, KEYS)], ["failed", "skipped"])
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {}, 6, "c" * 40, KEYS)], ["failed"] * 2)


    def test_production_holds_wait_for_every_targets_staging(self):
        store = dp.FolderStore(self.dir / "lite")
        got = dp.deploy_holds(flags({"brain": {"db": False}}), {"lite": store}, 5, "c" * 40, KEYS,
                              production_stop="staging failed for brain")
        self.assertEqual([(r["status"], r["reason"]) for r in got], [("deployed", None), ("skipped", "staging failed for brain")])
        self.assertFalse((self.dir / "lite/production/holds.json").exists())

    def test_a_retried_holds_write_that_had_gone_through_is_done(self):
        class Retried(dp.FolderStore):
            def create(self, key, data):
                super().create(key, data)
                return False  # the first try landed; the retry met its own object
        got = dp.deploy_holds(flags({"brain": {"db": False}}), {"lite": Retried(self.dir / "lite")}, 5, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed"] * 2)


if __name__ == "__main__":
    unittest.main()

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
from layout import commit_tree, work_tree  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"
REASON = "Being rewritten so it checks what it changes."


def brain(id, v):
    return json.dumps({"definitionId": id, "customProperties": {"tamma:flowVersion": v}, "note": "secret-definition"}).encode()


def pack(v, workflows):
    return json.dumps({"pack_id": "reference", "version": v, "note": "secret-definition",
                       "workflows": [{"workflow_id": w, "version": wv, "requires": {"engine": ">=3"}} for w, wv in workflows]}).encode()


def entries(**e):
    return json.dumps({k.replace("_", "-"): v for k, v in e.items()}).encode()


def hold(tier, until, reason=REASON):
    return {"tier": tier, "reason": reason, "until_version": until}


TREE = {"brain/db/1.0.0.json": brain("db", "1.0.0"),
        "brain/hotfix/1.2.0.json": brain("hotfix", "1.2.0"),
        "lite/reference/1.0.0.json": pack("1.0.0", [("lite-research", "1.0.0"), ("old-one", "1.0.0")]),
        "lite/reference/1.1.0.json": pack("1.1.0", [("lite-research", "1.0.0"), ("issue-to-pr", "1.1.1")])}
HELD = {"db": hold("brain", "1.1.0"), "hotfix": hold("brain", "1.3.0"), "lite-research": hold("lite", "999.0.0")}


def with_held(tree=TREE, **e):
    return {**tree, "held.json": json.dumps(e or HELD).encode()}


class HeldList(unittest.TestCase):
    def test_the_repository_list_is_valid_and_holds_what_it_should(self):
        head = work_tree(ROOT)
        self.assertEqual(held.problems(head, commit_tree(ROOT, "HEAD")), [])
        got = held.holding(head)
        self.assertEqual(len(got["brain"]), 19)
        self.assertEqual(got["lite"], {"lite-research": {"until_version": "999.0.0"}})
        self.assertNotIn("issue-to-pr", got["lite"])
        self.assertNotIn("bugfix-fast", got["lite"])

    def test_active_versions(self):
        self.assertEqual(held.active_versions(TREE), {("brain", "db"): "1.0.0", ("brain", "hotfix"): "1.2.0",
                                                      ("lite", "lite-research"): "1.0.0", ("lite", "issue-to-pr"): "1.1.1"})

    def test_clearing(self):
        self.assertFalse(held.cleared("1.1.0", "1.0.9"))
        self.assertTrue(held.cleared("1.1.0", "1.1.0"))
        self.assertTrue(held.cleared("1.1.0", "1.10.0"))
        tree = with_held({**TREE, "brain/db/1.1.0.json": brain("db", "1.1.0")})
        self.assertEqual(held.problems(tree, with_held()), [])
        self.assertEqual(sorted(held.holding(tree)["brain"]), ["hotfix"])
        stale = held.stale(tree)
        self.assertEqual(len(stale), 1)
        self.assertIn("db is stale and can be deleted", stale[0])
        self.assertEqual(held.stale(with_held()), [])

    def test_what_fails(self):
        cases = {
            "no Full flow has this id": {"nope": hold("brain", "1.0.0")},
            "no workflow in the newest Lite pack": {"old-one": hold("lite", "2.0.0")},
            "no Full flow has this id ": {"lite-research": hold("brain", "2.0.0")},
            "reason is empty": {"db": hold("brain", "1.1.0", " ")},
            "at most 200": {"db": hold("brain", "1.1.0", "x" * 201)},
            "one line": {"db": hold("brain", "1.1.0", "a\nb")},
            "tier is brain or lite": {"db": hold("full", "1.1.0")},
            "until_version is major.minor.patch": {"db": hold("brain", "1.1")},
            "exactly tier, reason and until_version": {"db": {"tier": "brain", "until_version": "1.1.0"}},
            "not above the active 1.2.0": {"hotfix": hold("brain", "1.1.0")},
            "not above the active 1.2.0 ": {"hotfix": hold("brain", "1.2.0")},
        }
        for want, e in cases.items():
            got = held.problems({**TREE, "held.json": json.dumps(e).encode()}, TREE)
            self.assertTrue(any(want.strip() in p for p in got), (want, got))
        self.assertIn("not valid JSON", held.problems({**TREE, "held.json": b'{"db": {}, "db": {}}'})[0])
        both = {**TREE, "brain/issue-to-pr/1.0.0.json": brain("issue-to-pr", "1.0.0")}
        self.assertIn("gateway would hold both", held.problems({**both, "held.json": json.dumps({"issue-to-pr": hold("brain", "1.1.0")}).encode()})[0])
        with self.assertRaises(held.Invalid):
            held.holding({**TREE, "held.json": json.dumps({"nope": hold("brain", "1.0.0")}).encode()})

    def test_an_entry_already_on_main_may_fall_behind_without_failing(self):
        """Below the active version fails only on entry; after that it is stale."""
        tree = with_held({**TREE, "brain/hotfix/1.4.0.json": brain("hotfix", "1.4.0")})
        self.assertEqual(held.problems(tree, with_held()), [])
        self.assertIn("hotfix is stale", held.stale(tree)[0])
        self.assertTrue(held.problems(tree, TREE))  # a new entry like it fails

    def test_no_list_holds_nothing(self):
        self.assertEqual((held.problems(TREE, TREE), held.stale(TREE)), ([], []))
        self.assertEqual(held.holding(TREE), {"brain": {}, "lite": {}})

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
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def deploy(self, tree, seq=1, target="lite", sources=("lite",), store=None):
        got = dp.deploy_target(target, sources, tree, store or dp.FolderStore(self.dir / target), seq, "c" * 40, KEYS)
        self.assertNotIn("secret-definition", json.dumps(got))
        self.assertNotIn("Being rewritten so", json.dumps(got))
        return got

    def read(self, name, channel="production", target="lite"):
        f = self.dir / target / channel / name
        return dp.open_index(f.read_bytes(), KEYS, "holds" if name == "holds.json" else "index")

    def test_written_read_back_and_reported_on_both_channels(self):
        got = self.deploy(with_held())
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        for r in got:
            doc = self.read("holds.json", r["channel"])
            self.assertEqual(doc, {"schema": "tamma.flow-holds.v1", "channel": r["channel"], "seq": 1, "commit": "c" * 40,
                                   "reason": "being rewritten", "held": {"brain": {"db": {"until_version": "1.1.0"},
                                                                                   "hotfix": {"until_version": "1.3.0"}},
                                                                         "lite": {"lite-research": {"until_version": "999.0.0"}}}})
            self.assertEqual(r["holds"], {"status": "deployed", "seq": 1, "held": {"brain": ["db", "hotfix"], "lite": ["lite-research"]}})
            envelope = json.loads((self.dir / "lite" / r["channel"] / "holds.json").read_bytes())
            self.assertEqual(envelope["schema"], "tamma.signed-flow-holds.v1")
        self.assertNotIn(b"Being rewritten so", b"".join(p.read_bytes() for p in self.dir.rglob("*.json")))

    def test_the_index_does_not_change(self):
        self.deploy(TREE, target="lite")
        plain = {c: self.read("index.json", c) for c in dp.CHANNELS}
        got = self.deploy(with_held(), seq=2)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])  # the holds changed
        self.assertEqual({c: self.read("index.json", c) for c in dp.CHANNELS}, plain)
        got = self.deploy(with_held(), target="brain", sources=("brain",))  # only the Lite store has holds
        self.assertEqual(([r["status"] for r in got], got[1]["holds"]), (["deployed", "deployed"], None))
        self.assertFalse(list((self.dir / "brain").rglob("holds.json")))
        self.assertEqual(set(self.read("index.json", target="brain")), {"schema", "target", "channel", "seq", "commit", "flows"})

    def test_with_no_list_every_tier_is_empty(self):
        self.deploy(TREE)
        self.assertEqual(self.read("holds.json")["held"], {"brain": {}, "lite": {}})

    def test_a_cleared_hold_leaves_the_document_and_seq_moves_on(self):
        self.deploy(with_held(), seq=3)
        got = self.deploy(with_held({**TREE, "brain/db/1.1.0.json": b"{}"}), seq=4, target="lite")  # no Lite change
        self.assertEqual([r["holds"]["status"] for r in got], ["deployed", "deployed"])
        doc = self.read("holds.json")
        self.assertEqual((doc["seq"], sorted(doc["held"]["brain"])), (4, ["hotfix"]))
        self.assertEqual(self.read("index.json")["seq"], 3)  # the index did not change

    def test_nothing_new_writes_nothing(self):
        self.deploy(with_held())
        before = (self.dir / "lite/production/holds.json").read_bytes()
        got = self.deploy(with_held(), seq=9)
        self.assertEqual([(r["status"], r["holds"]["status"], r["holds"]["seq"]) for r in got], [("unchanged", "unchanged", 1)] * 2)
        self.assertEqual((self.dir / "lite/production/holds.json").read_bytes(), before)

    def test_an_older_commit_cannot_take_a_hold_back(self):
        self.deploy(with_held(), seq=5)
        got = self.deploy(TREE, seq=4)
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertIn("holds only move forward", got[0]["reason"])
        self.assertEqual(self.read("holds.json")["seq"], 5)

    def test_a_bad_list_deploys_nothing_for_lite(self):
        got = self.deploy({**TREE, "held.json": b"{"})
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertFalse((self.dir / "lite/staging/index.json").exists())

    def test_a_holds_document_for_the_other_channel_or_changed_meanwhile_fails(self):
        self.deploy(with_held())
        (self.dir / "lite/production/holds.json").write_bytes((self.dir / "lite/staging/holds.json").read_bytes())
        self.assertEqual(self.deploy(TREE, seq=2)[1]["status"], "failed")

        class Race(dp.FolderStore):
            def replace(self, key, data, tag):
                if key.endswith("holds.json"):
                    (self.root / key).write_bytes(b"other")
                return super().replace(key, data, tag)
        self.assertEqual(self.deploy(with_held(), seq=3, store=Race(self.dir / "lite"))[0]["status"], "failed")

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
        self.assertEqual(self.read("holds.json")["held"], held.holding(with_held()))
        self.assertEqual({t: set(ids) for t, ids in self.read("holds.json")["held"].items()},
                         {t: {i for i, e in HELD.items() if e["tier"] == t} for t in held.TIERS})


if __name__ == "__main__":
    unittest.main()

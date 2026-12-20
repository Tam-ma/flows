import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import deploy as dp  # noqa: E402

# A throwaway key for tests and examples/store. It signs nothing real.
TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"
OTHER_KEY = "example-only:" + "B" * 42 + "E"


def flow(id, v, engine=1, note=""):
    return json.dumps({"id": id, "version": v, "requires": {"engine": f">={engine}"}, "note": "secret-definition" + note}).encode()


BASE = {"shared/repo.find/1.0.0.json": flow("repo.find", "1.0.0"),
        "shared/repo.find/1.10.0.json": flow("repo.find", "1.10.0", 2),
        "shared/repo.find/1.9.0.json": flow("repo.find", "1.9.0"),
        "local/chat/1.0.0.json": flow("chat", "1.0.0"),
        "brain/other/1.0.0.json": b"{}"}


class Deploy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.store = dp.FolderStore(self.dir)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def deploy(self, tree=BASE, seq=1, store=None):
        got = dp.deploy_target("desktop", ("shared", "local"), tree, store or self.store, seq, "c" * 40, KEYS)
        self.assertNotIn("secret-definition", json.dumps(got))
        return got

    def index(self, channel="production"):
        return dp.open_index((self.dir / channel / "index.json").read_bytes(), KEYS)

    def test_first_deploy(self):
        got = self.deploy()
        self.assertEqual([(r["channel"], r["status"]) for r in got], [("staging", "deployed"), ("production", "deployed")])
        self.assertEqual(got[1]["active"], {"repo.find": "1.10.0", "chat": "1.0.0"})
        self.assertEqual(got[1]["written"], ["chat@1.0.0", "repo.find@1.0.0", "repo.find@1.9.0", "repo.find@1.10.0"])
        for channel in ("staging", "production"):
            i = self.index(channel)
            self.assertEqual((i["schema"], i["target"], i["channel"], i["seq"]), ("tamma.flow-index.v1", "desktop", channel, 1))
            self.assertNotIn("other", i["flows"])
            v = i["flows"]["repo.find"]["versions"]["1.10.0"]
            self.assertEqual(v["requires"], {"engine": ">=2"})
            data = (self.dir / channel / v["path"]).read_bytes()
            self.assertEqual((dp.sha256(data), len(data)), (v["sha256"], v["size"]))

    def test_definitions_first_index_last(self):
        order = []
        real = self.store.create

        class Log(dp.FolderStore):
            def create(self, key, data):
                order.append(key)
                return real(key, data)
        self.deploy(store=Log(self.dir))
        for channel in ("staging", "production"):
            keys = [k for k in order if k.startswith(channel)]
            self.assertEqual(keys[-1], f"{channel}/index.json")
        self.assertLess(order.index("staging/index.json"), order.index("production/flows/chat/1.0.0.json"))

    def test_new_version(self):
        self.deploy()
        tree = {**BASE, "local/chat/1.0.1.json": flow("chat", "1.0.1")}
        got = self.deploy(tree, 2)
        self.assertEqual(got[1]["written"], ["chat@1.0.1"])
        self.assertEqual(got[1]["active"]["chat"], "1.0.1")
        self.assertEqual(self.index()["seq"], 2)

    def test_nothing_new_writes_no_index(self):
        self.deploy()
        got = self.deploy(seq=7)
        self.assertEqual([r["status"] for r in got], ["unchanged", "unchanged"])
        self.assertEqual(self.index()["seq"], 1)
        self.assertEqual(got[1]["seq"], 1)

    def test_a_rerun_of_an_older_commit_is_refused(self):
        tree = {**BASE, "local/chat/1.0.1.json": flow("chat", "1.0.1")}
        self.deploy(tree, 5)
        before = (self.dir / "production/index.json").read_bytes()
        got = self.deploy(BASE, 4)
        self.assertEqual(got[0]["status"], "failed")
        self.assertEqual(got[1]["status"], "skipped")
        self.assertEqual((self.dir / "production/index.json").read_bytes(), before)

    def test_published_versions_cannot_change_or_go(self):
        self.deploy()
        for tree in ({**BASE, "local/chat/1.0.0.json": flow("chat", "1.0.0", note="x")},
                     {k: v for k, v in BASE.items() if "1.9.0" not in k}):
            got = self.deploy(tree, 2)
            self.assertEqual(got[0]["status"], "failed")
            self.assertEqual(self.index()["seq"], 1)

    def test_a_different_object_already_in_the_store_fails(self):
        self.store.create("staging/flows/chat/1.0.0.json", b"tampered")
        got = self.deploy()
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertFalse((self.dir / "staging/index.json").exists())

    def test_an_index_signed_by_someone_else_fails(self):
        os.environ["FLOWS_SIGNING_KEY"] = OTHER_KEY
        self.assertEqual(self.deploy()[0]["status"], "failed")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.assertEqual(self.deploy()[0]["status"], "failed")

    def test_an_index_for_another_target_or_channel_is_refused(self):
        self.deploy()
        (self.dir / "production/index.json").write_bytes((self.dir / "staging/index.json").read_bytes())
        self.assertEqual(self.deploy(seq=2)[1]["status"], "failed")

    def test_an_unreadable_store_fails_and_production_is_not_touched(self):
        class Down(dp.FolderStore):
            def get(self, key):
                raise dp.Failed("store not reachable")
        got = self.deploy(store=Down(self.dir))
        self.assertEqual((got[0]["status"], got[0]["reason"], got[1]["status"]), ("failed", "store not reachable", "skipped"))

    def test_index_changed_by_someone_else_meanwhile_fails(self):
        self.deploy()

        class Race(dp.FolderStore):
            def replace(self, key, data, tag):
                (self.root / key).write_bytes(b"other")
                return super().replace(key, data, tag)
        got = self.deploy({**BASE, "local/chat/1.0.1.json": flow("chat", "1.0.1")}, 2, Race(self.dir))
        self.assertEqual(got[0]["status"], "failed")

    def test_a_target_without_flows_is_skipped(self):
        got = self.deploy({"brain/other/1.0.0.json": b"{}"})
        self.assertEqual([r["status"] for r in got], ["skipped", "skipped"])

    def test_choosing_a_version(self):
        f = {"active": "1.10.0", "versions": {"1.0.0": {"requires": {}}, "1.9.0": {"requires": {"engine": ">=1"}},
                                                  "1.10.0": {"requires": {"engine": ">=2"}}, "1.11.0": {"requires": {}}}}
        self.assertEqual(dp.choose(f, {"engine": "2"}), "1.10.0")
        self.assertEqual(dp.choose(f, {"engine": "1"}), "1.9.0")
        self.assertEqual(dp.choose(f, {"engine": "1"}, refused={"1.9.0"}), "1.0.0")
        f["versions"] = {"1.10.0": {"requires": {"engine": ">=2"}}}
        self.assertIsNone(dp.choose(f, {"engine": "1"}))

    def test_the_published_example_is_current(self):
        """examples/store is what products test their readers against."""
        tree = {p.relative_to(ROOT / "examples/flows").as_posix(): p.read_bytes()
                for p in (ROOT / "examples/flows").rglob("*.json")}
        dp.deploy_target("desktop", ("shared", "local"), tree, self.store, 3, "0" * 40, KEYS)
        want = {p.relative_to(self.dir).as_posix(): p.read_bytes() for p in self.dir.rglob("*") if p.is_file()}
        if os.environ.get("UPDATE_EXAMPLE") == "1":
            for rel, data in want.items():
                f = ROOT / "examples/store" / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
        have = {p.relative_to(ROOT / "examples/store").as_posix(): p.read_bytes()
                for p in (ROOT / "examples/store").rglob("*") if p.is_file()}
        self.assertEqual(have.keys(), want.keys())
        self.assertEqual(have, want)


if __name__ == "__main__":
    unittest.main()

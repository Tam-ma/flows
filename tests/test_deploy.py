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


class SideBySide(unittest.TestCase):
    def test_what_worked_is_reported_also_when_another_call_failed(self):
        def call(n):
            if n == 2:
                raise dp.Failed("two")
            return n
        done = []
        with self.assertRaisesRegex(dp.Failed, "two"):
            dp.each(call, [0, 1, 2, 3], done.append)
        self.assertEqual(done, [0, 1, 3])
        self.assertEqual(dp.each(call, [3, 1, 0]), [3, 1, 0])  # in order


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

    def test_a_wrong_signing_key_writes_nothing_and_the_right_one_then_works(self):
        os.environ["FLOWS_SIGNING_KEY"] = OTHER_KEY
        self.assertEqual(self.deploy()[0]["status"], "failed")
        self.assertEqual(list(self.dir.rglob("*.json")), [])
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.assertEqual(self.deploy()[1]["status"], "deployed")

    def test_an_index_in_the_store_signed_by_someone_else_fails(self):
        self.deploy()
        f = self.dir / "staging/index.json"
        doc = json.loads(f.read_bytes())
        doc["signatures"][0]["sig"] = "A" * 86
        f.write_text(json.dumps(doc))
        self.assertEqual(self.deploy(seq=2)[0]["status"], "failed")

    def test_a_write_that_did_not_stick_fails(self):
        self.deploy()

        class Lost(dp.FolderStore):
            def replace(self, key, data, tag):
                return True
        old, dp.key_ids = dp.key_ids, lambda data: [str(len(data)), os.urandom(4).hex()]  # as in a key rotation
        self.addCleanup(setattr, dp, "key_ids", old)
        got = self.deploy(seq=2, store=Lost(self.dir))
        self.assertEqual(got[0]["status"], "failed")

    def test_any_error_is_a_failed_target_without_its_text(self):
        class Broken(dp.FolderStore):
            def create(self, key, data):
                raise ValueError("secret-definition")
        got = self.deploy(store=Broken(self.dir))
        self.assertEqual((got[0]["status"], got[0]["reason"]), ("failed", "unexpected ValueError"))

    def test_the_report_is_written_and_other_targets_run_when_one_breaks(self):
        old = dp.FolderStore
        self.addCleanup(setattr, dp, "FolderStore", old)
        report = self.dir / "report.json"
        made = []

        def make(root):
            made.append(root.name)
            if root.name == "tamma-flows-lite":
                raise OSError("x")
            return old(root)
        dp.FolderStore = make
        code = dp.main(["--report", str(report), "--folder", str(self.dir / "s"), "--keys", str(KEYS)])
        got = json.loads(report.read_text())
        self.assertEqual((code, got["ok"]), (1, False))
        self.assertEqual(len(made), 3)
        by = {(r["target"], r["channel"]): r["status"] for r in got["targets"]}
        self.assertEqual(by["lite", "staging"], "failed")
        self.assertEqual(by["brain", "staging"], "deployed")  # the other targets' staging still runs
        # No production store is touched while any staging store did not take this commit.
        self.assertEqual({s for (t, c), s in by.items() if c == "production"}, {"skipped"})
        self.assertEqual(list((self.dir / "s").glob("*/production/*")), [])
        self.assertEqual([(r["target"], r["channel"]) for r in got["targets"]],
                         [(t, c) for t in ("desktop", "lite", "brain") for c in dp.CHANNELS
                          if (t, c) in by])  # the report stays in target order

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

    def test_a_retried_index_write_that_had_gone_through_is_done(self):
        class Retried(dp.FolderStore):
            def create(self, key, data):
                super().create(key, data)
                return False
        got = self.deploy(store=Retried(self.dir))
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])

    def test_a_target_without_flows_is_skipped(self):
        got = self.deploy({"brain/other/1.0.0.json": b"{}"})
        self.assertEqual([r["status"] for r in got], ["skipped", "skipped"])

    def test_a_target_that_had_flows_cannot_become_empty(self):
        self.deploy()
        self.assertEqual(self.deploy({}, 2)[0]["status"], "failed")

    def test_store_answers(self):
        class Answer(Exception):
            def __init__(self, code):
                self.response = {"Error": {"Code": code}}

        class Unreachable(Exception):
            pass

        class Body:
            def read(self):
                return b"x"
        sent = []

        class Client:
            def __init__(self, answer=None):
                self.answer = answer

            def __getattr__(self, op):
                def call(**args):
                    sent.append((op, args))
                    if isinstance(self.answer, Exception):
                        raise self.answer
                    return self.answer or {"Body": Body(), "ETag": '"t"'}
                return call
        s = dp.R2Store("b", "acct", {}, client=Client(), errors=(Answer, Unreachable))
        self.assertEqual(s.get("k"), (b"x", '"t"'))
        self.assertEqual(sent[-1], ("get_object", {"Bucket": "b", "Key": "k"}))
        for code in ("NoSuchKey", "NoSuchBucket", "404"):
            s.s3 = Client(Answer(code))
            self.assertIsNone(s.get("k"))
        s.s3 = Client(Answer("PreconditionFailed"))
        self.assertFalse(s.create("k", b""))
        self.assertEqual(sent[-1][1]["IfNoneMatch"], "*")
        self.assertFalse(s.replace("k", b"", '"t"'))
        self.assertEqual(sent[-1][1]["IfMatch"], '"t"')
        s.s3 = Client({})
        self.assertTrue(s.create("staging/index.json", b"{}"))
        self.assertEqual((sent[-1][1]["CacheControl"], sent[-1][1]["Body"]), ("no-cache", b"{}"))
        self.assertTrue(s.create("staging/flows/a/1.0.0.json", b""))
        self.assertIn("immutable", sent[-1][1]["CacheControl"])
        self.assertTrue(s.create("staging/holds.json", b"{}"))
        self.assertEqual(sent[-1][1]["CacheControl"], "no-cache")
        for fault in (Answer("AccessDenied"), Answer("ConditionalRequestConflict"), Answer("InternalError"), Unreachable("x")):
            s.s3 = Client(fault)
            for call in (lambda: s.get("k"), lambda: s.create("k", b""), s.ensure):
                with self.assertRaises(dp.Failed):
                    call()
        calls = []

        class NewBucket:
            def head_bucket(self, **a):
                calls.append("head")
                raise Answer("404")

            def create_bucket(self, **a):
                calls.append("create")
        s.s3 = NewBucket()
        s.ensure()
        self.assertEqual(calls, ["head", "create"])

    def test_the_client_is_pinned_with_hashes(self):
        req = (ROOT / "tools/requirements-deploy.txt").read_text()
        pins = [l for l in req.splitlines() if l and not l.startswith((" ", "#"))]
        self.assertTrue(pins)
        for line in pins:
            self.assertRegex(line, r"^[a-z0-9-]+==[0-9][0-9.]*( \\)?$")
        self.assertEqual(req.count("==") , len(pins))
        self.assertGreaterEqual(req.count("--hash=sha256:"), len(pins))
        self.assertIn("boto3==", req)
        deploy = (ROOT / ".github/workflows/deploy.yml").read_text()
        self.assertIn("--require-hashes --no-deps -r tools/requirements-deploy.txt", deploy)

    def test_sizes_readers_rely_on(self):
        big = {**BASE, "local/chat/1.0.1.json": flow("chat", "1.0.1", note="x" * dp.MAX_VERSION)}
        self.assertEqual(self.deploy(big)[0]["status"], "failed")
        old, dp.MAX_INDEX = dp.MAX_INDEX, 10
        self.addCleanup(setattr, dp, "MAX_INDEX", old)
        self.assertEqual(self.deploy()[0]["status"], "failed")

    def test_choosing_a_version(self):
        f = {"active": "1.10.0", "versions": {"1.0.0": {"requires": {}}, "1.9.0": {"requires": {"engine": ">=1"}},
                                                  "1.10.0": {"requires": {"engine": ">=2"}}, "1.11.0": {"requires": {}}}}
        self.assertEqual(dp.choose(f, {"engine": "2"}), "1.10.0")
        self.assertEqual(dp.choose(f, {"engine": "1"}), "1.9.0")
        self.assertEqual(dp.choose(f, {"engine": "1"}, refused={"1.9.0"}), "1.0.0")
        f["versions"] = {"1.10.0": {"requires": {"engine": ">=2"}}}
        self.assertIsNone(dp.choose(f, {"engine": "1"}))
        for have, need, ok in (("3", ">=3.0", True), ("0.10.0", ">=0.9.1", True), ("0.2", ">=0.2.1", False), ("10", ">=9", True)):
            f["versions"] = {"1.0.0": {"requires": {"gateway": need}}}
            self.assertEqual(dp.choose(f, {"gateway": have}), "1.0.0" if ok else None, (have, need))
        self.assertIsNone(dp.choose(f, {"engine": "1"}))

    def test_the_flows_a_flow_starts_are_pinned_exactly_in_the_index(self):
        """requires.flows keeps its ranges in the file; the index has the exact versions subflows/lock.json pinned."""
        doc = {"id": "a.b", "version": "1.0.0", "requires": {"engine": ">=2", "flows": {"repo.find": "^1.2"}}}
        tree = {**BASE, "shared/a.b/1.0.0.json": json.dumps(doc).encode()}
        with self.assertRaisesRegex(dp.Failed, "a.b@1.0.0 calls flows that subflows/lock.json does not pin"):
            dp.build_flows(tree, ("shared",))
        tree["subflows/lock.json"] = json.dumps({"calls": {"shared/a.b/1.0.0.json": {"repo.find": "1.9.0"}}}).encode()
        flows, _, _ = dp.build_flows(tree, ("shared",))
        self.assertEqual(flows["a.b"]["versions"]["1.0.0"]["requires"], {"engine": ">=2"})
        self.assertEqual(flows["a.b"]["versions"]["1.0.0"]["calls"], {"repo.find": "1.9.0"})
        self.assertNotIn("calls", flows["repo.find"]["versions"]["1.9.0"])
        self.assertEqual(dp.choose(flows["a.b"], {"engine": "2"}, flows=flows), "1.0.0")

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

import json
import os
import sys
import tempfile
import hashlib
import unittest
import unittest.mock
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
        "local/note.chat/1.0.0.json": flow("note.chat", "1.0.0"),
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
        self.assertEqual(got[1]["active"], {"repo.find": "1.10.0", "note.chat": "1.0.0"})
        self.assertEqual(got[1]["written"], ["note.chat@1.0.0", "repo.find@1.0.0", "repo.find@1.9.0", "repo.find@1.10.0"])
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
        self.assertLess(order.index("staging/index.json"), order.index("production/flows/note.chat/1.0.0.json"))

    def test_new_version(self):
        self.deploy()
        tree = {**BASE, "local/note.chat/1.0.1.json": flow("note.chat", "1.0.1")}
        got = self.deploy(tree, 2)
        self.assertEqual(got[1]["written"], ["note.chat@1.0.1"])
        self.assertEqual(got[1]["active"]["note.chat"], "1.0.1")
        self.assertEqual(self.index()["seq"], 2)

    def test_nothing_new_writes_no_index(self):
        self.deploy()
        got = self.deploy(seq=7)
        self.assertEqual([r["status"] for r in got], ["unchanged", "unchanged"])
        self.assertEqual(self.index()["seq"], 1)
        self.assertEqual(got[1]["seq"], 1)

    def test_a_rerun_of_an_older_commit_is_refused(self):
        tree = {**BASE, "local/note.chat/1.0.1.json": flow("note.chat", "1.0.1")}
        self.deploy(tree, 5)
        before = (self.dir / "production/index.json").read_bytes()
        got = self.deploy(BASE, 4)
        self.assertEqual(got[0]["status"], "failed")
        self.assertEqual(got[1]["status"], "skipped")
        self.assertEqual((self.dir / "production/index.json").read_bytes(), before)

    def test_published_versions_cannot_change_or_go(self):
        self.deploy()
        for tree in ({**BASE, "local/note.chat/1.0.0.json": flow("note.chat", "1.0.0", note="x")},
                     {k: v for k, v in BASE.items() if "1.9.0" not in k}):
            got = self.deploy(tree, 2)
            self.assertEqual(got[0]["status"], "failed")
            self.assertEqual(self.index()["seq"], 1)

    def test_a_different_object_already_in_the_store_fails(self):
        self.store.create("staging/flows/note.chat/1.0.0.json", b"tampered")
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
        f.write_text(json.dumps(doc), encoding="utf-8")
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

    def test_the_report_is_written_and_no_target_runs_when_a_store_cannot_be_read(self):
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
        got = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual((code, got["ok"]), (1, False))
        self.assertEqual(made, ["tamma-flows-desktop", "tamma-flows-lite"])
        by = {(r["target"], r["channel"]): r["status"] for r in got["targets"]}
        # What is live could not be compared, so no store is written, staging included.
        self.assertEqual({s for (t, c), s in by.items() if c == "staging"}, {"failed"})
        self.assertEqual({s for (t, c), s in by.items() if c == "production"}, {"skipped"})
        self.assertEqual([p for p in (self.dir / "s").rglob("*") if p.is_file()], [])

    def test_production_waits_when_one_staging_store_breaks(self):
        real = dp.deploy_target

        def one_breaks(target, *args, **kw):
            if target == "lite" and not kw.get("stop"):
                raise OSError("x")
            return real(target, *args, **kw)
        report = self.dir / "report.json"
        with unittest.mock.patch.object(dp, "deploy_target", one_breaks):
            self.assertEqual(dp.main(["--report", str(report), "--folder", str(self.dir / "s"), "--keys", str(KEYS)]), 1)
        got = json.loads(report.read_text(encoding="utf-8"))
        by = {(r["target"], r["channel"]): r["status"] for r in got["targets"]}
        self.assertEqual((by["lite", "staging"], by["brain", "staging"]), ("failed", "deployed"))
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
        got = self.deploy({**BASE, "local/note.chat/1.0.1.json": flow("note.chat", "1.0.1")}, 2, Race(self.dir))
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
        self.assertTrue(s.create("staging/other.json", b"{}"))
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
        req = (ROOT / "tools/requirements-deploy.txt").read_text(encoding="utf-8")
        pins = [l for l in req.splitlines() if l and not l.startswith((" ", "#"))]
        self.assertTrue(pins)
        for line in pins:
            self.assertRegex(line, r"^[a-z0-9-]+==[0-9][0-9.]*( \\)?$")
        self.assertEqual(req.count("==") , len(pins))
        self.assertGreaterEqual(req.count("--hash=sha256:"), len(pins))
        self.assertIn("boto3==", req)
        deploy = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
        self.assertIn("--require-hashes --no-deps -r tools/requirements-deploy.txt", deploy)

    def test_sizes_readers_rely_on(self):
        big = {**BASE, "local/note.chat/1.0.1.json": flow("note.chat", "1.0.1", note="x" * dp.MAX_VERSION)}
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
        self.assertEqual(dp.choose(flows["a.b"], {"engine": "2"}), "1.0.0")

    def test_the_published_example_is_current(self):
        """examples/store is what products test their readers against."""
        tree = {p.relative_to(ROOT / "examples/flows").as_posix(): p.read_bytes()
                for p in (ROOT / "examples/flows").rglob("*") if p.is_file()}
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


def md(body="Do it.\n", version=1, variables=None) -> bytes:
    return (f"---\nversion: {version}\n" + (f"variables: {variables}\n" if variables else "") + "---\n" + body).encode()


PROMPTS = {"prompts/security/_system.md": md("You are the security engineer.\n", 4),
           "prompts/security/threat-model.md": md("Model {{planJson}}.\n", 5, "planJson")}


class Prompts(unittest.TestCase):
    """Prompts go to every store, beside the flows, through the same signed index (docs/STORE.md, "Prompts")."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def deploy(self, tree, seq=1, target=("desktop", ("shared", "local"))):
        return dp.deploy_target(target[0], target[1], tree, dp.FolderStore(self.dir / target[0]), seq, "c" * 40, KEYS)

    def index(self, target="desktop", channel="production"):
        return dp.open_index((self.dir / target / channel / "index.json").read_bytes(), KEYS)

    def files(self, target="desktop"):
        return sorted(p.relative_to(self.dir / target).as_posix() for p in (self.dir / target).rglob("*") if p.is_file())

    def test_every_store_gets_the_prompts(self):
        tree = {**BASE, **PROMPTS, "lite/pack/1.0.0.json": json.dumps({"pack_id": "pack", "version": "1.0.0", "workflows": []}).encode(),
                "brain/other/1.0.0.json": json.dumps({"definitionId": "other", "customProperties": {"tamma:flowVersion": "1.0.0"}}).encode()}
        for target, sources in (("desktop", ("shared", "local")), ("lite", ("lite",)), ("brain", ("brain",))):
            with self.subTest(target=target):
                got = self.deploy(tree, target=(target, sources))
                self.assertEqual([r["status"] for r in got], ["deployed", "deployed"], got)
                for channel in dp.CHANNELS:
                    i = self.index(target, channel)
                    self.assertEqual(i["schema"], "tamma.flow-index.v1")
                    data = PROMPTS["prompts/security/threat-model.md"]
                    sha = dp.sha256(data)
                    versioned = f"prompts/security/threat-model/{sha}.md"
                    # Desktop 0.1.70 takes only prompts/<role>/<action>.md (flow_store.rs prompt_entry); Lite and Brain
                    # only the sha256 form (tamma-brain flow_store.rs prompt_entry_ok). Every store keeps the sha256 object.
                    want = ({"path": "prompts/security/threat-model.md", "versioned_path": versioned} if target == "desktop"
                            else {"path": versioned})
                    self.assertEqual(i["prompts"]["security/threat-model"],
                                     {**want, "sha256": sha, "size": len(data), "version": 5, "variables": ["planJson"]})
                    self.assertEqual(i["prompts"]["security/_system"]["version"], 4)
                    self.assertNotIn("variables", i["prompts"]["security/_system"])
                    for path in want.values():
                        self.assertEqual((self.dir / target / channel / path).read_bytes(), data)
                self.assertIn(f"prompt security/threat-model@{sha[:12]}", got[1]["written"])
                self.assertEqual(dp.store_problems(target, i), [])

    def test_named_prompts_are_written_after_every_other_object_and_before_the_index(self):
        self.deploy({**BASE, **PROMPTS})
        order = []

        class Log(dp.FolderStore):
            def create(self, key, data):
                order.append(("create", key))
                return super().create(key, data)

            def replace(self, key, data, tag):
                order.append(("replace", key))
                return super().replace(key, data, tag)
        tree = {**BASE, **PROMPTS, "prompts/security/threat-model.md": md("Model {{planJson}} well.\n", 6, "planJson"),
                "local/note.chat/1.0.1.json": flow("note.chat", "1.0.1")}
        got = dp.deploy_target("desktop", ("shared", "local"), tree, Log(self.dir / "desktop"), 2, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        for c in dp.CHANNELS:
            mine = [k for _, k in order if k.startswith(f"{c}/")]
            named = mine.index(f"{c}/prompts/security/threat-model.md")
            self.assertEqual(mine[-1], f"{c}/index.json")
            self.assertTrue(all(dp.is_named_prompt(k) for k in mine[named:-1]), mine)
            self.assertLess(mine.index(f"{c}/flows/note.chat/1.0.1.json"), named)

    def test_a_retried_named_write_that_had_gone_through_is_done(self):
        self.deploy({**BASE, **PROMPTS})

        class Retried(dp.FolderStore):
            def replace(self, key, data, tag):
                super().replace(key, data, tag)
                return False
        tree = {**BASE, **PROMPTS, "prompts/security/threat-model.md": md("Model {{planJson}} well.\n", 6, "planJson")}
        got = dp.deploy_target("desktop", ("shared", "local"), tree, Retried(self.dir / "desktop"), 2, "c" * 40, KEYS)
        self.assertEqual(got[0]["reason"], None, got[0])

    def test_a_named_prompt_is_never_cached_whatever_its_role_is_called(self):
        sha = "0" * 64
        self.assertEqual(dp.cache_control("staging/prompts/flows/greet.md"), "no-cache")
        self.assertEqual(dp.cache_control("staging/prompts/r/a.md"), "no-cache")
        self.assertEqual(dp.cache_control("staging/index.json"), "no-cache")
        self.assertEqual(dp.cache_control(f"staging/prompts/flows/greet/{sha}.md"), "public, max-age=31536000, immutable")
        self.assertEqual(dp.cache_control("staging/flows/a.b/1.0.0.json"), "public, max-age=31536000, immutable")

    def test_changing_one_prompt_writes_one_object_and_the_indexes(self):
        self.deploy({**BASE, **PROMPTS})
        before = self.files()
        old = self.index()["prompts"]["security/threat-model"]
        tree = {**BASE, **PROMPTS, "prompts/security/threat-model.md": md("Model {{planJson}} well.\n", 6, "planJson")}
        got = self.deploy(tree, 2)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        new = self.index()["prompts"]["security/threat-model"]
        # The new sha256 object, and Desktop's named object written over.
        self.assertEqual([len(r["written"]) for r in got], [2, 2])
        self.assertEqual(sorted(set(self.files()) - set(before)),
                         sorted(f"{c}/{new['versioned_path']}" for c in dp.CHANNELS), "one new object a channel")
        self.assertEqual(self.index()["seq"], 2, "a prompt-only change is a new index")
        for c in dp.CHANNELS:  # the earlier text stays in the store, for a run that recorded it
            self.assertEqual((self.dir / "desktop" / c / old["versioned_path"]).read_bytes(), PROMPTS["prompts/security/threat-model.md"])
            self.assertEqual((self.dir / "desktop" / c / new["path"]).read_bytes(), tree["prompts/security/threat-model.md"])

    def test_a_desktop_named_prompt_is_not_cached_as_immutable(self):
        # Its bytes change over time; an app holding an older index refuses the new bytes and reads them again after
        # its next index (flow_store.rs take_prompt, WrongBytes).
        self.assertEqual(dp.cache_control("staging/prompts/security/threat-model.md"), "no-cache")
        self.assertEqual(dp.cache_control("staging/prompts/security/threat-model/" + "a" * 64 + ".md"),
                         "public, max-age=31536000, immutable")
        self.assertEqual(dp.cache_control("staging/flows/x/1.0.0.json"), "public, max-age=31536000, immutable")
        self.assertEqual(dp.cache_control("staging/index.json"), "no-cache")

    def test_the_prompt_form_is_a_setting_of_each_target(self):
        self.assertEqual({t: d["prompt_path"] for t, d in dp.TARGETS.items()},
                         {"desktop": "named", "lite": "content", "brain": "content"})

    def test_lite_and_brain_indexes_keep_their_prompt_entries(self):
        # Exactly what was built before Desktop's form was a setting: the content index, unchanged.
        tree = {**BASE, **PROMPTS}
        index, _ = dp.build_prompts(tree)
        for target in ("lite", "brain"):
            self.assertEqual(dp.target_prompts(target, tree)[0], index)

    def test_store_readers_refuse_what_the_products_refuse(self):
        sha = "a" * 64
        good = {"path": "prompts/r/a.md", "versioned_path": f"prompts/r/a/{sha}.md", "sha256": sha, "size": 3}
        doc = {"target": "desktop", "flows": {"x.y": {"active": "1.0.0", "versions": {"1.0.0": {
            "path": "flows/x.y/1.0.0.json", "sha256": sha, "size": 3, "requires": {}}}}}, "prompts": {"r/a": good}}
        self.assertEqual(dp.store_problems("desktop", doc), [])
        bad = json.loads(json.dumps(doc))
        bad["prompts"]["r/a"]["path"] = f"prompts/r/a/{sha}.md"
        bad["flows"]["x.y"]["versions"]["1.0.0"]["path"] = "flows/x.y/1.0.1.json"
        self.assertEqual(dp.store_problems("desktop", bad), ["Desktop 0.1.70 refuses flow x.y", "Desktop 0.1.70 refuses prompt r/a"])
        # Desktop's own edges: an id needs a dot and a letter first in each part; a prompt up to 256 KiB.
        for flow_id, ok in (("x.y", True), ("greet", False), ("x_y.z", False), ("1x.y", False), ("x.y-2", True)):
            other = json.loads(json.dumps(doc).replace('"x.y"', json.dumps(flow_id)).replace("flows/x.y/", f"flows/{flow_id}/"))
            self.assertEqual(dp.store_problems("desktop", other) == [], ok, flow_id)
        for key, entry, ok in (("r/a", {**good, "size": 256 * 1024}, True), ("r/a", {**good, "size": 0}, False),
                               ("r/a", {**good, "size": 256 * 1024 + 1}, False), ("r/a", {**good, "sha256": "A" * 64}, False),
                               ("-r/a", {**good, "path": "prompts/-r/a.md"}, False),
                               ("r/" + "a" * 65, {**good, "path": f"prompts/r/{'a' * 65}.md"}, False)):
            self.assertEqual(dp.store_problems("desktop", {**doc, "prompts": {key: entry}}) == [], ok, (key, entry))
        lite = {"target": "lite", "flows": {}, "prompts": {"r/a": {"path": "prompts/r/a.md", "sha256": sha, "size": 3}}}
        self.assertEqual(dp.store_problems("lite", lite), ["Lite refuses prompt r/a, and with it the whole index"])

    def test_a_list_with_a_part_missing_or_of_another_kind_is_never_published(self):
        tree = {**BASE, **PROMPTS}
        for target, t in dp.TARGETS.items():
            flows, _, _ = dp.build_flows(tree, t["sources"], target)
            self.assertEqual(dp.shape_problems(target, {"flows": flows, "prompts": dp.target_prompts(target, tree)[0]}), [])
        version = {"path": "flows/a.b/1.0.0.json", "sha256": "a" * 64, "size": 3, "requires": {"engine": ">=1"}}
        source = dp.TARGETS["desktop"]["sources"][0]

        def problems(entry=None, target="desktop", **change):
            v = {k: x for k, x in {**version, **change}.items() if x is not None}
            return dp.shape_problems(target, {"flows": {"a.b": {"source": source, "active": "1.0.0", "enabled": False,
                                                               "versions": {"1.0.0": v}, **(entry or {})}}, "prompts": {}})
        self.assertEqual(problems(), [])
        for change in ({"size": 2 ** 31}, {"size": 0}, {"size": True}, {"path": ""}, {"path": "flows/a.b/2.0.0.json"}, {"sha256": "x"},
                       {"requires": {"engine": 1}}, {"requires": []}, {"calls": {"c.d": None}}):
            self.assertEqual(problems(**change), ["a.b@1.0.0"], change)
        for entry in ({"source": "other"}, {"active": "2.0.0"}):
            self.assertEqual(problems(entry), ["flow a.b: its source or active version"], entry)
        real = dp.build_flows
        self.addCleanup(setattr, dp, "build_flows", real)

        def broken(tree, sources, target=None):
            flows, objects, held = real(tree, sources, target)
            for v in [v for e in flows.values() for v in e["versions"].values()]:
                v["size"] = 2 ** 31
            return flows, objects, held
        dp.build_flows = broken
        with tempfile.TemporaryDirectory() as tmp:
            stores = {t: dp.FolderStore(Path(tmp) / t) for t in dp.TARGETS}
            for target, t in dp.TARGETS.items():
                got = dp.deploy_target(target, t["sources"], tree, stores[target], 1, "c" * 40, KEYS)
                if got[0]["status"] != "skipped":
                    self.assertIn("missing or of another kind", got[0]["reason"])
            self.assertEqual([p for p in Path(tmp).rglob("*") if p.is_file()], [])

    def test_a_desktop_list_without_the_lowest_app_version_is_never_built(self):
        tree = dp.commit_tree(ROOT, "HEAD")
        real = dp.features.min_desktop
        self.addCleanup(setattr, dp.features, "min_desktop", real)
        dp.features.min_desktop = lambda *a: None
        with self.assertRaises(dp.Failed) as e:
            dp.build_flows(tree, dp.TARGETS["desktop"]["sources"], "desktop")
        self.assertIn("no min_desktop for ", str(e.exception))

    def test_the_check_reads_each_built_index_as_its_product(self):
        tree = {**BASE, **PROMPTS}
        self.assertEqual(dp.built_index_problems(tree), [])
        real = dp.target_prompts
        self.addCleanup(setattr, dp, "target_prompts", real)
        dp.target_prompts = lambda target, t: ({k: {**e, "path": e.get("versioned_path", e["path"])} for k, e in real(target, t)[0].items()}, {})
        self.assertEqual(dp.built_index_problems(tree), ["desktop store: Desktop 0.1.70 refuses prompt security/_system",
                                                         "desktop store: Desktop 0.1.70 refuses prompt security/threat-model"])

    def test_the_ported_reader_is_the_pinned_desktops(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / dp.DESKTOP_STORE_SOURCE
            src.parent.mkdir(parents=True)
            self.assertEqual(dp.reader_pin_problems(Path(tmp)), [f"Desktop clone: no {dp.DESKTOP_STORE_SOURCE}"])
            src.write_text("fn entry(id: &str) -> Option<Entry> {\n    None\n}\n", encoding="utf-8")  # 0.1.69: no prompt reader
            self.assertEqual(dp.reader_pin_problems(Path(tmp)), [])
            src.write_text('fn prompt_entry2(p: &Value) {\n    p["prompts"];\n}\n', encoding="utf-8")  # renamed, still reads prompts
            found = dp.reader_pin_problems(Path(tmp))
            self.assertEqual(len(found), len(dp.DESKTOP_STORE_READER) + 2)  # the five, the size cap, the id pattern
            self.assertTrue(all("is not the one deploy.store_problems follows" in f for f in found))

    def test_the_reader_pin_is_the_text_of_each_function(self):
        # Each pinned function's text as it is at 343b46f gives its hash; one changed word, or a visibility, does not.
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            src = clone / dp.DESKTOP_STORE_SOURCE
            src.parent.mkdir(parents=True)
            schema = clone / dp.DESKTOP_FLOW_SCHEMA
            schema.parent.mkdir(parents=True)
            schema.write_text(json.dumps({"properties": {"id": {"type": "string", "pattern": dp.DESKTOP_FLOW_ID}}}), encoding="utf-8")
            body = 'fn prompt_path(role: &str, action: &str) -> String {\n    format!("prompts/{role}/{action}.md")\n}\n'
            text = 'pub const MAX_PROMPT_BYTES: usize = 256 * 1024;\n// reads "prompts"\n' + body
            pinned = {**dp.DESKTOP_STORE_READER, "prompt_path": hashlib.sha256(("\n" + body).encode()).hexdigest()[:16]}
            with unittest.mock.patch.object(dp, "DESKTOP_STORE_READER", pinned):
                found = lambda t: (src.write_text(t, encoding="utf-8"), dp.reader_pin_problems(clone))[1]
                self.assertEqual([f for f in found(text) if "prompt_path" in f], [])
                self.assertEqual(len([f for f in found(text.replace("fn prompt", "pub(crate) fn prompt")) if "prompt_path" in f]), 1)
                self.assertEqual(len([f for f in found(text.replace(".md", ".txt")) if "prompt_path" in f]), 1)
                self.assertEqual([f for f in found(text.replace("256 * 1024", "512 * 1024")) if "MAX_PROMPT_BYTES" in f] != [], True)
                schema.write_text(json.dumps({"properties": {"id": {"pattern": "^.+$"}}}), encoding="utf-8")
                self.assertEqual(len([f for f in found(text) if "flow id pattern" in f]), 1)

    def test_a_desktop_index_a_released_desktop_refuses_stops_the_deploy(self):
        real = dp.store_problems
        self.addCleanup(setattr, dp, "store_problems", real)
        dp.store_problems = lambda target, doc: ["Desktop 0.1.70 refuses prompt security/_system"] if target == "desktop" else []
        got = self.deploy({**BASE, **PROMPTS})
        self.assertEqual(got[0]["status"], "failed")
        self.assertIn("a product would refuse the index: Desktop 0.1.70 refuses prompt security/_system", got[0]["reason"])
        self.assertFalse((self.dir / "desktop").exists())  # nothing at all was written
        self.assertEqual(got[0]["written"], [])

    def test_the_report_names_the_index_it_left(self):
        got = self.deploy({**BASE, **PROMPTS})
        for r in got:
            self.assertEqual(r["index_sha256"], dp.sha256((self.dir / "desktop" / r["channel"] / "index.json").read_bytes()))

    def test_nothing_new_writes_nothing(self):
        self.deploy({**BASE, **PROMPTS})
        self.assertEqual([r["status"] for r in self.deploy({**BASE, **PROMPTS}, 2)], ["unchanged", "unchanged"])

    def test_an_index_without_prompts_gains_them(self):
        self.deploy(BASE)
        self.assertEqual(self.index()["prompts"], {})
        got = self.deploy({**BASE, **PROMPTS}, 2)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        self.assertEqual(sorted(self.index()["prompts"]), ["security/_system", "security/threat-model"])

    def test_a_removed_prompt_leaves_its_object(self):
        self.deploy({**BASE, **PROMPTS})
        path = self.index()["prompts"]["security/threat-model"]["path"]
        self.deploy({**BASE, "prompts/security/_system.md": PROMPTS["prompts/security/_system.md"]}, 2)
        self.assertNotIn("security/threat-model", self.index()["prompts"])
        self.assertTrue((self.dir / "desktop/production" / path).is_file())

    def test_an_active_flow_that_names_a_missing_prompt_stops_the_deploy(self):
        doc = {"id": "team.review", "version": "1.0.0", "requires": {"engine": ">=1"},
               "stages": [{"stage_id": "s", "prompt": {"role": "security", "action": "nope"}}]}
        got = self.deploy({**BASE, **PROMPTS, "shared/team.review/1.0.0.json": json.dumps(doc).encode()})
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertIn("team.review@1.0.0 names prompt security/nope", got[0]["reason"])
        self.assertFalse((self.dir / "desktop/staging/index.json").exists())
        doc["stages"][0]["prompt"]["action"] = "threat-model"
        got = self.deploy({**BASE, **PROMPTS, "shared/team.review/1.0.0.json": json.dumps(doc).encode()})
        self.assertEqual(got[1]["status"], "deployed")

    def brain_naming(self, action="threat-model", brief="Model it."):
        spec = {"stages": [{"stage_id": "s", "kind": "work", "title": "Model", "brief": brief,
                            "prompt": {"role": "security", "action": action}}]}
        return json.dumps({"definitionId": "alpha", "requires": {"engine": ">=13"},
                           "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": spec}}).encode()

    def test_a_step_a_cell_would_refuse_stops_the_deploy(self):
        spec = {"stages": [{"stage_id": "s", "kind": "work", "title": "T", "sub_flow": {"workflow_id": "alpha", "version": "1.0.0"}}]}
        caller = json.dumps({"definitionId": "beta", "requires": {"engine": ">=1", "flows": {"alpha": "1.0.0"}},
                             "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:catalogSpec": spec}}).encode()
        big = {**BASE, "prompts/security/_system.md": md("s" * (60 << 10) + "\n"),
               "prompts/security/threat-model.md": md("a" * (60 << 10) + "\n"), "brain/beta/1.0.0.json": caller,
               "subflows/lock.json": json.dumps({"calls": {"brain/beta/1.0.0.json": {"alpha": "1.0.0"}}}).encode()}
        for target in (("brain", ("brain",)), ("desktop", ("shared", "local"))):
            with self.subTest(target=target[0]):
                got = self.deploy({**big, "brain/alpha/1.0.0.json": self.brain_naming(brief="b" * ((7 << 10) + 1))}, target=target)
                self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
                self.assertIn("alpha@1.0.0 stage 1: security/_system, security/threat-model and its longest brief", got[0]["reason"])
                self.assertIn("unavailable: alpha@1.0.0, and through sub-flow calls beta@1.0.0", got[0]["reason"])
                self.assertNotIn("aaaa", got[0]["reason"])
                self.assertFalse((self.dir / target[0] / "staging/index.json").exists())
        # 60 + 60 + 7 KiB: exactly the 127 KiB a stage may have.
        got = self.deploy({**big, "brain/alpha/1.0.0.json": self.brain_naming(brief="b" * (7 << 10))}, target=("brain", ("brain",)))
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"], got)

    def test_an_index_entry_a_cell_would_not_read_stops_the_deploy(self):
        real = dp.build_prompts
        self.addCleanup(setattr, dp, "build_prompts", real)

        def wrong_size(tree):
            index, objects = real(tree)
            index["security/threat-model"] = {**index["security/threat-model"], "size": 1}
            return index, objects
        dp.build_prompts = wrong_size
        got = self.deploy({**BASE, **PROMPTS, "brain/alpha/1.0.0.json": self.brain_naming()}, target=("brain", ("brain",)))
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertIn("prompt security/threat-model: its size is not its object's size", got[0]["reason"])
        self.assertIn("unavailable: alpha@1.0.0", got[0]["reason"])
        self.assertFalse((self.dir / "brain/staging/index.json").exists())

    def test_a_prompt_object_with_other_bytes_fails(self):
        sha = dp.sha256(PROMPTS["prompts/security/threat-model.md"])
        dp.FolderStore(self.dir / "desktop").create(f"staging/prompts/security/threat-model/{sha}.md", b"tampered")
        self.assertEqual(self.deploy({**BASE, **PROMPTS})[0]["status"], "failed")

    def test_an_invalid_prompt_fails_without_its_text(self):
        got = self.deploy({**BASE, **PROMPTS, "prompts/security/x.md": b"secret-definition"})
        self.assertEqual(got[0]["status"], "failed")
        self.assertNotIn("secret-definition", json.dumps(got))

    def test_the_index_of_this_repository_has_room(self):
        """Every reader caps the envelope at 1 MiB (tamma-brain's flow_store.rs, Desktop's). Keep it under a quarter."""
        from layout import TARGETS, work_tree
        tree = work_tree(ROOT)
        self.assertTrue(any(p.startswith("prompts/") for p in tree))
        for target, t in TARGETS.items():
            flows, _, _ = dp.build_flows(tree, t["sources"], target)
            index, _ = dp.build_prompts(tree)
            sealed = dp.seal({"schema": "tamma.flow-index.v1", "target": target, "channel": "production", "seq": 10 ** 6,
                              "commit": "0" * 40, "flows": flows, "prompts": index})
            self.assertLess(len(sealed), dp.MAX_INDEX // 4, target)

    def test_prompt_objects_are_markdown_and_never_change(self):
        sent = []

        class Client:
            def put_object(self, **args):
                sent.append(args)
                return {}
        s = dp.R2Store("b", "acct", {}, client=Client(), errors=(KeyError, OSError))
        s.create("staging/prompts/security/x/" + "a" * 64 + ".md", b"x")
        self.assertEqual(sent[-1]["ContentType"], "text/markdown; charset=utf-8")
        self.assertIn("immutable", sent[-1]["CacheControl"])
        s.create("staging/index.json", b"{}")
        self.assertEqual((sent[-1]["ContentType"], sent[-1]["CacheControl"]), ("application/json", "no-cache"))


if __name__ == "__main__":
    unittest.main()

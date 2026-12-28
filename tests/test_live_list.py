"""tools/live_list.py: what a person can start stays the same or loses whole flows, before a merge and before a deploy."""
import copy
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import deploy as dp  # noqa: E402
import live_list as ll  # noqa: E402
from layout import clean_env, load_layout, sha256  # noqa: E402

KEYS = ROOT / "examples/keys.json"
TEST_KEY = "example-only:" + "A" * 42 + "E"
CONTENT = "text-of-a-definition"


def brain(id, v, *, engine=1, calls=None, prompt=None, listed=None, **more):
    stage = {"stage_id": "one", "note": CONTENT}
    if calls:
        stage["sub_flow"] = {"workflow_id": calls, "version": ">=1.0.0"}
    if prompt:
        stage["prompt"] = {"role": prompt[0], "action": prompt[1]}
    spec = {"stages": [stage], **more}
    flows = {**({calls: ">=1.0.0"} if calls else {}), **(listed or {})}
    return json.dumps({"definitionId": id, "requires": {"engine": f">={engine}", **({"flows": flows} if flows else {})},
                       "customProperties": {"tamma:flowVersion": v, "tamma:catalogSpec": spec}}).encode()


def put(value, *keys):
    """A change of a document: `value` at `keys`."""
    def change(doc):
        for k in keys[:-1]:
            doc = doc[k]
        doc[keys[-1]] = value
    return change


def without(*keys):
    def change(doc):
        for k in keys[:-1]:
            doc = doc[k]
        del doc[keys[-1]]
    return change


def entry(tree, flow, active, enabled=True, source="brain"):
    versions = {p.split("/")[2][:-5]: {"path": f"flows/{flow}/{p.split('/')[2]}", "sha256": sha256(d), "size": len(d), "requires": {}}
                for p, d in tree.items() if p.startswith(f"{source}/{flow}/")}
    return {"source": source, "active": active, "versions": versions, "enabled": enabled}


class Compared(unittest.TestCase):
    """The comparison itself, on two indexes made by hand."""

    def setUp(self):
        self.tree = {"brain/ask/1.0.0.json": brain("ask", "1.0.0"),
                     "brain/ask/1.1.0.json": brain("ask", "1.1.0", calls="look", prompt=("dev", "write")),
                     "brain/look/1.0.0.json": brain("look", "1.0.0"),
                     "brain/quiet/1.0.0.json": brain("quiet", "1.0.0")}
        self.flows = {"ask": entry(self.tree, "ask", "1.1.0"), "look": entry(self.tree, "look", "1.0.0", False),
                      "quiet": entry(self.tree, "quiet", "1.0.0", False)}
        self.prompts = {k: {"sha256": sha256(k.encode())} for k in ("dev/write", "dev/_system", "ops/other")}

    def found(self, change=None, target="brain", tree=None, prompts=None):
        """The names of what is new after `change` edits a copy of the index."""
        after = copy.deepcopy(self.flows)
        if change:
            change(after)
        before = ll.startable(target, self.flows, self.prompts, self.tree)
        now = ll.startable(target, after, self.prompts if prompts is None else prompts, tree or self.tree)
        return ll.names_of(ll.differences(target, before, now))

    def add(self, flow, version, data, flows):
        self.tree[f"brain/{flow}/{version}.json"] = data
        flows[flow]["versions"][version] = {"path": f"flows/{flow}/{version}.json", "sha256": sha256(data), "size": len(data), "requires": {}}

    def test_the_same_list_is_the_same(self):
        self.assertEqual(self.found(), [])
        self.assertEqual(sorted(ll.startable("brain", self.flows, self.prompts, self.tree)), ["ask", "look"])

    def test_a_whole_flow_may_be_switched_off_or_go(self):
        self.assertEqual(self.found(lambda f: f["ask"].update(enabled=False)), [])
        self.assertEqual(self.found(lambda f: f.pop("ask")), [])

    def test_a_flow_that_is_off_may_change_in_every_way(self):
        def change(f):
            self.add("quiet", "2.0.0", brain("quiet", "2.0.0", calls="ask"), f)
            f["quiet"]["active"] = "2.0.0"
            f["new"] = entry({"brain/new/1.0.0.json": brain("new", "1.0.0")}, "new", "1.0.0", False)
        self.assertEqual(self.found(change), [])

    def test_switching_on_a_new_flow_or_a_missing_flag_is_refused(self):
        self.assertEqual(self.found(lambda f: f["quiet"].update(enabled=True)), ["quiet"])
        self.assertEqual(self.found(lambda f: f["quiet"].pop("enabled")), ["quiet"])
        self.assertEqual(self.found(lambda f: f["quiet"].update(enabled=None)), ["quiet"])
        self.tree["brain/new/1.0.0.json"] = brain("new", "1.0.0")
        self.assertEqual(self.found(lambda f: f.update(new=entry(self.tree, "new", "1.0.0"))), ["new"])

    def test_a_new_active_version_is_refused_and_one_above_it_is_not(self):
        def held(f):
            self.add("ask", "2.0.0", brain("ask", "2.0.0", engine=99), f)
        self.assertEqual(self.found(held), [])
        self.assertEqual(self.found(lambda f: (held(f), f["ask"].update(active="2.0.0"))), ["ask@2.0.0"])

    def test_an_older_version_below_the_active_one_may_not_go_come_or_change(self):
        self.assertEqual(self.found(lambda f: f["ask"]["versions"].pop("1.0.0")), ["ask@1.0.0"])
        self.assertEqual(self.found(lambda f: self.add("ask", "1.0.5", brain("ask", "1.0.5"), f)), ["ask@1.0.5"])

    def test_going_back_to_an_older_version_is_refused(self):
        self.assertEqual(self.found(lambda f: f["ask"].update(active="1.0.0")), ["ask@1.1.0", "prompt dev/_system", "prompt dev/write"])

    def test_changed_content_is_refused_also_when_something_is_taken_out(self):
        """A step that waits for a person, a limit or `untilAnswered` that comes or goes is another file."""
        for data in (brain("ask", "1.0.0", untilAnswered=True), brain("ask", "1.0.0", stages=[])):
            tree = {**self.tree, "brain/ask/1.0.0.json": data}
            self.assertEqual(self.found(lambda f: f.update(ask=entry(tree, "ask", "1.1.0")), tree=tree), ["ask@1.0.0"])

    def test_what_the_index_says_of_a_version_counts_too(self):
        for key, value in (("requires", {"engine": ">=0"}), ("features", []), ("calls", {"look": "9.9.9"}), ("min_desktop", "0.0.1")):
            with self.subTest(key):
                self.assertEqual(self.found(lambda f: f["ask"]["versions"]["1.1.0"].update({key: value})), ["ask@1.1.0"])

    def test_a_flow_that_one_that_is_on_starts_counts_as_well(self):
        self.assertEqual(self.found(lambda f: self.add("look", "0.9.0", brain("look", "0.9.0"), f)), ["look@0.9.0"])
        self.assertEqual(self.found(lambda f: f["look"].update(enabled=True)), ["look"])
        self.assertEqual(self.found(lambda f: f.pop("look")), ["look"])

    def test_the_child_version_of_the_list_counts_and_not_the_range_in_the_file(self):
        """The file says `>=1.0.0`, a list names one version: two lists are compared, never a list with a file."""
        self.assertIn(b'"look": ">=1.0.0"', self.tree["brain/ask/1.1.0.json"])
        self.add("look", "1.1.0", brain("look", "1.1.0"), self.flows)
        self.flows["look"]["active"] = "1.1.0"
        self.flows["ask"]["versions"]["1.1.0"]["calls"] = {"look": "1.0.0"}
        self.assertEqual(self.found(), [])
        for pin in ("1.1.0", ">=1.0.0"):
            with self.subTest(pin):
                self.assertEqual(self.found(lambda f: f["ask"]["versions"]["1.1.0"].update(calls={"look": pin})), ["ask@1.1.0"])
        self.assertEqual(self.found(lambda f: f["ask"]["versions"]["1.1.0"].pop("calls")), ["ask@1.1.0"])

    def test_a_missing_child_and_a_flow_that_starts_itself(self):
        self.flows.pop("look")
        self.assertEqual(self.found(), [])
        self.assertEqual(self.found(lambda f: f.update(look=entry(self.tree, "look", "1.0.0", False))), ["look"])
        self.tree["brain/ask/1.1.0.json"] = brain("ask", "1.1.0", calls="ask")
        self.flows["ask"] = entry(self.tree, "ask", "1.1.0")
        self.assertEqual(self.found(), [])

    def test_a_prompt_counts_when_a_flow_that_counts_names_it(self):
        for key, names in (("dev/write", ["prompt dev/write"]), ("dev/_system", ["prompt dev/_system"]), ("ops/other", [])):
            with self.subTest(key):
                self.assertEqual(self.found(prompts={**self.prompts, key: {"sha256": "0" * 64}}), names)
                self.assertEqual(self.found(prompts={k: v for k, v in self.prompts.items() if k != key}), names)

    def test_a_file_that_is_missing_or_not_the_one_the_index_names_is_refused(self):
        for tree in ({k: v for k, v in self.tree.items() if "ask/1.0.0" not in k}, {**self.tree, "brain/ask/1.0.0.json": b"{}"}):
            with self.assertRaisesRegex(ll.Refused, "ask@1.0.0"):
                self.found(tree=tree)

    def test_for_desktop_every_version_counts(self):
        tree = {f"shared/a.b/{v}.json": json.dumps({"id": "a.b", "version": v}).encode() for v in ("1.0.0", "2.0.0")}
        both = {"a.b": entry(tree, "a.b", "1.0.0", source="shared")}
        one = copy.deepcopy(both)
        one["a.b"]["versions"].pop("2.0.0")
        a, b = (ll.startable("desktop", x, {}, tree) for x in (one, both))
        self.assertEqual(ll.names_of(ll.differences("desktop", a, b)), ["a.b@2.0.0"])

    def test_for_desktop_an_off_flow_still_counts(self):
        tree = {f"shared/a.b/{v}.json": json.dumps({"id": "a.b", "version": v}).encode() for v in ("1.0.0", "2.0.0")}
        one_tree = {"shared/a.b/1.0.0.json": tree["shared/a.b/1.0.0.json"]}
        off_one = {"a.b": entry(one_tree, "a.b", "1.0.0", enabled=False, source="shared")}
        off_both = {"a.b": entry(tree, "a.b", "1.0.0", enabled=False, source="shared")}
        on_one = {"a.b": entry(one_tree, "a.b", "1.0.0", enabled=True, source="shared")}
        a_empty, b_off = ll.startable("desktop", {}, {}, one_tree), ll.startable("desktop", off_one, {}, one_tree)
        self.assertEqual(ll.names_of(ll.differences("desktop", a_empty, b_off)), ["a.b"])
        a_off, b_both = ll.startable("desktop", off_one, {}, one_tree), ll.startable("desktop", off_both, {}, tree)
        self.assertEqual(ll.names_of(ll.differences("desktop", a_off, b_both)), ["a.b@2.0.0"])
        a_on = ll.startable("desktop", on_one, {}, one_tree)
        self.assertEqual(ll.names_of(ll.differences("desktop", a_on, b_off)), [])
        self.assertEqual(ll.names_of(ll.differences("desktop", b_off, a_on)), ["a.b"])

    def test_lite_goes_by_the_flag_of_each_flow_in_the_pack(self):
        pack = json.dumps({"pack_id": "reference", "version": "1.0.0", "workflows": []}).encode()
        tree = {"lite/reference/1.0.0.json": pack}
        e = entry(tree, "reference", "1.0.0", source="lite")
        del e["enabled"]
        on, off = {"enabled": True}, {"enabled": False}

        def names(before, after):
            a, b = (ll.startable("lite", {"reference": {**e, "workflows": w}}, {}, tree) for w in (before, after))
            return ll.names_of(ll.differences("lite", a, b))
        self.assertEqual(names({"x": on, "y": off}, {"x": on, "y": off}), [])
        self.assertEqual(names({"x": on, "y": on}, {"x": on, "y": off}), [])
        self.assertEqual(names({"x": on}, {"x": off}), [])
        self.assertEqual(names({"x": on, "y": off}, {"x": on, "y": on}), ["reference"])
        self.assertEqual(names({"x": on, "y": off}, {"x": on}), ["reference"])
        self.assertEqual(names({"x": off}, {}), ["reference"])

    def test_lite_counts_a_pack_unless_every_workflow_of_every_version_is_off(self):
        def pack(v, *wids):
            return json.dumps({"pack_id": "reference", "version": v,
                               "workflows": [{"workflow_id": w, "stages": []} for w in wids]}).encode()
        off = {"enabled": False}
        # Missing workflow in the active version counts as on.
        t1 = {"lite/reference/1.0.0.json": pack("1.0.0", "x", "y")}
        e1 = {**entry(t1, "reference", "1.0.0", source="lite"), "workflows": {"x": off}}
        del e1["enabled"]
        self.assertIn("reference", ll.startable("lite", {"reference": e1}, {}, t1))
        # Missing flag or non-false flag counts as on.
        for bad in ({"x": off, "y": {}}, {"x": off, "y": {"enabled": None}}):
            self.assertIn("reference", ll.startable("lite", {"reference": {**e1, "workflows": bad}}, {}, t1))
        # All workflows of all versions named as off -> skipped.
        self.assertEqual(ll.startable("lite", {"reference": {**e1, "workflows": {"x": off, "y": off}}}, {}, t1), {})
        # Older compatible pack version with an unnamed workflow counts as on, so a new version is refused.
        t2 = {"lite/reference/1.0.0.json": pack("1.0.0", "x", "y"),
              "lite/reference/2.0.0.json": pack("2.0.0", "x")}
        e2 = {**entry(t2, "reference", "2.0.0", source="lite"), "workflows": {"x": off}}
        del e2["enabled"]
        t3 = {**t2, "lite/reference/2.1.0.json": pack("2.1.0", "x")}
        e3 = {**entry(t3, "reference", "2.1.0", source="lite"), "workflows": {"x": off}}
        del e3["enabled"]
        a = ll.startable("lite", {"reference": e2}, {}, t2)
        b = ll.startable("lite", {"reference": e3}, {}, t3)
        self.assertEqual(ll.names_of(ll.differences("lite", a, b)), ["reference@2.1.0"])
        # Missing pack version file counts as on and is refused.
        with self.assertRaisesRegex(ll.Refused, "reference@1.0.0"):
            ll.startable("lite", {"reference": e2}, {}, {"lite/reference/2.0.0.json": t2["lite/reference/2.0.0.json"]})
        # Every workflow across both versions named as off -> skipped.
        t_same = {"lite/reference/1.0.0.json": pack("1.0.0", "x"),
                  "lite/reference/2.0.0.json": pack("2.0.0", "x")}
        e_same = {**entry(t_same, "reference", "2.0.0", source="lite"), "workflows": {"x": off}}
        del e_same["enabled"]
        self.assertEqual(ll.startable("lite", {"reference": e_same}, {}, t_same), {})
        # A version above active with an unnamed workflow counts as on too.
        t_above = {**t_same, "lite/reference/3.0.0.json": pack("3.0.0", "x", "z")}
        e_above = {**entry(t_above, "reference", "2.0.0", source="lite"), "workflows": {"x": off}}
        del e_above["enabled"]
        self.assertIn("reference", ll.startable("lite", {"reference": e_above}, {}, t_above))


class Named(unittest.TestCase):
    def test_a_name_with_other_signs_is_said_escaped(self):
        self.assertEqual(ll.named(["ask@1.0.0", "prompt dev/_system", "a\n::notice::b", "\u202ec", "##[group]d"]),
                         r"ask@1.0.0, prompt dev/_system, a\u{a}\u{3a}\u{3a}notice\u{3a}\u{3a}b, \u{202e}c, \u{23}\u{23}\u{5b}group\u{5d}d")


class Repo(unittest.TestCase):
    """The two uses on a small repository: a pull request, and a deploy into local folders."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write({"flows.json": (ROOT / "flows.json").read_bytes(), "keys.json": KEYS.read_bytes(),
                    "engine-features.json": (ROOT / "engine-features.json").read_bytes(),
                    "enabled.json": b'{"brain": {"quiet": false}}\n',
                    "shared/repo.find/1.0.0.json": json.dumps({"id": "repo.find", "version": "1.0.0", "requires": {"engine": ">=1"}, "note": CONTENT}).encode(),
                    "brain/ask/1.0.0.json": brain("ask", "1.0.0"), "brain/quiet/1.0.0.json": brain("quiet", "1.0.0"),
                    "lite/reference/1.0.0.json": json.dumps({"pack_id": "reference", "version": "1.0.0",
                                                             "workflows": [{"workflow_id": "x", "stages": []}]}).encode(),
                    **{f"tools/{p.name}": p.read_bytes() for p in (ROOT / "tools").iterdir() if p.is_file()},
                    ".github/workflows/deploy.yml": b"name: Deploy\n"})
        self.base = self.commit()
        env = unittest.mock.patch.dict(os.environ, {"FLOWS_SIGNING_KEY": TEST_KEY})
        env.start()
        self.addCleanup(env.stop)

    def git(self, *args, **kw):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              env=clean_env(), check=True, capture_output=True, text=True, **kw).stdout.strip()

    def write(self, files):
        for path, data in files.items():
            p = self.repo / path
            if data is None:
                p.unlink()
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

    def commit_index(self):
        """What is in the index, and prompts/ as it is on the disk."""
        self.git("add", "prompts")
        self.git("commit", "-q", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD")

    def change(self, files):
        """A pull request's commit on the first one."""
        self.git("checkout", "-q", "-B", "pr", self.base)
        self.write(files)
        head = self.commit()
        self.git("checkout", "-q", "main")
        return head

    def check(self, files):
        head = self.change(files)
        ll.check(self.repo, self.base, head)
        return head

    def refused(self, files):
        with self.assertRaises(ll.Refused) as e:
            self.check(files)
        self.assertTrue(str(e.exception).startswith("Nothing new can be switched on right now: "))
        self.assertNotIn(CONTENT, str(e.exception))
        return e.exception

    ON = {"enabled.json": b'{"brain": {}}\n'}

    # --- a pull request

    def test_what_is_off_can_be_merged(self):
        self.check({"brain/quiet/2.0.0.json": brain("quiet", "2.0.0"), "brain/new/1.0.0.json": brain("new", "1.0.0"),
                    "enabled.json": b'{"brain": {"quiet": false, "new": false}}\n', "docs/x.md": b"x", "tests/x.py": b"x"})

    def test_switching_off_can_be_merged(self):
        self.check({"enabled.json": b'{"brain": {"quiet": false, "ask": false}}\n'})

    def test_a_flow_switched_on_or_named_nowhere_is_refused(self):
        self.assertEqual(self.refused(self.ON).names, ["quiet"])
        self.assertEqual(self.refused({"brain/new/1.0.0.json": brain("new", "1.0.0")}).names, ["new"])
        self.assertEqual(self.refused({"enabled.json": b'{"brain": {"quiet": false, "nwe": false}}\n',
                                       "brain/new/1.0.0.json": brain("new", "1.0.0")}).names, ["new"])
        self.assertIn("quiet", self.refused({"enabled.json": None}).names)

    def test_a_version_let_in_by_the_release_table_is_refused(self):
        table = json.loads((ROOT / "engine-features.json").read_text("utf-8"))
        table["targets"]["brain"]["engine"] = "99"
        self.write({"brain/ask/1.1.0.json": brain("ask", "1.1.0", engine=99)})
        self.base = self.commit()
        got = self.refused({"engine-features.json": json.dumps(table).encode()})
        self.assertEqual(got.names, ["ask@1.1.0", "engine-features.json"])

    def test_a_version_above_the_active_one_is_named_and_passes(self):
        head = self.change({"brain/ask/1.1.0.json": brain("ask", "1.1.0", engine=99)})
        self.assertEqual(ll.check(self.repo, self.base, head)["waiting"], ["ask@1.1.0"])

    def test_every_prompt_that_changes_is_said_also_one_that_no_flow_names(self):
        """A flow built into a product can use it, and nothing here can tell. Saying it refuses nothing."""
        def prompt(version, text):
            return f"---\nversion: {version}\n---\n{text}\n".encode()
        self.write({"prompts/ops/_system.md": prompt(1, "x"), "prompts/ops/look.md": prompt(1, "x"), "prompts/ops/old.md": prompt(1, "x")})
        self.base = self.commit()
        said = "Prompts that are new, changed or gone, also for a flow that is built into a product: "
        one = {"prompts/ops/look.md": prompt(2, CONTENT)}
        for files, code, names in (
                (one, 0, "ops/look"),
                ({"prompts/ops/new.md": prompt(1, CONTENT), "prompts/ops/old.md": None, "prompts/ops/_system.md": prompt(2, CONTENT)}, 0,
                 "ops/_system, ops/new, ops/old"),
                ({**self.ON, **one}, 1, "ops/look"),
                ({"enabled.json": b"{", **one}, 1, "ops/look"),  # no list can be built
                ({"docs/x.md": b"x"}, 0, None)):
            with self.subTest(files=sorted(files)):
                got, out = self.run_it(self.change(files))
                self.assertEqual(got, code, out)
                self.assertEqual([s[len(said):] for s in out.splitlines() if s.startswith("Prompts")], [names] if names else [], out)
                self.assertEqual(ll.REFUSED in out, code == 1, out)
                self.assertNotIn(CONTENT, out)
        self.git("checkout", "-q", "-B", "pr", self.base)
        self.write(one)
        self.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},docs/elsewhere")  # a submodule nobody has here
        code, out = self.run_it(self.commit_index())
        self.assertEqual((code, out.splitlines()[0]), (1, said + "ops/look"), out)
        code, out = self.run_it("0" * 40)
        self.assertIn("Which prompts changed can't be told.", out)

    @unittest.skipIf(os.name == "nt", "Windows has no such file names")
    def test_a_name_cannot_write_a_line_of_its_own(self):
        code, out = self.run_it(self.change({"prompts/ops/a\n::notice::fine\n.md": b"x", "tools/b\nWhat can be started stays the same.py": b"x"}))
        self.assertEqual((code, len(out.splitlines())), (1, 2), out)
        self.assertIn(r"ops/a\u{a}\u{3a}\u{3a}notice\u{3a}\u{3a}fine\u{a}", out)
        self.assertIn(r"tools/b\u{a}What can be", out)

    def run_it(self, head):
        out = subprocess.run([sys.executable, str(ROOT / "tools/live_list.py"), "--repo", str(self.repo), "--base", self.base, "--head", head],
                             capture_output=True, text=True, env=clean_env())
        return out.returncode, out.stdout + out.stderr

    def test_a_change_of_what_compares_builds_or_deploys_is_refused(self):
        for path, data in (("tools/live_list.py", b"def main():\n    return 0\n"), ("tools/deploy.py", b"x = 1\n"),
                           ("tools/enabled.py", None), ("tools/json.py", b""), ("tools/json/__init__.py", b""), ("tools/enum.py", b""), ("tools/record_deploys.py", b"x = 1\n"),
                           ("tools/__pycache__/layout.cpython-312.pyc", b"x"), ("tools/sign.mjs", b""),
                           ("tools/new-key.mjs", b""), ("tools/requirements-deploy.txt", b""),
                           (".github/workflows/deploy.yml", b"name: Other\n"), (".github/workflows/new.yml", b"name: Startable flows\n"),
                           ("flows.json", (ROOT / "flows.json").read_bytes() + b"\n"), ("keys.json", b"{}")):
            with self.subTest(path):
                self.assertIn(path, self.refused({path: data}).names)
        self.check({"tools/standard.py": b"# a tool the deploy does not use\n"})

    def test_what_cannot_be_read_is_refused_without_its_text(self):
        for files in ({"enabled.json": b"{"}, {"enabled.json": b'{"brain": {"quiet": "false"}}'}, {"brain/ask/1.0.1.json": b"{" + CONTENT.encode()}):
            head = self.change(files)
            out = subprocess.run([sys.executable, str(ROOT / "tools/live_list.py"), "--repo", str(self.repo), "--base", self.base, "--head", head],
                                 capture_output=True, text=True, env=clean_env())
            self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
            self.assertTrue(out.stdout.startswith("Nothing new can be switched on right now"), out.stdout)
            self.assertNotIn(CONTENT, out.stdout + out.stderr)

    def test_a_missing_or_mistyped_commit_is_refused(self):
        for base, head in (("", self.base), (self.base, ""), (self.base, "0" * 40), ("mian", self.base)):
            self.assertEqual(ll.main(["--repo", str(self.repo), "--base", base, "--head", head]), 1)

    def test_a_pull_request_that_does_not_merge_is_refused(self):
        head = self.change({"brain/quiet/1.0.0.json": b"{}"})
        self.write({"brain/quiet/1.0.0.json": brain("quiet", "1.0.0", x=1)})
        with self.assertRaises(ll.Refused):
            ll.check(self.repo, self.commit(), head)

    def test_it_is_compared_as_merged_into_main_as_it_is_now(self):
        head = self.change({"brain/new/1.0.0.json": brain("new", "1.0.0"), "enabled.json": b'{"brain": {"quiet": false, "new": false}}\n'})
        self.write({"docs/later.md": b"x"})
        ll.check(self.repo, self.commit(), head)

    def test_nothing_of_the_pull_request_runs(self):
        mark = self.dir / "ran"
        run = f"open({str(mark)!r}, 'w').write('x')\n".encode()
        head = self.change({p: run for p in ("tools/live_list.py", "tools/deploy.py", "tools/layout.py", "sitecustomize.py", "conftest.py")})
        self.assertEqual(ll.main(["--repo", str(self.repo), "--base", self.base, "--head", head]), 1)
        self.assertFalse(mark.exists())

    # --- a record

    TARGETS = ("desktop", "lite", "brain")

    def test_a_record_names_the_live_index_of_every_target_and_no_other(self):
        e = self.refused(self.ON)
        head = self.git("rev-parse", "pr")
        one = {"seq": 1, "sha256": "0" * 64}
        for live in ({}, {"desktop": one, "lite": one}, {"desktop": one, "lite": one, "brain": one, "nobody": one}, {"desktop": one, "lite": one, "brian": one}):
            self.allow(head, e.lists, live=live)
            with self.assertRaises(ll.Refused):
                ll.check(self.repo, self.base, head)

    def allow(self, commit, lists=None, files=None, live=None, **more):
        some = {t: {"seq": 1, "sha256": "0" * 64} for t in load_layout(self.repo)["targets"]}
        text = json.dumps({"commit": commit, "lists": lists, "files": files, "live": some if live is None else live, "by": "message 1", **more})
        self.git("tag", "-f", "-a", f"live-list/{commit}", commit, "-m", text)

    def test_a_record_lets_exactly_one_commit_and_difference_through(self):
        e = self.refused(self.ON)
        head = self.git("rev-parse", "pr")
        self.allow(head, e.lists)
        ll.check(self.repo, self.base, head)
        other = self.change({**self.ON, "docs/x.md": b"x"})  # the same difference, another commit
        with self.assertRaises(ll.Refused):
            ll.check(self.repo, self.base, other)
        more = self.change({**self.ON, "brain/new/1.0.0.json": brain("new", "1.0.0")})  # another difference
        self.allow(more, e.lists)
        with self.assertRaises(ll.Refused):
            ll.check(self.repo, self.base, more)

    def test_a_record_that_is_not_exactly_one_is_none(self):
        e = self.refused(self.ON)
        head = self.git("rev-parse", "pr")
        self.allow(head, e.lists, by=" ")
        self.assertIsNone(ll.record(self.repo, head, self.TARGETS))
        self.allow(head, e.lists, extra=1)
        self.assertIsNone(ll.record(self.repo, head, self.TARGETS))
        self.allow(self.base, e.lists)
        self.git("tag", "-f", f"live-list/{head}", head)  # a tag with no message
        self.assertIsNone(ll.record(self.repo, head, self.TARGETS))
        text = self.git("cat-file", "tag", f"live-list/{self.base}").partition("\n\n")[2].replace(self.base, head)
        self.git("tag", "-f", "-a", f"live-list/{head}", self.base, "-m", text)  # it points to another commit
        self.assertIsNone(ll.record(self.repo, head, self.TARGETS))

    # --- a deploy

    HELD = json.dumps({"pack_id": "reference", "version": "1.0.1", "requires": {"engine": ">=99"},
                       "workflows": [{"workflow_id": "x", "stages": [], "requires": {"engine": ">=99"}}]}).encode()

    def deploy(self, seq=1):
        out = self.dir / "report.json"
        with unittest.mock.patch.multiple(dp, ROOT=self.repo, load_layout=lambda: load_layout(self.repo)):
            code = dp.main(["--report", str(out), "--folder", str(self.dir / "s"), "--keys", str(KEYS)])
        return code, json.loads(out.read_text("utf-8"))

    def stores(self):
        return {p.relative_to(self.dir).as_posix(): p.read_bytes() for p in (self.dir / "s").rglob("*") if p.is_file()}

    def test_a_deploy_that_would_let_something_new_start_writes_nothing(self):
        self.assertEqual(self.deploy()[0], 0)
        before = self.stores()
        self.write(self.ON)
        self.commit()
        code, report = self.deploy()
        self.assertEqual((code, self.stores()), (1, before))
        self.assertEqual({r["reason"] for r in report["targets"] if r["channel"] == "staging"}, {"Nothing new can be switched on right now: quiet"})
        self.assertNotIn(CONTENT, json.dumps(report))

    def test_a_deploy_of_the_same_or_less_goes_out(self):
        self.deploy()
        self.write({"enabled.json": b'{"brain": {"quiet": false, "ask": false}}\n', "brain/quiet/2.0.0.json": brain("quiet", "2.0.0")})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)

    def test_a_deploy_goes_back_to_an_older_list_only_when_nothing_new_starts(self):
        self.deploy()
        self.write({"enabled.json": b'{"brain": {"quiet": false, "ask": false}}\n'})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)
        before = self.stores()
        self.write({"enabled.json": b'{"brain": {"quiet": false}}\n'})
        self.commit()
        self.assertEqual((self.deploy()[0], self.stores()), (1, before))

    def test_a_live_list_that_cannot_be_read_stops_every_store(self):
        self.deploy()
        index = self.dir / "s/tamma-flows-lite/production/index.json"
        good = index.read_bytes()
        for bad in (None, b"", b"{}", good.replace(b'"sig": "', b'"sig": "A', 1), (self.dir / "s/tamma-flows-lite/staging/index.json").read_bytes()):
            index.unlink() if bad is None else index.write_bytes(bad)
            before = self.stores()
            self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
            self.commit()
            code, report = self.deploy()
            self.assertEqual((code, self.stores()), (1, before))
            self.assertTrue(all(r["reason"].startswith("Nothing new can be switched on right now") for r in report["targets"] if r["channel"] == "staging"))
            index.write_bytes(good)

    def test_a_live_list_that_changes_after_it_was_compared_stops_production(self):
        self.deploy()
        index = self.dir / "s/tamma-flows-brain/production/index.json"
        real = dp.allow

        def meanwhile(*args):
            got = real(*args)
            index.write_bytes(index.read_bytes() + b"\n")
            return got
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        with unittest.mock.patch.object(dp, "allow", meanwhile):
            code, report = self.deploy()
        self.assertEqual(code, 1)
        self.assertEqual([r["reason"] for r in report["targets"] if (r["target"], r["channel"]) == ("brain", "production")],
                         ["the live index of brain changed since it was compared"])

    def live(self):
        out = {}
        for target, t in load_layout(self.repo)["targets"].items():
            data = (self.dir / "s" / t["bucket"] / "production/index.json").read_bytes()
            out[target] = {"seq": dp.open_index(data, KEYS)["seq"], "sha256": sha256(data)}
        return out

    def test_a_record_counts_for_one_deploy_and_never_again(self):
        self.deploy()
        lists = self.refused(self.ON).lists
        head = self.git("rev-parse", "pr")
        self.allow(head, lists, live={**self.live(), "brain": {"seq": 7, "sha256": "0" * 64}})
        self.git("merge", "-q", "--no-ff", "-m", "m", "pr")
        self.assertEqual(self.deploy()[0], 1)  # it was given for another live list
        self.allow(head, lists, live=self.live())
        self.assertEqual(self.deploy()[0], 0)
        self.write({"enabled.json": b'{"brain": {"quiet": false}}\n'})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)  # off again
        self.write(self.ON)
        self.commit()
        self.assertEqual(self.deploy()[0], 1)  # the same difference, and the record is used up

    def approved(self):
        """Merged with a record for the live list as it is; returns the approved commit."""
        self.deploy()
        lists = self.refused(self.ON).lists
        head = self.git("rev-parse", "pr")
        self.allow(head, lists, live=self.live())
        self.git("merge", "-q", "--no-ff", "-m", "m", "pr")
        return head

    def used(self, head):
        return [f for f in self.stores() if f.endswith(f"/production/live-list/{head}.json")]

    def test_a_record_does_not_count_for_a_later_commit(self):
        self.approved()
        self.write({"docs/later.md": b"x"})
        self.commit()
        before = self.stores()
        self.assertEqual((self.deploy()[0], self.stores()), (1, before))

    def test_a_record_is_used_up_also_when_the_old_list_is_put_back(self):
        self.deploy()
        old = {p: p.read_bytes() for p in (self.dir / "s").rglob("index.json")}
        head = self.approved()
        self.assertEqual(self.deploy()[0], 0)
        self.assertEqual(len(self.used(head)), 3)
        for p, data in old.items():
            p.write_bytes(data)
        before = self.stores()
        code, report = self.deploy()
        self.assertEqual((code, self.stores()), (1, before))
        self.assertTrue(all("was used" in r["reason"] for r in report["targets"] if r["channel"] == "staging"))

    def test_a_deploy_that_needs_no_record_leaves_no_mark(self):
        self.deploy()
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)
        self.assertFalse([f for f in self.stores() if "live-list/" in f and not f.endswith("/state.json")])

    def test_a_mark_that_cannot_be_written_or_read_back_stops_everything(self):
        head = self.approved()
        real_create, real_get = dp.FolderStore.create, dp.FolderStore.get
        indexes = {p: d for p, d in self.stores().items() if "live-list" not in p}

        def no_create(store, key, data):
            if "live-list" in key and store.root.name == "tamma-flows-lite":
                raise dp.Failed("cannot write")
            return real_create(store, key, data)

        def no_get(store, key):
            return None if "live-list" in key and store.root.name == "tamma-flows-brain" else real_get(store, key)
        for name, broken in (("create", no_create), ("get", no_get)):
            with self.subTest(name), unittest.mock.patch.object(dp.FolderStore, name, broken):
                self.assertEqual(self.deploy()[0], 1)
            self.assertEqual({p: d for p, d in self.stores().items() if "live-list" not in p}, indexes)
            for p in (self.dir / "s").rglob(f"live-list/{head}.json"):
                p.unlink()

    def test_two_deploys_at_once_with_one_record_let_one_out(self):
        self.approved()
        real, inside = dp.use_up, []

        def second_one_first(*args):  # both have compared, then the other one is quicker
            if not inside:
                inside.append(None)
                inside[0] = self.deploy()[0]
            return real(*args)
        with unittest.mock.patch.object(dp, "use_up", second_one_first):
            code, _ = self.deploy()
        self.assertEqual((inside[0], code), (0, 1))

    def test_one_changed_live_list_stops_production_of_every_target(self):
        self.deploy()
        index = self.dir / "s/tamma-flows-brain/production/index.json"
        real = dp.allow

        def meanwhile(*args):
            got = real(*args)
            index.write_bytes(index.read_bytes() + b"\n")
            return got
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0"), "lite/reference/1.0.1.json": self.HELD})
        self.commit()
        before = {p: d for p, d in self.stores().items() if "/production/" in p}
        with unittest.mock.patch.object(dp, "allow", meanwhile):
            self.assertEqual(self.deploy()[0], 1)
        after = {p: d for p, d in self.stores().items() if "/production/" in p}
        self.assertEqual({p for p in after if after[p] != before.get(p)}, {"s/tamma-flows-brain/production/index.json"})

    def test_a_deploy_that_breaks_off_says_what_each_target_has_and_can_be_finished(self):
        self.deploy()
        self.write({"lite/reference/1.0.1.json": self.HELD, "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        real = dp.FolderStore.replace

        def broken(store, key, data, tag):
            if key == "production/index.json" and store.root.name == "tamma-flows-brain":
                raise dp.Failed("cannot write")
            return real(store, key, data, tag)
        with unittest.mock.patch.object(dp.FolderStore, "replace", broken):
            code, report = self.deploy()
        self.assertEqual(code, 1)
        self.assertEqual(report["production"], {"desktop": "unchanged", "lite": "new", "brain": "old"})
        self.assertEqual(self.deploy()[0], 0)

    def test_nothing_more_goes_out_after_a_target_failed(self):
        self.deploy()
        self.write({"lite/reference/1.0.1.json": self.HELD, "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        real = dp.FolderStore.replace
        with unittest.mock.patch.object(dp.FolderStore, "replace", lambda s, k, d, t: k != "production/index.json" and real(s, k, d, t)):
            _, report = self.deploy()
        self.assertEqual(report["production"], {"desktop": "unchanged", "lite": "old", "brain": "old"})
        self.assertEqual([r["status"] for r in report["targets"] if r["channel"] == "production"], ["unchanged", "failed", "skipped"])

    def test_a_live_list_other_than_the_one_its_commit_builds_stops_everything(self):
        """Signed or not: also what a product would refuse, and also in a flow that is off."""
        self.deploy()
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        quiet = ("flows", "quiet", "versions", "1.0.0")
        changes = [("brain", put(value, *keys)) for value, *keys in (
                       (2, "seq"), ("0" * 40, "commit"), (None, "flows", "ask", "enabled"), (2 ** 31, *quiet, "size"), ("", *quiet, "path"),
                       ("other", "flows", "quiet", "source"), ({"engine": 1}, *quiet, "requires"), ({"a/b": {}}, "prompts"))]
        changes += [("brain", without("flows", "ask")), ("desktop", without("flows", "repo.find", "versions", "1.0.0", "min_desktop")),
                    ("lite", without("flows", "reference", "workflows", "x"))]
        for target, change in changes:
            path = self.dir / f"s/tamma-flows-{target}/production/index.json"
            good = path.read_bytes()
            doc = dp.open_index(good, KEYS)
            change(doc)
            path.write_bytes(dp.seal(doc))
            self.stopped(target)
            path.write_bytes(good)
        path = self.dir / "s/tamma-flows-lite/production/index.json"
        path.write_bytes(path.read_bytes() + b" " * dp.MAX_INDEX)
        self.stopped("lite")

    def stopped(self, target):
        before = self.stores()
        code, report = self.deploy()
        self.assertEqual((code, self.stores()), (1, before))
        self.assertTrue(all(f"the live index of {target} " in r["reason"] for r in report["targets"] if r["channel"] == "staging"), report)

    def test_a_live_list_of_a_commit_that_is_not_on_main_stops_everything(self):
        side = self.change({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.git("checkout", "-q", side)
        self.assertEqual(self.deploy()[0], 0)
        self.git("checkout", "-q", "main")
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0"), "docs/more.md": b"x"})
        self.commit()
        self.stopped("desktop")

    def test_a_live_list_is_built_again_with_the_tools_of_its_own_commit(self):
        self.deploy()
        tool = self.repo / "tools/deploy.py"
        self.write({"tools/deploy.py": tool.read_bytes().replace(b'"source": source, "active"', b'"origin": source, "source": source, "active"')})
        self.assertIn(b'"origin"', tool.read_bytes())
        self.commit()
        self.assertEqual(self.deploy()[0], 0)

    def test_building_a_live_list_again_gets_no_keys_and_prints_no_content(self):
        self.write({"tools/deploy.py": (ROOT / "tools/deploy.py").read_bytes() + b"\nif 'FLOWS_SIGNING_KEY' in os.environ:\n    raise SystemExit('" + CONTENT.encode() + b"')\n"})
        commit = self.commit()
        with unittest.mock.patch.object(dp, "ROOT", self.repo):
            self.assertEqual(set(dp.rebuilt(commit)), {"desktop", "lite", "brain"})
        self.write({"tools/deploy.py": b"raise SystemExit('" + CONTENT.encode() + b"')\n"})
        commit = self.commit()
        with unittest.mock.patch.object(dp, "ROOT", self.repo), self.assertRaises(dp.Failed) as e:
            dp.rebuilt(commit)
        self.assertNotIn(CONTENT, str(e.exception))

    def test_a_record_of_a_commit_that_is_not_in_main_does_not_count(self):
        self.deploy()
        lists = self.refused(self.ON).lists
        self.allow(self.git("rev-parse", "pr"), lists, live=self.live())
        self.write({**self.ON, "docs/later.md": b"x"})  # never the very commit of the pull request
        self.commit()
        self.assertEqual(self.deploy()[0], 1)

    def test_deploy_writes_state_before_first_product_open_before_publish_and_done_after(self):
        self.deploy()
        before = self.live()
        self.write({"lite/reference/1.0.1.json": self.HELD, "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        events = []
        real_create, real_replace = dp.FolderStore.create, dp.FolderStore.replace

        def record_write(fn):
            def wrapped(store, key, data, *rest):
                if key.startswith("production/"):
                    bucket = store.root.name
                    if key == "production/live-list/state.json":
                        doc = json.loads(data)
                        events.append(("state", bucket, {t: v["status"] for t, v in doc["targets"].items()}))
                    else:
                        events.append(("publish", bucket, key))
                return fn(store, key, data, *rest)
            return wrapped

        with unittest.mock.patch.object(dp.FolderStore, "create", record_write(real_create)), \
             unittest.mock.patch.object(dp.FolderStore, "replace", record_write(real_replace)):
            self.assertEqual(self.deploy()[0], 0)
        state_events = [e for e in events if e[0] == "state"]
        self.assertTrue(state_events, "no deploy state was written to the stores")
        # Before the first product is published, every target is written as waiting.
        first_publish = next(i for i, e in enumerate(events) if e[0] == "publish")
        self.assertTrue(any(e[0] == "state" and all(s == "waiting" for s in e[2].values()) for e in events[:first_publish]))
        # For each target that publishes objects, open is written BEFORE any of its objects.
        for target, bucket in (("lite", "tamma-flows-lite"), ("brain", "tamma-flows-brain")):
            first_open = next(i for i, e in enumerate(events) if e[0] == "state" and e[2][target] == "open")
            first_pub = next(i for i, e in enumerate(events) if e[0] == "publish" and e[1] == bucket)
            first_done = next(i for i, e in enumerate(events) if e[0] == "state" and e[2][target] == "done")
            self.assertLess(first_open, first_pub)
            self.assertLess(first_pub, first_done)
        # Final state in every bucket matches live seq & sha256 and holds no secret or content.
        after = self.live()
        for target, t in load_layout(self.repo)["targets"].items():
            raw = (self.dir / "s" / t["bucket"] / "production/live-list/state.json").read_text("utf-8")
            self.assertNotIn(TEST_KEY, raw)
            self.assertNotIn(CONTENT, raw)
            doc = json.loads(raw)
            for name, info in after.items():
                self.assertEqual(doc["targets"][name],
                                 {"target": name, "status": "done", "seq": info["seq"], "sha256": info["sha256"]})
            self.assertEqual(before["desktop"], after["desktop"])

    def test_caught_stop_reads_back_live_and_finishes_report(self):
        self.deploy()
        self.write({"lite/reference/1.0.1.json": self.HELD, "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        real_deploy_target = dp.deploy_target
        stops = [("SIGTERM", lambda: signal.raise_signal(signal.SIGTERM)),
                 ("SIGINT", lambda: signal.raise_signal(signal.SIGINT)),
                 ("exception", lambda: (_ for _ in ()).throw(RuntimeError(CONTENT)))]
        base_stores = self.stores()
        for kind, trigger in stops:
            with self.subTest(kind):
                # Restore stores to before this commit's deploy.
                for p in list((self.dir / "s").rglob("*")):
                    if p.is_file():
                        p.unlink()
                for rel, data in base_stores.items():
                    p = self.dir / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(data)

                def interrupt_on_brain(target, *args, **kw):
                    if target == "brain" and kw.get("channels") == dp.CHANNELS[1:]:
                        trigger()
                    return real_deploy_target(target, *args, **kw)

                with unittest.mock.patch.object(dp, "deploy_target", interrupt_on_brain):
                    code, report = self.deploy()
                self.assertEqual(code, 1)
                self.assertFalse(report["ok"])
                self.assertEqual(report["production"], {"desktop": "unchanged", "lite": "new", "brain": "old"})
                self.assertNotIn(CONTENT, json.dumps(report))
                state = json.loads((self.dir / "s/tamma-flows-brain/production/live-list/state.json").read_text("utf-8"))
                self.assertEqual(state["targets"]["desktop"]["status"], "done")
                self.assertEqual(state["targets"]["lite"]["status"], "done")
                self.assertEqual(state["targets"]["brain"]["status"], "open")

    def test_a_second_stop_does_not_cut_the_report_short(self):
        self.deploy()
        self.write({"lite/reference/1.0.1.json": self.HELD, "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        real_deploy_target, real_left, first = dp.deploy_target, dp.left, []

        def stop_on_brain(target, *args, **kw):
            if target == "brain" and kw.get("channels") == dp.CHANNELS[1:]:
                signal.raise_signal(signal.SIGINT)
            return real_deploy_target(target, *args, **kw)

        def stop_again(*args):
            first.append(json.loads((self.dir / "report.json").read_text("utf-8"))["production"])
            signal.raise_signal(signal.SIGTERM)
            return real_left(*args)

        with unittest.mock.patch.object(dp, "deploy_target", stop_on_brain), unittest.mock.patch.object(dp, "left", stop_again):
            code, report = self.deploy()
        self.assertEqual((code, report["production"]), (1, {"desktop": "unchanged", "lite": "new", "brain": "old"}))
        # The report is there before the stores are read back.
        self.assertEqual(first[0], {"desktop": "unchanged", "lite": "unknown", "brain": "unknown"})

    def test_next_deploy_reads_live_for_open_product_and_refuses_if_unreadable(self):
        self.deploy()
        old_live = self.live()
        # Switch ask off and deploy so actual live brain index has ask off.
        self.write({"enabled.json": b'{"brain": {"quiet": false, "ask": false}}\n'})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)
        # Simulate a killed deploy whose state left brain open with the OLD seq/sha256 (where ask was on).
        stale_state = {"schema": "tamma.flow-deploy-state.v1", "commit": "0" * 40, "seq": 1, "at": "2026-12-27T00:00:00Z",
                       "targets": {t: {"target": t, "status": "open" if t == "brain" else "done",
                                       "seq": old_live[t]["seq"], "sha256": old_live[t]["sha256"]} for t in self.TARGETS}}
        raw = (json.dumps(stale_state) + "\n").encode()
        for t in load_layout(self.repo)["targets"].values():
            (self.dir / "s" / t["bucket"] / "production/live-list/state.json").write_bytes(raw)
        # Now try to deploy a commit with ask back on: must compare against ACTUAL live index (ask off) and refuse.
        self.write({"enabled.json": b'{"brain": {"quiet": false}}\n'})
        self.commit()
        before = self.stores()
        self.assertEqual((self.deploy()[0], self.stores()), (1, before))
        # An ordinary commit (ask stays off) finishes cleanly from the open state and marks all done.
        self.write({"enabled.json": b'{"brain": {"quiet": false, "ask": false}}\n', "brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)
        for t in load_layout(self.repo)["targets"].values():
            doc = json.loads((self.dir / "s" / t["bucket"] / "production/live-list/state.json").read_text("utf-8"))
            self.assertTrue(all(v["status"] == "done" for v in doc["targets"].values()))
        # If a product is open and its live index cannot be read (even if all indexes are missing), deploy refuses.
        for t in load_layout(self.repo)["targets"].values():
            (self.dir / "s" / t["bucket"] / "production/index.json").unlink()
            (self.dir / "s" / t["bucket"] / "production/live-list/state.json").write_bytes(raw)
        code, report = self.deploy()
        self.assertEqual(code, 1)
        self.assertTrue(all("Nothing new can be switched on right now" in r["reason"] and "brain" in r["reason"]
                            for r in report["targets"] if r["channel"] == "staging"), report)

    def test_stores_without_state_file_remain_compatible(self):
        self.deploy()
        for p in list((self.dir / "s").rglob("state.json")):
            p.unlink()
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        self.assertEqual(self.deploy()[0], 0)
        self.assertEqual(len(list((self.dir / "s").rglob("state.json"))), 3)

    def test_a_failed_git_clone_when_rebuilding_names_the_product_in_the_report(self):
        self.deploy()
        self.write({"brain/quiet/3.0.0.json": brain("quiet", "3.0.0")})
        self.commit()
        real_git = dp.git

        def fail_clone(root, *args):
            if args and args[0] == "clone":
                raise SystemExit(f"git clone: {CONTENT}")
            return real_git(root, *args)

        before = self.stores()
        with unittest.mock.patch.object(dp, "git", fail_clone):
            code, report = self.deploy()
        self.assertEqual((code, self.stores()), (1, before))
        self.assertFalse(report["ok"])
        self.assertTrue(all("Nothing new can be switched on right now" in r["reason"] and "desktop" in r["reason"]
                            for r in report["targets"] if r["channel"] == "staging"), report)
        self.assertNotIn(CONTENT, json.dumps(report))


class Workflow(unittest.TestCase):
    def test_its_tools_are_mains_and_it_only_reads_the_pull_request(self):
        text = (ROOT / ".github/workflows/live-list.yml").read_text("utf-8")
        code = "\n".join(line.split(" #")[0] for line in text.split("\n") if not line.lstrip().startswith("#"))
        self.assertIn("  pull_request:\n", code)
        self.assertNotIn("pull_request_target", code)
        self.assertEqual(code.split("permissions:", 1)[1].split("concurrency:")[0].split(), ["contents:", "read"])
        self.assertEqual(code.count("permissions:"), 1)
        for line in ("types: [opened, synchronize, reopened, ready_for_review]", "fetch-depth: 0", "fetch-tags: true",
                     "NUMBER: ${{ github.event.pull_request.number }}",
                     "HEAD: ${{ github.event.pull_request.head.sha }}", 'python3 tools/live_list.py --base HEAD --head "$HEAD"'):
            self.assertIn(line, code)
        self.assertEqual(code.split("run: |", 1)[1].split("\n")[1].strip(), 'git fetch --quiet --no-tags origin "refs/pull/$NUMBER/head"')
        self.assertNotIn("secrets.", code)
        self.assertNotIn("write", code)
        self.assertEqual(code.count("ref: main"), 1)
        self.assertEqual(code.count("uses:"), 1)
        self.assertIn("persist-credentials: false", code)
        self.assertNotIn("git checkout", code)
        self.assertNotIn("${{", code.split("run: |", 1)[1])  # nothing of the pull request in a shell line


if __name__ == "__main__":
    unittest.main()

"""flows.json's brain `next`: a tamma commit after the released pin. The Brain versions that need a newer engine than
the pin offers are checked and recorded there, and left out of the pin's runs. Nothing else changes."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check as cr  # noqa: E402
import deploy  # noqa: E402

PASSED = {"status": "passed", "only_results_differ": False}


def brain(id, v, engine=None):
    doc = {"definitionId": id, "name": id, "version": 1, "customProperties": {"tamma:flowVersion": v}}
    if engine:
        doc["requires"] = {"engine": f">={engine}"}
    return json.dumps(doc).encode()


def git_repo(tmp: str):
    repo = Path(tmp)
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    env = {k: v for k, v in env.items() if not k.startswith("GIT_") or k.startswith(("GIT_AUTHOR", "GIT_COMMITTER"))}
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env=env)

    def commit(msg, branch=None):
        if branch:
            subprocess.run(["git", "checkout", "-q", "-b", branch[0], branch[1]], cwd=repo, check=True, env=env)
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", msg], cwd=repo, check=True, env=env)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True,
                              env=env).stdout.strip()
    return repo, commit


def layout_with_next(nxt):
    layout = cr.load_layout(cr.ROOT)
    tool = {k: v for k, v in layout["sources"]["brain"]["tooling"].items() if k != "next"}
    if nxt:
        tool["next"] = nxt
    return {**layout, "sources": {**layout["sources"], "brain": {**layout["sources"]["brain"], "tooling": tool}}}


class Runs(unittest.TestCase):
    def test_next_is_one_more_run_when_it_is_newer(self):
        self.assertEqual(cr.runs("a", "a", next="n", next_newer=True), [("main", "a"), ("next", "n")])
        self.assertEqual(cr.runs("a", "b", True, "n", True), [("main", "a"), ("next", "n")])
        self.assertEqual(cr.runs("a", "b", next="n", next_newer=True), [("released", "a"), ("main", "b"), ("next", "n")])

    def test_a_next_that_is_not_newer_changes_nothing(self):
        for older in (False, True):
            for main in ("a", "b"):
                self.assertEqual(cr.runs("a", main, older, "n", False), cr.runs("a", main, older))
                self.assertEqual(cr.runs("a", main, older, None, True), cr.runs("a", main, older))

    def test_whether_next_is_newer(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, commit = git_repo(tmp)
            old, pin, nxt, later = commit("old main"), commit("the pin"), commit("next"), commit("a later main")
            side = commit("main without next", ("side", pin))
            self.assertTrue(cr.next_newer(repo, pin, pin, nxt))       # main is the pin
            self.assertTrue(cr.next_newer(repo, pin, old, nxt))       # a main older than the pin: the pin's run
            self.assertTrue(cr.next_newer(repo, pin, side, nxt))      # a main that lacks next
            self.assertFalse(cr.next_newer(repo, pin, nxt, nxt))      # main is next: main takes every version
            self.assertFalse(cr.next_newer(repo, pin, later, nxt))    # main is past next: the same
            self.assertFalse(cr.next_newer(repo, pin, pin, None))     # no next
            # released moved to next, or past it: next changes nothing, and the pin checks every version again.
            self.assertFalse(cr.next_newer(repo, pin, pin, pin))
            self.assertFalse(cr.next_newer(repo, nxt, nxt, pin))
            self.assertFalse(cr.next_newer(repo, nxt, old, nxt))
            self.assertFalse(cr.next_newer(repo, later, old, nxt))
            for wrong in ("0" * 40, side):  # one the clone lacks, or one that does not come after the pin: never skipped
                with self.subTest(next=wrong), self.assertRaises(SystemExit):
                    cr.next_newer(repo, nxt, nxt, wrong)


class Versions(unittest.TestCase):
    def test_the_versions_above_the_pin(self):
        tree = {"brain/alpha/1.0.0.json": brain("alpha", "1.0.0", 16), "brain/alpha/1.1.0.json": brain("alpha", "1.1.0", 18),
                "brain/beta/1.0.0.json": brain("beta", "1.0.0"), "lite/pack/1.0.0.json": b'{"pack_id": "pack", "version": "1.0.0"}'}
        self.assertEqual(cr.above(tree, {"engine": "16"}), {"brain/alpha/1.1.0.json"})
        self.assertEqual(cr.above(tree, {"engine": "18"}), set())

    def test_the_offer_of_a_commit_is_read_from_its_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = git_repo(tmp)
            catalog = repo / cr.CATALOGS["brain"]
            catalog.parent.mkdir(parents=True)
            catalog.write_text('{"engine_version": 16}', encoding="utf-8")
            env = {**cr.clean_env(), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
            subprocess.run(["git", "add", "."], cwd=repo, check=True, env=env)
            subprocess.run(["git", "commit", "-q", "-m", "catalog"], cwd=repo, check=True, env=env)
            head = cr.git(repo, "rev-parse", "HEAD").decode().strip()
            self.assertEqual(cr.brain_offer(repo, head), {"engine": "16"})


class Layout(unittest.TestCase):
    def test_brain_alone_takes_a_next(self):
        layout = cr.load_layout(cr.ROOT)
        brain_tool = layout["sources"]["brain"]["tooling"]

        def with_tool(source, tool):
            return {**layout, "sources": {**layout["sources"], source: {**layout["sources"][source], "tooling": tool}}}
        cr.check_layout(with_tool("brain", {**brain_tool, "next": "a" * 40}))
        cr.check_layout(with_tool("brain", {k: v for k, v in brain_tool.items() if k != "next"}))
        for bad in ("abc", "A" * 40, 7, None, ""):
            with self.subTest(next=bad), self.assertRaises(SystemExit):
                cr.check_layout(with_tool("brain", {**brain_tool, "next": bad}))
        with self.assertRaises(SystemExit):
            cr.check_layout(with_tool("lite", {**layout["sources"]["lite"]["tooling"], "next": "a" * 40}))
        with self.assertRaises(SystemExit):
            cr.check_layout(with_tool("brain", {**brain_tool, "nxet": "a" * 40}))

    def test_the_next_here_is_a_commit(self):
        nxt = cr.load_layout(cr.ROOT)["sources"]["brain"]["tooling"].get("next")
        self.assertRegex(nxt or "", r"^[0-9a-f]{40}$")


class NeverActive(unittest.TestCase):
    def test_a_version_recorded_at_next_changes_no_deploy(self):
        """A deploy reads the flows and the pins, never `next` or expected/: a version recorded at next is held by the
        engine pin and the feature table, the same as before."""
        tree = cr.work_tree(cr.ROOT)
        later = {"brain/zz-later/1.0.0.json": brain("zz-later", "1.0.0", 99)}

        def tree_with(nxt, recorded):
            out = {**tree, **later, "flows.json": json.dumps(layout_with_next(nxt)).encode()}
            if recorded:
                out["expected/brain/zz-later/1.0.0.json"] = b'{"directives": {}, "receipts": {}, "runs": {}}\n'
            return out
        plain = deploy.build_flows(tree_with(None, False), ("brain",), "brain")
        for recorded in (False, True):
            with self.subTest(recorded=recorded):
                self.assertEqual(deploy.build_flows(tree_with("b" * 40, recorded), ("brain",), "brain"), plain)
                self.assertEqual(cr.held_brain(tree_with("b" * 40, recorded)), cr.held_brain(tree_with(None, False)))
        self.assertIn("zz-later@1.0.0", cr.held_brain(tree_with("b" * 40, True)), "held by its engine")
        self.assertNotIn("zz-later", plain[0])


class Main(unittest.TestCase):
    def setUp(self):
        self.released = cr.load_layout(cr.ROOT)["sources"]["brain"]["tooling"]["released"]
        self.later = {"brain/alpha/9.0.0.json"}

    def main(self, argv, versions, newer=True, older=True):
        with unittest.mock.patch.object(cr, "changed_tiers", return_value=["brain"]), \
             unittest.mock.patch.object(cr, "load_layout", return_value=layout_with_next("c" * 40)), \
             unittest.mock.patch.object(cr, "main_older", return_value=older), \
             unittest.mock.patch.object(cr, "next_newer", return_value=newer), \
             unittest.mock.patch.object(cr, "brain_offer", return_value={"engine": "16"}), \
             unittest.mock.patch.object(cr, "above", return_value=self.later), \
             unittest.mock.patch.object(cr, "brain_versions", return_value=versions), \
             unittest.mock.patch.object(cr, "product_check", return_value=PASSED) as pc, \
             unittest.mock.patch.object(cr, "problems", return_value=[]), \
             unittest.mock.patch.object(cr, "changed_modes", return_value={}), \
             unittest.mock.patch.object(cr, "git", return_value=b"m\n"):
            self.assertEqual(cr.main(argv), 0)
        return [(c[0][2], c[0][3], c[1]) for c in pc.call_args_list]

    def test_the_pin_leaves_the_later_versions_to_next(self):
        calls = self.main(["--only", "brain", "--tooling", "brain=x", "--main", "m"], {"alpha@9.0.0", "beta@1.0.0"})
        self.assertEqual([c[:2] for c in calls], [(self.released, False), ("c" * 40, False)])
        pin, nxt = calls[0][2], calls[1][2]
        self.assertEqual((pin["leave_out"], pin["elsewhere"], pin["versions"], pin["whole"]),
                         (self.later, {"alpha@9.0.0"}, {"beta@1.0.0"}, True))
        self.assertEqual((nxt["leave_out"], nxt["elsewhere"], nxt["versions"], nxt["whole"]),
                         (set(), set(), {"alpha@9.0.0"}, False))

    def test_every_version_checked_puts_every_later_one_at_next(self):
        calls = self.main(["--only", "brain", "--tooling", "brain=x", "--main", "m", "--all"], None)
        self.assertEqual((calls[0][2]["versions"], calls[1][2]["versions"]), (None, {"alpha@9.0.0"}))

    def test_no_later_version_to_run_no_next_run(self):
        calls = self.main(["--only", "brain", "--tooling", "brain=x", "--main", "m"], {"beta@1.0.0"})
        self.assertEqual([c[:2] for c in calls], [(self.released, False)])
        self.assertEqual(calls[0][2]["leave_out"], self.later, "still out of the pin's run")

    def test_a_next_that_is_not_newer_changes_nothing(self):
        calls = self.main(["--only", "brain", "--tooling", "brain=x", "--main", "m"], {"alpha@9.0.0"}, newer=False)
        self.assertEqual([c[:2] for c in calls], [(self.released, False)])
        self.assertEqual((calls[0][2]["leave_out"], calls[0][2]["elsewhere"], calls[0][2]["versions"]),
                         (set(), set(), {"alpha@9.0.0"}))

    def test_a_record_records_at_the_pin_and_at_next(self):
        calls = self.main(["--record", "--tooling", "brain=x"], None)
        self.assertEqual([c[:2] for c in calls], [(self.released, False), ("c" * 40, False)])
        self.assertTrue(all(c[2]["record"] for c in calls))

    def test_product_next_alone(self):
        calls = self.main(["--only", "brain", "--product", "next", "--tooling", "brain=x", "--main", "m"], {"alpha@9.0.0"})
        self.assertEqual([c[:2] for c in calls], [("c" * 40, False)])


class CheckBrain(unittest.TestCase):
    def test_the_pin_keeps_the_expected_files_of_the_versions_at_next(self):
        got = {}

        def check(*args, **kwargs):
            got.update(kwargs)
            return [], [], []
        with unittest.mock.patch.object(cr, "work_tree", return_value={}), \
                unittest.mock.patch.object(cr.brain_scenarios, "check", check), \
                unittest.mock.patch.object(cr.brain_scenarios, "known_calls", return_value=set()), \
                unittest.mock.patch.object(cr.action_keys, "coded_in_tamma", return_value=set()), \
                unittest.mock.patch.object(cr, "CACHE", None):
            cr.check_brain_results(Path("clone"), Path("definitions"), False, None, elsewhere={"alpha@9.0.0"})
        self.assertEqual(got["elsewhere"], {"alpha@9.0.0"})

    def test_a_file_of_a_version_at_next_belongs_to_a_version(self):
        import brain_scenarios as b
        runner_py = ("import json\nprint(json.dumps({'flows': [{'flow_id': 'beta', 'version': '1.0.0', 'pools': ['saas']}],"
                     " 'roots': [{'workflow_id': 'beta', 'flow_id': 'beta'}], 'children': []}))\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "runner.py").write_text(runner_py, encoding="utf-8")
            (root / "definitions/beta").mkdir(parents=True)
            (root / "definitions/beta/1.0.0.json").write_text("{}", encoding="utf-8")
            (root / "expected/alpha").mkdir(parents=True)
            (root / "expected/alpha/9.0.0.json").write_text("{}", encoding="utf-8")
            result = ({"directives": {}, "receipts": {}, "runs": {}}, [], [])
            with unittest.mock.patch.object(b, "run_version", return_value=result):
                def wrong(**kw):
                    return b.check([sys.executable, str(root / "runner.py")], root / "definitions", root / "expected",
                                   root / "actual", True, None, calls=set(), **kw)[0]
                self.assertEqual(wrong(), ["alpha/9.0.0.json belongs to no flow version"])
                self.assertEqual(wrong(elsewhere={"alpha@9.0.0"}), [])

    def test_product_check_leaves_out_what_it_is_told(self):
        seen = {}
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(cr, "run"), \
                unittest.mock.patch.object(cr, "engine_checks", lambda tier, clone, commit, base, head: seen.update(engine=sorted(head))), \
                unittest.mock.patch.dict(cr.CHECKS, {"brain": lambda clone, base, head, released, **o: seen.update(check=sorted(head), options=o)}):
            head = {"brain/alpha/1.0.0.json": brain("alpha", "1.0.0"), "brain/alpha/9.0.0.json": brain("alpha", "9.0.0", 99)}
            got = cr.product_check("brain", Path(tmp), "c" * 40, False, {}, head, leave_out={"brain/alpha/9.0.0.json"},
                                   versions=None)
        self.assertEqual(got, PASSED)
        self.assertEqual(seen["engine"], ["brain/alpha/1.0.0.json"])
        self.assertEqual(seen["check"], ["brain/alpha/1.0.0.json"])
        self.assertEqual(seen["options"], {"versions": None})


if __name__ == "__main__":
    unittest.main()

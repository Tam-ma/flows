"""flows.json's brain `next`: a tamma commit after the released pin. The Brain versions that need a newer engine than
the pin offers are checked and recorded there, and left out of the pin's runs. Nothing else changes."""
import contextlib
import io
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
from layout import run_git  # noqa: E402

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
            run_git(repo, "update-ref", "refs/remotes/origin/main", later, check=True)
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
            with self.assertRaises(SystemExit) as e:  # a pin the clone lacks is said as such, never "not an ancestor"
                cr.next_newer(repo, "1" * 40, pin, nxt)
            self.assertIn("released pin", str(e.exception))

    def test_next_has_to_be_on_tammas_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, commit = git_repo(tmp)
            pin = commit("the pin")
            off = commit("a commit only on another branch", ("other", pin))
            run_git(repo, "update-ref", "refs/remotes/origin/main", pin, check=True)
            with self.assertRaises(SystemExit) as e:
                cr.next_newer(repo, pin, pin, off)
            self.assertIn("not on tamma's main", str(e.exception))


class Versions(unittest.TestCase):
    def test_the_versions_above_the_pin(self):
        tree = {"brain/alpha/1.0.0.json": brain("alpha", "1.0.0", 16), "brain/alpha/1.1.0.json": brain("alpha", "1.1.0", 18),
                "brain/beta/1.0.0.json": brain("beta", "1.0.0"), "lite/pack/1.0.0.json": b'{"pack_id": "pack", "version": "1.0.0"}'}
        self.assertEqual(cr.above(tree, {"engine": "16"}), {"brain/alpha/1.1.0.json"})
        self.assertEqual(cr.above(tree, {"engine": "18"}), set())

    def test_a_caller_of_a_later_part_is_later_too(self):
        part = brain("part", "1.1.0", 18)
        caller = brain("caller", "1.0.0", 16)
        top = brain("top", "1.0.0")
        lock = json.dumps({"schema": "tamma.subflow-lock.v1", "calls": {
            "brain/caller/1.0.0.json": {"part": "1.1.0"}, "brain/top/1.0.0.json": {"caller": "1.0.0"},
            "brain/other/1.0.0.json": {"part": "1.0.0"}}}).encode()
        tree = {"brain/part/1.0.0.json": brain("part", "1.0.0", 16), "brain/part/1.1.0.json": part,
                "brain/caller/1.0.0.json": caller, "brain/top/1.0.0.json": top,
                "brain/other/1.0.0.json": brain("other", "1.0.0"), "subflows/lock.json": lock}
        self.assertEqual(cr.above(tree, {"engine": "16"}),
                         {"brain/part/1.1.0.json", "brain/caller/1.0.0.json", "brain/top/1.0.0.json"})

    def test_a_garbage_engine_or_file_is_left_to_the_structure_check(self):
        tree = {"brain/alpha/1.0.0.json": b'{"requires": {"engine": "lots"}}', "brain/beta/1.0.0.json": b"not json",
                "brain/gamma/1.0.0.json": brain("gamma", "1.0.0", 18), "subflows/lock.json": b"{"}
        self.assertEqual(cr.above(tree, {"engine": "16"}), {"brain/gamma/1.0.0.json"})

    def test_a_catalog_without_its_engine_is_a_clear_error(self):
        with unittest.mock.patch.object(cr, "git", return_value=b'{"stages": []}'), self.assertRaises(SystemExit) as e:
            cr.brain_offer(Path("x"), "c" * 40)
        self.assertIn("engine_version", str(e.exception))
        with unittest.mock.patch.object(cr, "git", return_value=b"not json"), self.assertRaises(SystemExit):
            cr.brain_offer(Path("x"), "c" * 40)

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

    def main(self, argv, versions, newer=True, older=True, calls=([], []), code=0):
        with unittest.mock.patch.object(cr, "changed_tiers", return_value=["brain"]), \
             unittest.mock.patch.object(cr, "load_layout", return_value=layout_with_next("c" * 40)), \
             unittest.mock.patch.object(cr, "main_older", return_value=older), \
             unittest.mock.patch.object(cr, "next_newer", return_value=newer), \
             unittest.mock.patch.object(cr, "brain_offer", return_value={"engine": "16"}), \
             unittest.mock.patch.object(cr, "above", return_value=self.later), \
             unittest.mock.patch.object(cr, "brain_versions", return_value=versions), \
             unittest.mock.patch.object(cr, "outcome_code_check", return_value=([], [])), \
             unittest.mock.patch.object(cr.call_engines, "tamma_problems", return_value=calls) as self.calls_check, \
             unittest.mock.patch.object(cr, "product_check", return_value=PASSED) as pc, \
             unittest.mock.patch.object(cr, "problems", return_value=[]), \
             unittest.mock.patch.object(cr, "changed_modes", return_value={}), \
             unittest.mock.patch.object(cr, "git", return_value=b"m\n"):
            self.assertEqual(cr.main(argv), code)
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

    def test_the_calls_table_is_compared_with_tammas(self):
        argv = ["--only", "brain", "--tooling", "brain=x", "--main", "m"]
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.main(argv, {"beta@1.0.0"}, calls=(["XX differs"], ["YY note"]), code=1)
        self.assertIn("FAIL  XX differs", err.getvalue())
        self.assertIn("note  YY note", err.getvalue())
        self.assertEqual(self.calls_check.call_args[0][1:], (Path("x"), "m"))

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



class Tamma:
    """A tamma clone: old, the pin (engine 16), next (engine 19), a later main; side branches off the pin."""

    def __init__(self, tmp: str):
        self.repo, commit = git_repo(tmp)
        catalog = self.repo / cr.CATALOGS["brain"]
        catalog.parent.mkdir(parents=True)

        def at(msg, engine, branch=None):
            if branch:
                subprocess.run(["git", "checkout", "-q", "-b", branch[0], branch[1]], cwd=self.repo, check=True,
                               env=cr.clean_env())
            catalog.write_text(json.dumps({"engine_version": engine, "engines": [{"engine": engine}]}), encoding="utf-8")
            run_git(self.repo, "add", ".", check=True)
            return commit(msg)
        self.old, self.pin, self.next, self.later = at("old", 15), at("pin", 16), at("next", 19), at("later", 19)
        run_git(self.repo, "update-ref", "refs/remotes/origin/main", self.later, check=True)
        self.side = at("side", 16, ("side", self.pin))


HEAD = {
    "brain/alpha/1.0.0.json": brain("alpha", "1.0.0", 16),
    "brain/part/1.0.0.json": brain("part", "1.0.0", 16),
    "brain/part/1.1.0.json": brain("part", "1.1.0", 18),
    "brain/caller/1.0.0.json": brain("caller", "1.0.0", 16),
    "subflows/lock.json": json.dumps({"schema": "tamma.subflow-lock.v1", "calls": {
        "brain/caller/1.0.0.json": {"part": "1.1.0"}}}).encode(),
}


class RealMain(unittest.TestCase):
    """main() with real requires, a real tamma clone, next_newer and above: only the structure rules and the
    product checks themselves stand in."""

    def main(self, argv, tamma, head=HEAD, found=()):
        layout = layout_with_next(tamma.next)
        layout["sources"]["brain"]["tooling"]["released"] = tamma.pin
        patches = [
            unittest.mock.patch.object(cr, "load_layout", return_value=layout),
            unittest.mock.patch.object(cr, "work_tree", return_value=dict(head)),
            unittest.mock.patch.object(cr, "commit_tree", return_value={}),
            unittest.mock.patch.object(cr, "changed_tiers", return_value=["brain"]),
            unittest.mock.patch.object(cr, "changed_modes", return_value={}),
            unittest.mock.patch.object(cr, "problems", return_value=list(found)),
            unittest.mock.patch.object(cr, "beyond_a_publish", return_value=[]),
            unittest.mock.patch.object(cr.enabled, "problems", return_value=[]),
            unittest.mock.patch.object(cr.enabled, "transitions", return_value={}),
            unittest.mock.patch.object(cr.action_keys, "pin_problems", return_value=[]),
            unittest.mock.patch.object(cr.review_status, "review", return_value=([], [])),
            unittest.mock.patch.object(cr.subflows, "problems", return_value=([], [])),
            unittest.mock.patch.object(cr.subflows, "copies", return_value=[]),
            unittest.mock.patch.object(cr, "route_problems", return_value=[]),
            unittest.mock.patch.object(cr, "step_output_problems", return_value=([], [])),
            unittest.mock.patch.object(cr, "product_check", return_value=PASSED),
            unittest.mock.patch.object(cr, "build_runners"),
        ]
        for p in patches:
            p.start()
        try:
            code = cr.main([*argv, "--tooling", f"brain={tamma.repo}"])
            return code, cr.product_check.call_args_list, cr.build_runners.call_args_list
        finally:
            for p in reversed(patches):
                p.stop()

    def test_the_pin_and_next_split_by_the_versions_own_requires(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tamma(tmp)
            code, calls, _ = self.main(["--only", "brain", "--main", t.old], t)  # the pin's run, then next
            self.assertEqual(code, 0)
            self.assertEqual([(c[0][2], c[0][3]) for c in calls], [(t.pin, False), (t.next, False)])
            pin, nxt = calls[0][1], calls[1][1]
            later = {"brain/part/1.1.0.json", "brain/caller/1.0.0.json"}
            self.assertEqual(pin["leave_out"], later, "the caller of a later part goes with it")
            self.assertEqual(pin["versions"], {"alpha@1.0.0", "part@1.0.0"})
            self.assertEqual(nxt["versions"], {"part@1.1.0", "caller@1.0.0"})
            self.assertEqual(nxt["whole"], False)

    def test_three_runs_when_main_is_newer_than_the_pin_and_lacks_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tamma(tmp)
            code, calls, _ = self.main(["--only", "brain", "--main", t.side], t)
            self.assertEqual(code, 0)
            self.assertEqual([(c[0][2], c[0][3]) for c in calls], [(t.pin, True), (t.side, False), (t.next, False)])
            self.assertEqual([c[1]["leave_out"] for c in calls[:2]], [{"brain/part/1.1.0.json", "brain/caller/1.0.0.json"}] * 2)

    def test_a_main_that_contains_next_compares_every_version_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tamma(tmp)
            code, calls, _ = self.main(["--only", "brain", "--main", t.later], t)
            self.assertEqual([(c[0][2], c[0][3]) for c in calls], [(t.pin, True), (t.later, False)])
            self.assertEqual(calls[1][1]["leave_out"], set())

    def test_the_runners_built(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tamma(tmp)
            _, _, built = self.main(["--only", "brain", "--build-runners", "--main", t.old], t)
            self.assertEqual(built[0][0][1], [t.pin, t.old, t.next])
            none_later = {k: v for k, v in HEAD.items() if "part/1.1.0" not in k and "lock" not in k}
            _, _, built = self.main(["--only", "brain", "--build-runners", "--main", t.old], t, none_later)
            self.assertEqual(built[0][0][1], [t.pin, t.old], "no version above the pin: no runner at next")

    def test_a_garbage_engine_fails_as_a_line_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Tamma(tmp)
            head = {**HEAD, "brain/bad/1.0.0.json": b'{"requires": {"engine": "lots"}}'}
            code, calls, _ = self.main(["--only", "brain", "--main", t.old], t, head, found=["brain/bad/1.0.0.json: bad"])
            self.assertEqual(code, 1)
            self.assertEqual(calls, [])


class WholeOnShardZero(unittest.TestCase):
    def test_the_run_at_next_leaves_the_whole_tier_files_even_on_shard_0(self):
        got = []
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(cr, "run"), unittest.mock.patch.object(cr, "build_runner"), \
                unittest.mock.patch.object(cr, "dry_run"), \
                unittest.mock.patch.object(cr, "check_brain_results",
                                           lambda clone, definitions, record, chosen, whole=True, elsewhere=frozenset():
                                           got.append(whole)):
            clone = Path(tmp)
            (clone / "apps/tamma-elsa/tools/Tamma.FlowRunner").mkdir(parents=True)
            head = {"brain/alpha/1.0.0.json": brain("alpha", "1.0.0")}
            for whole in (True, False):
                cr.check_brain(clone, {}, head, False, versions=None, part=f"0/{cr.SHARDS}", whole=whole)
        self.assertEqual(got, [True, False])


if __name__ == "__main__":
    unittest.main()

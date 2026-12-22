"""Git run by the tools and tests touches only the repository it names.

Inside a git hook, `git rebase --exec` and some harnesses, GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE are set. Git
then ignores `-C` and the working folder, so `git init tmp` writes core.worktree into the real repository's config,
and a test's commit lands on the real branch. Each run below has those set to a decoy repository, which must come
out as it went in.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
sys.path.insert(0, str(HERE))
import check as cr  # noqa: E402
import layout  # noqa: E402

NO_GIT = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
TOOLS = HERE.parent / "tools"


def plain_git(root: Path, *args: str) -> bytes:
    """Git without any GIT_* variable, to set up and read the decoy: not the code under test."""
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=d", "-c", "user.email=d@example.invalid",
                           "-c", "commit.gpgsign=false", *args], env=NO_GIT, check=True, capture_output=True).stdout


def state(repo: Path) -> dict:
    """Everything a stray git command could change: refs, HEAD, every object (a blob `git add` wrote is reachable
    from nothing), config, index, and the working tree's files with their contents."""
    g = repo / ".git"
    return {"refs": plain_git(repo, "for-each-ref", "--format=%(refname) %(objectname)"), "head": (g / "HEAD").read_bytes(),
            "objects": plain_git(repo, "cat-file", "--batch-all-objects", "--batch-check"),
            "config": (g / "config").read_bytes(), "index": (g / "index").read_bytes(),
            "files": {p.relative_to(repo).as_posix(): p.read_bytes() for p in sorted(repo.rglob("*"))
                      if ".git" not in p.relative_to(repo).parts and p.is_file()}}


class TheSnapshot(unittest.TestCase):
    def test_it_sees_a_stray_object_and_a_changed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            plain_git(repo, "init", "-q")
            (repo / "kept.txt").write_text("kept\n", encoding="utf-8")
            plain_git(repo, "add", "-A")
            plain_git(repo, "commit", "-q", "-m", "decoy")
            before = state(repo)
            (repo / "stray.txt").write_text("stray\n", encoding="utf-8")
            plain_git(repo, "hash-object", "-w", "stray.txt")  # what `git add` leaves: reachable from nothing
            (repo / "stray.txt").unlink()
            self.assertNotEqual(state(repo), before)
            self.assertEqual(state(repo)["files"], before["files"])
            (repo / "kept.txt").write_text("changed\n", encoding="utf-8")
            self.assertNotEqual(state(repo)["files"], before["files"])


class EachTestFile(unittest.TestCase):
    def test_each_test_module_loads_in_a_fresh_python(self):
        """The full run imports them all in one process, where one module's sys.path change hides another's need."""
        for f in sorted(HERE.glob("test_*.py")):
            with self.subTest(f.stem), tempfile.TemporaryDirectory() as tmp:
                r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(HERE)!r}); import {f.stem}"],
                                   cwd=tmp, env=NO_GIT, capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])


class ChildProcesses(unittest.TestCase):
    """A command these tools start (node, gh, the flow runner) may itself run git: it gets no GIT_* either."""

    def envs(self, call, *args, **kw):
        seen = []

        def fake(cmd, *a, **k):
            seen.append(k.get("env"))
            return subprocess.CompletedProcess(cmd, 1, b"", b"stopped here")
        with unittest.mock.patch.dict(os.environ, GIT_DIR="/nowhere", GIT_INDEX_FILE="/nowhere/index"), \
                unittest.mock.patch.object(subprocess, "run", fake):
            try:
                call(*args, **kw)
            except (SystemExit, Exception):
                pass
        self.assertTrue(seen, call)
        for env in seen:
            self.assertIsNotNone(env, call)
            self.assertFalse([k for k in env if k.startswith("GIT_") and k not in layout.GIT_KEEP], call)

    def test_each_tool_that_starts_a_command(self):
        import brain_scenarios
        import deploy
        import flow_review
        import record_deploys
        with tempfile.TemporaryDirectory() as tmp:
            self.envs(deploy.node, "sign", data=b"")
            self.envs(record_deploys.post, "repos/x/deployments", {})
            self.envs(flow_review.publish_to_lawh, Path(tmp), project="p", slug="s", title="t", summary="s",
                      decisions_path=None, lawh_cli=Path(tmp) / "cli.mjs")
            self.envs(brain_scenarios._ask, ["runner"], ("runner",))
            self.envs(brain_scenarios.check, ["runner"], Path(tmp), Path(tmp), Path(tmp), False)

    def new_key(self, tmp: Path, *args: str, **env: str):
        """Run node with a stand-in gh that records its arguments and the GIT_* variables it got. PATH is only an
        empty folder: no real gh can be found there on any OS, so none can run."""
        node = shutil.which("node")
        self.assertTrue(node, "node is not installed")
        empty, seen, stand_in = tmp / "empty", tmp / "seen.json", tmp / "gh-stand-in.mjs"
        empty.mkdir()
        stand_in.write_text('import { readFileSync, writeFileSync } from "node:fs";\n'
                            'readFileSync(0);\n'
                            'const git = Object.keys(process.env).filter((k) => k.startsWith("GIT_")).sort();\n'
                            'writeFileSync(process.env.SEEN, JSON.stringify({ args: process.argv.slice(2), git }));\n', encoding="utf-8")
        full = {**NO_GIT, "PATH": str(empty), "SEEN": str(seen), "GIT_DIR": "/nowhere", "GIT_WORK_TREE": "/nowhere",
                "GIT_TERMINAL_PROMPT": "0", **{k: v.replace("STAND_IN", str(stand_in)) for k, v in env.items()}}
        args = [a.replace("STAND_IN", str(stand_in)) for a in args]
        r = subprocess.run([node, *args], env=full, cwd=empty, capture_output=True, text=True, timeout=60)
        return r, (json.loads(seen.read_text(encoding="utf-8")) if seen.is_file() else None)

    def test_new_key_starts_gh_without_git_variables(self):
        # The test calls setSecret through a driver with the stand-in as gh; the CLI always runs "gh".
        with tempfile.TemporaryDirectory() as tmp:
            driver = Path(tmp) / "driver.mjs"
            driver.write_text(f'import {{ setSecret }} from {(TOOLS / "new-key.mjs").as_uri()!r};\n'
                              'const r = setSecret({ gh: [process.execPath, process.argv[2]], keyId: "test-only", secret: "TEST_ONLY" });\n'
                              'process.exit(r.status === 0 && r.publicKey ? 0 : 1);\n', encoding="utf-8")
            r, got = self.new_key(Path(tmp), str(driver), "STAND_IN")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIsNotNone(got, "the stand-in did not run")
            self.assertEqual(got["args"][:3], ["secret", "set", "TEST_ONLY"])
            self.assertEqual(got["git"], ["GIT_TERMINAL_PROMPT"])

    def test_the_new_key_command_runs_only_gh(self):
        # Nothing in the environment changes which program gets the private key: FLOWS_TEST_GH is ignored.
        with tempfile.TemporaryDirectory() as tmp:
            r, got = self.new_key(Path(tmp), str(TOOLS / "new-key.mjs"), "test-only", "TEST_ONLY", FLOWS_TEST_GH="STAND_IN")
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("gh: not found", r.stderr)
            self.assertIsNone(got, "the stand-in ran")


class Decoy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.decoy = Path(tmp.name) / "decoy"
        self.decoy.mkdir()
        plain_git(self.decoy, "init", "-q")
        (self.decoy / "kept.txt").write_text("kept\n", encoding="utf-8")
        plain_git(self.decoy, "add", "-A")
        plain_git(self.decoy, "commit", "-q", "-m", "decoy")
        self.before = self.state()
        env = {"GIT_DIR": str(self.decoy / ".git"), "GIT_WORK_TREE": str(self.decoy), "GIT_INDEX_FILE": str(self.decoy / ".git/index")}
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def state(self):
        return state(self.decoy)

    def tearDown(self):
        self.assertEqual(self.state(), self.before)

    def run_test(self, name: str):
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromName(f"test_check.CheckRepo.{name}").run(result)
        self.assertEqual(result.testsRun, 1)
        self.assertTrue(result.wasSuccessful(), [str(e[1]) for e in result.errors + result.failures])

    def test_the_tests_that_make_repositories(self):
        for name in ("test_files_left_by_the_system_or_the_editor_are_not_flows",
                     "test_a_flow_branch_changes_no_modes_links_or_submodules",
                     "test_lite_packs_are_checked_against_the_base_and_as_a_store"):
            with self.subTest(name):
                self.run_test(name)

    def test_check_lite_commits_its_base_in_the_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            plain_git(clone, "init", "-q")
            real = cr.run
            # run() sends output to stderr, which has to be a real file: the test runner buffers it.
            with open(os.devnull, "w", encoding="utf-8") as null, unittest.mock.patch.object(sys, "stderr", null), \
                    unittest.mock.patch.object(cr, "run", lambda cmd, cwd, **env: real(cmd, cwd, **env) if cmd[0] == "git" else None), \
                    unittest.mock.patch.object(cr, "check_lite_store"):
                cr.check_lite(clone, {"lite/p/1.0.0.json": json.dumps({"pack_id": "p"}).encode()}, {}, False)
            self.assertEqual(plain_git(clone, "log", "--format=%s").decode().split(), ["base"])
            self.assertEqual(plain_git(clone, "ls-tree", "-r", "--name-only", "HEAD").decode().split(), ["lite/p/1.0.0.json"])

    def test_reads_go_to_the_repository_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp)
            plain_git(other, "init", "-q")
            (other / "brain").mkdir()
            (other / "brain/x.txt").write_text("x", encoding="utf-8")
            plain_git(other, "add", "-A")
            plain_git(other, "commit", "-q", "-m", "other")
            self.assertEqual(layout.git(other, "rev-parse", "HEAD"), plain_git(other, "rev-parse", "HEAD"))
            self.assertEqual(sorted(layout.commit_tree(other, "HEAD")), ["brain/x.txt"])
            self.assertEqual(sorted(layout.work_tree(other)), ["brain/x.txt"])

    def test_no_git_variable_reaches_a_command(self):
        self.assertFalse([k for k in layout.clean_env() if k.startswith("GIT_") and k not in layout.GIT_KEEP])
        self.assertEqual(layout.clean_env(X="1")["X"], "1")


if __name__ == "__main__":
    unittest.main()

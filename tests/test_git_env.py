"""Git run by the tools and tests touches only the repository it names.

Inside a git hook, `git rebase --exec` and some harnesses, GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE are set. Git
then ignores `-C` and the working folder, so `git init tmp` writes core.worktree into the real repository's config,
and a test's commit lands on the real branch. Each run below has those set to a decoy repository, which must come
out as it went in.
"""
import json
import os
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


def plain_git(root: Path, *args: str) -> bytes:
    """Git without any GIT_* variable, to set up and read the decoy: not the code under test."""
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=d", "-c", "user.email=d@example.invalid",
                           "-c", "commit.gpgsign=false", *args], env=NO_GIT, check=True, capture_output=True).stdout


class Decoy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.decoy = Path(tmp.name) / "decoy"
        self.decoy.mkdir()
        plain_git(self.decoy, "init", "-q")
        (self.decoy / "kept.txt").write_text("kept\n")
        plain_git(self.decoy, "add", "-A")
        plain_git(self.decoy, "commit", "-q", "-m", "decoy")
        self.before = self.state()
        env = {"GIT_DIR": str(self.decoy / ".git"), "GIT_WORK_TREE": str(self.decoy), "GIT_INDEX_FILE": str(self.decoy / ".git/index")}
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def state(self):
        g = self.decoy / ".git"
        return {"refs": plain_git(self.decoy, "for-each-ref", "--format=%(refname) %(objectname)"),
                "head": (g / "HEAD").read_bytes(), "commits": plain_git(self.decoy, "rev-list", "--all"),
                "config": (g / "config").read_bytes(), "index": (g / "index").read_bytes(),
                "files": sorted(p.relative_to(self.decoy).as_posix() for p in self.decoy.rglob("*") if ".git" not in p.parts)}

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
            with open(os.devnull, "w") as null, unittest.mock.patch.object(sys, "stderr", null), \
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
            (other / "brain/x.txt").write_text("x")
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

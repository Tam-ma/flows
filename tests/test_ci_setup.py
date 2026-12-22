"""The PR check and Deploy run the tests through one shared setup (.github/actions/tests), so they cannot drift apart.

Deploy once ran tests/run.py without the Tam-ma/tamma-desktop checkout the PR check had, and failed on every merge.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTION = ".github/actions/tests"


def active(text):
    """The text without comments: whole comment lines go, and so does a trailing ' # ...' on a line."""
    kept = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        kept.append(re.sub(r"\s+#.*$", "", line))
    return "\n".join(kept) + "\n"


def uses_action(text):
    """Whether an active step in this text runs the shared test action."""
    return re.search(r"^\s*(- )?\s*uses:\s*\./" + re.escape(ACTION) + r"\s*$", text, flags=re.M) is not None


def jobs(workflow):
    """Each job's active text in a workflow file, by job name (top-level keys under jobs:, two-space indent)."""
    text = active((ROOT / ".github/workflows" / workflow).read_text(encoding="utf-8"))
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class SharedTestSetup(unittest.TestCase):
    def test_the_action_checks_out_desktop_and_runs_the_tests_with_it(self):
        action = active((ROOT / ACTION / "action.yml").read_text(encoding="utf-8"))
        self.assertIn("repository: Tam-ma/tamma-desktop", action)
        self.assertIn("path: review/out/desktop", action)
        self.assertIn("TAMMA_DESKTOP_DIR: ${{ github.workspace }}/review/out/desktop", action)
        self.assertIn("run: python3 tests/run.py", action)
        self.assertNotIn("SKIP_DESKTOP_TESTS", action)

    def test_deploy_tests_through_the_action_before_it_deploys(self):
        deploy = jobs("deploy.yml")["deploy"]
        self.assertTrue(uses_action(deploy))
        self.assertNotIn("tests/run.py", deploy)
        self.assertNotIn("SKIP_DESKTOP_TESTS", deploy)
        self.assertLess(deploy.index(f"uses: ./{ACTION}"), deploy.index("tools/deploy.py"))

    def test_a_commented_out_step_does_not_count(self):
        deploy = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
        off = deploy.replace(f"- uses: ./{ACTION}", f"# - uses: ./{ACTION}")
        self.assertNotEqual(off, deploy)
        self.assertFalse(uses_action(active(off)))
        self.assertTrue(uses_action(active(deploy.replace(f"uses: ./{ACTION}", f"uses: ./{ACTION}  # the shared setup"))))

    def test_the_pr_check_tests_through_the_same_action(self):
        check = jobs("check.yml")
        self.assertTrue(uses_action(check["structure"]))
        self.assertNotIn("tests/run.py", check["structure"])
        # The only other place: Windows, which says why it skips the Desktop tests.
        others = [name for name, text in check.items() if "tests/run.py" in text]
        self.assertEqual(others, ["windows"])
        self.assertIn("SKIP_DESKTOP_TESTS:", check["windows"])



class DeployRunsForWhatItSends(unittest.TestCase):
    def test_every_file_deploy_reads_starts_it(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools"))
        import features
        import enabled
        import subflows
        from layout import SOURCES
        deploy = (ROOT / ".github/workflows/deploy.yml").read_text(encoding="utf-8")
        paths = set(re.findall(r'^\s+- "([^"]+)"$', deploy.split("paths:", 1)[1].split("workflow_dispatch", 1)[0], re.M))
        want = {f"{s}/**" for s in SOURCES} | {"prompts/**", "flows.json", "keys.json", features.REGISTRY, features.NEEDS, enabled.FILE, subflows.LOCK}
        self.assertLessEqual(want, paths)
        self.assertIn("workflow_dispatch:", deploy)  # to deploy by hand what changed elsewhere
        for other in ("tools/**", "tests/**", ".github/**", "docs/**", "README.md"):
            self.assertNotIn(other, paths)


if __name__ == "__main__":
    unittest.main()

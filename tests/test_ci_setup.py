"""The PR check and Deploy run the tests through one shared setup (.github/actions/tests), so they cannot drift apart.

Deploy once ran tests/run.py without the Tam-ma/tamma-desktop checkout the PR check had, and failed on every merge.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ACTION = ".github/actions/tests"


def jobs(workflow):
    """Each job's text in a workflow file, by job name (top-level keys under jobs:, two-space indent)."""
    text = (ROOT / ".github/workflows" / workflow).read_text()
    body = text.split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class SharedTestSetup(unittest.TestCase):
    def test_the_action_checks_out_desktop_and_runs_the_tests_with_it(self):
        action = (ROOT / ACTION / "action.yml").read_text()
        self.assertIn("repository: Tam-ma/tamma-desktop", action)
        self.assertIn("path: review/out/desktop", action)
        self.assertIn("TAMMA_DESKTOP_DIR: ${{ github.workspace }}/review/out/desktop", action)
        self.assertIn("run: python3 tests/run.py", action)
        self.assertNotIn("SKIP_DESKTOP_TESTS", action)

    def test_deploy_tests_through_the_action_before_it_deploys(self):
        deploy = jobs("deploy.yml")["deploy"]
        self.assertIn(f"uses: ./{ACTION}\n", deploy)
        self.assertNotIn("tests/run.py", deploy)
        self.assertNotIn("SKIP_DESKTOP_TESTS", deploy)
        self.assertLess(deploy.index(f"uses: ./{ACTION}"), deploy.index("tools/deploy.py"))

    def test_the_pr_check_tests_through_the_same_action(self):
        check = jobs("check.yml")
        self.assertIn(f"uses: ./{ACTION}\n", check["structure"])
        self.assertNotIn("tests/run.py", check["structure"])
        # The only other place: Windows, which says why it skips the Desktop tests.
        others = [name for name, text in check.items() if "tests/run.py" in text]
        self.assertEqual(others, ["windows"])
        self.assertIn("SKIP_DESKTOP_TESTS:", check["windows"])


if __name__ == "__main__":
    unittest.main()

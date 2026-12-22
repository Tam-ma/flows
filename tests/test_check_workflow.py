"""The rules check.yml keeps: what a PR's jobs may do, which caches they read and write, and that `ok` hears from every
part of the check."""

import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ci_setup import active, jobs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / ".github/workflows/check.yml").read_text()
JOBS = jobs("check.yml")


def steps(job: str) -> list[str]:
    """A job's steps, each as its active text."""
    return re.split(r"^      - ", JOBS[job].split("\n    steps:\n", 1)[1], flags=re.M)[1:]


def keys(job: str, action: str) -> list[tuple[str, str]]:
    """(the step's text, its key) of each step of a job that uses actions/cache's `action` (restore or save)."""
    return [(s, re.search(r"^\s+key: (.+)$", s, re.M)[1]) for s in steps(job) if f"actions/cache/{action}@" in s]


class Workflow(unittest.TestCase):
    def test_no_pr_job_gets_a_secret_or_the_base_repository_s_rights(self):
        self.assertNotIn("pull_request_target", TEXT)
        self.assertIn("pull_request:", TEXT)
        self.assertNotIn("secrets.", active(TEXT))
        self.assertIn("permissions:\n  contents: read\n", TEXT)

    def test_every_action_is_pinned_by_its_commit(self):
        for use in re.findall(r"uses:\s*(\S+)", active(TEXT)):
            if not use.startswith("./"):
                self.assertRegex(use, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", use)

    def test_brain_runs_in_parts_that_ok_waits_for(self):
        for job in ("brain-runners", "brain", "brain-main"):
            self.assertIn(job, JOBS)
        needs = re.search(r"^    needs: \[(.+)\]$", JOBS["ok"], re.M)[1].split(", ")
        self.assertEqual(set(needs), {"structure", "windows", "product", "brain-runners", "brain"})
        # ci_report says a part that wrote no report failed; ok fails when its report is not ok.
        self.assertIn("tools/ci_report.py --jobs \"$JOBS\"", JOBS["ok"])
        self.assertIn("jq -e .ok out/check-report.json", JOBS["ok"])
        # Each part of Brain's check is a job of the matrix, named by its part.
        self.assertIn("matrix.part", JOBS["brain"])
        self.assertIn("--part \"$PART\"", JOBS["brain"])

    def test_only_a_run_of_main_moves_the_tamma_main_prs_check_against(self):
        writes = [name for name, text in JOBS.items() if re.search(r">\s*\"?brain-main/main", text)]
        self.assertEqual(writes, ["brain-main"])
        self.assertIn("github.event_name != 'pull_request'", re.search(r"^    if: (.+)$", JOBS["brain-main"], re.M)[1])
        for _, key in keys("brain-main", "save"):
            self.assertTrue(key.startswith(("flows-main-brain-", "weekly-brain-")), key)

    def test_a_pr_saves_its_runs_under_its_own_name_and_reads_its_own_first(self):
        saves = keys("brain", "save")
        pr = [(s, k) for s, k in saves if "flows-pr-brain-" in k]
        main = [(s, k) for s, k in saves if "flows-pr-brain-" not in k]
        self.assertEqual(len(pr), 1)
        self.assertIn("github.event.pull_request.number", pr[0][1])
        self.assertIn("matrix.shard", pr[0][1])
        self.assertIn("env.PR == 'true'", pr[0][0])
        for s, k in main:
            self.assertIn("env.ON_MAIN == 'true'", s, k)
            # No key of main's starts with a PR's prefix, or the other way round: a PR never reads its own as main's.
            self.assertFalse(k.startswith("flows-pr-"), k)
        restores = keys("brain", "restore")
        prefixes = [re.search(r"restore-keys: (.+)$", s, re.M)[1] for s, _ in restores if "restore-keys:" in s]
        own = [p for p in prefixes if p.startswith("flows-pr-brain-")]
        theirs = [p for p in prefixes if p.startswith("flows-brain-runs-")]
        self.assertEqual((len(own), len(theirs)), (1, 1), prefixes)
        # The PR cache holds only what main's did not: runs of the PR's own, never main's pointer.
        self.assertIn("main-runs.list", JOBS["brain"])
        self.assertNotIn("brain-pr/main", JOBS["brain"])

    def test_the_runner_is_built_once_and_handed_to_the_parts(self):
        self.assertIn("--build-runners", JOBS["brain-runners"])
        self.assertIn("name: brain-runners", JOBS["brain-runners"])
        self.assertIn("actions/upload-artifact@", JOBS["brain-runners"])
        self.assertIn("actions/download-artifact@", JOBS["brain"])
        self.assertIn("needs: [structure, brain-runners]", JOBS["brain"])


if __name__ == "__main__":
    unittest.main()

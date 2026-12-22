import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check as cr  # noqa: E402
import deploy as dp  # noqa: E402
import enabled  # noqa: E402
from layout import work_tree  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"

# The flags this change sets: Full flows that need what the released app or cell lacks, and Lite playbooks Desktop
# runs standalone that edit, run commands or need an earlier step's output. Opening one is a reviewed change here.
FULL_OFF = [
    "access-change", "access-review", "add-logging", "adr", "api-migration", "artifact-publish", "backend-test",
    "backlog-prioritization", "backlog-refinement", "backport", "bisect", "branch-cleanup", "branch-sync",
    "capacity-review", "cert-watch", "change-freeze", "ci-health", "ci-maintenance", "cloud-architecture",
    "compliance-evidence", "concurrency", "container-image", "coverage-audit", "coverage-policy", "daily-scrum",
    "data-model-design", "db", "db-health", "db-profile", "decommission", "dependency-updates",
    "deployment-pipeline", "design-principles", "diagram-update", "dns-change", "docs-drift-scan", "docs-task",
    "domain-model", "emergency-rollback", "enterprise-architecture", "escalation", "feature-flag", "flag-rollout",
    "flake-hunt", "git-commit-push", "golden-update", "host-maintenance", "hosting", "hotfix", "iac-drift",
    "iac-state", "incident-response", "load-test", "meeting-actions", "mentorship", "mobile-test", "network-design",
    "new-project", "onboarding", "oncall-setup", "perf-investigation", "perf-regression-gate", "pipeline-setup",
    "plan", "postmortem", "pr-review", "pr-review-feedback", "preview-env", "prod-logging-setup", "project-charter",
    "project-close", "project-plan", "refactor", "regression-management", "release", "release-train",
    "reliability-review", "repo-hygiene", "research", "resilience-test", "restore-drill", "retrospective", "revert",
    "risk-review", "roadmap-planning", "runbook", "scope-change", "secret-leak-response", "secret-rotation",
    "security-audit", "security-scan", "server-access", "shift-handover", "slo-setup", "solution-design", "spec",
    "spike", "split-work", "sprint-change", "sprint-close", "sprint-planning", "sprint-review", "status-answer",
    "status-report", "support-triage", "tech-debt-triage", "tech-selection", "test-authoring", "test-plan",
    "threat-model", "toil-automation", "toolchain-upgrade", "ui-test", "user-data-access", "ux-design"]
LITE_OFF = [
    "lite-adr", "lite-api-migration", "lite-backend-test", "lite-backport", "lite-bisect", "lite-branch-cleanup",
    "lite-branch-sync", "lite-coding", "lite-concurrency", "lite-coverage-audit", "lite-data-model-design",
    "lite-design-principles", "lite-diagram-update", "lite-docs-task", "lite-feature-flag", "lite-flake-hunt",
    "lite-git-commit-push", "lite-golden-update", "lite-meeting-actions", "lite-new-project",
    "lite-perf-investigation", "lite-plan", "lite-pr-review-feedback", "lite-refactor", "lite-repo-hygiene",
    "lite-requirements", "lite-research", "lite-revert", "lite-spec", "lite-spike", "lite-split-work",
    "lite-status-answer", "lite-tech-selection", "lite-test-authoring", "lite-test-plan", "lite-ui-test",
    "lite-ux-design"]


def brain(id, v="1.0.0"):
    return json.dumps({"definitionId": id, "customProperties": {"tamma:flowVersion": v}}).encode()


def pack(v, workflows):
    return json.dumps({"pack_id": "reference", "version": v,
                       "workflows": [{"workflow_id": w, "version": v} for w in workflows]}).encode()


def shared(id="a.b", v="1.0.0"):
    return json.dumps({"id": id, "version": v, "requires": {"engine": ">=1"}, "stages": [{"stage_id": "s"}]}).encode()


TREE = {"brain/db/1.0.0.json": brain("db"), "brain/plan/1.0.0.json": brain("plan"),
        "lite/reference/1.0.0.json": pack("1.0.0", ["old-one", "lite-coding"]),
        "lite/reference/1.1.0.json": pack("1.1.0", ["lite-coding", "issue-to-pr"]),
        "shared/a.b/1.0.0.json": shared()}


def flags(doc):
    return {**TREE, enabled.FILE: json.dumps(doc).encode()}


class Flags(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def index(self, tree, target, channel="production"):
        results = dp.deploy_target(target, enabled.TARGETS[target], tree, dp.FolderStore(self.dir / target), 1, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in results], ["deployed", "deployed"], results)
        return dp.open_index((self.dir / target / channel / "index.json").read_bytes(), KEYS)["flows"], results

    def test_the_flag_lands_in_the_signed_index_entry_for_both_tiers(self):
        tree = flags({"brain": {"db": False}, "lite": {"lite-coding": False}, "desktop": {"a.b": False}})
        got, results = self.index(tree, "brain")
        self.assertEqual({f: e["enabled"] for f, e in got.items()}, {"db": False, "plan": True})
        self.assertEqual(got["db"]["active"], "1.0.0")
        self.assertEqual(results[1]["disabled"], ["db"])
        got, results = self.index(tree, "lite")
        # Per workflow of the active pack version, one level down; never on the pack entry.
        self.assertEqual(got["reference"]["workflows"], {"lite-coding": {"enabled": False}, "issue-to-pr": {"enabled": True}})
        self.assertNotIn("enabled", got["reference"])
        self.assertEqual(results[1]["disabled"], ["lite-coding"])
        got, _ = self.index(tree, "desktop")
        self.assertIs(got["a.b"]["enabled"], False)

    def test_a_missing_flag_is_true(self):
        for tree in (TREE, flags({}), flags({"brain": {}}), flags({"brain": {"plan": False}})):
            got, _ = self.index(tree, "brain")
            self.assertIs(got["db"]["enabled"], True)
            got, _ = self.index(tree, "lite")
            self.assertEqual(got["reference"]["workflows"], {"lite-coding": {"enabled": True}, "issue-to-pr": {"enabled": True}})
            for d in (self.dir / "brain", self.dir / "lite"):
                for f in d.rglob("index.json"):
                    f.unlink()

    def test_a_flag_is_a_boolean(self):
        for bad in ("false", 0, None, {"enabled": False}):
            with self.subTest(bad=bad):
                tree = flags({"lite": {"lite-coding": bad}})
                self.assertIn("a flag is true or false", enabled.problems(tree)[0])
                results = dp.deploy_target("lite", ("lite",), tree, dp.FolderStore(self.dir / "lite"), 1, "c" * 40, KEYS)
                self.assertEqual(results[0]["status"], "failed")
        # What the readers take, at both levels: a non-boolean anywhere makes Lite refuse the whole index.
        self.assertEqual(enabled.entry_problems("brain", {"db": {"enabled": "no"}}), ["db: enabled is true or false"])
        self.assertTrue(enabled.entry_problems("lite", {"reference": {"workflows": {"lite-coding": {"enabled": 1}}}}))
        self.assertEqual(enabled.entry_problems("lite", {"reference": {"enabled": False, "workflows": {}}}),
                         ["reference: a Lite pack entry has no enabled; its workflows have"])

    def test_an_id_no_one_starts_fails(self):
        cases = [({"lite": {"old-one": False}}, "lite old-one: no workflow in the newest Lite pack"),  # only in an older pack
                 ({"lite": {"reference": False}}, "lite reference: no workflow"),  # a pack id is not a workflow id
                 ({"brain": {"lite-coding": False}}, "brain lite-coding: no brain flow"),
                 ({"desktop": {"db": False}}, "desktop db: no desktop flow"),
                 ({"shared": {"a.b": False}}, "an object with the targets"),
                 ([], "an object with the targets")]
        for doc, text in cases:
            with self.subTest(doc=doc):
                self.assertIn(text, " ".join(enabled.problems(flags(doc))))
        self.assertIn("not valid JSON", enabled.problems({**TREE, enabled.FILE: b'{"brain": {"db": false, "db": true}}'})[0])
        self.assertEqual(enabled.problems(flags({"brain": {"db": True}, "lite": {"issue-to-pr": False}})), [])

    def test_a_flow_branch_cannot_flip_a_flag(self):
        base = flags({"brain": {"db": False}})
        head = flags({"brain": {"db": True}})
        self.assertEqual(cr.beyond_a_publish("flow/db-1.1.0", base, head, {}),
                         [f"{enabled.FILE}: a flow/* branch changes only flow versions, their expected results and engine-needs.json, as plain files"])
        self.assertEqual(cr.beyond_a_publish("t3/open-db", base, head, {}), [])

    def test_a_change_to_the_flags_runs_the_lite_store_check(self):
        self.assertIn("lite", cr.changed_tiers(TREE, flags({"lite": {"lite-coding": False}}), ("brain", "lite")))

    def test_the_initial_lists(self):
        tree = work_tree(ROOT)
        doc = enabled.read(tree)
        self.assertEqual(sorted(doc), ["brain", "lite"])
        self.assertEqual(doc["brain"], {f: False for f in FULL_OFF})
        self.assertEqual(doc["lite"], {w: False for w in LITE_OFF})
        self.assertEqual((len(FULL_OFF), len(LITE_OFF)), (115, 37))
        self.assertEqual(enabled.problems(tree), [])
        live = {"desktop-requirements", "desktop-triage", "desktop-coding", "desktop-issue-cycle", "desktop-debug", "desktop-subtask"}
        self.assertTrue(live.isdisjoint(doc["brain"]))
        self.assertTrue({"issue-to-pr", "bugfix-fast", "lite-triage"}.isdisjoint(doc["lite"]))
        self.assertIn("lite-coding", doc["lite"])  # the live check uses it

    def test_holds_json_is_still_published_from_the_flags_until_tamma_brains_reader_goes(self):
        store = dp.FolderStore(self.dir / "lite")
        tree = flags({"brain": {"db": False}, "lite": {"lite-coding": False, "issue-to-pr": True}})
        got = dp.deploy_holds(tree, {"lite": store}, 5, "c" * 40, KEYS)
        self.assertEqual([r["status"] for r in got], ["deployed", "deployed"])
        doc = dp.open_index((self.dir / "lite/production/holds.json").read_bytes(), KEYS, "holds")
        self.assertEqual(doc, {"schema": "tamma.flow-holds.v1", "channel": "production", "seq": 5, "commit": "c" * 40,
                               "reason": "being rewritten", "held": {"brain": {"db": {}}, "lite": {"lite-coding": {}}}})
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {"lite": store}, 5, "c" * 40, KEYS)], ["unchanged"] * 2)
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {"lite": store}, 4, "b" * 40, KEYS)], ["failed"] * 2)
        self.assertEqual([r["status"] for r in dp.deploy_holds(tree, {}, 6, "c" * 40, KEYS)], ["failed"] * 2)


if __name__ == "__main__":
    unittest.main()

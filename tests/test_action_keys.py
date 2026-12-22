import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import action_keys as ak  # noqa: E402
import check as cr  # noqa: E402
from layout import work_tree  # noqa: E402

DESKTOP_RELEASED = "d" * 40


def stage(id, **more):
    return {"stage_id": id, "kind": "bookkeeping", **more}


def brain(id, v="1.0.0", *stages):
    spec = {"workflow_id": id, "stages": list(stages)}
    return json.dumps({"definitionId": id, "customProperties": {"tamma:flowVersion": v, "tamma:catalogSpec": spec}}).encode()


def pack(v, workflows):
    """workflows: {workflow id: [exact_calls of its one stage]}"""
    return json.dumps({"pack_id": "reference", "version": v, "workflows": [
        {"workflow_id": w, "version": v, "stages": [{"stage_id": "s", "exact_calls": calls}]} for w, calls in workflows.items()]}).encode()


def git_action(key):
    return {"type": "git_action", "action_key": key}


def flags(**targets):
    return json.dumps(targets).encode()


def pin_file(desktop=None, coded=("git-commit-push",)):
    return json.dumps({"schema": ak.SCHEMA, "desktop": desktop,
                       "coded_flows": {"from": "Tam-ma/tamma abc1234 BrainCellBridgeService.cs", "flows": list(coded)}}).encode()


def flows_json(released=DESKTOP_RELEASED):
    tooling = {"repository": "Tam-ma/tamma-desktop", "released": released}
    return json.dumps({"sources": {"shared": {"tooling": tooling}, "local": {"tooling": tooling}}}).encode()


def with_desktop(tree, keys, coded=None, commit=DESKTOP_RELEASED):
    """tree with a pinned Desktop key file listing `keys` ({type: [key]}) and `coded` ({flow: {type: [key]}})."""
    copy = json.dumps({"keys": keys, **({"flows": coded} if coded is not None else {})}).encode()
    pin = {"repository": "Tam-ma/tamma-desktop", "path": "schemas/action-keys.json", "commit": commit,
           "sha256": hashlib.sha256(copy).hexdigest()}
    return {**tree, ak.FILE: pin_file(pin), ak.COPY: copy, "flows.json": flows_json()}


RESEARCH = brain("research", "1.0.0", stage("note", action_key="tracker.issue.comment"))
BASE = {
    ak.FILE: pin_file(),
    "flows.json": flows_json(),
    "enabled.json": flags(brain={"research": True, "release": False, "git-commit-push": False},
                          lite={"lite-coding": True, "issue-to-pr": False}),
    "brain/research/1.0.0.json": RESEARCH,
    "brain/release/1.0.0.json": brain("release", "1.0.0", stage("tag", action_key="git.release.publish"),
                                      stage("note", action_key="tracker.issue.comment")),
    "brain/git-commit-push/1.0.0.json": brain("git-commit-push", "1.0.0"),
    "lite/reference/1.0.0.json": pack("1.0.0", {"lite-coding": [git_action("commit")], "issue-to-pr": [git_action("push")]}),
}


def switch_on(tree, target, id):
    doc = json.loads(tree["enabled.json"])
    doc.setdefault(target, {})[id] = True
    return {**tree, "enabled.json": json.dumps(doc).encode()}


class Keys(unittest.TestCase):
    def test_a_brain_version_s_keys(self):
        doc = json.loads(brain("x", "1.0.0",
                               stage("a", action_key="tracker.issue.create"),
                               stage("b", call={"type": "git_action", "key": "git-commit-push.commit", "params": {}}),
                               stage("c", call={"type": "verify_gate", "checks": ["tests", "lint"]}),
                               {"stage_id": "d", "kind": "work", "after": [
                                   {"type": "tracker_action", "key": "tracker.issue.label"},
                                   {"type": "verify_gate", "checks": ["build"]}]}))
        self.assertEqual(ak.version_keys("brain", doc), {"x": {
            "tracker_action:tracker.issue.create", "git_action:git-commit-push.commit", "verify_gate:tests",
            "verify_gate:lint", "tracker_action:tracker.issue.label", "verify_gate:build"}})

    def test_a_brain_bookkeeping_action_key_goes_out_as_a_tracker_action(self):
        # tamma's CatalogFlowPolicy sends a bookkeeping stage's action_key as ExactCall.TrackerAction.
        doc = json.loads(brain("x", "1.0.0", stage("a", action_key="git.push")))
        self.assertEqual(ak.version_keys("brain", doc), {"x": {"tracker_action:git.push"}})

    def test_a_lite_pack_s_keys_are_per_workflow(self):
        doc = json.loads(pack("1.0.0", {
            "one": [{"type": "provider_turn", "role": "r"}, git_action("commit"),
                    {"type": "verify_gate", "gate_id": "ci-equivalent", "required_checks": ["tests", "lint"]}],
            "two": [{"type": "mcp_tool", "server": "github", "tool": "get_pull_request_diff"}]}))
        self.assertEqual(ak.version_keys("lite", doc), {
            "one": {"git_action:commit", "verify_gate:tests", "verify_gate:lint"},
            "two": {"mcp_tool:github.get_pull_request_diff"}})

    def test_a_desktop_flow_has_no_call_keys(self):
        # Desktop's own check (tamma flow check) refuses an action a shared or local flow names that the app lacks.
        doc = {"id": "a.b", "version": "1.0.0", "stages": [{"stage_id": "s", "kind": "action", "action": "repos.find"}]}
        self.assertEqual(ak.version_keys("shared", doc), {"a.b": set()})

    def test_a_brain_caller_has_the_keys_of_the_sub_flows_it_pins(self):
        child = brain("child", "1.0.0", stage("p", action_key="git.push"))
        caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "child", "version": "1.0.0"}})
        tree = {"brain/child/1.0.0.json": child, "brain/caller/1.0.0.json": caller}
        self.assertEqual(ak.keys_of(tree, "brain/caller/1.0.0.json", ak.read_pin(BASE)), {"caller": ak.Found({"tracker_action:git.push"}, set())})


class Interim(unittest.TestCase):
    def test_the_fallback_is_the_keys_of_enabled_flows(self):
        found = ak.supported(BASE)
        self.assertEqual(found.source, "enabled")
        self.assertEqual(found.keys, {"tracker_action:tracker.issue.comment", "git_action:commit"})

    def test_switching_on_a_flow_with_an_unused_key_is_refused(self):
        found = ak.problems(BASE, switch_on(BASE, "brain", "release"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("brain/release/1.0.0.json", found[0])
        self.assertIn("tracker_action:git.release.publish", found[0])
        self.assertIn("no enabled flow uses", found[0])

    def test_switching_on_a_flow_whose_keys_enabled_flows_use_passes(self):
        tree = {**BASE, "brain/release/1.0.0.json": brain("release", "1.0.0", stage("note", action_key="tracker.issue.comment"))}
        self.assertEqual(ak.problems(tree, switch_on(tree, "brain", "release")), [])

    def test_a_lite_workflow_is_switched_on_by_its_own_id(self):
        found = ak.problems(BASE, switch_on(BASE, "lite", "issue-to-pr"))
        self.assertTrue(found and "issue-to-pr" in found[0] and "git_action:push" in found[0], found)

    def test_a_new_version_of_an_enabled_flow_with_a_new_key_is_refused(self):
        head = {**BASE, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("pr", action_key="forge.pr.create"))}
        found = ak.problems(BASE, head)
        self.assertTrue(found and "brain/research/1.1.0.json" in found[0] and "forge.pr.create" in found[0], found)

    def test_a_new_version_of_an_off_flow_is_not_checked(self):
        head = {**BASE, "brain/release/1.1.0.json": brain("release", "1.1.0", stage("x", action_key="secret.rotate"))}
        self.assertEqual(ak.problems(BASE, head), [])

    def test_a_new_flow_with_no_flag_is_on_and_is_checked(self):
        head = {**BASE, "brain/fresh/1.0.0.json": brain("fresh", "1.0.0", stage("x", action_key="secret.rotate"))}
        self.assertTrue(ak.problems(BASE, head))

    def test_a_key_added_in_the_same_change_does_not_vouch_for_itself(self):
        # The supported set comes from the base: two flows switched on together cannot vouch for each other.
        tree = {**BASE, "brain/other/1.0.0.json": brain("other", "1.0.0", stage("t", action_key="git.release.publish")),
                "enabled.json": flags(brain={"research": True, "release": False, "other": False, "git-commit-push": False},
                                      lite={"lite-coding": True, "issue-to-pr": False})}
        head = switch_on(switch_on(tree, "brain", "release"), "brain", "other")
        self.assertEqual(len(ak.problems(tree, head)), 2)

    def test_switching_off_is_never_refused(self):
        doc = json.loads(BASE["enabled.json"])
        doc["brain"]["research"] = False
        self.assertEqual(ak.problems(BASE, {**BASE, "enabled.json": json.dumps(doc).encode()}), [])

    def test_a_coded_flow_is_refused_until_desktop_names_its_keys(self):
        found = ak.problems(BASE, switch_on(BASE, "brain", "git-commit-push"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("tamma code", found[0])

    def test_a_caller_of_a_coded_sub_flow_is_refused_too(self):
        caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "git-commit-push", "version": "1.0.0"}})
        head = {**BASE, "brain/caller/1.0.0.json": caller}
        found = ak.problems(BASE, head)
        self.assertTrue(found and "git-commit-push" in found[0] and "tamma code" in found[0], found)


class Pinned(unittest.TestCase):
    def test_a_pinned_desktop_file_replaces_the_fallback(self):
        tree = with_desktop(BASE, {"tracker_action": ["tracker.issue.comment", "git.release.publish"], "git_action": ["commit"]})
        found = ak.supported(tree)
        self.assertEqual(found.source, "desktop")
        self.assertEqual(ak.problems(tree, switch_on(tree, "brain", "release")), [])

    def test_a_key_the_desktop_file_lacks_is_refused_even_if_an_enabled_flow_uses_it(self):
        tree = with_desktop(BASE, {"git_action": ["commit"]})
        head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("note", action_key="tracker.issue.comment"))}
        found = ak.problems(tree, head)
        self.assertTrue(found and "the pinned Desktop key file" in found[0], found)

    def test_desktop_names_a_coded_flow_s_keys(self):
        keys = {"tracker_action": ["tracker.issue.comment"], "git_action": ["commit", "git-commit-push.commit"]}
        named = with_desktop(BASE, keys, {"git-commit-push": {"git_action": ["git-commit-push.commit"]}})
        self.assertEqual(ak.problems(named, switch_on(named, "brain", "git-commit-push")), [])
        unrunnable = with_desktop(BASE, keys, {"git-commit-push": {"hygiene_action": ["scan"]}})
        found = ak.problems(unrunnable, switch_on(unrunnable, "brain", "git-commit-push"))
        self.assertTrue(found and "hygiene_action:scan" in found[0], found)
        unnamed = with_desktop(BASE, keys)
        self.assertTrue(ak.problems(unnamed, switch_on(unnamed, "brain", "git-commit-push")))

    def test_the_pin_is_checked(self):
        good = with_desktop(BASE, {"git_action": ["commit"]})
        self.assertEqual(ak.pin_problems(good), [])
        self.assertEqual(ak.pin_problems(BASE), [])
        self.assertTrue(ak.pin_problems({**good, ak.COPY: good[ak.COPY] + b" "}))  # sha256
        self.assertTrue(ak.pin_problems({k: v for k, v in good.items() if k != ak.COPY}))  # no copy
        self.assertTrue(ak.pin_problems({**BASE, ak.COPY: good[ak.COPY]}))  # a copy with no pin
        self.assertTrue(ak.pin_problems(with_desktop(BASE, {"git_action": ["commit"]}, commit="e" * 40)))  # not the release
        self.assertTrue(ak.pin_problems({**BASE, ak.FILE: b"{}"}))
        self.assertTrue(ak.pin_problems({**BASE, ak.FILE: pin_file({"repository": "Tam-ma/tamma-desktop"})}))
        self.assertTrue(ak.pin_problems({**good, ak.COPY: json.dumps({"keys": {"git_action": "commit"}}).encode()}
                                        | {ak.FILE: pin_file({**json.loads(good[ak.FILE])["desktop"],
                                                              "sha256": hashlib.sha256(json.dumps({"keys": {"git_action": "commit"}}).encode()).hexdigest()})}))

    def test_the_pin_file_cannot_go_away(self):
        self.assertTrue(ak.problems(BASE, {k: v for k, v in BASE.items() if k != ak.FILE}))

    def test_the_product_check_compares_the_copy_with_desktop_s_file(self):
        tree = with_desktop(BASE, {"git_action": ["commit"]})
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            (clone / "schemas").mkdir()
            (clone / "schemas/action-keys.json").write_bytes(tree[ak.COPY])
            self.assertEqual(ak.desktop_problems(tree, clone), [])
            (clone / "schemas/action-keys.json").write_bytes(b"{}")
            self.assertTrue(ak.desktop_problems(tree, clone))
            (clone / "schemas/action-keys.json").unlink()
            self.assertTrue(ak.desktop_problems(tree, clone))
        self.assertEqual(ak.desktop_problems(BASE, Path("/nonexistent")), [])  # nothing pinned yet


class Review(unittest.TestCase):
    """Regressions from review."""

    def test_the_head_s_desktop_file_decides(self):
        # A change that moves the pin: the release it pins is what runs the flow.
        old = with_desktop(BASE, {"tracker_action": ["tracker.issue.comment", "git.release.publish"], "git_action": ["commit"]})
        new = with_desktop(BASE, {"tracker_action": ["tracker.issue.comment"], "git_action": ["commit"]})
        found = ak.problems(old, switch_on(new, "brain", "release"))
        self.assertTrue(found and "git.release.publish" in found[0], found)
        self.assertEqual(ak.problems(new, switch_on(old, "brain", "release")), [])

    def test_the_active_brain_version_is_checked_too(self):
        # 2.0.0 needs an engine the pinned tamma lacks, so deploy makes 1.0.0 active: both are checked.
        held = json.loads(brain("release", "2.0.0", stage("note", action_key="tracker.issue.comment")))
        held["requires"] = {"engine": ">=999"}
        tree = {**BASE, "brain/release/2.0.0.json": json.dumps(held).encode(),
                "engine-features.json": (ROOT / "engine-features.json").read_bytes(),
                "engine-needs.json": (ROOT / "engine-needs.json").read_bytes()}
        found = ak.problems(tree, switch_on(tree, "brain", "release"))
        self.assertTrue(found and "brain/release/1.0.0.json" in found[0] and "git.release.publish" in found[0], found)

    def test_keys_go_by_the_path_s_id(self):
        doc = json.loads(brain("release", "1.1.0", stage("x", action_key="secret.rotate")))
        doc["customProperties"]["tamma:workflowId"] = "elsewhere"
        head = {**switch_on(BASE, "brain", "release"), "brain/release/1.1.0.json": json.dumps(doc).encode()}
        found = ak.problems(BASE, head)
        self.assertTrue(any("brain release uses" in p and "secret.rotate" in p for p in found), found)

    def test_a_coded_flow_s_entry_names_keys(self):
        empty = with_desktop(BASE, {"git_action": ["commit"]}, {"git-commit-push": {}})
        self.assertTrue(ak.pin_problems(empty))
        self.assertEqual(ak.problems(empty, switch_on(empty, "brain", "git-commit-push")), [])  # pin_problems refuses it
        self.assertRaises(ak.Invalid, ak.supported, empty)
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({"keys": {}, "flows": {"x": {"git_action": []}}}).encode())

    def test_the_desktop_path_stays_in_its_checkout(self):
        for bad in ("/etc/x.json", "../x.json", "a/../../x.json", "./x.json", "a//x.json", "a\\x.json", "C:x.json", ""):
            with self.subTest(path=bad):
                pin = {**json.loads(with_desktop(BASE, {"git_action": ["commit"]})[ak.FILE])["desktop"], "path": bad}
                self.assertTrue(ak.pin_problems({**BASE, ak.FILE: pin_file(pin)}))
        tree = with_desktop(BASE, {"git_action": ["commit"]})
        with tempfile.TemporaryDirectory() as tmp:
            clone, outside = Path(tmp) / "clone", Path(tmp) / "outside.json"
            (clone / "schemas").mkdir(parents=True)
            outside.write_bytes(tree[ak.COPY])
            (clone / "schemas/action-keys.json").symlink_to(outside)
            found = ak.desktop_problems(tree, clone)
            self.assertTrue(found and "outside" in found[0], found)

    def test_a_coded_chain_two_levels_down(self):
        mid = brain("mid", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "git-commit-push", "version": "1.0.0"}})
        top = brain("top", "1.0.0", stage("n", action_key="tracker.issue.comment"),
                    {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "mid", "version": "1.0.0"}})
        tree = {**BASE, "brain/mid/1.0.0.json": mid, "brain/top/1.0.0.json": top}
        self.assertEqual(ak.keys_of(tree, "brain/top/1.0.0.json", ak.read_pin(tree))["top"],
                         ak.Found({"tracker_action:tracker.issue.comment"}, {"git-commit-push"}))
        found = ak.problems(BASE, tree)
        self.assertTrue(any("brain/top/1.0.0.json" in p and "git-commit-push" in p for p in found), found)

    def test_a_lite_workflow_in_the_newest_and_the_active_pack(self):
        # 2.0.0 is held (it needs a gateway nobody has), so 1.0.0 stays active: a key in either is checked.
        newer = json.loads(pack("2.0.0", {"lite-coding": [git_action("commit")], "issue-to-pr": [git_action("commit")]}))
        for w in newer["workflows"]:
            w["requires"] = {"engine": ">=1", "gateway": ">=999.0.0"}
        tree = {**BASE, "lite/reference/2.0.0.json": json.dumps(newer).encode(),
                "engine-features.json": (ROOT / "engine-features.json").read_bytes(),
                "engine-needs.json": (ROOT / "engine-needs.json").read_bytes()}
        found = ak.problems(tree, switch_on(tree, "lite", "issue-to-pr"))
        self.assertTrue(found and "lite/reference/1.0.0.json" in found[0] and "git_action:push" in found[0], found)


class CodedList(unittest.TestCase):
    POLICY = "apps/tamma-elsa/src/Tamma.ElsaServer/BrainCell/"

    def tamma(self, tmp: Path, roots: str, children: str):
        d = tmp / self.POLICY
        d.mkdir(parents=True)
        (d / "BrainCellBridgeService.cs").write_text(
            "class S {\n public static readonly IReadOnlyDictionary<string, string> RootWorkflows = new Dictionary<string, string>(StringComparer.Ordinal)\n"
            f" {{\n{roots}\n }};\n public static readonly IReadOnlyDictionary<string, string> ChildWorkflows = new Dictionary<string, string>(StringComparer.Ordinal)\n"
            f" {{\n{children}\n }};\n}}\n")
        (d / "RepoGitPolicy.cs").write_text('class RepoGitPolicy {\n    public const string GitCommitPushId = "git-commit-push";\n'
                                            '    public const string RepoHygieneId = "repo-hygiene";\n}\n')
        return tmp

    def test_the_coded_list_is_tamma_s_coded_workflows(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = self.tamma(Path(tmp), "[RepoGitPolicy.GitCommitPushId] = RepoGitPolicy.GitCommitPushId,",
                               "[RepoGitPolicy.RepoHygieneId] = RepoGitPolicy.RepoHygieneId,")
            self.assertEqual(ak.coded_in_tamma(clone), {"git-commit-push", "repo-hygiene"})
            tree = {**BASE, ak.FILE: pin_file(coded=("git-commit-push", "repo-hygiene"))}
            self.assertEqual(ak.coded_problems(tree, clone), [])
            found = ak.coded_problems(BASE, clone)
            self.assertTrue(found and "repo-hygiene" in found[0], found)

    def test_an_entry_it_cannot_resolve_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = self.tamma(Path(tmp), '[RepoGitPolicy.GitCommitPushId] = RepoGitPolicy.GitCommitPushId,\n["new-flow"] = "new-flow",',
                               "[RepoGitPolicy.RepoHygieneId] = RepoGitPolicy.RepoHygieneId,")
            self.assertIsNone(ak.coded_in_tamma(clone))
            self.assertTrue(ak.coded_problems(BASE, clone))

    def test_tamma_s_list_that_cannot_be_read_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(ak.coded_problems(BASE, Path(tmp)))

    def test_the_coded_list_covers_review_s_coded_flows(self):
        listed = set(json.loads((ROOT / ak.FILE).read_text())["coded_flows"]["flows"])
        review = {f["flow_id"] for f in json.loads((ROOT / "review/standard/coded-flows.json").read_text())["flows"]}
        self.assertLessEqual(review, listed)

    def test_the_coded_list_matches_tamma_at_the_released_commit(self):
        import os
        tamma = os.environ.get("TAMMA_DIR")
        if not tamma:
            self.skipTest("TAMMA_DIR names no tamma clone")
        released = json.loads((ROOT / "flows.json").read_text())["sources"]["brain"]["tooling"]["released"]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for name in ("BrainCellBridgeService", "RepoGitPolicy", "DesktopCyclePolicy", "DesktopTriagePolicy",
                         "DesktopRequirementsPolicy", "DesktopCodingPolicy", "DesktopDebugPolicy"):
                (out / self.POLICY).mkdir(parents=True, exist_ok=True)
                (out / self.POLICY / f"{name}.cs").write_bytes(subprocess.run(
                    ["git", "show", f"{released}:{self.POLICY}{name}.cs"], cwd=tamma, capture_output=True, check=True).stdout)
            self.assertEqual(ak.coded_problems(work_tree(ROOT), out), [])


class Repo(unittest.TestCase):
    def test_this_repository_passes(self):
        tree = work_tree(ROOT)
        self.assertEqual(ak.pin_problems(tree), [])
        self.assertEqual(ak.problems(tree, tree), [])

    def test_the_pin_is_a_checker_file(self):
        for path in (ak.FILE, ak.COPY, "tools/action_keys.py"):
            self.assertIn(path, cr.CHECKER)

    def test_the_structure_check_runs_it(self):
        found = cr.problems(BASE, switch_on(BASE, "brain", "release"))
        self.assertTrue(any("git.release.publish" in p for p in found), found)


if __name__ == "__main__":
    unittest.main()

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


# Desktop's key file exactly as it ships in 0.1.70 (crates/tammad/contracts/brain-call-keys.v1.json).
SAMPLE = json.loads("""
{"schema":"tamma.brain-call-keys.v1","source":"tamma-desktop",
 "call_types":["file_issue","git_action","mcp_tool","provider_turn","tracker_action","verify_gate"],
 "call_types_by_flow":{
  "desktop-coding":["file_issue","git_action","provider_turn","tracker_action","verify_gate"],
  "desktop-debug":["file_issue","git_action","provider_turn","tracker_action","verify_gate"],
  "desktop-issue-cycle":["file_issue","git_action","mcp_tool","provider_turn","tracker_action","verify_gate"],
  "desktop-requirements":["provider_turn"],
  "desktop-subtask":["file_issue","git_action","mcp_tool","provider_turn","tracker_action","verify_gate"],
  "desktop-triage":["file_issue","git_action","mcp_tool","provider_turn","tracker_action","verify_gate"]},
 "git_action_keys":["commit","commit_work_in_progress","diff_stat","merge","open_pull_request","push","status","sync"],
 "git_action_keys_by_flow":{"desktop-coding":["commit","commit_work_in_progress"],"desktop-debug":["commit","commit_work_in_progress"]},
 "tracker_action_keys":["file_issue"],
 "verify_gate_checks":["build","lint","test","tests"],
 "mcp_tools":[{"server":"github","tool":"get_pull_request_diff"}],
 "unsupported_call_types":["done_facts","hygiene_action","project_probe"]}
""")
FIELDS = {"git_action": "git_action_keys", "tracker_action": "tracker_action_keys", "verify_gate": "verify_gate_checks"}


def desktop_doc(keys=None, **fields):
    """SAMPLE with the key lists of `keys` ({type: [key]}) and any other field replaced."""
    return {**SAMPLE, **{FIELDS[t]: ks for t, ks in (keys or {}).items()}, **fields}


def with_desktop(tree, keys=None, commit=DESKTOP_RELEASED, **fields):
    """tree with a pinned Desktop key file: SAMPLE, its lists of `keys` ({type: [key]}) and `fields` replaced."""
    copy = json.dumps(desktop_doc(keys, **fields)).encode()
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
            "verify_gate:lint", "tracker_action:tracker.issue.label", "verify_gate:build",
            "git_action", "verify_gate", "tracker_action"}})  # each call's bare type too

    def test_a_brain_bookkeeping_action_key_goes_out_as_a_tracker_action(self):
        # tamma's CatalogFlowPolicy sends a bookkeeping stage's action_key as ExactCall.TrackerAction.
        doc = json.loads(brain("x", "1.0.0", stage("a", action_key="git.push")))
        self.assertEqual(ak.version_keys("brain", doc), {"x": {"tracker_action", "tracker_action:git.push"}})

    def test_a_lite_pack_s_keys_are_per_workflow(self):
        doc = json.loads(pack("1.0.0", {
            "one": [{"type": "provider_turn", "role": "r"}, git_action("commit"),
                    {"type": "verify_gate", "gate_id": "ci-equivalent", "required_checks": ["tests", "lint"]}],
            "two": [{"type": "mcp_tool", "server": "github", "tool": "get_pull_request_diff"}]}))
        self.assertEqual(ak.version_keys("lite", doc), {
            "one": {"provider_turn", "git_action", "git_action:commit", "verify_gate", "verify_gate:tests", "verify_gate:lint"},
            "two": {"mcp_tool", 'mcp_tool:["github", "get_pull_request_diff"]'}})

    def test_a_desktop_flow_has_no_call_keys(self):
        # Desktop's own check (tamma flow check) refuses an action a shared or local flow names that the app lacks.
        doc = {"id": "a.b", "version": "1.0.0", "stages": [{"stage_id": "s", "kind": "action", "action": "repos.find"}]}
        self.assertEqual(ak.version_keys("shared", doc), {"a.b": set()})

    def test_a_brain_caller_has_the_keys_of_the_sub_flows_it_pins(self):
        child = brain("child", "1.0.0", stage("p", action_key="git.push"))
        caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "child", "version": "1.0.0"}})
        tree = {"brain/child/1.0.0.json": child, "brain/caller/1.0.0.json": caller}
        self.assertEqual(ak.keys_of(tree, "brain/caller/1.0.0.json", ak.read_pin(BASE)), {"caller": ak.Found({("child", "tracker_action"), ("child", "tracker_action:git.push")}, set())})


class Interim(unittest.TestCase):
    def test_the_fallback_is_the_keys_of_enabled_flows(self):
        found = ak.supported(BASE)
        self.assertEqual(found.source, "enabled")
        self.assertEqual(found.keys, {"tracker_action", "tracker_action:tracker.issue.comment", "git_action", "git_action:commit"})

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
        tree = with_desktop(BASE, {"git_action": ["commit"], "tracker_action": []})
        head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("note", action_key="tracker.issue.comment"))}
        found = ak.problems(tree, head)
        self.assertTrue(found and "the pinned Desktop key file" in found[0], found)

    def flow_tree(self, flow, *stages):
        """BASE with `flow` off, its one version made of `stages`, and Desktop's file (SAMPLE) pinned."""
        tree = {**BASE, f"brain/{flow}/1.0.0.json": brain(flow, "1.0.0", *stages),
                "enabled.json": flags(brain={"research": True, "release": False, "git-commit-push": False, flow: False},
                                      lite={"lite-coding": True, "issue-to-pr": False})}
        out = with_desktop(tree)
        out[ak.FILE] = pin_file(json.loads(out[ak.FILE])["desktop"], coded=("git-commit-push", "desktop-coding",
                                "desktop-debug", "desktop-issue-cycle", "desktop-requirements"))
        return out

    def opens(self, flow, *stages):
        tree = self.flow_tree(flow, *stages)
        return ak.problems(tree, switch_on(tree, "brain", flow))

    def test_the_final_file(self):
        # The cases of Desktop's 0.1.70 file, as the orchestrator gave them.
        push = stage("p", call={"type": "git_action", "key": "push"})
        found = self.opens("desktop-coding", push)  # its own git_action list has commit and commit_work_in_progress
        self.assertTrue(found and "git_action:push" in found[0], found)
        self.assertEqual(self.opens("desktop-coding", stage("c", call={"type": "git_action", "key": "commit"})), [])
        self.assertEqual(self.opens("desktop-issue-cycle", stage("m", call={"type": "git_action", "key": "merge"})), [])
        found = self.opens("desktop-requirements", stage("v", call={"type": "verify_gate", "checks": ["tests"]}))
        self.assertTrue(found and "verify_gate:tests" in found[0], found)
        self.assertEqual(self.opens("plain", stage("d", call={"type": "git_action", "key": "diff_stat"})), [])
        found = self.opens("plain", stage("t", call={"type": "tracker_action", "key": "triage.mark"}))
        self.assertTrue(found and "tracker_action:triage.mark" in found[0], found)
        self.assertEqual(self.opens("plain", stage("f", call={"type": "tracker_action", "key": "file_issue"}),
                                    stage("g", call={"type": "file_issue"})), [])

    def test_a_coded_flow_with_a_file_has_no_refusal_of_its_own(self):
        self.assertEqual(self.opens("desktop-coding"), [])
        tree = self.flow_tree("desktop-coding")
        tree = {k: v for k, v in tree.items() if k != ak.COPY}
        tree[ak.FILE] = pin_file(coded=("git-commit-push", "desktop-coding"))
        found = ak.problems(tree, switch_on(tree, "brain", "desktop-coding"))  # no file pinned
        self.assertTrue(found and "tamma code" in found[0], found)

    def test_a_coded_flow_the_file_does_not_name_is_refused(self):
        # tamma's code sends git_action keys for git-commit-push and repo-hygiene (RepoGitPolicy.cs) that no flow file
        # shows. Desktop's file says what it runs for a coded flow only where call_types_by_flow names it.
        for flow in ("git-commit-push", "repo-hygiene"):
            with self.subTest(flow=flow):
                tree = self.flow_tree("desktop-coding")
                tree[f"brain/{flow}/1.0.0.json"] = brain(flow, "1.0.0")
                doc = json.loads(tree["enabled.json"])
                doc["brain"][flow] = False
                tree["enabled.json"] = json.dumps(doc).encode()
                tree[ak.FILE] = pin_file(json.loads(tree[ak.FILE])["desktop"], coded=("git-commit-push", "repo-hygiene", "desktop-coding"))
                found = ak.problems(tree, switch_on(tree, "brain", flow))
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"runs tamma code whose keys no flow file shows ({flow}", found[0])
                self.assertIn("Desktop's key file does not name it in call_types_by_flow", found[0])
                caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": flow, "version": "1.0.0"}})
                found = ak.problems(tree, {**tree, "brain/caller/1.0.0.json": caller})
                self.assertTrue(any(f"({flow}" in p and "call_types_by_flow" in p for p in found), found)
        self.assertEqual(self.opens("desktop-coding"), [], "a coded flow the file names")

    def test_any_list_can_come_by_flow(self):
        # <list>_by_flow works the same for each list: the flow it names uses it, any other the general list.
        for field, call, key in (("verify_gate_checks", {"type": "verify_gate", "checks": ["lint"]}, "verify_gate:lint"),
                                 ("tracker_action_keys", {"type": "tracker_action", "key": "file_issue"}, "tracker_action:file_issue"),
                                 ("mcp_tools", {"type": "mcp_tool", "server": "github", "tool": "get_pull_request_diff"},
                                  'mcp_tool:["github", "get_pull_request_diff"]'),
                                 ("unsupported_call_types", {"type": "file_issue"}, "file_issue")):
            with self.subTest(field=field):
                narrow = [] if field != "unsupported_call_types" else ["file_issue"]
                doc = {**SAMPLE, f"{field}_by_flow": {"x": narrow}}
                if field == "unsupported_call_types":
                    doc["call_types_by_flow"] = {**SAMPLE["call_types_by_flow"], "x": ["provider_turn"]}
                keys = ak.desktop_file(json.dumps(doc).encode())
                self.assertFalse(keys.runs("x", key))
                self.assertTrue(keys.runs("y", key))
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({**SAMPLE, "mcp_tools_by_flow": {"x": ["github"]}}).encode())
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({**SAMPLE, "call_types_by_flow": {"x": [1]}}).encode())
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({**SAMPLE, "call_types_by_flow": []}).encode())
        # A flow whose call types include one that is unsupported for it: refused.
        bad = {**SAMPLE, "call_types_by_flow": {"x": ["done_facts"]}}
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps(bad).encode())

    def test_a_sub_flow_s_keys_go_by_the_sub_flow(self):
        tree = self.flow_tree("desktop-coding", stage("p", call={"type": "git_action", "key": "push"}))
        caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "desktop-coding", "version": "1.0.0"}})
        found = ak.problems(tree, {**tree, "brain/caller/1.0.0.json": caller})
        self.assertTrue(found and "git_action:push" in found[0], found)  # desktop-coding's list, not the caller's
        ok = self.flow_tree("desktop-coding", stage("p", call={"type": "git_action", "key": "commit"}))
        self.assertEqual(ak.problems(ok, {**ok, "brain/caller/1.0.0.json": caller}), [])

    def test_devrun_call_types_fail_closed(self):
        for extra in ({"devrun_call_types": ["file_issue"]}, {"capabilities": ["data_calls"]}, {"notes": "x"},
                      {"devrun_call_types": ["file_issue"], "call_types_by_flow": {}}, {"schema_by_flow": {}}):
            with self.subTest(extra=extra):
                self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({**SAMPLE, **extra}).encode())

    def test_call_types(self):
        # A type the file lists as unsupported, or doesn't list, is refused whatever its key.
        tree = with_desktop(BASE)
        for call, key in (({"type": "hygiene_action", "key": "scan"}, "hygiene_action:scan"),
                          ({"type": "done_facts", "key": "x"}, "done_facts:x"),
                          ({"type": "project_probe", "key": "git_status"}, "project_probe:git_status"),
                          ({"type": "brand_new", "key": "x"}, "brand_new:x")):
            with self.subTest(key=key):
                head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("s", call=call))}
                found = ak.problems(tree, head)
                self.assertTrue(found and key in found[0], found)
        ok = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("s", call={"type": "file_issue"}),
                                                         stage("v", call={"type": "verify_gate", "checks": ["build", "test"]}))}
        self.assertEqual(ak.problems(tree, ok), [])

    def test_each_type_against_its_own_list(self):
        tree = with_desktop(BASE)
        good = [{"type": "git_action", "key": "sync"}, {"type": "verify_gate", "checks": ["lint"]},
                {"type": "mcp_tool", "server": "github", "tool": "get_pull_request_diff"},
                {"type": "tracker_action", "key": "file_issue"}]
        bad = [({"type": "git_action", "key": "git-commit-push.push"}, "git_action:git-commit-push.push"),
               ({"type": "verify_gate", "checks": ["fmt"]}, "verify_gate:fmt"),
               ({"type": "mcp_tool", "server": "github", "tool": "merge_pull_request"}, 'mcp_tool:["github", "merge_pull_request"]'),
               ({"type": "mcp_tool", "server": "gitlab", "tool": "get_pull_request_diff"}, 'mcp_tool:["gitlab", "get_pull_request_diff"]'),
               ({"type": "tracker_action", "key": "tracker.issue.create"}, "tracker_action:tracker.issue.create")]
        head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", {"stage_id": "w", "kind": "work", "after": good})}
        self.assertEqual(ak.problems(tree, head), [])
        for call, key in bad:
            with self.subTest(key=key):
                head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("s", call=call))}
                found = ak.problems(tree, head)
                self.assertTrue(found and key in found[0], found)
        # A bookkeeping action_key goes out as a tracker_action.
        head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("s", action_key="forge.pr.create"))}
        self.assertTrue(any("tracker_action:forge.pr.create" in p for p in ak.problems(tree, head)))

    def test_a_lite_pack_against_the_file(self):
        tree = with_desktop(BASE)
        head = switch_on(tree, "lite", "issue-to-pr")
        self.assertEqual(ak.problems(tree, head), [])  # git_action push is listed
        tree = with_desktop(BASE, {"git_action": ["commit"]})
        self.assertTrue(ak.problems(tree, switch_on(tree, "lite", "issue-to-pr")))

    def test_every_call_s_type_is_checked_even_with_no_key(self):
        # desktop-requirements may only make provider turns: a verify_gate with no checks is still a verify_gate.
        found = self.opens("desktop-requirements", stage("v", call={"type": "verify_gate", "checks": []}))
        self.assertTrue(found and "verify_gate" in found[0], found)
        found = self.opens("plain", stage("v", call={"type": "verify_gate", "checks": "tests"}))  # malformed checks
        self.assertTrue(found and "verify_gate:" in found[0], found)
        # A Lite workflow's provider_turn goes by that workflow's call types.
        keys = ak.desktop_file(json.dumps({**SAMPLE, "call_types_by_flow": {"issue-to-pr": []}}).encode())
        self.assertFalse(keys.runs("issue-to-pr", "provider_turn"))
        self.assertTrue(keys.runs("lite-coding", "provider_turn"))
        doc = json.loads(pack("1.0.0", {"w": [{"type": "provider_turn", "role": "r"}]}))
        self.assertEqual(ak.version_keys("lite", doc), {"w": {"provider_turn"}})

    def test_a_lite_workflow_s_own_lists(self):
        tree = with_desktop(BASE, git_action_keys_by_flow={"issue-to-pr": ["commit"]})
        found = ak.problems(tree, switch_on(tree, "lite", "issue-to-pr"))
        self.assertTrue(found and "issue-to-pr" in found[0] and "git_action:push" in found[0], found)
        tree = with_desktop(BASE, git_action_keys_by_flow={"lite-coding": ["commit"]})
        self.assertEqual(ak.problems(tree, switch_on(tree, "lite", "issue-to-pr")), [])

    def test_an_mcp_pair_keeps_its_parts(self):
        keys = ak.desktop_file(json.dumps({**SAMPLE, "mcp_tools": [{"server": "a.b", "tool": "c"}]}).encode())
        self.assertTrue(keys.runs("x", ak._key({"type": "mcp_tool", "server": "a.b", "tool": "c"})[-1]))
        self.assertFalse(keys.runs("x", ak._key({"type": "mcp_tool", "server": "a", "tool": "b.c"})[-1]))

    def test_a_keyed_call_with_no_key_is_refused(self):
        self.assertRaises(ak.Invalid, ak.desktop_file, json.dumps({**SAMPLE, "git_action_keys": ["commit", ""]}).encode())
        for call in ({"type": "git_action"}, {"type": "git_action", "key": ""}, {"type": "tracker_action"},
                     {"type": "mcp_tool", "server": "github"}):
            with self.subTest(call=call):
                found = self.opens("plain", stage("s", call=call))
                self.assertTrue(found, found)
        # Nor does an enabled flow with the same malformed call vouch for it.
        base = {**BASE, "brain/research/1.0.0.json": brain("research", "1.0.0", stage("g", call={"type": "git_action"}))}
        head = {**base, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("g", call={"type": "git_action"}))}
        self.assertTrue(ak.problems(base, head))

    def test_a_coded_caller_still_says_what_needs_a_later_file(self):
        child = brain("git-commit-push", "1.0.0", {"stage_id": "g", "kind": "gate", "human_approval_action": "handoff.person_done"})
        caller = brain("caller", "1.0.0", {"stage_id": "c", "kind": "work", "sub_flow": {"workflow_id": "git-commit-push", "version": "1.0.0"}})
        tree = {**BASE, "brain/git-commit-push/1.0.0.json": child}
        found = ak.problems(tree, {**tree, "brain/caller/1.0.0.json": caller})
        self.assertTrue(any("needs a later Desktop key file" in p for p in found), found)
        self.assertTrue(any("tamma code" in p for p in found), found)

    def test_what_waits_for_0_1_71(self):
        # handoff.person_done (a gate action) and a call on an earlier stage's list (data_calls) are needs, not keys: no
        # key file this reads lists them, so they are refused outright. The published-documents store is the tracker
        # key tracker.doc.publish, which tracker_action_keys covers. A doc.accept.* gate action is not a key.
        person = {"stage_id": "g", "kind": "gate", "human_approval_action": "handoff.person_done"}
        items = stage("c", call={"type": "tracker_action", "key": "file_issue", "params": {"items": {"from": "draft.issues"}}})
        self.assertEqual(ak.version_keys("brain", json.loads(brain("x", "1.0.0", person, items))),
                         {"x": {"needs:handoff.person_done", "needs:data_calls", "tracker_action", "tracker_action:file_issue"}})
        for st, need in ((person, "handoff.person_done"), (items, "data_calls")):
            for tree in (with_desktop(BASE), BASE):
                with self.subTest(need=need, pinned=tree is not BASE):
                    found = ak.problems(tree, {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", st)})
                    self.assertTrue(any(need in p and "needs a later Desktop key file" in p for p in found), found)
        tree = with_desktop(BASE)
        head = {**tree, "brain/research/1.1.0.json": brain("research", "1.1.0", stage("p", action_key="tracker.doc.publish"))}
        self.assertTrue(any("tracker.doc.publish" in p for p in ak.problems(tree, head)))
        other = {"stage_id": "g", "kind": "gate", "human_approval_action": "doc.accept.acceptance_criteria"}
        self.assertEqual(ak.version_keys("brain", json.loads(brain("x", "1.0.0", other))), {"x": set()})

    def test_the_file_is_read_closed(self):
        self.assertEqual(ak.desktop_file(json.dumps(SAMPLE).encode()).source, "tamma-desktop")
        broken = [{**SAMPLE, "schema": "tamma.brain-call-keys.v2"}, {**SAMPLE, "source": "tamma"}, b"[]", b"{",
                  {**SAMPLE, "git_action_keys": ["commit", 1]}, {**SAMPLE, "call_types": "git_action"},
                  {**SAMPLE, "mcp_tools": [{"server": "github"}]}, {**SAMPLE, "mcp_tools": [["github", "x"]]},
                  {**SAMPLE, "mcp_tools": [{"server": "github", "tool": "x", "scope": "read"}]},
                  {**SAMPLE, "call_types": SAMPLE["call_types"] + ["hygiene_action"]}]  # both supported and not
        broken += [{k: v for k, v in SAMPLE.items() if k != field} for field in SAMPLE if not field.endswith("_by_flow")]
        for doc in broken:
            with self.subTest(doc=doc):
                self.assertRaises(ak.Invalid, ak.desktop_file, doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        # The _by_flow maps are optional.
        plain = {k: v for k, v in SAMPLE.items() if not k.endswith("_by_flow")}
        self.assertTrue(ak.desktop_file(json.dumps(plain).encode()).runs("desktop-coding", "git_action:push"))

    def test_moving_the_pin_changes_only_action_keys_json(self):
        # The copy and the pin are all a move to 0.1.70 changes; the repository's own pin passes as it is today.
        tree = with_desktop(work_tree(ROOT))
        tree["flows.json"] = work_tree(ROOT)["flows.json"]
        released = json.loads(tree["flows.json"])["sources"]["shared"]["tooling"]["released"]
        pin = {**json.loads(tree[ak.FILE])["desktop"], "path": "crates/tammad/contracts/brain-call-keys.v1.json", "commit": released}
        tree[ak.FILE] = json.dumps({**json.loads(work_tree(ROOT)[ak.FILE]), "desktop": pin}).encode()
        self.assertEqual(ak.pin_problems(tree), [])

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

    def test_a_broken_file_refuses_nothing_but_fails_the_pin(self):
        broken = with_desktop(BASE, git_action_keys=[1])
        self.assertTrue(ak.pin_problems(broken))
        self.assertEqual(ak.problems(broken, switch_on(broken, "brain", "release")), [])  # pin_problems fails the change
        self.assertRaises(ak.Invalid, ak.supported, broken)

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
                         ak.Found({("top", "tracker_action"), ("top", "tracker_action:tracker.issue.comment")}, {"git-commit-push"}))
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
            f" {{\n{children}\n }};\n}}\n", encoding="utf-8")
        (d / "RepoGitPolicy.cs").write_text('class RepoGitPolicy {\n    public const string GitCommitPushId = "git-commit-push";\n'
                                            '    public const string RepoHygieneId = "repo-hygiene";\n}\n', encoding="utf-8")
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
        listed = set(json.loads((ROOT / ak.FILE).read_text(encoding="utf-8"))["coded_flows"]["flows"])
        review = {f["flow_id"] for f in json.loads((ROOT / "review/standard/coded-flows.json").read_text(encoding="utf-8"))["flows"]}
        self.assertLessEqual(review, listed)

    def test_the_coded_list_matches_tamma_at_the_released_commit(self):
        import os
        tamma = os.environ.get("TAMMA_DIR")
        if not tamma:
            self.skipTest("TAMMA_DIR names no tamma clone")
        released = json.loads((ROOT / "flows.json").read_text(encoding="utf-8"))["sources"]["brain"]["tooling"]["released"]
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

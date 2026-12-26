import contextlib
import copy
import io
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
import features as ft  # noqa: E402
import layout  # noqa: E402

TEST_KEY = "example-only:" + "A" * 42 + "E"
KEYS = ROOT / "examples/keys.json"
REAL = json.loads((ROOT / ft.REGISTRY).read_text("utf-8"))
REAL_BYTES = (ROOT / ft.REGISTRY).read_bytes()


BASELINE = json.loads((ROOT / "tests/fixtures/active-baseline.json").read_text("utf-8"))


def reg(desktop="0.1.68", brain="2", lite=("4", "0.4.0"), desktop_engine="1", local=None, floor=None, floor_engine=None, **since):
    """The registry in this repository, with other pins, and other Desktop versions for features. `local`:
    {feature: the release whose own shared and local flows have it} (desktop_local). `floor` and `floor_engine`
    are the pinned release and engine when not given."""
    r = copy.deepcopy(REAL)
    r["targets"] = {"desktop": {"release": desktop, "engine": desktop_engine, "floor": floor or desktop,
                                "floor_engine": floor_engine or desktop_engine}, "brain": {"engine": brain},
                    "lite": {"engine": lite[0], "gateway": lite[1]}}
    for f, v in since.items():
        r["features"][f.replace("_", "-")]["desktop"] = v
    for f, v in (local or {}).items():
        r["features"][f]["desktop_local"] = v
    return json.dumps(r).encode()


def flows_json(desktop_released="fd3fbabd40a0619a159e91536f16306e47400f6c"):
    doc = json.loads((ROOT / "flows.json").read_text("utf-8"))
    for t in ("shared", "local"):
        doc["sources"][t]["tooling"]["released"] = desktop_released
    return json.dumps(doc).encode()


def baseline_changes(tree) -> list[str]:
    """What activates differently from the frozen baseline, for the versions that existed then."""
    out = []
    for target, t in layout.TARGETS.items():
        then = BASELINE[target]
        old = {f"{s}/{f}/{v}.json" for s in t["sources"] for f, e in then.items() for v in e["versions"]}
        flows, _, _ = dp.build_flows({p: d for p, d in tree.items() if p in old or not cr.parts(p)}, t["sources"], target)
        now = {f: e["active"] for f, e in flows.items()}
        out += [f"{target} {f}: {now.get(f)} instead of {e['active']}" for f, e in then.items() if now.get(f) != e["active"]]
    return out


def shared(id="a.b", v="1.0.0", engine=1, **extra):
    return json.dumps({"id": id, "version": v, "requires": {"engine": f">={engine}"}, "stages": [{"stage_id": "s", **extra}]}).encode()


def brain(id="alpha", v="1.0.0", needs=None, stages=None, flows=None, as_string=False, engine=1, revise_rounds=2):
    props = {"tamma:flowVersion": v, "tamma:pools": ["saas"]}
    if needs is not None:
        props[ft.BRAIN_KEY] = needs
    if stages is not None:
        spec = {"workflow_id": id, "max_steps": 10, "max_revise_rounds": revise_rounds, "stages": stages}
        props["tamma:catalogSpec"] = json.dumps(spec) if as_string else spec
    doc = {"definitionId": id, "requires": {"engine": f">={engine}", **({"flows": flows} if flows else {})}, "customProperties": props}
    return json.dumps(doc).encode()


def lite(v="1.0.0", engine="4", gateway="0.4.0", **stage):
    return json.dumps({"pack_id": "pack", "version": v, "workflows": [
        {"workflow_id": "w", "requires": {"engine": f">={engine}", "gateway": f">={gateway}"},
         "stages": [{"stage_id": "a", "template": "{{ issue.title }}"}, {"stage_id": "b", **stage}]}]}).encode()


def stage(id, kind="work", reads=None, revise=None):
    return {"stage_id": id, "kind": kind, **({"reads_stages": reads} if reads is not None else {}),
            **({"on_revise_stage": revise} if revise else {})}


def problems(base, head):
    return ft.problems(base, head, cr.parts)


class Activation(unittest.TestCase):
    """A version is active only once its target's pinned release has every feature it needs."""

    def build(self, tree, target="desktop", sources=("shared", "local")):
        flows, objects, held = dp.build_flows(tree, sources, target)
        return flows, objects, held

    def test_a_newer_version_that_needs_more_is_stored_but_not_active(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0", reads_stages=["x"]),
                ft.NEEDS: json.dumps({"shared/a.b@1.1.0": ["step-outputs"]}).encode()}
        flows, objects, held = self.build(tree)
        self.assertEqual(flows["a.b"]["active"], "1.0.0")
        self.assertEqual(sorted(flows["a.b"]["versions"]), ["1.0.0", "1.1.0"])
        self.assertEqual(flows["a.b"]["versions"]["1.1.0"]["features"], ["step-outputs"])
        self.assertNotIn("features", flows["a.b"]["versions"]["1.0.0"])
        self.assertEqual(len(objects), 2)
        self.assertEqual(held, [{"flow": "a.b", "version": "1.1.0", "waiting_for": ["step-outputs"], "requires": {}}])
        # 0.1.69 has it only in Brain runs: still held here.
        self.assertEqual(self.build({**tree, ft.REGISTRY: reg(desktop="0.1.69")})[0]["a.b"]["active"], "1.0.0")
        # The PR that pins a Desktop release whose own flows have it makes it active.
        flows, _, held = self.build({**tree, ft.REGISTRY: reg(desktop="0.1.70", local={"step-outputs": "0.1.70"})})
        self.assertEqual((flows["a.b"]["active"], held), ("1.1.0", []))

    def test_without_a_target_nothing_is_held(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), ft.NEEDS: json.dumps({"shared/a.b@1.0.0": ["for-each-target"]}).encode()}
        flows, _, held = dp.build_flows(tree, ("shared",))
        self.assertEqual((flows["a.b"]["active"], held), ("1.0.0", []))

    def test_a_held_version_below_active_is_never_chosen(self):
        tree = {ft.REGISTRY: reg(desktop_engine="2"), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
                "shared/a.b/1.2.0.json": shared(v="1.2.0", engine=2), ft.NEEDS: json.dumps({"shared/a.b@1.1.0": ["plan-approval"]}).encode()}
        flows, _, held = self.build(tree)
        f = flows["a.b"]
        self.assertEqual(f["active"], "1.2.0")
        self.assertEqual([h["version"] for h in held], ["1.1.0"])
        self.assertEqual(dp.choose(f, {"engine": "2"}), "1.2.0")
        self.assertEqual(dp.choose(f, {"engine": "1"}), "1.0.0")  # falls back past the held one
        self.assertEqual(dp.choose(f, {"engine": "1"}, has={"plan-approval"}), "1.1.0")

    def test_a_flow_with_no_version_it_can_run_yet_is_left_out_of_the_index(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/c.d/1.0.0.json": shared("c.d"),
                ft.NEEDS: json.dumps({"shared/c.d@1.0.0": ["subflow-call"]}).encode()}
        flows, objects, held = self.build(tree)
        self.assertEqual(list(flows), ["a.b"])
        self.assertIn("flows/c.d/1.0.0.json", objects)
        self.assertEqual(held[0]["flow"], "c.d")

    def test_brain_needs_the_desktop_features_and_the_released_tammas_engine(self):
        tree = {ft.REGISTRY: reg(), "brain/alpha/1.0.0.json": brain(),
                "brain/alpha/1.1.0.json": brain(v="1.1.0", needs=["step-outputs"], engine=3)}
        for pins, active, why in ((reg(), "1.0.0", {"waiting_for": ["step-outputs"], "requires": {"engine": ">=3"}}),
                                  (reg(desktop="0.1.69"), "1.0.0", {"waiting_for": [], "requires": {"engine": ">=3"}}),
                                  (reg(brain="3"), "1.0.0", {"waiting_for": ["step-outputs"], "requires": {}}),
                                  (reg(desktop="0.1.69", brain="3"), "1.1.0", None)):
            flows, _, held = self.build({**tree, ft.REGISTRY: pins}, "brain", ("brain",))
            self.assertEqual(flows["alpha"]["active"], active, pins)
            self.assertEqual(held, [{"flow": "alpha", "version": "1.1.0", **why}] if why else [])
            self.assertEqual(flows["alpha"]["versions"]["1.1.0"]["features"], ["step-outputs"])

    def test_lite_is_held_by_its_own_requires(self):
        tree = {ft.REGISTRY: reg(), "lite/pack/1.0.0.json": lite(),
                "lite/pack/1.1.0.json": lite("1.1.0", "5", "0.5.0", reads_stages=["a"])}
        flows, _, held = self.build(tree, "lite", ("lite",))
        self.assertEqual(flows["pack"]["active"], "1.0.0")
        self.assertNotIn("features", flows["pack"]["versions"]["1.1.0"])  # readers already honour requires
        self.assertEqual(held, [{"flow": "pack", "version": "1.1.0", "waiting_for": [],
                                 "requires": {"engine": ">=5", "gateway": ">=0.5.0"}}])
        flows, _, held = self.build({**tree, ft.REGISTRY: reg(lite=("5", "0.5.0"))}, "lite", ("lite",))
        self.assertEqual((flows["pack"]["active"], held), ("1.1.0", []))
        # What the gateway picks agrees with active, as check_lite_store requires.
        self.assertEqual(dp.choose(self.build(tree, "lite", ("lite",))[0]["pack"], {"engine": "5", "gateway": "0.5.0"}), "1.0.0")

    def test_supported(self):
        r = json.loads(reg())
        self.assertEqual([ft.supported(r, t) for t in ("desktop", "brain", "lite")], [set(), set(), set()])
        r = json.loads(reg(desktop="0.1.69"))
        self.assertEqual(sorted(r["features"]), ["calls-and-fill", "delivery-result", "file-issue", "for-each-flows", "for-each-target", "hash-lock", "on-fail-route",
                                                 "open-wait", "orchestrator-asks", "plan-approval", "pr-delivery", "preview-teardown", "read-only-steps",
                                                 "read-only-tracker-read", "refusal-flows", "release-publish", "routes", "seats", "stage-prompts", "step-outputs", "step-report",
                                                 "subflow-call"])
        # Desktop 0.1.69 starts a sub-flow but passes it no inputs and gives the caller none of its output.
        self.assertIsNone(r["features"]["subflow-call"]["desktop"])
        released = set(r["features"]) - {"routes", "step-report", "hash-lock", "open-wait", "calls-and-fill", "seats", "for-each-flows", "file-issue",
                                         "stage-prompts", "subflow-call", "orchestrator-asks", "delivery-result",
                                         "release-publish", "pr-delivery", "preview-teardown", "read-only-steps", "read-only-tracker-read", "refusal-flows"}  # no Desktop release has these yet
        self.assertEqual(ft.supported(r, "brain"), released)  # Brain's steps run on Desktop
        # 0.1.69 handles reads_stages, for_each and on_fail in the Brain runs it drives, not in shared and local flows.
        self.assertEqual(ft.supported(r, "desktop"), released - {"step-outputs", "for-each-target", "on-fail-route"})
        self.assertNotIn("subflow-call", ft.supported(json.loads(reg(desktop="9.9.9")), "desktop"))  # null: no release yet
        self.assertEqual(ft.supported(r, "lite"), set())
        self.assertEqual(ft.supported(ft.EMPTY, "desktop"), set())

    def test_a_stage_prompt_version_waits_for_a_desktop_that_has_it(self):
        """Desktop 0.1.70 (343b46f) runs a Brain step's stage prompt (tammad/src/brain_exec.rs:2761-2770). Its own runner
        takes model steps only under adl.coding and adl.debug (tamma-workflows/src/shared_flows.rs:698-713), so a shared
        or Local version that names a prompt stays held (desktop_local null). Before 0.1.70 a Brain one is held too."""
        tree = layout.work_tree(ROOT)
        r = json.loads(tree[ft.REGISTRY])
        self.assertEqual(r["features"]["stage-prompts"]["desktop"], "0.1.70")
        self.assertIsNone(r["features"]["stage-prompts"]["desktop_local"])
        self.assertEqual(r["features"]["stage-prompts"]["detect"], {"brain": [["stages.prompt"]], "desktop": [["prompt"]]})
        doc = json.loads(brain(stages=[{**stage("a"), "prompt": {"role": "r", "action": "a"}}], needs=["stage-prompts"], engine=13))
        self.assertIsNone(ft.held("brain", "brain", "alpha", "1.0.0", doc, r, {}))
        before = {**r, "targets": {**r["targets"], "desktop": {**r["targets"]["desktop"], "release": "0.1.69", "engine": "2"}}}
        self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, before, {}), {"waiting_for": ["stage-prompts"], "requires": {}})
        # A shared or Local one stays held: no Desktop release takes stage prompts outside its coding flows.
        side = {"shared/a.b@1.0.0": ["stage-prompts"]}
        self.assertEqual(ft.held("desktop", "shared", "a.b", "1.0.0", json.loads(shared(prompt={"role": "r", "action": "a"})), r, side),
                         {"waiting_for": ["stage-prompts"], "requires": {}})

    def test_lite_engine_6(self):
        """tamma-brain e4a2f4a is Lite engine 6 (stage prompts), gateway 0.6.0. Its catalog says a stage's prompt needs
        engine 6; a Lite pack holds no Desktop feature, so it waits on nothing else."""
        tree = layout.work_tree(ROOT)
        r = json.loads(tree[ft.REGISTRY])
        self.assertEqual(r["targets"]["lite"], {"engine": "6", "gateway": "0.6.0"})
        self.assertEqual(layout.load_layout()["sources"]["lite"]["tooling"]["released"], "e4a2f4a51d04c65a8d073d4f460b71a2c82be836")
        catalog = {"engine": {"current": 6, "features": {"field:StageDef.prompt": 6, "field:StageDef.reads_stages": 5}}}
        named = lite(engine="5", prompt={"role": "r", "action": "a"})
        self.assertEqual([p.split(": ", 1)[1] for p in ft.catalog_problems("lite", catalog, {"lite/pack/1.0.0.json": named})],
                         ["playbook 1 uses field:StageDef.prompt, from engine 6; its requires.engine is lower"])
        self.assertEqual(ft.catalog_problems("lite", catalog, {"lite/pack/1.0.0.json": lite(engine="6", prompt={"role": "r", "action": "a"})}), [])
        # Nothing activates differently than at engine 5 and gateway 0.5.1: no Lite version needs more.
        at_5 = {**r, "targets": {**r["targets"], "lite": {"engine": "5", "gateway": "0.5.1"}}}
        before = dp.build_flows({**tree, ft.REGISTRY: json.dumps(at_5).encode()}, ("lite",), "lite")
        now = dp.build_flows(tree, ("lite",), "lite")
        self.assertEqual(({f: e["active"] for f, e in before[0].items()}, before[2]), ({f: e["active"] for f, e in now[0].items()}, now[2]))
        self.assertEqual(now[2], [])

    def test_nothing_active_today_changes(self):
        """Against tests/fixtures/active-baseline.json, the versions and what was active when this rule came in."""
        tree = layout.work_tree(ROOT)
        self.assertEqual(baseline_changes(tree), [])
        # Desktop 0.1.69 brought step-outputs (tamma-desktop#1056), which research 1.1.0 waited for. Pinned at
        # 0.1.68 (engine 1) it stays at 1.0.0, and nothing else in the baseline moves.
        registry = json.loads(tree[ft.REGISTRY])
        before = {**registry, "targets": {**registry["targets"], "desktop": {"release": "0.1.68", "engine": "1", "floor": "0.1.68", "floor_engine": "1"}}}
        self.assertEqual(baseline_changes({**tree, ft.REGISTRY: json.dumps(before).encode()}), ["brain research: 1.0.0 instead of 1.1.0"])
        # A later held-back version doesn't change that, and isn't refused for being held: it waits for a feature
        # no Desktop release has (set here, whatever today's registry says).
        unreleased = {**registry, "features": {**registry["features"], "test-unreleased": {
            "what": "A feature no release has, for this test.", "desktop": None, "detect": {"brain": [], "desktop": []}}}}
        later = {**tree, "shared/project.repos.discover/9.0.0.json": shared("project.repos.discover", "9.0.0"),
                 ft.REGISTRY: json.dumps(unreleased).encode(),
                 ft.NEEDS: json.dumps({"shared/project.repos.discover@9.0.0": ["test-unreleased"]}).encode()}
        self.assertEqual(baseline_changes(later), [])
        held = dp.build_flows(later, ("shared", "local"), "desktop")[2]
        self.assertEqual([h["version"] for h in held if h["flow"] == "project.repos.discover"], ["9.0.0"])
        # Pinning a lower release would.
        self.assertTrue(baseline_changes({**tree, ft.REGISTRY: reg(brain="1")}))
        # Engines 13 (stage-prompts, tamma 84addf9), 14 (tamma 69db5bf), 15 (asks the Orchestrator may answer,
        # tamma 5444175a), 16 (tamma f64987a) 17 to 23 (tamma 4f6b6f9) and 24 (tamma 314d8b4) moved
        # nothing: engine 12 activates the same versions and holds the same ones. Engine 25 (tamma cc645aa) lets in
        # one version, desktop-requirements 1.1.0, and moves nothing in the baseline. A version
        # that names stored prompts is held at each, since it also waits for the Desktop release that sends them
        # (review/required-features.json).
        self.assertEqual(registry["targets"]["brain"], {"engine": "25"})
        at_12 = {**registry, "targets": {**registry["targets"], "brain": {"engine": "12"}}}
        self.assertEqual(baseline_changes({**tree, ft.REGISTRY: json.dumps(at_12).encode()}), [])
        def held(t):
            return [(h["flow"], h["version"]) for h in dp.build_flows(t, ("brain",), "brain")[2]]
        self.assertEqual([h for h in held({**tree, ft.REGISTRY: json.dumps(at_12).encode()}) if h not in held(tree)],
                         [("desktop-requirements", "1.1.0")])
        self.assertNotIn(("desktop-requirements", "1.1.0"), held(tree))

    def test_brain_run_features_hold_shared_and_local_flows_at_0_1_69(self):
        """desktop is the release that brings a feature to the Brain runs Desktop drives; desktop_local, to its own
        shared and local flows. 0.1.69 has reads_stages, for_each and on_fail only in Brain runs."""
        pinned = reg(desktop="0.1.69", desktop_engine="2")
        for feature, field in (("step-outputs", {"reads_stages": ["s"]}), ("for-each-target", {"for_each": "repos"}),
                               ("on-fail-route", {"on_fail": "s"})):
            with self.subTest(feature):
                tree = {ft.REGISTRY: pinned, "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0", **field),
                        "local/c.d/1.0.0.json": shared("c.d"), "local/c.d/1.1.0.json": shared("c.d", "1.1.0", **field),
                        ft.NEEDS: json.dumps({"shared/a.b@1.1.0": [feature], "local/c.d@1.1.0": [feature]}).encode()}
                flows, _, held = self.build(tree)
                self.assertEqual({f: e["active"] for f, e in flows.items()}, {"a.b": "1.0.0", "c.d": "1.0.0"})
                self.assertEqual(sorted((h["flow"], h["waiting_for"]) for h in held), [("a.b", [feature]), ("c.d", [feature])])
                b = {ft.REGISTRY: pinned, "brain/alpha/1.0.0.json": brain(), "brain/alpha/1.1.0.json": brain(v="1.1.0", needs=[feature])}
                flows, _, held = self.build(b, "brain", ("brain",))
                self.assertEqual((flows["alpha"]["active"], held), ("1.1.0", []))

    def test_without_desktop_local_a_feature_has_desktops_release(self):
        r = json.loads(reg(desktop="0.1.69"))
        self.assertNotIn("desktop_local", r["features"]["plan-approval"])
        self.assertIn("plan-approval", ft.supported(r, "desktop"))
        self.assertIn("plan-approval", ft.supported(r, "brain"))
        del r["features"]["step-outputs"]["desktop_local"]
        self.assertIn("step-outputs", ft.supported(r, "desktop"))
        r["features"]["step-outputs"]["desktop_local"] = "0.1.70"
        self.assertNotIn("step-outputs", ft.supported(r, "desktop"))
        self.assertIn("step-outputs", ft.supported(r, "brain"))

    def test_desktop_local_is_a_release_or_null(self):
        r = json.loads(reg())
        self.assertEqual(ft.registry_problems(r), [])
        for good in (None, "0.1.70"):
            r["features"]["step-outputs"]["desktop_local"] = good
            self.assertEqual(ft.registry_problems(r), [], good)
        for bad in ("0.1", "soon", 169, True, ["0.1.69"]):
            r["features"]["step-outputs"]["desktop_local"] = bad
            self.assertEqual(ft.registry_problems(r), [
                f"{ft.REGISTRY}: step-outputs: desktop_local is the Desktop version whose own shared and local flows "
                "have it, major.minor.patch, or null"], bad)
        r["features"]["step-outputs"]["desktop_lokal"] = None
        del r["features"]["step-outputs"]["desktop_local"]
        self.assertEqual(len(ft.registry_problems(r)), 1)

    def test_desktop_is_held_by_the_released_engine_too(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0", engine=99)}
        flows, _, held = self.build(tree)
        self.assertEqual(flows["a.b"]["active"], "1.0.0")
        self.assertEqual(held, [{"flow": "a.b", "version": "1.1.0", "waiting_for": [], "requires": {"engine": ">=99"}}])
        flows, _, held = self.build({**tree, ft.REGISTRY: reg(desktop_engine="99")})
        self.assertEqual((flows["a.b"]["active"], held), ("1.1.0", []))


class Floor(unittest.TestCase):
    """The Desktop index: `active` for the oldest release served (targets.desktop.floor), and each version's
    min_desktop, the oldest Desktop that can run it, for newer apps to pick by."""

    def build(self, tree, target="desktop", sources=("shared", "local")):
        return dp.build_flows(tree, sources, target)

    def test_active_is_for_the_floor_and_newer_versions_are_listed_with_their_min_desktop(self):
        pins = reg(desktop="0.1.70", desktop_engine="2", floor="0.1.69", plan_approval="0.1.70")
        tree = {ft.REGISTRY: pins, "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
                "shared/a.b/2.0.0.json": shared(v="2.0.0", engine=2), ft.NEEDS: json.dumps({"shared/a.b@2.0.0": ["plan-approval"]}).encode()}
        flows, _, held = self.build(tree)
        f = flows["a.b"]
        self.assertEqual(f["active"], "1.1.0")
        self.assertEqual({v: e["min_desktop"] for v, e in f["versions"].items()}, {"1.0.0": "0.1.69", "1.1.0": "0.1.69", "2.0.0": "0.1.70"})
        self.assertEqual(held, [{"flow": "a.b", "version": "2.0.0", "waiting_for": ["plan-approval"], "requires": {}}])
        # An app that reads only `active` stays on 1.x; one that reads min_desktop picks the newest it can run.
        self.assertEqual(dp.choose(f, {"engine": "2"}, has={"plan-approval"}), "1.1.0")
        self.assertEqual(dp.choose(f, {"engine": "2"}, has={"plan-approval"}, desktop="0.1.70"), "2.0.0")
        self.assertEqual(dp.choose(f, {"engine": "2"}, has={"plan-approval"}, desktop="0.1.69"), "1.1.0")
        self.assertEqual(dp.choose(f, {"engine": "2"}, desktop="0.1.70"), "1.1.0")  # it still needs every feature
        self.assertEqual(dp.choose(f, {"engine": "1"}, has={"plan-approval"}, desktop="0.1.70"), "1.1.0")  # and the engine
        # The floor moving up makes it active.
        flows, _, held = self.build({**tree, ft.REGISTRY: reg(desktop="0.1.70", desktop_engine="2", plan_approval="0.1.70")})
        self.assertEqual((flows["a.b"]["active"], held), ("2.0.0", []))
        self.assertEqual(flows["a.b"]["versions"]["1.0.0"]["min_desktop"], "0.1.70")  # never below the floor

    def test_min_desktop_is_the_newest_release_a_feature_needs(self):
        pins = reg(desktop="0.1.71", floor="0.1.69", plan_approval="0.1.70", local={"for-each-target": "0.1.71"})
        tree = {ft.REGISTRY: pins, "shared/a.b/1.0.0.json": shared(), "local/c.d/1.0.0.json": shared("c.d", for_each={"from_stage": "s"}),
                ft.NEEDS: json.dumps({"shared/a.b@1.0.0": ["plan-approval"], "local/c.d@1.0.0": ["for-each-target", "plan-approval"]}).encode()}
        flows, _, _ = dp.build_flows(tree, ("shared", "local"))
        self.assertEqual(flows["a.b"]["versions"]["1.0.0"]["min_desktop"], "0.1.70")
        self.assertEqual(flows["c.d"]["versions"]["1.0.0"]["min_desktop"], "0.1.71")  # desktop_local, for Desktop's own flows

    def test_a_version_may_declare_a_higher_min_desktop(self):
        needs = {"shared/a.b@1.1.0": {"min_desktop": "0.1.72"}, "shared/a.b@1.2.0": {"features": ["plan-approval"], "min_desktop": "0.1.71"}}
        tree = {ft.REGISTRY: reg(desktop="0.1.70", floor="0.1.69", plan_approval="0.1.69"), "shared/a.b/1.0.0.json": shared(),
                "shared/a.b/1.1.0.json": shared(v="1.1.0"), "shared/a.b/1.2.0.json": shared(v="1.2.0"), ft.NEEDS: json.dumps(needs).encode()}
        flows, _, held = self.build(tree)
        f = flows["a.b"]
        self.assertEqual(f["active"], "1.0.0")
        self.assertEqual([f["versions"][v]["min_desktop"] for v in ("1.0.0", "1.1.0", "1.2.0")], ["0.1.69", "0.1.72", "0.1.71"])
        self.assertEqual(f["versions"]["1.2.0"]["features"], ["plan-approval"])
        self.assertNotIn("features", f["versions"]["1.1.0"])
        self.assertEqual(held, [{"flow": "a.b", "version": v, "waiting_for": [], "requires": {}, "min_desktop": m}
                                for v, m in (("1.1.0", "0.1.72"), ("1.2.0", "0.1.71"))])
        self.assertEqual(dp.choose(f, {"engine": "1"}, has={"plan-approval"}, desktop="0.1.71"), "1.2.0")

    def test_active_is_for_the_floors_engine_too(self):
        tree = {ft.REGISTRY: reg(desktop="0.1.70", desktop_engine="3", floor="0.1.69", floor_engine="2"),
                "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0", engine=3)}
        flows, _, held = self.build(tree)
        self.assertEqual(flows["a.b"]["active"], "1.0.0")
        self.assertEqual(held, [{"flow": "a.b", "version": "1.1.0", "waiting_for": [], "requires": {"engine": ">=3"}}])
        self.assertEqual(dp.choose(flows["a.b"], {"engine": "3"}, desktop="0.1.70"), "1.1.0")

    def test_a_caller_needs_the_desktop_its_pinned_sub_flows_need(self):
        """A Desktop that picks by min_desktop has to be able to run the whole run, sub-flows included."""
        def v(m, calls=None):
            return {"min_desktop": m, **({"calls": calls} if calls else {})}
        flows = {"top": {"versions": {"1.0.0": v("0.1.69", {"mid": "1.0.0"})}},
                 "mid": {"versions": {"1.0.0": v("0.1.69", {"low": "2.0.0"})}},
                 "low": {"versions": {"1.0.0": v("0.1.69"), "2.0.0": v("0.1.71")}},
                 "loop": {"versions": {"1.0.0": v("0.1.70", {"loop": "1.0.0"})}},
                 "brain": {"versions": {"1.0.0": {"calls": {"low": "2.0.0"}}}}}
        dp.sub_flow_min_desktop(flows)
        self.assertEqual([flows[f]["versions"]["1.0.0"].get("min_desktop") for f in ("top", "mid", "low", "loop", "brain")],
                         ["0.1.71", "0.1.71", "0.1.69", "0.1.70", None])  # Brain versions have none

    def test_brain_and_lite_have_no_min_desktop_and_brain_is_held_at_the_pinned_release(self):
        pins = reg(desktop="0.1.70", floor="0.1.69", plan_approval="0.1.70", lite=("5", "0.5.0"))
        tree = {ft.REGISTRY: pins, "brain/alpha/1.0.0.json": brain(), "brain/alpha/1.1.0.json": brain(v="1.1.0", needs=["plan-approval"]),
                "lite/pack/1.0.0.json": lite()}
        flows, _, held = self.build(tree, "brain", ("brain",))
        self.assertEqual((flows["alpha"]["active"], held), ("1.1.0", []))
        self.assertFalse([e for e in flows["alpha"]["versions"].values() if "min_desktop" in e])
        flows, _, _ = self.build(tree, "lite", ("lite",))
        self.assertNotIn("min_desktop", flows["pack"]["versions"]["1.0.0"])

    def test_the_floor_pin(self):
        r = json.loads(reg())
        for change, text in ((lambda r: r["targets"]["desktop"].pop("floor"), "targets.desktop has engine, floor, floor_engine, release"),
                             (lambda r: r["targets"]["desktop"].update(floor="0.1"), "major.minor.patch"),
                             (lambda r: r["targets"]["desktop"].update(floor="0.1.69"), "floor is at most the pinned release"),
                             (lambda r: r["targets"]["desktop"].update(floor_engine="2"), "its engine at most the pinned engine")):
            bad = copy.deepcopy(r)
            change(bad)
            with self.subTest(text=text):
                self.assertTrue(any(text in p for p in ft.registry_problems(bad)), ft.registry_problems(bad))
        self.assertEqual(ft.registry_problems(json.loads(reg(desktop="0.1.70", floor="0.1.69"))), [])
        self.assertEqual(REAL["targets"]["desktop"]["floor"], "0.1.69")
        # Adding the pin to a registry that had none moves no feature's support.
        old = json.loads(reg(desktop="0.1.69", desktop_engine="2"))
        del old["targets"]["desktop"]["floor"], old["targets"]["desktop"]["floor_engine"]
        base = {ft.REGISTRY: json.dumps(old).encode(), "flows.json": flows_json()}
        self.assertEqual(problems(base, {**base, ft.REGISTRY: reg(desktop="0.1.69", desktop_engine="2")}), [])

    def test_the_check_refuses_a_declared_min_desktop_below_what_its_features_need(self):
        pins = reg(desktop="0.1.70", floor="0.1.69", plan_approval="0.1.70")
        base = {ft.REGISTRY: pins, "shared/a.b/1.0.0.json": shared()}
        new = {**base, "shared/a.b/1.1.0.json": shared(v="1.1.0")}

        def head(entry):
            return {**new, ft.NEEDS: json.dumps({"shared/a.b@1.1.0": entry}).encode()}
        for ok in ({"features": ["plan-approval"], "min_desktop": "0.1.70"}, {"features": ["plan-approval"], "min_desktop": "0.1.71"},
                   {"min_desktop": "0.1.68"}, ["plan-approval"]):
            with self.subTest(ok=ok):
                self.assertEqual(problems(base, head(ok)), [])
        # A published version gets no line later, not even null.
        for late in (None, {"min_desktop": "0.1.70"}):
            self.assertIn(f"{ft.NEEDS}: shared/a.b@1.0.0 was published; its needs never change",
                          problems(base, {**base, ft.NEEDS: json.dumps({"shared/a.b@1.0.0": late}).encode()}))
        lower = problems(base, head({"features": ["plan-approval"], "min_desktop": "0.1.69"}))
        self.assertEqual(lower, [f"{ft.NEEDS}: shared/a.b@1.1.0: min_desktop is lower than its features need (0.1.70)"])
        # Features it uses but leaves undeclared count too.
        used = {**base, "shared/a.b/1.1.0.json": shared(v="1.1.0", for_each={"from_stage": "s"})}
        pins = reg(desktop="0.1.70", floor="0.1.69", local={"for-each-target": "0.1.70"})
        found = problems({**base, ft.REGISTRY: pins}, {**used, ft.REGISTRY: pins, ft.NEEDS: json.dumps({"shared/a.b@1.1.0": {"min_desktop": "0.1.69"}}).encode()})
        self.assertIn(f"{ft.NEEDS}: shared/a.b@1.1.0: min_desktop is lower than its features need (0.1.70)", found)
        for bad, text in (({}, "has min_desktop"), ({"min_desktop": "0.1"}, "has min_desktop"), ({"min_desktop": "0.1.70", "x": 1}, "has min_desktop"),
                          ({"features": [], "min_desktop": "0.1.70"}, "a non-empty list of feature ids"),
                          ({"features": None, "min_desktop": "0.1.70"}, "a non-empty list of feature ids"),
                          (None, "a non-empty list of feature ids"),
                          ({"features": ["teleport"], "min_desktop": "0.1.70"}, "item 1 is not a feature id")):
            with self.subTest(bad=bad):
                self.assertTrue(any(text in p for p in problems(base, head(bad))), problems(base, head(bad)))


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        old = os.environ.get("FLOWS_SIGNING_KEY")
        os.environ["FLOWS_SIGNING_KEY"] = TEST_KEY
        self.addCleanup(lambda: os.environ.pop("FLOWS_SIGNING_KEY", None) if old is None else os.environ.update(FLOWS_SIGNING_KEY=old))

    def test_the_report_lists_held_versions_and_what_they_wait_for(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
                ft.NEEDS: json.dumps({"shared/a.b@1.1.0": ["on-fail-route", "step-outputs"]}).encode()}
        got = dp.deploy_target("desktop", ("shared", "local"), tree, dp.FolderStore(self.dir), 1, "c" * 40, KEYS)
        for r in got:
            self.assertEqual(r["status"], "deployed")
            self.assertEqual(r["active"], {"a.b": "1.0.0"})
            self.assertEqual(r["held"], [{"flow": "a.b", "version": "1.1.0", "waiting_for": ["on-fail-route", "step-outputs"], "requires": {}}])
            self.assertIn("a.b@1.1.0", r["written"])
            index = dp.open_index((self.dir / r["channel"] / "index.json").read_bytes(), KEYS)
            self.assertEqual(index["flows"]["a.b"]["versions"]["1.1.0"]["features"], ["on-fail-route", "step-outputs"])
        # Desktop releases them for its own flows: the next deploy makes it active, and moves the index forward.
        later = reg(desktop="0.1.70", local={"step-outputs": "0.1.70", "on-fail-route": "0.1.70"})
        got = dp.deploy_target("desktop", ("shared", "local"), {**tree, ft.REGISTRY: later},
                               dp.FolderStore(self.dir), 2, "d" * 40, KEYS)
        self.assertEqual([(r["status"], r["active"], r["held"], r["written"]) for r in got],
                         [("deployed", {"a.b": "1.1.0"}, [], [])] * 2)

    def test_main_prints_held_versions(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
                ft.NEEDS: json.dumps({"shared/a.b@1.1.0": ["plan-approval"]}).encode()}
        calls = {"commit_tree": lambda root, rev: tree, "git": lambda root, *a: b"false" if "--is-shallow-repository" in a else b"1"}
        old = {k: getattr(dp, k) for k in calls}
        self.addCleanup(lambda: [setattr(dp, k, v) for k, v in old.items()])
        for k, v in calls.items():
            setattr(dp, k, v)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dp.main(["--report", str(self.dir / "r.json"), "--folder", str(self.dir / "s"), "--keys", str(KEYS)])
        self.assertIn("held back desktop a.b@1.1.0: waiting for plan-approval", out.getvalue())
        report = json.loads((self.dir / "r.json").read_text(encoding="utf-8"))
        self.assertEqual({r["target"]: len(r["held"]) for r in report["targets"]}, {"desktop": 1, "lite": 0, "brain": 0})

    def test_every_object_written_is_read_back_held_ones_too(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
                "shared/c.d/1.0.0.json": shared("c.d"),
                ft.NEEDS: json.dumps({"shared/a.b@1.1.0": ["plan-approval"], "shared/c.d@1.0.0": ["plan-approval"]}).encode()}
        for bad in ("flows/a.b/1.1.0.json", "flows/c.d/1.0.0.json"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                class Lossy(dp.FolderStore):
                    def get(self, key):
                        got = super().get(key)
                        return (b"lost", got[1]) if got and key.endswith(bad) and key in written else got

                    def create(self, key, data):
                        written.add(key)
                        return super().create(key, data)
                written = set()
                got = dp.deploy_target("desktop", ("shared",), tree, Lossy(Path(tmp)), 1, "c" * 40, KEYS)
                self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"), got[0]["reason"])
                self.assertIn("read back does not match", got[0]["reason"])

    def test_a_bad_registry_fails_the_target(self):
        tree = {ft.REGISTRY: b'{"schema": "x"}', "shared/a.b/1.0.0.json": shared()}
        got = dp.deploy_target("desktop", ("shared",), tree, dp.FolderStore(self.dir), 1, "c" * 40, KEYS)
        self.assertEqual((got[0]["status"], got[1]["status"]), ("failed", "skipped"))
        self.assertFalse((self.dir / "staging/index.json").exists())


class Check(unittest.TestCase):
    def assertFinds(self, base, head, text):
        found = problems(base, head)
        self.assertTrue(any(text in p for p in found), found)

    def test_this_repository(self):
        tree = layout.work_tree(ROOT)
        self.assertEqual(problems({}, tree), [])  # every version, as if it were new
        self.assertEqual(problems(tree, tree), [])

    def test_unknown_feature_ids_fail(self):
        base = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared()}
        self.assertFinds(base, {**base, ft.NEEDS: b'{"shared/a.b@1.0.0": ["teleport"]}', "shared/a.b/1.1.0.json": shared(v="1.1.0")},
                         "a.b@1.0.0 was published")
        head = {**base, "shared/a.b/1.1.0.json": shared(v="1.1.0"), ft.NEEDS: b'{"shared/a.b@1.1.0": ["teleport"]}'}
        self.assertFinds(base, head, "item 1 is not a feature id")
        self.assertFinds(base, {**base, "brain/alpha/1.0.0.json": brain(needs=["teleport"])}, "item 1 is not a feature id")
        for bad in ([], "step-outputs", ["step-outputs", "step-outputs"]):
            self.assertFinds(base, {**base, "brain/alpha/1.0.0.json": brain(needs=bad)}, "a non-empty list of feature ids")

    def test_the_registry_is_checked(self):
        r = json.loads(reg())
        for change, text in ((lambda r: r["features"].update({"Bad_Id": r["features"]["plan-approval"]}), "lowercase words"),
                             (lambda r: r["features"]["plan-approval"].pop("detect"), "and nothing else"),
                             (lambda r: r["features"]["step-outputs"].update(desktop="0.1"), "major.minor.patch, or null"),
                             (lambda r: r["features"]["step-outputs"]["detect"].update(brain=["reads_stages"]), "list of shapes"),
                             (lambda r: r["targets"].pop("lite"), "targets are"),
                             (lambda r: r["targets"]["lite"].update(engine=4), "as strings"),
                             (lambda r: r.update(extra=1), "nothing else")):
            bad = copy.deepcopy(r)
            change(bad)
            with self.subTest(text=text):
                self.assertFinds({}, {ft.REGISTRY: json.dumps(bad).encode()}, text)
        self.assertFinds({ft.REGISTRY: reg()}, {}, "was removed")
        self.assertFinds({}, {ft.REGISTRY: b"{"}, "not valid JSON")

    def test_a_construct_needs_its_feature_declared(self):
        base = {ft.REGISTRY: reg()}
        cases = [  # (tier path, document, feature)
            ("shared/a.b/1.0.0.json", shared(reads_stages=["x"]), "step-outputs"),
            ("local/a.b/1.0.0.json", shared(on_fail={"goto": "s"}), "on-fail-route"),
            ("local/a.b/1.0.0.json", shared(only_on_fail=True), "on-fail-route"),
            ("shared/a.b/1.0.0.json", shared(for_each={"from_stage": "s"}), "for-each-target"),
            ("shared/a.b/1.0.0.json", shared(call={"workflow_id": "c.d", "version": "1.0.0", "inputs": {}}), "subflow-call"),
            ("brain/alpha/1.0.0.json", brain(stages=[stage("a"), stage("b", reads=["a"])]), "step-outputs"),
            ("brain/alpha/1.0.0.json", brain(stages=[stage("a"), stage("b", reads=["a"])], as_string=True), "step-outputs"),
            ("brain/alpha/1.0.0.json", brain(stages=[{**stage("a"), "on_fail": {"goto": "a"}}]), "on-fail-route"),
            ("brain/alpha/1.0.0.json", brain(stages=[{**stage("a"), "for_each": {}}]), "for-each-target"),
            ("brain/alpha/1.0.0.json", brain(stages=[{**stage("a"), "sub_flow": {}}]), "subflow-call"),
            ("brain/alpha/1.0.0.json", brain(stages=[{**stage("a"), "prompt": {"role": "r", "action": "a"}}]), "stage-prompts"),
            ("shared/a.b/1.0.0.json", shared(prompt={"role": "r", "action": "a"}), "stage-prompts"),
            ("local/a.b/1.0.0.json", shared(prompt={"role": "r", "action": "a"}), "stage-prompts"),
        ]
        for path, doc, feature in cases:
            with self.subTest(path=path, feature=feature):
                self.assertFinds(base, {**base, path: doc}, f"uses {feature}")
                tier, flow, version = cr.parts(path)
                if tier == "brain":
                    d = json.loads(doc)
                    d["customProperties"][ft.BRAIN_KEY] = [feature]
                    declared = {path: json.dumps(d).encode()}
                else:
                    declared = {path: doc, ft.NEEDS: json.dumps({f"{tier}/{flow}@1.0.0": [feature]}).encode()}
                self.assertEqual(problems(base, {**base, **declared}), [])

    def test_a_brain_flow_calling_a_shared_flow_needs_subflow_call(self):
        head = {ft.REGISTRY: reg(), "shared/c.d/1.0.0.json": shared("c.d"), "brain/alpha/1.0.0.json": brain(flows={"c.d": "^1.0.0"})}
        self.assertFinds({}, head, "uses subflow-call (requires.flows names a shared flow)")
        self.assertEqual(problems({}, {**head, "brain/alpha/1.0.0.json": brain(flows={"beta": "^1.0.0"})}), [])

    def test_lite_has_no_desktop_features(self):
        base = {ft.REGISTRY: reg()}
        self.assertEqual(problems(base, {**base, "lite/pack/1.0.0.json": lite(reads_stages=["a"], on_fail={"goto": "a"})}), [])

    def test_the_side_file(self):
        base = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), ft.NEEDS: b"{}"}
        new = {**base, "shared/a.b/1.1.0.json": shared(v="1.1.0")}
        self.assertEqual(problems(base, {**new, ft.NEEDS: b'{"shared/a.b@1.1.0": ["plan-approval"]}'}), [])
        self.assertFinds(base, {**new, ft.NEEDS: b'{"shared/a.b@1.0.0": ["plan-approval"]}'}, "was published; its needs never change")
        self.assertFinds(base, {**new, ft.NEEDS: b'{"shared/a.b@2.0.0": ["plan-approval"]}'}, "no such flow version")
        self.assertFinds(base, {**new, ft.NEEDS: b'{"brain/alpha@1.0.0": ["plan-approval"]}'}, "a key is not <shared|local>")
        self.assertFinds(base, {**new, ft.NEEDS: b"[]"}, "not a JSON object")
        published = {**base, ft.NEEDS: b'{"shared/a.b@1.0.0": ["plan-approval"]}'}
        self.assertFinds(published, {**published, ft.NEEDS: b"{}"}, "was published with these needs")
        self.assertEqual(problems(published, published), [])

    def test_reads_stages_follows_fulls_rules(self):
        def found(*stages):
            return ft.reads_stages_problems({"stages": list(stages)})
        self.assertEqual(found(stage("research"), stage("plan", "review_vote"), stage("apply", reads=["research", "plan"])), [])
        # A rework stage reads the review that can send the run back to it.
        self.assertEqual(found(stage("build", reads=["review"]), stage("review", "review_vote", ["build"], revise="build")), [])
        for reads, text in ((["missing"], "names a stage the flow does not have"), (["apply"], "must not name the stage itself"),
                            (["ok"], "names stage 1, a gate, which has no output"), (["report"], "names stage 3, which always runs later")):
            with self.subTest(text=text):
                self.assertEqual(found(stage("ok", "gate"), stage("apply", reads=reads), stage("report")), [f"stage 2: reads_stages {text}"])
        self.assertEqual(found(stage("a"), stage("b", reads=["a", "a"])), ["stage 2: reads_stages repeats a stage"])
        # CatalogFlowPolicy.ValidateReadsStages (tamma 5444175a) refuses only a gate without questions_from: one that
        # asks questions from a list keeps the answers as its output.
        asks = {**stage("ok", "gate"), "questions_from": {"stage": "research", "field": "questions"}}
        self.assertEqual(found(stage("research"), asks, stage("apply", reads=["ok"])), [])
        many = [stage(f"s{i}") for i in range(9)]
        self.assertEqual(found(*many, stage("last", reads=[s["stage_id"] for s in many] + ["nope"])), ["stage 10: reads_stages names more than 8 stages"])
        only = ("stage 2: reads_stages is only allowed on work and review_vote stages, a stage with call, and a gate that "
                "shows a filled text or questions")
        self.assertEqual(found(stage("a"), stage("ok", "gate", ["a"])), [only])
        self.assertEqual(found(stage("a"), stage("b", "bookkeeping", ["a"])), [only])
        # What tamma 5444175a also takes (CatalogFlowPolicy.ValidateReadsStages): a call, a sub-flow, a gate that shows
        # a filled text or questions from a stage.
        for more in ({"kind": "bookkeeping", "call": {"type": "git_action", "key": "push"}},
                     {"kind": "work", "sub_flow": {"workflow_id": "x", "version": "1.0.0"}},
                     {"kind": "gate", "human_approval_question": {"fill": "Go on with {a.n}?"}},
                     {"kind": "gate", "questions_from": {"stage": "a", "field": "q"}}):
            with self.subTest(more=more):
                self.assertEqual(found(stage("a"), {**stage("b", reads=["a"]), **more}), [])
        self.assertEqual(found(stage("a", reads="b")), ["stage 1: reads_stages is a list of stage ids"])
        for bad in ("", " a", "a/b", "x" * 65, 3):
            self.assertEqual(found(stage("a"), stage("b", reads=[bad])), ["stage 2: reads_stages holds a value that is not a stage id (letters, digits, . _ - :, at most 64)"])
        self.assertEqual(found(stage("a.b_c-d:e"), stage("b", reads=["a.b_c-d:e"])), [])
        for not_ascii in ("é", "a\u0661", "ß"):  # isalnum() would take these
            self.assertEqual(found(stage(not_ascii), stage("b", reads=[not_ascii])),
                             ["stage 2: reads_stages holds a value that is not a stage id (letters, digits, . _ - :, at most 64)"])
        # Later stages: only along real revise steps, within max_revise_rounds; a gate's on_revise_stage does not count.
        chain = [stage("a", reads=["d"]), stage("b"), stage("c", revise="a"), stage("d", "review_vote", revise="c")]
        self.assertEqual(ft.reads_stages_problems({"max_revise_rounds": 2, "stages": chain}), [])
        self.assertEqual(ft.reads_stages_problems({"max_revise_rounds": 1, "stages": chain}), ["stage 1: reads_stages names stage 4, which always runs later"])
        self.assertEqual(ft.reads_stages_problems({"stages": [stage("a", reads=["b"]), stage("b"), stage("g", "gate", revise="a")]}),
                         ["stage 1: reads_stages names stage 2, which always runs later"])
        self.assertEqual(ft.reads_stages_problems({"stages": [stage("a", reads=["b"]), stage("b", revise="a")]}), [])  # default 3 rounds
        self.assertEqual(ft.reads_stages_problems({"max_revise_rounds": 0, "stages": [stage("a", reads=["b"]), stage("b", revise="a")]}),
                         ["stage 1: reads_stages names stage 2, which always runs later"])
        self.assertEqual(found(stage("a", reads=[])), [])

    def test_the_check_applies_fulls_rules_and_names_no_value(self):
        doc = brain(needs=["step-outputs"], stages=[stage("SECRET-A", reads=["SECRET-B"]), stage("SECRET-B")], as_string=True)
        found = problems({ft.REGISTRY: reg()}, {ft.REGISTRY: reg(), "brain/alpha/1.0.0.json": doc})
        self.assertEqual(found, ["brain/alpha/1.0.0.json: stage 1: reads_stages names stage 2, which always runs later"])

    def test_a_feature_becomes_supported_only_with_a_desktop_release(self):
        base = {ft.REGISTRY: reg(), "flows.json": flows_json()}
        sooner = {**base, ft.REGISTRY: reg(plan_approval="0.1.68")}
        self.assertFinds(base, sooner, "plan-approval becomes supported only with a Desktop release")
        self.assertEqual(problems(base, {**sooner, "flows.json": flows_json("a" * 40)}), [])  # moved released: the pins are checked there
        self.assertEqual(problems(base, {**base, ft.REGISTRY: reg(plan_approval="0.1.70")}), [])  # later is fine
        self.assertFinds(base, {**base, ft.REGISTRY: reg(desktop="0.1.69")}, "becomes supported only with a Desktop release")
        new = copy.deepcopy(REAL)
        new["features"]["teleport"] = {"what": "x", "desktop": "0.1.1", "detect": {"brain": [], "desktop": []}}
        self.assertFinds(base, {**base, ft.REGISTRY: json.dumps(new).encode()}, "teleport becomes supported only with a Desktop release")
        # Support for shared and local flows alone (desktop_local) is held to the same rule, at an unchanged pin.
        pinned = {ft.REGISTRY: reg(desktop="0.1.69", desktop_engine="2"), "flows.json": flows_json("b" * 40)}
        local = {**pinned, ft.REGISTRY: reg(desktop="0.1.69", desktop_engine="2", local={"step-outputs": "0.1.69"})}
        self.assertFinds(pinned, local, "step-outputs becomes supported only with a Desktop release")
        self.assertEqual(problems(pinned, {**local, "flows.json": flows_json("c" * 40)}), [])

    def test_a_feature_stops_being_supported_only_with_a_desktop_release(self):
        # A held version waits for its feature, and published ones are checked again when it is released
        # (tools/check.py approval_problems): taking support back at the same pin would skip that.
        base = {ft.REGISTRY: reg(plan_approval="0.1.60"), "flows.json": flows_json()}
        back = {**base, ft.REGISTRY: reg(plan_approval=None)}
        self.assertFinds(base, back, "plan-approval stops being supported only with a Desktop release")
        self.assertFinds(base, {**base, ft.REGISTRY: reg(plan_approval="0.1.70")}, "plan-approval stops being supported")
        self.assertEqual(problems(base, {**back, "flows.json": flows_json("a" * 40)}), [])  # the pin moved too

    def test_check_py_runs_it(self):
        head = {ft.REGISTRY: reg(), "brain/alpha/1.0.0.json": brain(needs=["teleport"])}
        found = cr.problems({}, head)
        self.assertTrue(any("item 1 is not a feature id" in p for p in found), found)
        self.assertFalse([p for p in found if "teleport" in p], "a value of the version is never printed")
        self.assertEqual(cr.beyond_a_publish("flow/shared-a.b-1.1.0", {}, {ft.NEEDS: b"{}"}, {}), [])
        self.assertEqual(len(cr.beyond_a_publish("flow/shared-a.b-1.1.0", {}, {ft.REGISTRY: b"{}"}, {})), 1)
        self.assertEqual(cr.changed_tiers({}, {ft.REGISTRY: b"{}"}), ["brain", "lite"])
        self.assertEqual(cr.changed_tiers({}, {ft.NEEDS: b"{}"}), [])


BRAIN_CATALOG = {"engine_version": 3, "engines": [{"engine": 1, "spec_fields_added": []}, {"engine": 3, "spec_fields_added": ["stages.reads_stages"]}]}
LITE_CATALOG = {"engine": {"current": 8, "features": {
    "field:StageDef.on_fail": 1, "field:StageDef.reads_stages": 5, "field:SpawnDef.inputs": 6, "template_var:inputs": 6,
    "field:SpawnDef.for_each": 7, "template_var:item.summary": 7, "field:StageDef.only_on_fail": 8, "role:architect": 4,
    "stage_kind:review": 1, "field:StepDirective.x": 9}}}


class ProductCatalogs(unittest.TestCase):
    """A version declares the engine of every field it uses, by the product's own catalog."""

    def test_brain_spec_fields_come_from_tammas_engines_table(self):
        self.assertEqual(ft.brain_spec_fields(BRAIN_CATALOG), {"stages.reads_stages": 3})
        uses = [stage("a"), stage("b", reads=["a"])]
        for doc, found in ((brain(stages=uses, engine=2), 1), (brain(stages=uses, engine=3), 0),
                           (brain(stages=uses, engine=2, as_string=True), 1), (brain(stages=[stage("a")], engine=1), 0)):
            got = ft.catalog_problems("brain", BRAIN_CATALOG, {"brain/alpha/1.0.0.json": doc})
            self.assertEqual(len(got), found, got)
        self.assertIn("uses the catalog spec field stages.reads_stages, from engine 3", got[0] if got else
                      ft.catalog_problems("brain", BRAIN_CATALOG, {"p": brain(stages=uses, engine=2)})[0])
        # A spec written on the InitCatalogFlow activity counts too.
        d = json.loads(brain(engine=2))
        d["root"] = {"activities": [{"type": ft.INIT_CATALOG_FLOW, "specJson": {"expression": {"type": "Literal", "value": json.dumps({"stages": uses})}}}]}
        self.assertEqual(len(ft.catalog_problems("brain", BRAIN_CATALOG, {"p": json.dumps(d).encode()})), 1)
        self.assertEqual(len(problems({ft.REGISTRY: reg()}, {ft.REGISTRY: reg(), "brain/alpha/1.0.0.json": json.dumps(d).encode()})), 1)  # step-outputs

    RULES = {"engines": [{"engine": 1}, {"engine": 21, "coded_rules_added": ["desktop-coding refusals are not debugged"]},
                         {"engine": 23, "coded_rules_added": ["desktop-coding install_requested"]}]}

    def ends(self, engine, as_string=False, outcomes=None, **more):
        d = json.loads(brain(stages=[{**stage("a"), **more}], engine=engine))
        spec = d["customProperties"]["tamma:catalogSpec"]
        if outcomes:
            spec["outcomes"] = outcomes
        if as_string:
            d["customProperties"]["tamma:catalogSpec"] = json.dumps(spec)
        return json.dumps(d).encode()

    def test_an_outcome_code_a_coded_flow_honours_later_needs_that_engine(self):
        """tamma's engines table says since when a coded flow honours a code (`coded_rules_added`, "<flow> <code>")."""
        codes, end = ft.outcome_codes([self.RULES]), {"end": "install_requested"}
        self.assertEqual(codes, {"install_requested": ("desktop-coding", 23)})
        ways = [{"routes": {"pass": end}}, {"routes": {"pass": {"stage": "b", "else": end}}}, {"routes": {"pass": end}, "as_string": True},
                {"routes": {"pass": {"ask": {"choices": {"install": end}}}}}, {"outcomes": {"install_requested": "complete"}}]
        for way in ways:
            with self.subTest(way=way):
                self.assertEqual(ft.outcome_problems(codes, {"p": self.ends(22, **way)}), [
                    "p: can end with install_requested, which desktop-coding honours from engine 23; its requires.engine is lower"])
                self.assertEqual(ft.outcome_problems(codes, {"p": self.ends(23, **way)}), [])
        # A step's result of that name that leads on is no end, and a code no table ties to an engine asks nothing.
        on = {"result": ["install_requested"], "routes": {"install_requested": {"stage": "b"}}}
        self.assertEqual(ft.outcome_problems(codes, {"p": self.ends(22, **on)}), [])
        self.assertEqual(ft.outcome_problems({}, {"p": self.ends(22, **ways[0])}), [])

    def test_only_codes_a_coded_flow_reads_as_a_childs_end(self):
        rules = ["desktop-issue-cycle unverified_change", "desktop-coding red_change_repeat", "desktop-coding refusal_disputed",
                 "desktop-coding refusal_flow", "desktop-coding tool_vouched_for"]
        self.assertEqual(ft.outcome_codes([{"engines": [{"engine": 22, "coded_rules_added": rules}]}]), {})
        # One not known yet counts, so that a new code is never skipped without a word.
        self.assertEqual(ft.outcome_codes([{"engines": [{"engine": 24, "coded_rules_added": ["desktop-coding new_code"]}]}]),
                         {"new_code": ("desktop-coding", 24)})

    def test_a_code_two_coded_flows_honour_counts_the_later_one(self):
        two = {"engines": [{"engine": 20, "coded_rules_added": ["a-flow some_code"]}, {"engine": 24, "coded_rules_added": ["b-flow some_code"]}]}
        self.assertEqual(ft.outcome_codes([two]), {"some_code": ("b-flow", 24)})
        self.assertEqual(ft.outcome_codes([{"engines": []}, self.RULES, {"no": "table"}]), {"install_requested": ("desktop-coding", 23)})

    def test_the_codes_come_from_every_tamma_commit_the_check_knows(self):
        """The pin's catalog may lack the row: the newest one that has it is used, and a note says so."""
        path = cr.CATALOGS["brain"]
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                return cr.git(Path(tmp), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args).decode().strip()

            def commit(catalog):
                f = Path(tmp) / path
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(catalog), encoding="utf-8")
                git("add", "-A")
                git("commit", "-qm", "x")
                return git("rev-parse", "HEAD")
            git("init", "-q")
            old, new = commit({"engines": [{"engine": 1}]}), commit(self.RULES)
            head = {"brain/alpha/1.0.0.json": self.ends(22, routes={"pass": {"end": "install_requested"}})}
            wrong = ["brain/alpha/1.0.0.json: can end with install_requested, which desktop-coding honours from engine 23; "
                     "its requires.engine is lower"]
            note = (f"brain: tamma's released {old[:12]} has no row for install_requested (engine 23): it is checked by main {new[:12]}")
            self.assertEqual(cr.outcome_code_check(Path(tmp), [("released", old), ("main", new)], {}, head), (wrong, [note]))
            self.assertEqual(cr.outcome_code_check(Path(tmp), [("released", new)], {}, head), (wrong, []))
            self.assertEqual(cr.outcome_code_check(Path(tmp), [("released", old), ("main", new)], head, head), ([], [note]))
            self.assertEqual(cr.outcome_code_check(Path(tmp), [("released", old)], {}, head), ([], []))
            gone = "0" * 40
            failed, notes = cr.outcome_code_check(Path(tmp), [("released", gone), ("next", new)], {}, head)
            self.assertEqual((failed, notes[0]), (wrong, f"brain: tamma's released {gone[:12]} has no engine table that can be read: "
                                                         "outcome codes are not checked by it"))
            failed, notes = cr.outcome_code_check(Path(tmp), [("released", gone), ("main", gone)], {}, head)
            self.assertEqual((failed, len(notes)), (["brain: tamma's engine table can be read at none of released, main: "
                                                     "outcome codes cannot be checked"], 2))

    def test_lite_keys_come_from_tamma_brains_catalog(self):
        def found(**stage):
            return [p.split(": ", 1)[1] for p in ft.catalog_problems("lite", LITE_CATALOG, {"lite/pack/1.0.0.json": lite(**stage)})]
        self.assertEqual(found(reads_stages=["a"]), ["playbook 1 uses field:StageDef.reads_stages, from engine 5; its requires.engine is lower"])
        self.assertEqual(found(engine="5", reads_stages=["a"]), [])
        self.assertEqual(found(engine="6", spawn=[{"workflow_id": "w", "for_each": {}}]), ["playbook 1 uses field:SpawnDef.for_each, from engine 7; its requires.engine is lower"])
        self.assertEqual(found(engine="5", spawn={"workflow_id": "w", "inputs": {}}), ["playbook 1 uses field:SpawnDef.inputs, from engine 6; its requires.engine is lower"])
        self.assertEqual(found(template="{{ inputs.repo }}"), ["playbook 1 uses template_var:inputs, from engine 6; its requires.engine is lower"])
        self.assertEqual(found(only_on_fail=True, engine="7"), ["playbook 1 uses field:StageDef.only_on_fail, from engine 8; its requires.engine is lower"])
        self.assertEqual(found(on_fail={"goto": "a"}, kind="review"), [])  # Lite's own on_fail goto is old
        self.assertEqual(found(role="architect", engine="3"), ["playbook 1 uses role:architect, from engine 4; its requires.engine is lower"])

    def test_check_py_runs_them_with_the_clone_and_checks_the_pins_at_the_released_commit(self):
        released = layout.load_layout()["sources"]["lite"]["tooling"]["released"]
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            (clone / "schemas/flows/v1").mkdir(parents=True)
            (clone / "deploy/lite/releases").mkdir(parents=True)
            (clone / "schemas/flows/v1/lite-catalog.json").write_text(json.dumps(LITE_CATALOG), encoding="utf-8")
            (clone / "deploy/lite/releases/0.4.0.json").write_text("{}", encoding="utf-8")
            head = {ft.REGISTRY: reg(), "lite/pack/1.0.0.json": lite(reads_stages=["a"])}
            quiet = contextlib.redirect_stderr(io.StringIO())
            quiet.__enter__()
            self.addCleanup(quiet.__exit__, None, None, None)
            with self.assertRaises(cr.subprocess.CalledProcessError):
                cr.engine_checks("lite", clone, "main-commit", {}, head)
            cr.engine_checks("lite", clone, "main-commit", head, head)  # published: not checked again
            with self.assertRaises(cr.subprocess.CalledProcessError):  # the catalog says engine 8, the pin 4
                cr.engine_checks("lite", clone, released, head, head)
            cr.engine_checks("lite", clone, released, head, {**head, ft.REGISTRY: reg(lite=("8", "0.4.0"))})


class Pins(unittest.TestCase):
    """The pins are what each target's released commit offers; CI checks them there."""

    CARGO = '[workspace]\nmembers = []\n\n[workspace.package]\nversion = "0.1.68"\nedition = "2021"\n\n[x]\nversion = "9.9.9"\n'
    ENGINE = "/// The engine API.\npub const ENGINE_API_VERSION: u32 = 1;\n"
    SCHEMA = json.dumps({"properties": {"stages": {"items": {"properties": {"stage_id": {}, "kind": {}}}}}})

    def desktop(self, cargo=CARGO, engine=ENGINE, schema=SCHEMA):
        return {"Cargo.toml": cargo, "shared_flows.rs": engine, "shared-flow.schema.json": schema}

    def test_pins(self):
        r = json.loads(reg())
        self.assertEqual(ft.desktop_release(self.CARGO), "0.1.68")
        self.assertEqual(ft.desktop_engine(self.ENGINE), "1")
        self.assertEqual(ft.pin_problems("shared", r, {}, self.desktop()), [])
        self.assertEqual(len(ft.pin_problems("local", r, {}, self.desktop(cargo=self.CARGO.replace("0.1.68", "0.1.69")))), 1)
        self.assertEqual(len(ft.pin_problems("shared", r, {}, self.desktop(engine=self.ENGINE.replace("= 1", "= 2")))), 1)
        self.assertEqual(len(ft.pin_problems("shared", r, {}, {})), 3)  # a moved file is a failure, not a pass
        self.assertEqual(ft.pin_problems("brain", r, {"engine": "2"}), [])
        self.assertEqual(len(ft.pin_problems("brain", r, {"engine": "3"})), 1)
        self.assertEqual(ft.pin_problems("lite", r, {"engine": "4", "gateway": "0.4.0"}), [])
        self.assertEqual(len(ft.pin_problems("lite", r, {"engine": "5", "gateway": "0.5.0"})), 1)

    def test_the_0_1_69_pins_match_its_schema(self):
        """Only what shared and local flows may use (desktop_local) has to be in the released schema."""
        fields = json.loads((ROOT / "tests/fixtures/desktop-0.1.69-schema-fields.json").read_text("utf-8"))["fields"]
        schema = json.dumps({"properties": {f: {} for f in fields}})
        r = json.loads(reg(desktop="0.1.69", desktop_engine="2"))
        files = self.desktop(cargo=self.CARGO.replace("0.1.68", "0.1.69"), engine=self.ENGINE.replace("= 1", "= 2"), schema=schema)
        self.assertEqual(ft.pin_problems("shared", r, {}, files), [])
        self.assertEqual(ft.pin_problems("local", r, {}, files), [])
        # Were they allowed in shared and local flows at 0.1.69, the schema would have to have their fields.
        for f in ("step-outputs", "for-each-target", "on-fail-route"):
            r["features"][f]["desktop_local"] = "0.1.69"
        self.assertEqual(sorted(w.split(":")[1].strip() for w in ft.pin_problems("shared", r, {}, files)),
                         ["for-each-target", "on-fail-route", "step-outputs"])

    def test_a_supported_feature_has_its_fields_in_the_released_desktops_schema(self):
        r = json.loads(reg(desktop="0.1.69"))
        for f in ("step-outputs", "for-each-target", "on-fail-route"):
            r["features"][f]["desktop_local"] = "0.1.69"  # as if shared and local flows could use them
        cargo = self.CARGO.replace("0.1.68", "0.1.69")
        wrong = ft.pin_problems("shared", r, {}, self.desktop(cargo=cargo))
        self.assertEqual(sorted(w.split(":")[1].strip() for w in wrong), ["for-each-target", "on-fail-route", "step-outputs"])
        stage_fields = {k: {} for k in ("stage_id", "reads_stages", "workflow_id", "version", "for_each", "on_fail", "only_on_fail")}
        schema = json.dumps({"$defs": {"Stage": {"properties": stage_fields}}})
        self.assertEqual(ft.pin_problems("shared", r, {}, self.desktop(cargo=cargo, schema=schema)), [])

    def test_the_desktop_pin_matches_the_released_desktop(self):
        """With a clone of tamma-desktop, as the tests of flow_review use."""
        desktop = os.environ.get("TAMMA_DESKTOP_DIR")
        if not desktop:
            self.skipTest("TAMMA_DESKTOP_DIR is not set")
        released = layout.load_layout()["sources"]["shared"]["tooling"]["released"]
        try:
            files = {name: layout.git(Path(desktop), "show", f"{released}:{path}").decode() for name, path in cr.DESKTOP_FILES.items()}
        except SystemExit:
            self.skipTest("the Desktop clone does not have the released commit")
        self.assertEqual(ft.pin_problems("shared", REAL, {}, files), [])


class MissingCatalogs(unittest.TestCase):
    """A product that moves or drops its catalog fails the check instead of skipping it."""

    def setUp(self):
        quiet = contextlib.redirect_stderr(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def test_missing_or_tableless_catalogs_fail(self):
        head = {ft.REGISTRY: reg()}
        for tier, path, tableless in (("brain", cr.CATALOGS["brain"], {"engine_version": 2}),
                                      ("lite", cr.CATALOGS["lite"], {"engine": {"current": 4}})):
            for commit in ("main-commit", layout.load_layout()["sources"][tier]["tooling"]["released"]):
                with self.subTest(tier=tier, commit=commit), tempfile.TemporaryDirectory() as tmp:
                    clone = Path(tmp)
                    with self.assertRaises(cr.subprocess.CalledProcessError):
                        cr.engine_checks(tier, clone, commit, head, head)
                    (clone / path).parent.mkdir(parents=True)
                    (clone / path).write_text(json.dumps(tableless), encoding="utf-8")
                    with self.assertRaises(cr.subprocess.CalledProcessError):
                        cr.engine_checks(tier, clone, commit, head, head)
        self.assertEqual(ft.catalog_table("brain", {"engines": [{"engine": 1, "activities_added": []}]}), {})  # before #791: no spec fields yet
        self.assertIsNone(ft.catalog_table("brain", {"engines": "x"}))

    def test_a_missing_desktop_file_at_the_released_commit_fails(self):
        released = layout.load_layout()["sources"]["shared"]["tooling"]["released"]
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(cr.subprocess.CalledProcessError):
            cr.engine_checks("shared", Path(tmp), released, {}, {ft.REGISTRY: reg()})
        with tempfile.TemporaryDirectory() as tmp:
            cr.engine_checks("shared", Path(tmp), "main-commit", {}, {ft.REGISTRY: reg()})  # Desktop has no engine table to read at main


class RequiredFeatures(unittest.TestCase):
    """review/required-features.json: versions that must use a feature, so an app without it refuses them at the start."""

    PATH = "brain/alpha/1.0.0.json"

    def tree(self, uses: bool, listed=("on-fail-route",)):
        doc = json.loads(brain(stages=[{**stage("a"), **({"on_fail": {"goto": "a"}} if uses else {})}]))
        if uses:
            doc["customProperties"][ft.BRAIN_KEY] = ["on-fail-route"]
        return {ft.REGISTRY: reg(), self.PATH: json.dumps(doc).encode(),
                ft.REQUIRED: json.dumps({"versions": {self.PATH: list(listed)}}).encode()}

    def test_a_listed_version_uses_each_listed_feature(self):
        self.assertEqual(problems({}, self.tree(uses=True)), [])
        self.assertIn(f"{self.PATH}: {ft.REQUIRED} says it must use on-fail-route, and it does not",
                      problems({}, self.tree(uses=False)))

    def test_it_applies_to_a_published_version_too(self):
        head = self.tree(uses=False)
        self.assertIn(f"{self.PATH}: {ft.REQUIRED} says it must use on-fail-route, and it does not", problems(head, head))

    def test_a_version_not_here_yet_is_not_checked(self):
        head = self.tree(uses=False)
        head["brain/alpha/0.9.0.json"] = head.pop(self.PATH)  # the flow is here, the listed version not yet
        self.assertEqual([p for p in problems({}, head) if ft.REQUIRED in p], [])

    def test_a_listed_flow_that_is_not_here_fails(self):
        """A version not written yet waits for its file; a flow with no version here at all is a wrong path."""
        head = self.tree(uses=True)
        head[ft.REQUIRED] = json.dumps({"versions": {self.PATH: ["on-fail-route"],
                                                     "brain/alpah/2.0.0.json": ["on-fail-route"]}}).encode()
        self.assertIn(f"{ft.REQUIRED}: brain/alpah/2.0.0.json: no version of brain/alpah is here; is the path right?",
                      problems({}, head))
        later = {**head, ft.REQUIRED: json.dumps({"versions": {"brain/alpha/2.0.0.json": ["on-fail-route"]}}).encode()}
        self.assertEqual([p for p in problems({}, later) if ft.REQUIRED in p], [], "the flow is here; its version may come")
        other_tier = {**head, ft.REQUIRED: json.dumps({"versions": {"local/alpha/1.0.0.json": ["on-fail-route"]}}).encode()}
        self.assertIn(f"{ft.REQUIRED}: local/alpha/1.0.0.json: no version of local/alpha is here; is the path right?",
                      problems({}, other_tier))

    def test_a_feature_the_registry_lacks_fails(self):
        self.assertIn(f"{ft.REQUIRED}: {self.PATH}: item 1 is not a feature id {ft.REGISTRY} lists",
                      problems({}, self.tree(uses=True, listed=("no-such-feature",))))

    def test_a_malformed_file_fails(self):
        for bad in (b"[", b"[]", json.dumps({"versions": {"brain/alpha/1.0.0.json": "on-fail-route"}}).encode(),
                    json.dumps({"versions": {"not a path": ["on-fail-route"]}}).encode()):
            with self.subTest(bad=bad):
                head = {**self.tree(uses=True), ft.REQUIRED: bad}
                self.assertTrue(any(p.startswith(ft.REQUIRED) for p in problems({}, head)), problems({}, head))

    def test_only_the_spec_tamma_runs_counts(self):
        """tamma runs the spec on the InitCatalogFlow activity when there is one, else tamma:catalogSpec: a prompt only in
        the other spec makes no step carry a prompt, so the app is never asked for stage_prompts."""
        def doc(prop_prompt: bool, init_prompt: bool | None):
            d = json.loads(brain(stages=[{**stage("a"), **({"prompt": {"role": "r", "action": "a"}} if prop_prompt else {})}],
                                 needs=["stage-prompts"], engine=13))
            if init_prompt is not None:
                spec = {"workflow_id": "alpha", "max_steps": 10, "max_revise_rounds": 2,
                        "stages": [{**stage("a"), **({"prompt": {"role": "r", "action": "a"}} if init_prompt else {})}]}
                d["root"] = {"type": "Elsa.Flowchart", "activities": [{"type": ft.INIT_CATALOG_FLOW, "specJson": {
                    "expression": {"type": "Literal", "value": json.dumps(spec)}}}]}
            return json.dumps(d).encode()

        def found(d):
            return [p for p in problems({}, {ft.REGISTRY: REAL_BYTES, self.PATH: d,
                                             ft.REQUIRED: json.dumps({"versions": {self.PATH: ["stage-prompts"]}}).encode()})
                    if ft.REQUIRED in p]
        must = [f"{self.PATH}: {ft.REQUIRED} says it must use stage-prompts, and it does not"]
        self.assertEqual(found(doc(True, None)), [])
        self.assertEqual(found(doc(False, True)), [])
        self.assertEqual(found(doc(True, False)), must)  # the property's prompt is not the spec tamma runs
        self.assertEqual(found(doc(False, None)), must)

    def test_the_desktop_coding_flows_2_1_0_need_stored_prompts(self):
        """The 2.1.0 coding flows change the steps Desktop's coding driver runs. Each names stored prompts, so it needs
        stage_prompts, which an app before 0.1.70 does not declare: such an app is refused at the start."""
        listed = json.loads((ROOT / ft.REQUIRED).read_text("utf-8"))["versions"]
        for flow in ("desktop-coding", "desktop-debug", "desktop-issue-cycle"):
            self.assertEqual(listed.get(f"brain/{flow}/2.1.0.json"), ["stage-prompts"], flow)



class TheDeliveryResult(unittest.TestCase):
    """Desktop will save a push, open_pull_request or merge call's result as that stage's result, for a later step
    that lists the stage in reads_stages. No release does yet: a version that reads one stays held."""

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["delivery-result"]["desktop"])
        self.assertEqual(REAL["features"]["delivery-result"]["detect"], {"brain": [], "desktop": []})

    def test_a_step_that_reads_a_delivery_call_uses_the_delivery_result(self):
        r = json.loads(reg(desktop="9.9.9"))
        for key in ("push", "open_pull_request", "merge"):
            with self.subTest(key=key):
                deliver = {**stage("deliver", "bookkeeping"), "call": {"type": "git_action", "key": key}}
                doc = json.loads(brain(stages=[stage("a"), deliver, stage("check", reads=["a", "deliver"])], needs=["delivery-result"]))
                self.assertEqual(ft.used("brain", doc, r).get("delivery-result"), "stages.reads_stages names a push, open_pull_request or merge call")
                self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, r, {}), {"waiting_for": ["delivery-result"], "requires": {}})
        for call in ({"type": "git_action", "key": "commit"}, {"type": "tracker_action", "key": "push"}, None):
            with self.subTest(call=call):
                other = {**stage("deliver", "bookkeeping"), **({"call": call} if call else {})}
                doc = json.loads(brain(stages=[other, stage("check", reads=["deliver"])]))
                self.assertNotIn("delivery-result", ft.used("brain", doc, r))
        # Pushing without reading the result is not the feature.
        deliver = {**stage("deliver", "bookkeeping"), "call": {"type": "git_action", "key": "push"}}
        self.assertNotIn("delivery-result", ft.used("brain", json.loads(brain(stages=[stage("a"), deliver, stage("check", reads=["a"])])), r))

    def test_a_required_feature_found_in_code_counts(self):
        """engine-required.json may name a feature that no detect shape finds, such as delivery-result."""
        deliver = {**stage("deliver", "bookkeeping"), "call": {"type": "git_action", "key": "push"}}
        flow = brain(stages=[deliver, stage("check", reads=["deliver"])], needs=["delivery-result"])
        want = json.dumps({"versions": {"brain/alpha/1.0.0.json": ["delivery-result"]}}).encode()
        tree = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": flow, ft.REQUIRED: want}
        self.assertEqual(ft.required_problems(tree, REAL, lambda got: None, set()), [])
        tree["brain/alpha/1.0.0.json"] = brain(stages=[deliver, stage("check")], needs=[])
        self.assertEqual(ft.required_problems(tree, REAL, lambda got: None, set()),
                         [f"brain/alpha/1.0.0.json: {ft.REQUIRED} says it must use delivery-result, and it does not"])


class ThePrDelivery(unittest.TestCase):
    """Desktop will merge the run's own pull request on the code host at the checked head (git_action
    merge_pull_request) and wait for a pull request's checks in one step (tracker_action forge.pr.checks.wait), both
    engine 18. No release does yet: a version that sends either stays held."""

    MERGE = {"type": "git_action", "key": "merge_pull_request"}
    WAIT = {"type": "tracker_action", "key": "forge.pr.checks.wait", "params": {"deadline_minutes": 60}}
    WHAT = "a stage's call or after sends git_action merge_pull_request or tracker_action forge.pr.checks.wait"

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["pr-delivery"]["desktop"])
        self.assertEqual(REAL["features"]["pr-delivery"]["detect"], {"brain": [], "desktop": []})

    def test_a_step_that_sends_either_call_uses_it_and_is_held(self):
        for call in (self.MERGE, self.WAIT):
            with self.subTest(call=call["key"]):
                doc = json.loads(brain(stages=[stage("a"), {**stage("deliver", "bookkeeping"), "call": call}], needs=["pr-delivery"]))
                self.assertEqual(ft.used("brain", doc, REAL).get("pr-delivery"), self.WHAT)
                self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {})["waiting_for"], ["pr-delivery"])

    def test_a_step_that_sends_either_in_after_uses_it(self):
        for call in (self.MERGE, self.WAIT):
            with self.subTest(call=call["key"]):
                st = {**stage("deliver"), "after": [{"type": "git_action", "key": "commit"}, call]}
                doc = json.loads(brain(stages=[stage("a"), st], needs=["pr-delivery"], engine=18))
                self.assertEqual(ft.used("brain", doc, REAL).get("pr-delivery"), self.WHAT)
                self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {})["waiting_for"], ["pr-delivery"])

    def test_a_version_that_sends_it_needs_engine_18(self):
        """Engine 18 brings both calls: a version that sends either below it is reported, whatever the pinned engine
        table says."""
        for call in (self.MERGE, self.WAIT):
            for where in ("call", "after"):
                st = {**stage("deliver", "bookkeeping"), "call": call} if where == "call" else \
                    {**stage("deliver"), "after": [call]}
                for engine, bad in ((1, True), (17, True), (18, False), (19, False)):
                    with self.subTest(call=call["key"], where=where, engine=engine):
                        head = {ft.REGISTRY: REAL_BYTES,
                                "brain/alpha/1.0.0.json": brain(stages=[stage("a"), st], needs=["pr-delivery"], engine=engine)}
                        got = [p for p in problems({}, head) if "pr-delivery" in p]
                        want = [f"brain/alpha/1.0.0.json: uses pr-delivery ({self.WHAT}), from engine 18; its "
                                "requires.engine is lower"] if bad else []
                        self.assertEqual(got, want)

    def test_a_version_with_no_engine_requirement_is_engine_1(self):
        """No requires.engine, or one that is not text, takes engine 1: a version that sends either call then needs one."""
        for requires in ({}, {"engine": 18}, None):
            with self.subTest(requires=requires):
                doc = json.loads(brain(stages=[stage("a"), {**stage("deliver", "bookkeeping"), "call": self.MERGE}],
                                       needs=["pr-delivery"]))
                if requires is None:
                    del doc["requires"]
                else:
                    doc["requires"] = requires
                head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": json.dumps(doc).encode()}
                got = [p for p in problems({}, head) if "pr-delivery" in p]
                self.assertEqual(got, [f"brain/alpha/1.0.0.json: uses pr-delivery ({self.WHAT}), from engine 18; its "
                                       "requires.engine is lower"])

    def test_the_pinned_table_must_name_both_calls_once_a_pin_brings_them(self):
        fields = ["git_action merge_pull_request", "tracker_action forge.pr.checks.wait"]
        base = [{"engine": 1, "spec_fields_added": ["tracker_action git.release.publish"]}]
        listed = {"engine_version": 18, "engines": base + [{"engine": 18, "spec_fields_added": [*fields, "tracker_action preview.teardown"]}]}
        for name, r in (("a Desktop release has it", json.loads(reg(brain="16", pr_delivery="0.1.71", preview_teardown="0.1.71"))),
                        ("tamma is at engine 18", json.loads(reg(brain="18"))),
                        ("tamma is past engine 18", json.loads(reg(brain="19")))):
            with self.subTest(trigger=name):
                self.assertEqual(ft.table_call_problems(listed, r), [])
                for gone in fields:
                    table = {"engine_version": 18, "engines": base + [{"engine": 18, "spec_fields_added": [
                        f for f in [*fields, "tracker_action preview.teardown"] if f != gone]}]}
                    got = ft.table_call_problems(table, r)
                    self.assertEqual(len(got), 1, gone)
                    self.assertIn(f"names no {gone}", got[0])
        unlisted = {"engine_version": 17, "engines": base}
        self.assertEqual(ft.table_call_problems(unlisted, json.loads(reg(brain="17"))), [], "no pin brings them yet")
        self.assertFalse(ft.pr_delivery_brought(json.loads(reg(brain="16"))))
        self.assertTrue(ft.pr_delivery_brought(json.loads(reg(brain="16", pr_delivery="0.1.71"))))

    def test_the_calls_are_not_held_calls(self):
        """A held call is one Desktop's matrix may lack; these two are git and tracker calls the matrix already maps."""
        for key in ("merge_pull_request", "forge.pr.checks.wait"):
            self.assertNotIn(key, ft.CALL_FEATURES)

    def test_the_old_delivery_calls_do_not(self):
        for other in ({"type": "git_action", "key": "merge"}, {"type": "git_action", "key": "open_pull_request"},
                      {"type": "tracker_action", "key": "merge_pull_request"}, None):
            with self.subTest(call=other):
                st = {**stage("deliver", "bookkeeping"), **({"call": other} if other else {})}
                self.assertNotIn("pr-delivery", ft.used("brain", json.loads(brain(stages=[stage("a"), st])), REAL))

    def test_a_version_that_sends_it_must_declare_it(self):
        stages = [stage("a"), {**stage("merge", "bookkeeping"), "call": self.MERGE}]
        head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": brain(stages=stages, needs=[], engine=18)}
        self.assertIn(f"brain/alpha/1.0.0.json: uses pr-delivery ({self.WHAT}) but does not declare it in "
                      "customProperties.tamma:needsEngine", problems({}, head))
        head["brain/alpha/1.0.0.json"] = brain(stages=stages, needs=["pr-delivery"], engine=18)
        self.assertFalse([p for p in problems({}, head) if "pr-delivery" in p])


class TheReleasePublish(unittest.TestCase):
    """Desktop will run a git.release.publish call (a tracker_action that publishes a release at an exact tag and
    commit). No release does yet: a version that sends one stays held."""

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["release-publish"]["desktop"])
        self.assertEqual(REAL["features"]["release-publish"]["detect"], {"brain": [], "desktop": []})

    def test_a_step_that_sends_the_call_uses_it(self):
        r = json.loads(reg(desktop="9.9.9"))
        call = {"type": "tracker_action", "key": "git.release.publish", "params": {"items": {"from": "a.items"}}}
        doc = json.loads(brain(stages=[stage("a"), {**stage("publish", "bookkeeping"), "call": call}], needs=["release-publish"]))
        self.assertEqual(ft.used("brain", doc, r).get("release-publish"), "a stage's call or after sends git.release.publish")
        self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, r, {}), {"waiting_for": ["release-publish"], "requires": {}})
        for other in ({"type": "tracker_action", "key": "tracker.doc.publish"}, {"type": "git_action", "key": "git.release.publish"}, None):
            with self.subTest(call=other):
                st = {**stage("publish", "bookkeeping"), **({"call": other} if other else {})}
                self.assertNotIn("release-publish", ft.used("brain", json.loads(brain(stages=[stage("a"), st])), r))

    PUBLISH = {"type": "tracker_action", "key": "git.release.publish", "params": {"items": {"from": "a.items"}}}

    def sends(self, where):
        """A version whose stage sends the call as its `call`, or after its work in `after`."""
        st = {**stage("publish", "bookkeeping"), "call": self.PUBLISH} if where == "call" else \
            {**stage("publish"), "after": [{"type": "git_action", "key": "commit"}, self.PUBLISH]}
        return [stage("a"), st]

    def test_a_call_sent_after_a_step_uses_it_too(self):
        doc = json.loads(brain(stages=self.sends("after"), needs=["release-publish"]))
        self.assertEqual(ft.used("brain", doc, REAL).get("release-publish"), "a stage's call or after sends git.release.publish")

    def test_a_version_that_sends_it_must_declare_it(self):
        for where in ("call", "after"):
            with self.subTest(where=where):
                head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": brain(stages=self.sends(where), needs=[])}
                self.assertIn("brain/alpha/1.0.0.json: uses release-publish (a stage's call or after sends git.release.publish) but does "
                              "not declare it in customProperties.tamma:needsEngine", problems({}, head))
                head["brain/alpha/1.0.0.json"] = brain(stages=self.sends(where), needs=["release-publish"])
                self.assertFalse([p for p in problems({}, head) if "release-publish" in p])

    def test_no_desktop_release_has_it_so_a_version_that_sends_it_is_held(self):
        for where in ("call", "after"):
            with self.subTest(where=where):
                doc = json.loads(brain(stages=self.sends(where), needs=["release-publish"]))
                self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {})["waiting_for"], ["release-publish"])

    def test_tammas_engine_table_names_the_call_by_its_key(self):
        catalog = {"engine_version": 16, "engines": [{"engine": 1, "spec_fields_added": []},
                                                     {"engine": 16, "spec_fields_added": ["tracker_action git.release.publish"]}]}
        for where in ("call", "after"):
            with self.subTest(where=where):
                got = ft.catalog_problems("brain", catalog, {"p": brain(stages=self.sends(where), engine=15)})
                self.assertEqual(got, ["p: uses the catalog spec field tracker_action git.release.publish, from engine 16; "
                                       "its requires.engine is lower"])
                self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=self.sends(where), engine=16)}), [])
        other = [stage("a"), {**stage("publish", "bookkeeping"), "call": {**self.PUBLISH, "key": "tracker.doc.publish"}}]
        self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=other, engine=15)}), [])

    def test_other_call_entries_of_the_engine_table(self):
        """The real table also names file_issue (engine 12) by its key, and data_calls, a group of calls, by no key."""
        catalog = {"engine_version": 16, "engines": [{"engine": 1, "spec_fields_added": []},
                                                     {"engine": 12, "spec_fields_added": ["tracker_action file_issue"]},
                                                     {"engine": 14, "spec_fields_added": ["tracker_action data_calls"]},
                                                     {"engine": 15, "spec_fields_added": ["git_action git-commit-push.push"]}]}
        files = [stage("a"), {**stage("file", "bookkeeping"), "call": {"type": "tracker_action", "key": "file_issue"}}]
        self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=files, engine=11)}),
                         ["p: uses the catalog spec field tracker_action file_issue, from engine 12; its requires.engine is lower"])
        self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=files, engine=12)}), [])
        self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=files, engine=13)}), [],
                         "no call's key is data_calls: that entry names a group, so a version at engine 13 is not reported")
        push = [stage("a"), {**stage("p", "bookkeeping"), "call": {"type": "git_action", "key": "git-commit-push.push"}}]
        self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=push, engine=14)}),
                         ["p: uses the catalog spec field git_action git-commit-push.push, from engine 15; its requires.engine is lower"])

    def test_the_pinned_table_must_still_name_the_call(self):
        """With no fixed floor, catalog_problems is the only check of a version that sends the call; at the released pin
        the table must still list it, or that check would pass any engine (a renamed or grouped entry)."""
        def table(*release):
            """tamma's engine table at the pin: the calls the pin brings, with `release` where the release call goes."""
            return {"engine_version": 23, "engines": [
                {"engine": 1, "spec_fields_added": []}, {"engine": 16, "spec_fields_added": list(release)},
                {"engine": 18, "spec_fields_added": ["git_action merge_pull_request", "tracker_action forge.pr.checks.wait",
                                                     "tracker_action preview.teardown"]}]}
        self.assertEqual(ft.table_call_problems(table("tracker_action git.release.publish"), REAL), [])
        for listed in (table(), table("tracker_action release_calls")):
            with self.subTest(listed=listed):
                got = ft.table_call_problems(listed, REAL)
                self.assertEqual(len(got), 1)
                self.assertIn("names no tracker_action git.release.publish", got[0])
        self.assertEqual(len(ft.table_call_problems({"engine_version": 23}, REAL)), len(ft.TABLE_CALLS), "no table at all names nothing")


class ARouteFieldInTheEngineTable(unittest.TestCase):
    """A field on a route sits under a key the flow names (routes.<result>), so tamma's table path is not a literal one."""

    def test_its_engine_is_checked(self):
        accepts = {"end": "completed", "accepts_open_findings": True}
        for field, since, ask in (
                ("stages.routes.accepts_open_findings", 23, {"choices": {"x": accepts}}),
                ("stages.routes.accepts_open_findings", 23, {"timeout": "none", "choices": {"x": {"ask": {"choices": {"y": accepts}}}}}),
                ("stages.routes.ask.answers", 15, {"timeout": "none", "answers": "orchestrator"})):
            catalog = {"engine_version": since, "engines": [{"engine": 1, "spec_fields_added": []},
                                                            {"engine": since, "spec_fields_added": [field]}]}
            for key, route in (("failed", {"ask": ask}), ("found", {"goto": "a", "loop": "l", "else": {"ask": ask}})):
                stages = [{**stage("a"), "routes": {key: route}}]
                with self.subTest(field=field, key=key):
                    self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=stages, engine=since - 1)}),
                                     [f"p: uses the catalog spec field {field}, from engine {since}; its requires.engine is lower"])
                    self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=stages, engine=since)}), [])
            plain = [{**stage("a"), "routes": {"failed": "ask"}}]
            self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=plain, engine=1)}), [])


class ThePreviewTeardown(unittest.TestCase):
    """Desktop will run a preview.teardown call (full engine 18 and Desktop 0.1.71): a tracker_action whose one param,
    environment_id, is a fill of an id a create step reported, never items/from (it needs no data_calls); the client
    declares the capability preview_teardown. No release does yet: a version that sends one stays held."""

    TEARDOWN = {"type": "tracker_action", "key": "preview.teardown", "params": {"environment_id": {"fill": "{a.preview_environment_id}"}}}
    USES = "a stage's call or after sends preview.teardown"

    def sends(self, where):
        """A version whose stage sends the call as its `call`, or after its work in `after`."""
        st = {**stage("remove", "bookkeeping"), "call": self.TEARDOWN} if where == "call" else \
            {**stage("remove"), "after": [{"type": "git_action", "key": "commit"}, self.TEARDOWN]}
        return [stage("a"), st]

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["preview-teardown"]["desktop"])
        self.assertEqual(REAL["features"]["preview-teardown"]["detect"], {"brain": [], "desktop": []})

    def test_a_step_that_sends_the_call_uses_it(self):
        for where in ("call", "after"):
            with self.subTest(where=where):
                doc = json.loads(brain(stages=self.sends(where), needs=["preview-teardown"]))
                self.assertEqual(ft.used("brain", doc, REAL).get("preview-teardown"), self.USES)
        for other in ({"type": "tracker_action", "key": "git.release.publish"}, {"type": "git_action", "key": "preview.teardown"}, None):
            with self.subTest(call=other):
                st = {**stage("remove", "bookkeeping"), **({"call": other} if other else {})}
                self.assertNotIn("preview-teardown", ft.used("brain", json.loads(brain(stages=[stage("a"), st])), REAL))

    def test_a_version_that_sends_it_must_declare_it(self):
        for where in ("call", "after"):
            with self.subTest(where=where):
                head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": brain(stages=self.sends(where), needs=[])}
                self.assertIn(f"brain/alpha/1.0.0.json: uses preview-teardown ({self.USES}) but does not declare it in "
                              "customProperties.tamma:needsEngine", problems({}, head))
                head["brain/alpha/1.0.0.json"] = brain(stages=self.sends(where), needs=["preview-teardown"])
                self.assertFalse([p for p in problems({}, head) if "preview-teardown" in p])

    def test_no_desktop_release_has_it_so_a_version_that_sends_it_is_held(self):
        for where in ("call", "after"):
            with self.subTest(where=where):
                doc = json.loads(brain(stages=self.sends(where), needs=["preview-teardown"]))
                self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {}), {"waiting_for": ["preview-teardown"], "requires": {}})
                pinned = REAL["targets"]["desktop"]["release"]
                r = json.loads(reg(desktop=pinned, brain=REAL["targets"]["brain"]["engine"], preview_teardown=pinned))
                self.assertIsNone(ft.held("brain", "brain", "alpha", "1.0.0", doc, r, {}), "the release that brings it runs it")

    def test_malformed_stages_send_nothing(self):
        """A call that is not an object, an `after` that is not a list and stages that are not objects send no call."""
        for stages in ([stage("a"), {**stage("remove", "bookkeeping"), "call": "preview.teardown"}],
                       [stage("a"), {**stage("remove"), "after": self.TEARDOWN}],
                       [stage("a"), {**stage("remove"), "after": {"call": self.TEARDOWN}}],
                       ["preview.teardown", None, [self.TEARDOWN]]):
            with self.subTest(stages=stages):
                doc = json.loads(brain(stages=stages))
                self.assertNotIn("preview-teardown", ft.used("brain", doc, REAL))
        for spec in ({"stages": self.TEARDOWN}, {"stages": None}, {}):
            with self.subTest(spec=spec):
                self.assertFalse(ft.sends_teardown(spec))

    def test_the_pinned_table_must_name_the_call_once_a_pin_brings_it(self):
        """catalog_problems checks only new versions against the table. Once a pin brings the call (a Desktop release
        has it, or the pinned tamma is at engine 18 or later), the pinned table must name it, or a renamed entry, or a
        version merged before the table named the key, would go unchecked."""
        listed = {"engine_version": 18, "engines": [{"engine": 1, "spec_fields_added": ["tracker_action git.release.publish"]},
                                                    {"engine": 18, "spec_fields_added": ["tracker_action preview.teardown", *ft.PR_DELIVERY_FIELDS]}]}
        unlisted = {"engine_version": 18, "engines": [{"engine": 1, "spec_fields_added": ["tracker_action git.release.publish"]},
                                                      {"engine": 18, "spec_fields_added": ["tracker_action teardown_calls", *ft.PR_DELIVERY_FIELDS]}]}
        for name, r in (("a Desktop release has it", json.loads(reg(brain="16", preview_teardown="0.1.71"))),
                        ("tamma is at engine 18", json.loads(reg(brain="18"))),
                        ("tamma is past engine 18", json.loads(reg(brain="19")))):
            with self.subTest(trigger=name):
                self.assertEqual(ft.table_call_problems(listed, r), [])
                got = ft.table_call_problems(unlisted, r)
                self.assertEqual(len(got), 1)
                self.assertIn("names no tracker_action preview.teardown", got[0])
        self.assertEqual(ft.table_call_problems(unlisted, json.loads(reg(brain="17"))), [], "no pin brings it yet")
        self.assertEqual(ft.table_call_problems(unlisted, json.loads(reg(brain="16"))), [], "no pin brings it yet")

    def test_tammas_engine_table_sets_its_engine_by_the_key(self):
        """Engine 18 brings the call. Once the pinned engine table names it, a version below that engine is reported."""
        catalog = {"engine_version": 18, "engines": [{"engine": 1, "spec_fields_added": []},
                                                     {"engine": 18, "spec_fields_added": ["tracker_action preview.teardown"]}]}
        for where in ("call", "after"):
            with self.subTest(where=where):
                got = ft.catalog_problems("brain", catalog, {"p": brain(stages=self.sends(where), engine=17)})
                self.assertEqual(got, ["p: uses the catalog spec field tracker_action preview.teardown, from engine 18; "
                                       "its requires.engine is lower"])
                self.assertEqual(ft.catalog_problems("brain", catalog, {"p": brain(stages=self.sends(where), engine=18)}), [])


class TheReadOnlyTrackerRead(unittest.TestCase):
    """A read_only step that reads the tracker needs a Desktop that holds a read_only step to reading
    (tamma-desktop#1174). No release has it yet: a version with such a step stays held."""

    USES = "a read_only stage's allowed_tools include tracker_read"

    def look(self, read_only=True, tools=("read", "tracker_read")):
        return [stage("a"), {**stage("look"), **({"read_only": True} if read_only else {}), "allowed_tools": list(tools)}]

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["read-only-tracker-read"]["desktop"])
        self.assertEqual(REAL["features"]["read-only-tracker-read"]["detect"], {"brain": [], "desktop": []})

    def test_a_read_only_step_with_tracker_read_uses_it(self):
        doc = json.loads(brain(stages=self.look(), needs=["read-only-tracker-read"]))
        self.assertEqual(ft.used("brain", doc, REAL).get("read-only-tracker-read"), self.USES)

    def test_it_is_not_used_without_read_only_or_without_tracker_read(self):
        self.assertIn("read-only-tracker-read", ft.used("brain", json.loads(brain(stages=self.look())), REAL))
        for stages in (self.look(read_only=False), self.look(tools=("read", "git_read", "forge_read")), [stage("a")]):
            with self.subTest(stages=stages):
                self.assertNotIn("read-only-tracker-read", ft.used("brain", json.loads(brain(stages=stages)), REAL))

    def test_read_only_must_be_the_json_true(self):
        # tamma reads read_only as a bool: the text "true" is no read_only step, so nothing is held for it.
        stages = [stage("a"), {**stage("look"), "read_only": "true", "allowed_tools": ["read", "tracker_read"]}]
        self.assertNotIn("read-only-tracker-read", ft.used("brain", json.loads(brain(stages=stages)), REAL))

    def test_only_a_brain_version_is_looked_at(self):
        doc = json.loads(brain(stages=self.look()))
        for tier in ("desktop", "lite"):
            with self.subTest(tier=tier):
                self.assertNotIn("read-only-tracker-read", ft.used(tier, doc, REAL))

    def test_a_version_with_such_a_step_must_declare_it(self):
        head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": brain(stages=self.look(), needs=[])}
        self.assertIn(f"brain/alpha/1.0.0.json: uses read-only-tracker-read ({self.USES}) but does not declare it in "
                      "customProperties.tamma:needsEngine", problems({}, head))
        # A read_only step that reads the tracker is a read_only step too: it declares both.
        head["brain/alpha/1.0.0.json"] = brain(stages=self.look(), needs=["read-only-tracker-read"])
        self.assertTrue([p for p in problems({}, head) if "uses read-only-steps" in p])
        head["brain/alpha/1.0.0.json"] = brain(stages=self.look(), needs=["read-only-steps", "read-only-tracker-read"])
        self.assertFalse([p for p in problems({}, head) if "read-only" in p])

    def test_no_desktop_release_has_it_so_a_version_with_such_a_step_is_held(self):
        doc = json.loads(brain(stages=self.look(), needs=["read-only-steps", "read-only-tracker-read"]))
        self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {}),
                         {"waiting_for": ["read-only-steps", "read-only-tracker-read"], "requires": {}})
        r = json.loads(reg(desktop="0.1.72", brain=REAL["targets"]["brain"]["engine"], read_only_steps="0.1.71",
                           read_only_tracker_read="0.1.72"))
        self.assertIsNone(ft.held("brain", "brain", "alpha", "1.0.0", doc, r, {}), "the release that brings it runs it")


class TheReadOnlySteps(unittest.TestCase):
    """A Brain stage with read_only true is held to reading by engine 17. No Desktop release has it yet: a version with
    such a stage declares it and stays held."""

    def look(self, value=True):
        return [stage("a"), {**stage("look"), "read_only": value, "allowed_tools": ["read", "grep"]}]

    def test_the_registry_lists_it_with_no_release_yet(self):
        self.assertIsNone(REAL["features"]["read-only-steps"]["desktop"])
        self.assertEqual(REAL["features"]["read-only-steps"]["detect"], {"brain": [["stages.read_only"]], "desktop": []})

    def test_a_read_only_stage_uses_it(self):
        self.assertIn("read-only-steps", ft.used("brain", json.loads(brain(stages=self.look())), REAL))

    def test_a_version_without_a_read_only_stage_does_not_use_it(self):
        self.assertNotIn("read-only-steps", ft.used("brain", json.loads(brain(stages=[stage("a"), stage("b")])), REAL))

    def test_only_a_brain_version_is_looked_at(self):
        doc = json.loads(brain(stages=self.look()))
        for tier in ("desktop", "lite"):
            with self.subTest(tier=tier):
                self.assertNotIn("read-only-steps", ft.used(tier, doc, REAL))

    def test_a_version_with_such_a_stage_must_declare_it(self):
        head = {ft.REGISTRY: REAL_BYTES, "brain/alpha/1.0.0.json": brain(stages=self.look(), needs=[])}
        self.assertTrue([p for p in problems({}, head) if "uses read-only-steps" in p and "does not declare it" in p])
        head["brain/alpha/1.0.0.json"] = brain(stages=self.look(), needs=["read-only-steps"])
        self.assertFalse([p for p in problems({}, head) if "read-only-steps" in p])

    def test_no_desktop_release_has_it_so_a_version_with_such_a_stage_is_held(self):
        doc = json.loads(brain(stages=self.look(), needs=["read-only-steps"]))
        self.assertEqual(ft.held("brain", "brain", "alpha", "1.0.0", doc, REAL, {}),
                         {"waiting_for": ["read-only-steps"], "requires": {}})


if __name__ == "__main__":
    unittest.main()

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


def reg(desktop="0.1.68", brain="2", lite=("4", "0.4.0")):
    """The registry in this repository, with other pins."""
    r = copy.deepcopy(REAL)
    r["targets"] = {"desktop": {"release": desktop}, "brain": {"engine": brain}, "lite": {"engine": lite[0], "gateway": lite[1]}}
    return json.dumps(r).encode()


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
        # The PR that pins a Desktop release with it makes it active.
        flows, _, held = self.build({**tree, ft.REGISTRY: reg(desktop="0.1.69")})
        self.assertEqual((flows["a.b"]["active"], held), ("1.1.0", []))

    def test_without_a_target_nothing_is_held(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), ft.NEEDS: json.dumps({"shared/a.b@1.0.0": ["for-each-target"]}).encode()}
        flows, _, held = dp.build_flows(tree, ("shared",))
        self.assertEqual((flows["a.b"]["active"], held), ("1.0.0", []))

    def test_a_held_version_below_active_is_never_chosen(self):
        tree = {ft.REGISTRY: reg(), "shared/a.b/1.0.0.json": shared(), "shared/a.b/1.1.0.json": shared(v="1.1.0"),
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
        self.assertEqual(sorted(r["features"]), ["for-each-target", "on-fail-route", "plan-approval", "step-outputs", "subflow-call"])
        self.assertEqual(ft.supported(r, "desktop"), set(r["features"]))
        self.assertEqual(ft.supported(r, "brain"), set(r["features"]))  # Brain's steps run on Desktop
        self.assertEqual(ft.supported(r, "lite"), set())
        self.assertEqual(ft.supported(ft.EMPTY, "desktop"), set())

    def test_nothing_active_today_changes(self):
        tree = layout.work_tree(ROOT)
        for target, t in layout.TARGETS.items():
            with self.subTest(target=target):
                flows, objects, held = dp.build_flows(tree, t["sources"], target)
                before, _, _ = dp.build_flows(tree, t["sources"])
                self.assertEqual(held, [])
                self.assertEqual({f: e["active"] for f, e in flows.items()},
                                 {f: max(e["versions"], key=layout.semver) for f, e in before.items()})
                self.assertEqual(flows, before)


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
        # Desktop releases them: the next deploy makes it active, and moves the index forward.
        got = dp.deploy_target("desktop", ("shared", "local"), {**tree, ft.REGISTRY: reg(desktop="0.1.69")},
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
        report = json.loads((self.dir / "r.json").read_text())
        self.assertEqual({r["target"]: len(r["held"]) for r in report["targets"]}, {"desktop": 1, "lite": 0, "brain": 0})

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
        self.assertFinds(base, head, "unknown feature ids ['teleport']")
        self.assertFinds(base, {**base, "brain/alpha/1.0.0.json": brain(needs=["teleport"])}, "unknown feature ids ['teleport']")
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
        self.assertFinds(base, {**new, ft.NEEDS: b'{"brain/alpha@1.0.0": ["plan-approval"]}'}, "a key is <shared|local>")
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
        many = [stage(f"s{i}") for i in range(9)]
        self.assertEqual(found(*many, stage("last", reads=[s["stage_id"] for s in many] + ["nope"])), ["stage 10: reads_stages names more than 8 stages"])
        self.assertEqual(found(stage("a"), stage("ok", "gate", ["a"])), ["stage 2: reads_stages is only allowed on work and review_vote stages"])
        self.assertEqual(found(stage("a"), stage("b", "bookkeeping", ["a"])), ["stage 2: reads_stages is only allowed on work and review_vote stages"])
        self.assertEqual(found(stage("a", reads="b")), ["stage 1: reads_stages is a list of stage ids"])
        for bad in ("", " a", "a/b", "x" * 65, 3):
            self.assertEqual(found(stage("a"), stage("b", reads=[bad])), ["stage 2: reads_stages holds a value that is not a stage id (letters, digits, . _ - :, at most 64)"])
        self.assertEqual(found(stage("a.b_c-d:e"), stage("b", reads=["a.b_c-d:e"])), [])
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

    def test_check_py_runs_it(self):
        head = {ft.REGISTRY: reg(), "brain/alpha/1.0.0.json": brain(needs=["teleport"])}
        self.assertTrue(any("teleport" in p for p in cr.problems({}, head)))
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
            (clone / "schemas/flows/v1/lite-catalog.json").write_text(json.dumps(LITE_CATALOG))
            (clone / "deploy/lite/releases/0.4.0.json").write_text("{}")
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

    def test_pins(self):
        r = json.loads(reg())
        cargo = '[workspace]\nmembers = []\n\n[workspace.package]\nversion = "0.1.68"\nedition = "2021"\n\n[x]\nversion = "9.9.9"\n'
        self.assertEqual(ft.desktop_release(cargo), "0.1.68")
        self.assertEqual(ft.pin_problems("shared", r, {}, cargo), [])
        self.assertEqual(len(ft.pin_problems("local", r, {}, cargo.replace("0.1.68", "0.1.69"))), 1)
        self.assertEqual(ft.pin_problems("brain", r, {"engine": "2"}), [])
        self.assertEqual(len(ft.pin_problems("brain", r, {"engine": "3"})), 1)
        self.assertEqual(ft.pin_problems("lite", r, {"engine": "4", "gateway": "0.4.0"}), [])
        self.assertEqual(len(ft.pin_problems("lite", r, {"engine": "5", "gateway": "0.5.0"})), 1)

    def test_the_desktop_pin_matches_the_released_desktop(self):
        """With a clone of tamma-desktop, as the tests of flow_review use."""
        desktop = os.environ.get("TAMMA_DESKTOP_DIR")
        if not desktop:
            self.skipTest("TAMMA_DESKTOP_DIR is not set")
        released = layout.load_layout()["sources"]["shared"]["tooling"]["released"]
        try:
            cargo = layout.git(Path(desktop), "show", f"{released}:Cargo.toml").decode()
        except SystemExit:
            self.skipTest("the Desktop clone does not have the released commit")
        self.assertEqual(ft.pin_problems("shared", REAL, {}, cargo), [])


if __name__ == "__main__":
    unittest.main()

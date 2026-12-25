import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import brain_scenarios as b  # noqa: E402

# A stand-in for tamma's runner: a flow that works in "build" until it passes or its limit is reached, then asks.
RUNNER = r'''
import json, pathlib, sys, time, uuid
def option(name, default=None): return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
now = int(time.time() * 1000)
def say(**e): print(json.dumps(e))
coded = pathlib.Path(__file__).with_name("coded.json")
coded = set(json.loads(coded.read_text())) if coded.exists() else set()
if sys.argv[1] == "manifest":
    files = sorted(pathlib.Path(option("--flows")).glob("*/*.json"))
    flows = [{"flow_id": f.parent.name, "version": f.stem, "pools": json.loads(f.read_text())["pools"]} for f in files]
    # Like tamma's runner since #817 (Program.cs ManifestText): every flow is a root but the coded children (listed_child
    # here) and a catalog flow whose newest version has customProperties["tamma:subflow"], which are `children`. A coded
    # flow (coded.json here, RootWorkflows and ChildWorkflows there) is never sorted by its file.
    def sub(f): return f.parent.name not in coded and "tamma:subflow" in (json.loads(f.read_text()).get("customProperties") or {})
    newest = {}
    for f in files:
        if f.parent.name not in newest or tuple(map(int, f.stem.split("."))) > tuple(map(int, newest[f.parent.name].stem.split("."))):
            newest[f.parent.name] = f
    others = sorted(n for n, f in newest.items() if n != "alpha" and not json.loads(f.read_text()).get("child") and not sub(f))
    roots = [{"workflow_id": "w", "flow_id": "alpha"}] + [{"workflow_id": n, "flow_id": n} for n in others]
    children = [{"workflow_id": n, "flow_id": n} for n, f in sorted(newest.items()) if json.loads(f.read_text()).get("listed_child") or sub(f)]
    say(flows=flows, roots=roots, children=children)
    sys.exit()
if sys.argv[1] != "dry-run":
    sys.exit(print(f"unknown command '{sys.argv[1]}'", file=sys.stderr) or 2)  # as tamma's runner says it
flow = json.loads(pathlib.Path(option("--definition")).read_text())
# BrainCellFlowRegistry.IsOnlyForFlows: a coded root stays a root, whatever its file says.
if flow.get("child") or ("tamma:subflow" in (flow.get("customProperties") or {})
                         and pathlib.Path(option("--definition")).parent.name not in coded):
    say(type="run.finished", status="not_a_root", detail="only started by another flow")
    sys.exit(2)
steps = json.loads(pathlib.Path(option("--stubs")).read_text())["steps"] if "--stubs" in sys.argv else {}
seen = {}
def answer(stage, by=None):  # like tamma's runner: "<flow>/<stage>" wins over the stage id
    key = f"{by}/{stage}" if by and f"{by}/{stage}" in steps else stage
    entry = steps.get(key, steps.get("*", {"receipt": {}}))
    entry = entry if isinstance(entry, list) else [entry]
    seen[key] = seen.get(key, -1) + 1
    return entry[min(seen[key], len(entry) - 1)]
def hand_out(kind, stage, **more):
    say(type="bridge.directive", root=True, decision={"kind": kind, "body": {"stage_id": stage, "run_id": uuid.uuid4().hex, **more}})
say(type="run.started", protocol_version=option("--protocol", "v3"))
# Like tamma's runner (FlowHost.cs) and bridge since #817: a flow that lists the desktop pool runs there, any other in
# saas, and the flow's own tamma:pools decide whether it may start there.
declared = (flow.get("customProperties") or {}).get("tamma:pools")
if declared is not None and ("desktop" if "desktop" in declared else "saas") not in declared:
    say(type="run.finished", status="bridge_error", detail="422 CELL.UNSUPPORTED_IN_POOL")
    sys.exit(4)
if flow.get("hangs"):
    sys.exit("no end")
if flow.get("stuck"):
    say(type="run.finished", status="max_interactions", detail="200")
    sys.exit(4)
for stage, role, brief in flow.get("steps", []):  # AI turns, each with a brief
    hand_out("execute", stage, role=role, brief=brief, exact_calls=[{"type": flow.get("call", "provider_turn"), "role": role}])
    say(type="client.reply", root=True, kind="receipt", stage_id=stage, receipt={"status": "succeeded", **answer(stage).get("receipt", {})})
given = [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--input"]
for _ in range(flow["limit"]):
    hand_out("stage", "build", text=" ".join([flow["text"], *given]))
    receipt = {"status": "succeeded", "tests_passed": True, **flow.get("receipt", {}), **answer("build").get("receipt", {})}
    say(type="client.reply", root=True, kind="receipt", stage_id="build", receipt=receipt)
    if receipt["status"] == "succeeded":
        break
wait_id, deadline = "wait-" + uuid.uuid4().hex[:11], flow["wait"]["timeoutSeconds"]["expression"]
deadline = deadline["value"] if deadline["type"] == "Literal" else 0
asker = flow.get("asked_by")  # a sub-flow asks, as file-tracker-issues does for split-work
ask = {"stage_id": "approve", "run_id": uuid.uuid4().hex, "options": [{"id": "yes"}, {"id": "no"}], "wait_id": wait_id,
       "expires_at_ms": deadline and now + deadline * 1000 + 70}
say(type="bridge.directive", root=not asker, **({"run_flow_id": asker, "run_flow_version": "1.0.0"} if asker else {}),
    decision={"kind": "await_human", "body": ask})
say(type="bridge.events", response={"events": [{"kind": "run.awaiting_human", "wait_id": wait_id, "at_ms": now}]})
a = answer("approve", asker)
expired = a.get("expired") and deadline
say(type="client.reply", root=True, kind="answer", stage_id="approve", **({"expired": True} if expired else {"choice": a.get("choice", "yes")}))
say(type="bridge.active", response={"runs": [{"run_id": "0123456789abcdef", "started_at_ms": now, "state": "done"}]})
say(type="run.finished", status="finished", detail="expired" if expired else a.get("choice", "yes"))
'''


# tamma's batch command (tamma#801) in front of RUNNER: each line's run in a process of its own, its events in
# <out>/<id>.jsonl, and a line on stdout as each ends.
BATCH = r'''
import json, pathlib, subprocess, sys
single, rest = sys.argv[1], sys.argv[2:]
if not rest or rest[0] != "batch":
    sys.exit(subprocess.run([sys.executable, single, *rest]).returncode)
out = pathlib.Path(rest[rest.index("--out") + 1]); out.mkdir(parents=True)
lines = [json.loads(l) for l in sys.stdin.read().splitlines() if l.strip()]
if any("id" not in l or "args" not in l for l in lines):
    sys.exit(2)
for l in lines:
    r = subprocess.run([sys.executable, single, *l["args"]], capture_output=True)
    (out / f"{l['id']}.jsonl").write_bytes(r.stdout)
    print(json.dumps({"id": l["id"], "exit": r.returncode, "stderr": r.stderr.decode()[-2000:]}), flush=True)
'''


def flow(**changes) -> dict:
    wait = {"type": "Tamma.BrainCell.WaitForHumanResponseActivity",
            "timeoutSeconds": {"expression": {"type": "Variable", "value": {}}}}
    return {"pools": ["desktop"], "limit": 2, "text": "Build it.", "wait": wait, **changes}


def deadline(seconds: int) -> dict:
    return {**flow()["wait"], "timeoutSeconds": {"expression": {"type": "Literal", "value": seconds}}}


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.tmp = tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.expected, self.actual, self.definitions = (Path(tmp.name) / x for x in ("expected", "actual", "definitions"))
        (Path(tmp.name) / "runner.py").write_text(RUNNER, encoding="utf-8")
        self.runner = [sys.executable, str(Path(tmp.name) / "runner.py")]
        self.put(flow())

    def put(self, doc: dict, id="alpha", version="1.0.0"):
        f = self.definitions / id / f"{version}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc), encoding="utf-8")

    def check(self, record=False, only=None, memo=None, coded=frozenset()) -> str:
        wrong, different, _ = b.check(self.runner, self.definitions, self.expected, self.actual, record, only, memo=memo,
                                      coded=coded)
        return "\n".join(wrong + different)

    def notes(self, readings=None) -> list[str]:
        wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, None, readings)
        self.assertEqual(wrong, [])
        return notes

    def test_a_runner_without_a_manifest_is_wrong(self):
        self.runner = [sys.executable, "-c", "import sys; sys.exit(3)"]
        self.assertIn("manifest: exit 3", self.check())

    def test_a_step_that_needs_an_output_desktop_would_not_pass_is_a_note(self):
        steps = [["scan", "pentester", "Scan the code."], ["file", "orchestrator", "File the findings."]]
        self.put(flow(steps=steps))
        missed = "alpha@1.0.0: step file (orchestrator) reads the output of {}; a real Desktop passes it nothing"
        self.assertEqual(self.notes(), ["alpha@1.0.0: no reading in review/step-reads.json; its steps are judged by "
                                        "their briefs' wording", missed.format("an earlier step")])
        recorded = self.expected.joinpath("alpha/1.0.0.json").read_bytes()
        self.assertEqual(self.notes({"brain/alpha/1.0.0": {"file": ["scan"]}}), [missed.format("scan")])
        self.assertEqual(self.notes({"brain/alpha/1.0.0": {}}), [])
        self.assertEqual(self.expected.joinpath("alpha/1.0.0.json").read_bytes(), recorded, "notes are no results")
        # The plan reaches a reviewer on a real Desktop, so a dry run that passes it hides nothing.
        self.put(flow(steps=[["plan", "planner", "Plan it."], ["review", "reviewer", "Review it against the plan."]]))
        self.assertEqual(self.notes({"brain/alpha/1.0.0": {"review": ["plan"]}}), [])

    def test_the_stand_in_refuses_a_call_type_the_released_gateway_or_desktop_does_not_know(self):
        self.put(flow(steps=[["file", "orchestrator", "File it."]], call="tracker_action"))
        refusal = "alpha@1.0.0: step file sends tracker_action, which the released gateway or Desktop doesn't know"
        known = {"provider_turn", "verify_gate", "git_action", "mcp_tool"}
        wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known)
        self.assertEqual(wrong, [refusal])
        wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                                  held={"alpha"})
        self.assertEqual((wrong, notes[-1:]), ([], [refusal + " (disabled)"]))  # nobody can start it
        wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                                  excused={"alpha": {"tracker_action"}})
        self.assertEqual((wrong, notes[-1:]), ([], [refusal + " (excepted: being fixed)"]))
        wrong, _, _ = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                              excused={"alpha": {"file_issue"}})
        self.assertEqual(wrong, [refusal])
        # A version the pins keep inactive: a note that names what it waits for, and only for that version.
        waits = {"alpha@1.0.0": ["file-issue", "engine >=12"]}
        wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                                  waiting=waits)
        self.assertEqual((wrong, notes[-1:]), ([], [refusal + " (held: waits for file-issue, engine >=12)"]))
        wrong, _, _ = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                              waiting={"alpha@0.9.0": ["file-issue"]})
        self.assertEqual(wrong, [refusal], "another version's hold is not this one's")
        wrong, _, _ = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known,
                              waiting={"alpha@1.0.0": []})
        self.assertEqual(wrong, [refusal], "a version that waits for nothing is active")
        self.put(flow(steps=[["file", "orchestrator", "File it."]]))
        self.assertEqual(b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={}, calls=known)[0], [])

    def test_a_pin_move_that_makes_a_held_version_active_turns_its_unknown_call_into_an_error(self):
        import check as cr
        self.put(flow(steps=[["file", "orchestrator", "File it."]], call="tracker_action"))
        refusal = "alpha@1.0.0: step file sends tracker_action, which the released gateway or Desktop doesn't know"
        known = {"provider_turn", "verify_gate", "git_action", "mcp_tool"}
        registry = json.loads((Path(__file__).resolve().parent.parent / "engine-features.json").read_text("utf-8"))
        registry["features"]["step-outputs"]["desktop"] = "0.1.69"
        version = json.dumps({"definitionId": "alpha", "requires": {"engine": ">=1"},
                              "customProperties": {"tamma:flowVersion": "1.0.0", "tamma:needsEngine": ["step-outputs"]}})

        def run_with_desktop(release: str) -> tuple[list[str], list[str]]:
            registry["targets"]["desktop"].update(release=release, floor=release)
            tree = {"engine-features.json": json.dumps(registry).encode(), "brain/alpha/1.0.0.json": version.encode()}
            wrong, _, notes = b.check(self.runner, self.definitions, self.expected, self.actual, True, readings={},
                                      calls=known, excused=b.EXCUSED, waiting=cr.held_brain(tree))
            return wrong, [n for n in notes if " sends " in n]  # not the step-reading notes
        self.assertEqual(run_with_desktop("0.1.68"), ([], [refusal + " (held: waits for step-outputs)"]))
        self.assertEqual(run_with_desktop("0.1.69"), ([refusal], []), "the Desktop that has step-outputs starts it")

    def test_the_known_call_types_come_from_the_published_protocol_files_at_the_released_commits(self):
        protocol_rs = """pub enum ExactCall { ProviderTurn {}, FileIssue(FileIssueCall) }
impl ExactCall {
    pub const fn kind(&self) -> &'static str {
        match self {
            ExactCall::ProviderTurn { .. } => "provider_turn",
            ExactCall::VerifyGate { .. } => "verify_gate",
            ExactCall::GitAction { .. } => "git_action",
            ExactCall::McpTool { .. } => "mcp_tool",
            ExactCall::FileIssue(_) => "file_issue",
        }
    }
}
"""
        catalog = json.dumps({"actions": [{"id": "provider_turn"}, {"id": "verify_gate"}, {"id": "git_action"}, {"id": "mcp_tool"}]})
        self.assertEqual(b.desktop_call_types(protocol_rs), {"provider_turn", "verify_gate", "git_action", "mcp_tool", "file_issue"})
        layout = json.loads((Path(__file__).resolve().parent.parent / "flows.json").read_text(encoding="utf-8"))
        asked = []

        def read(repository, commit, path):
            asked.append((repository, commit, path))
            return protocol_rs if path.endswith(".rs") else catalog
        # Full passes the gateway too: file_issue counts only once both list it.
        self.assertEqual(b.known_calls(layout, read), {"provider_turn", "verify_gate", "git_action", "mcp_tool"})
        self.assertEqual(sorted(asked), sorted([
            ("Tam-ma/tamma-desktop", layout["sources"]["shared"]["tooling"]["released"], "crates/tamma-brain-client/src/protocol.rs"),
            ("Tam-ma/tamma-brain", layout["sources"]["lite"]["tooling"]["released"], "schemas/flows/v1/lite-catalog.json")]))
        with self.assertRaises(ValueError):  # a file that moved lists nothing: the check never quietly passes
            b.known_calls(layout, lambda *a: "{}" if a[2].endswith(".json") else protocol_rs)

    def test_recorded_results_match_the_next_run(self):
        self.assertIn("does not exist", self.check())
        found = {f.name: f.read_bytes() for f in self.actual.rglob("*.json")}
        self.assertEqual(self.check(record=True), "")
        self.assertEqual({f.name: f.read_bytes() for f in self.expected.rglob("*.json")}, found)
        self.assertEqual(self.check(), "")

    def test_runs(self):
        self.check(record=True)
        runs = json.loads((self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))["runs"]
        ends = {name: lines[-1] for name, lines in runs.items()}
        for p in ("v1", "v2", "v3"):
            self.assertEqual(runs[f"{p}, pass"][0], f"started as {p}")
            self.assertLessEqual({f"{p}, {x}" for x in b.PROFILES}, runs.keys())
        self.assertEqual(ends["v3, pass, approve answered no"], "finished: no")
        self.assertEqual(sum("build #" in str(x) for x in runs["v3, build fails"]), 2)
        self.assertIn("v3, build fails, approve answered no", runs)  # every run's own question, not only the first
        self.assertNotIn("v3, pass, approve expired", runs)  # the flow's question has no deadline, so it never expires
        self.assertIn({"bridge.active": {"runs": [{"state": "done"}]}}, runs["v3, pass"])

    def test_only_a_question_with_a_deadline_expires(self):
        self.put(flow(wait=deadline(7200)))
        self.check(record=True)
        runs = json.loads((self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))["runs"]
        self.assertEqual(runs["v3, pass, approve expired"][-1], "finished: expired")
        self.assertIn("v3, build fails, approve expired", runs)

    def test_every_kind_of_change_is_found(self):
        self.check(record=True)
        for change, shows in (({"text": "Build it!"}, "Build it!"), ({"limit": 3}, '+   "  -> build failed #1"'), ({"pools": ["saas"]}, "saas"),
                              ({"text": "See " + "ab" * 20}, "ab" * 20), ({"receipt": {"lint_passed": True}}, "lint_passed"),
                              ({"wait": deadline(7200)}, "after 7200 s")):
            with self.subTest(change):
                self.put(flow(**change))
                self.assertIn(shows, self.check())

    def test_every_published_version_runs(self):
        self.put(flow(text="New."), version="1.1.0")
        self.check(record=True)
        self.put(flow(text="Old changed."))
        self.assertIn("1.0.0.json (expected)", self.check())

    def test_the_versions_run_apart_do_what_all_of_them_do(self):
        self.put(flow(text="New."), version="1.1.0")
        self.check()
        whole = {f.relative_to(self.actual): f.read_bytes() for f in self.actual.rglob("*.json")}
        together = {}
        for only in ([], ["alpha@1.0.0"], ["alpha@1.1.0"]):
            self.assertIn("does not exist", self.check(only=only))  # pools.json, at least
            together |= {f.relative_to(self.actual): f.read_bytes() for f in self.actual.rglob("*.json")}
        self.assertEqual(together, whole)
        self.assertEqual(self.check(only=["alpha@1.0.0", "alpha@1.1.0"]), self.check())
        self.check(record=True)
        (self.expected / "alpha/0.9.0.json").write_text("{}", encoding="utf-8")
        self.assertIn("belongs to no flow version", self.check(only=[]))  # checked whatever runs
        self.assertIn("belongs to no flow version", self.check(only=["alpha@1.0.0"]))
        (self.expected / "alpha/0.9.0.json").unlink()
        self.assertEqual(self.check(only=["alpha@1.0.0"]), "")

    def test_a_part_that_is_not_the_whole_leaves_the_whole_tier_files_to_another(self):
        self.put(flow(text="New."), version="1.1.0")
        self.check(record=True)
        (self.expected / "alpha/0.9.0.json").write_text("{}", encoding="utf-8")
        (self.expected / "pools.json").write_text("{}", encoding="utf-8")
        whole = b.check(self.runner, self.definitions, self.expected, self.actual, False, ["alpha@1.0.0"])
        part = b.check(self.runner, self.definitions, self.expected, self.actual, False, ["alpha@1.1.0"], whole=False)
        self.assertTrue(any("belongs to no flow version" in w for w in whole[0]))
        self.assertTrue(any("pools.json" in d for d in whole[1]))
        self.assertEqual(part[:2], ([], []))
        self.assertFalse((self.actual / "pools.json").exists())

    def test_the_order_of_the_scenarios_is_part_of_the_run_cache_key(self):
        # The runs follow these in order, and so do the names and numbers of their results.
        key = b.memo_key("e", self.definitions, "alpha", "1.0.0", {})
        for name in ("PROFILES", "PROTOCOLS", "SUB_FLOWS"):
            with self.subTest(name), unittest.mock.patch.object(b, name, dict(reversed(getattr(b, name).items()))):
                self.assertNotEqual(b.memo_key("e", self.definitions, "alpha", "1.0.0", {}), key)
        self.assertEqual(b.memo_key("e", self.definitions, "alpha", "1.0.0", {}), key)

    def test_a_version_that_runs_nothing_says_why(self):
        self.put(flow(child=True, listed_child=True), id="kid")
        self.check(record=True)
        self.assertEqual(self.check(only=["kid@1.0.0"]), "")  # the runner says only other flows start it
        self.assertIn("does not list it", self.check(only=["kid@2.0.0"]))

    def test_a_version_runs_something_unless_the_runner_says_why_not(self):
        self.put(flow(child=True), id="other")  # neither a root nor a child the runner lists
        self.assertIn("runs nothing, and the runner does not say", self.check(only=["other@1.0.0"]))

    def batch_runner(self) -> list[str]:
        (Path(self.tmp.name) / "batch.py").write_text(BATCH, encoding="utf-8")
        return [sys.executable, str(Path(self.tmp.name) / "batch.py"), self.runner[1]]

    def test_a_runner_with_the_batch_command_runs_the_same(self):
        self.put(flow(text="New."), version="1.1.0")
        self.put(flow(stuck=True), id="other")
        self.check()
        one_by_one = {f.relative_to(self.actual): f.read_bytes() for f in self.actual.rglob("*.json")}
        wrong_one_by_one = self.check()
        single, self.runner = self.runner, self.batch_runner()
        self.assertTrue(b.batches(self.runner))
        self.assertFalse(b.batches(single))  # no batch command: one process a run, as before
        self.assertEqual(self.check(), wrong_one_by_one)  # the stuck run is wrong either way
        self.assertIn("exit 4, max_interactions", self.check())
        self.assertEqual({f.relative_to(self.actual): f.read_bytes() for f in self.actual.rglob("*.json")}, one_by_one)

    def test_a_batch_that_says_nothing_of_a_run_is_wrong(self):
        self.runner = self.batch_runner()
        # A batch that ends without a line for its runs.
        silent = Path(self.tmp.name) / "silent.py"
        silent.write_text("import pathlib, sys\nif sys.argv[2:3] == ['batch']:\n"
                          "    pathlib.Path(sys.argv[sys.argv.index('--out') + 1]).mkdir(); sys.stdin.read(); sys.exit(0)\n"
                          f"exec(open({str(Path(self.tmp.name) / 'batch.py')!r}, encoding='utf-8').read())\n", encoding="utf-8")
        self.runner = [sys.executable, str(silent), self.runner[2]]
        self.assertIn("the batch says nothing of this run", self.check())
        refusing = Path(self.tmp.name) / "refusing.py"
        refusing.write_text("import pathlib, sys\nif sys.argv[2:3] == ['batch'] and sys.stdin.read():\n    sys.exit(2)\n"
                            "if sys.argv[2:3] == ['batch']: pathlib.Path(sys.argv[sys.argv.index('--out') + 1]).mkdir(); sys.exit(0)\n"
                            f"exec(open({str(Path(self.tmp.name) / 'batch.py')!r}, encoding='utf-8').read())\n", encoding="utf-8")
        self.runner = [sys.executable, str(refusing), self.runner[2]]
        self.assertIn("batch: exit 2", self.check())

    def fake_batch(self, body: str) -> None:
        """A runner whose batch command does `body` (Python, with the batch's lines in `lines` and `out`)."""
        f = Path(self.tmp.name) / "fake_batch.py"
        f.write_text("import json, pathlib, sys\nif sys.argv[2:3] == ['batch']:\n"
                     "    out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1]); out.mkdir()\n"
                     "    lines = [json.loads(l) for l in sys.stdin.read().splitlines() if l.strip()]\n"
                     + "".join(f"    {x}\n" for x in body.splitlines()) + "    sys.exit(0)\n"
                     f"exec(open({str(Path(self.tmp.name) / 'batch.py')!r}, encoding='utf-8').read())\n", encoding="utf-8")
        (Path(self.tmp.name) / "batch.py").write_text(BATCH, encoding="utf-8")
        self.runner = [sys.executable, str(f), self.runner[1] if len(self.runner) == 2 else self.runner[2]]

    def test_a_batch_that_ends_a_run_twice_or_a_run_it_was_not_given_is_wrong(self):
        self.fake_batch("for l in lines: print(json.dumps({'id': l['id'], 'exit': 1}))\n"
                        "for l in lines: (out / (l['id'] + '.jsonl')).write_text(''); print(json.dumps({'id': l['id'], 'exit': 0}))")
        self.assertIn("has one already", self.check())
        self.fake_batch("print(json.dumps({'id': 'r999', 'exit': 0}))")
        self.assertIn("not one run of this batch", self.check())

    def test_a_runner_whose_batch_command_breaks_is_wrong_not_run_another_way(self):
        crash = Path(self.tmp.name) / "crash.py"
        crash.write_text("import sys\nif sys.argv[1] == 'batch': sys.exit(134)\n"
                         f"exec(open({self.runner[1]!r}, encoding='utf-8').read())\n", encoding="utf-8")
        self.runner = [sys.executable, str(crash)]
        self.assertIn("the runner's batch command: exit 134", self.check())

    def test_messages_never_carry_a_secret(self):
        with unittest.mock.patch.dict(os.environ, {"SOME_API_TOKEN": "s3cr3t-value-123"}):
            self.assertEqual(b.redact("failed with s3cr3t-value-123"), "failed with <SOME_API_TOKEN>")

    def test_a_long_error_is_redacted_before_it_is_cut(self):
        tail = Path(self.tmp.name) / "tail.py"
        tail.write_text("import sys\nif sys.argv[1] == 'batch':\n"
                        "    sys.stderr.write('x' * 990 + 's3cr3t-value-123' + 'y' * 5); sys.exit(134)\n"
                        f"exec(open({self.runner[1]!r}, encoding='utf-8').read())\n", encoding="utf-8")
        self.runner = [sys.executable, str(tail)]
        with unittest.mock.patch.dict(os.environ, {"SOME_API_TOKEN": "s3cr3t-value-123"}):
            text = str(self.check())
        self.assertNotIn("s3cr3t", text)
        self.assertNotIn("value-123", text)

    def test_kept_runs_depend_on_every_flow_a_run_may_reach(self):
        defs = Path(self.tmp.name) / "deep" / "definitions"
        def put(id, v, calls=()):
            f = defs / id / f"{v}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"definitionId": id, "requires": {"flows": {c: "^1.0.0" for c in calls}}}), encoding="utf-8")
        put("top", "1.0.0", ["cycle"]); put("cycle", "1.0.0", ["alpha"]); put("alpha", "1.0.0"); put("other", "1.0.0")
        key = lambda: b.memo_key("e", defs, "top", "1.0.0", {})
        first = key()
        put("other", "1.1.0")
        self.assertEqual(key(), first)  # a flow it never reaches
        put("alpha", "1.1.0")  # two calls down
        self.assertNotEqual(key(), first)

    def test_a_check_of_every_version_finds_one_that_runs_nothing(self):
        self.put(flow(child=True), id="other")  # neither a root nor a child the runner lists
        self.assertIn("other@1.0.0: runs nothing, and the runner does not say", self.check())

    def test_an_engine_is_its_built_files(self):
        runner = Path(self.tmp.name) / "built"
        runner.mkdir()
        (runner / "Tamma.FlowRunner.dll").write_bytes(b"one")
        first = b.engine_id(runner)
        (runner / "Tamma.ElsaServer.staticwebassets.runtime.json").write_text('{"where": "/tmp/x"}', encoding="utf-8")  # names the folder
        self.assertEqual(b.engine_id(runner), first)
        (runner / "Tamma.FlowRunner.dll").write_bytes(b"two")
        self.assertNotEqual(b.engine_id(runner), first)

    def test_kept_runs_are_used_only_for_the_same_inputs(self):
        memo = (Path(self.tmp.name) / "memo", "engine-1")
        self.check(record=True, memo=memo)
        self.assertEqual(len(list(memo[0].glob("*.json"))), 1)
        real = self.runner
        # From here a run fails; the manifest still works.
        no_runs = Path(self.tmp.name) / "no_runs.py"
        no_runs.write_text("import runpy, sys\nif 'dry-run' in sys.argv: sys.exit(3)\n"
                           f"sys.argv = [{real[1]!r}, *sys.argv[1:]]\nrunpy.run_path({real[1]!r}, run_name='__main__')\n", encoding="utf-8")
        self.runner = [sys.executable, str(no_runs)]
        self.assertEqual(self.check(memo=memo), "")
        self.assertIn("exit 3", self.check(memo=(memo[0], "engine-2")))  # another engine
        self.assertIn("exit 3", self.check())  # none kept
        self.put(flow(text="Changed."))
        self.assertIn("exit 3", self.check(memo=memo))  # another flow file
        self.runner = real
        self.assertIn("Changed.", self.check(memo=memo))

    def test_every_root_the_manifest_lists_runs(self):
        self.put(flow(text="Catalog."), id="catalog")
        self.put(flow(child=True, listed_child=True), id="kid")
        self.check(record=True)
        self.assertEqual(sorted(f.parent.name for f in self.expected.glob("*/1.0.0.json")), ["alpha", "catalog"])
        self.assertIn("Catalog.", (self.expected / "catalog/1.0.0.json").read_text(encoding="utf-8"))
        self.assertEqual(self.check(only=["catalog@1.0.0"]), "")
        self.assertEqual(self.check(only=[]), "")  # its recorded file belongs to a version

    def test_different_results_are_told_from_what_is_wrong(self):
        self.put(flow(text="Other."), version="1.1.0")
        self.put(flow(stuck=True))
        wrong, different, _ = b.check(self.runner, self.definitions, self.expected, self.actual, False)
        self.assertEqual((len(wrong), len(different)), (1, 2))  # the stuck run; the new version and pools.json

    def test_a_flow_the_bridge_starts_has_to_be_here(self):
        self.put(flow(), id="beta")
        (self.definitions / "alpha/1.0.0.json").unlink()
        self.assertIn("the bridge starts w", self.check(record=True))

    def test_a_pool_refusal_always_breaks_the_run(self):
        """Since tamma#817 a flow's own tamma:pools decide where it may start, so a refusal is the flow's own mistake:
        nothing in the check excuses it, and no list of tamma's is read."""
        self.put(flow(customProperties={"tamma:pools": []}))
        self.assertIn("exit 4, bridge_error (422 CELL.UNSUPPORTED_IN_POOL)", self.check(record=True))
        self.assertFalse((self.expected / "alpha/1.0.0.json").exists())
        self.put(flow(customProperties={"tamma:pools": ["desktop", "saas"]}))
        self.assertEqual(self.check(record=True), "")
        self.assertNotIn("refusal", (self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))
        for gone in ("POOL_LIST", "POOL_REFUSAL", "pool_list", "expected_pool_refusal"):
            self.assertFalse(hasattr(b, gone), gone)
        self.assertEqual(list(__import__("inspect").signature(b.memo_key).parameters), ["engine", "definitions", "flow", "version", "cases"])

    def test_a_sub_flow_is_one_of_the_children_and_runs_only_in_the_flows_that_start_it(self):
        """tamma#817: a flow with tamma:subflow is listed under `children`, and a dry run of it alone ends as not_a_root."""
        self.put(flow(customProperties={"tamma:subflow": {"inputs": [], "outputs": []}}), id="part")
        self.assertEqual(self.check(record=True), "")
        self.assertFalse((self.expected / "part").exists(), "it has no results of its own")
        self.assertEqual(self.check(only=["part@1.0.0"]), "")  # the runner says only other flows start it
        self.assertIn("part", json.loads((self.expected / "pools.json").read_text(encoding="utf-8")))
        (self.expected / "part").mkdir()
        (self.expected / "part/1.0.0.json").write_text("{}", encoding="utf-8")
        self.assertIn("part/1.0.0.json belongs to no flow version", self.check())

    def test_a_flow_with_root_and_sub_flow_versions_runs_each_version_by_its_own_file(self):
        """tamma lists a flow by its newest version, and runs each version by its own file."""
        sub = {"customProperties": {"tamma:subflow": {"inputs": [], "outputs": []}}}
        self.put(flow(**sub), id="part")
        self.put(flow(), id="part", version="1.1.0")  # a root now
        self.assertEqual(self.check(record=True), "")
        self.assertEqual(sorted(f.name for f in (self.expected / "part").glob("*.json")), ["1.1.0.json"])
        self.assertEqual(self.check(only=["part@1.0.0", "part@1.1.0"]), "")
        self.put(flow(), id="turn")
        self.put(flow(**sub), id="turn", version="1.1.0")  # a sub-flow now: its older root still runs
        self.assertEqual(self.check(record=True), "")
        self.assertEqual(sorted(f.name for f in (self.expected / "turn").glob("*.json")), ["1.0.0.json"])

    def test_a_coded_root_runs_every_version_alone_whatever_its_file_says(self):
        """tamma (BrainCellFlowRegistry.IsOnlyForFlows): a coded root stays a root, whatever its file says; only a
        catalog flow's tamma:subflow, or a coded child, makes a version one that only other flows start."""
        coded = {"coder", "helper"}
        (Path(self.tmp.name) / "coded.json").write_text(json.dumps(sorted(coded)), encoding="utf-8")
        sub = {"customProperties": {"tamma:subflow": {"inputs": [], "outputs": []}}}
        self.put(flow(**sub), id="coder")
        self.put(flow(text="Newer.", **sub), id="coder", version="1.1.0")
        self.put(flow(child=True, listed_child=True), id="helper")
        self.put(flow(**sub), id="part")  # a catalog flow: it still runs only in the flows that start it
        self.assertEqual(self.check(record=True, coded=coded), "")
        self.assertEqual(sorted(f.name for f in (self.expected / "coder").glob("*.json")), ["1.0.0.json", "1.1.0.json"])
        self.assertIn("Newer.", (self.expected / "coder/1.1.0.json").read_text(encoding="utf-8"))
        self.assertFalse((self.expected / "helper").exists(), "a coded child runs only in the flows that start it")
        self.assertFalse((self.expected / "part").exists())
        self.assertEqual(self.check(only=["coder@1.1.0", "helper@1.0.0", "part@1.0.0"], coded=coded), "")
        self.assertEqual(self.check(coded=coded), "")

    def test_a_coded_flow_that_is_both_a_root_and_a_child_runs_alone(self):
        """tamma lists desktop-coding in RootWorkflows and in ChildWorkflows; IsCodedChildOnly leaves out a root."""
        (Path(self.tmp.name) / "coded.json").write_text(json.dumps(["both"]), encoding="utf-8")
        self.put(flow(listed_child=True), id="both")
        self.put(flow(text="Newer.", listed_child=True, customProperties={"tamma:subflow": {"inputs": [], "outputs": []}}),
                 id="both", version="1.1.0")
        self.assertEqual(self.check(record=True, coded={"both"}), "")
        self.assertEqual(sorted(f.name for f in (self.expected / "both").glob("*.json")), ["1.0.0.json", "1.1.0.json"])
        self.assertEqual(self.check(coded={"both"}), "")

    def test_a_run_without_an_end_is_never_recorded(self):
        self.put(flow(hangs=True))
        self.assertIn("no end", self.check(record=True))
        self.assertFalse((self.expected / "alpha/1.0.0.json").exists())

    def test_a_run_that_stops_early_is_never_recorded(self):
        self.put(flow(stuck=True))
        self.assertIn("exit 4, max_interactions", self.check(record=True))

    def test_results_of_an_earlier_check_go_away(self):
        self.check(record=True)
        self.put(flow(text="Other."))
        self.check()
        self.assertTrue(self.actual.exists())
        self.put(flow())
        self.assertEqual(self.check(), "")
        self.assertFalse(self.actual.exists())

    def test_a_version_with_cases_of_its_own_runs_those_instead(self):
        self.put(flow(text="New."), version="1.1.0")
        (self.expected / "alpha/cases").mkdir(parents=True)
        (self.expected / "alpha/cases.json").write_text(json.dumps({"build is stuck": {"build": {"receipt": {"status": "blocked"}}}}), encoding="utf-8")
        (self.expected / "alpha/cases/1.1.0.json").write_text(json.dumps({"build is late": {"build": [{"receipt": {"status": "failed"}}, {}]}}), encoding="utf-8")
        self.check(record=True)
        old = json.loads((self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))["runs"]
        new = json.loads((self.expected / "alpha/1.1.0.json").read_text(encoding="utf-8"))["runs"]
        self.assertIn("v3, build is stuck", old)
        self.assertNotIn("v3, build is late", old)
        self.assertIn("v3, build is late", new)
        self.assertNotIn("v3, build is stuck", new)
        self.assertEqual(self.check(), "")
        self.assertEqual(self.check(only=["alpha@1.0.0"]), "", "the cases of a version belong to it, also when it does not run")
        (self.expected / "alpha/cases/0.9.0.json").write_text("{}", encoding="utf-8")
        self.assertIn("alpha/cases/0.9.0.json belongs to no flow version", self.check(only=["alpha@1.0.0"]))

    def test_a_case_can_start_with_inputs(self):
        (self.expected / "alpha").mkdir(parents=True)
        (self.expected / "alpha/cases.json").write_text(json.dumps({"push only": {"$inputs": {"trigger": "agent-push"},
                                                                                  "build": {"receipt": {"status": "blocked"}}}}), encoding="utf-8")
        self.assertEqual(self.check(record=True), "")
        got = json.loads((self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))

        def built(run: str) -> list[str]:
            """The text of each build step the runner handed out in `run`: what it was started with shows in it."""
            return [got["directives"][line]["body"]["text"] for line in got["runs"][run] if str(line).startswith("build #")]
        for run in ("v1, push only", "v3, push only", "v3, push only, approve answered no"):  # a follow-up starts the same way
            with self.subTest(run=run):
                self.assertEqual(built(run), ["Build it. trigger=agent-push"] * 2)
                self.assertIn("  -> build blocked #2", got["runs"][run])
        self.assertEqual(built("v3, pass"), ["Build it."], "a run without the case gets no inputs")

    def test_messages_name_files_from_expected_without_any_absolute_path(self):
        out = self.check()
        self.assertIn("alpha/1.0.0.json does not exist; record it", out.splitlines())
        self.check(record=True)
        self.put(flow(text="Other."))
        out = self.check()
        self.assertIn("--- alpha/1.0.0.json (expected)", out.splitlines())
        self.assertNotIn(str(self.expected), out)

    def test_cases_that_are_not_json_are_wrong_without_their_text(self):
        (self.expected / "alpha/cases").mkdir(parents=True)
        (self.expected / "alpha/cases/1.0.0.json").write_text('{"SECRET-MARKER": ', encoding="utf-8")
        out = self.check()
        self.assertIn("alpha@1.0.0: its cases are not JSON", out)
        self.assertNotIn("SECRET-MARKER", out)

    def test_a_case_can_say_what_the_client_can_do(self):
        step = {"green": {"receipt": {}}}
        self.assertEqual(b.started({"$capabilities": ["one", "two"], "$inputs": {"a": "b"}, **step}),
                         (["--input", "a=b", "--capability", "one", "--capability", "two"], step))
        self.assertEqual(b.started(step), ([], step))
        before = b.run_code()
        with unittest.mock.patch.object(b, "CAPABILITIES", "$can"):
            self.assertNotEqual(b.run_code(), before)

    def test_how_inputs_become_runner_options_is_part_of_the_run_cache_key(self):
        before = b.run_code()

        def started(case):  # another way to turn a case's inputs into options
            return [], case
        with unittest.mock.patch.object(b, "started", started):
            self.assertNotEqual(b.run_code(), before)
        with unittest.mock.patch.object(b, "INPUTS", "$start"):
            self.assertNotEqual(b.run_code(), before)
        self.assertEqual(b.run_code(), before)

    def test_results_of_no_version(self):
        self.check(record=True)
        (self.expected / "alpha/0.9.0.json").write_text("{}", encoding="utf-8")
        out = self.check()
        # Named from expected/, with forward slashes on every OS: the logs are public, so no absolute or temporary path.
        self.assertIn("alpha/0.9.0.json belongs to no flow version", out.splitlines())
        self.assertNotIn(str(self.expected), out)

    def test_an_answer_goes_to_the_question_that_offers_it(self):
        steps = b.with_answer({"*": b.FAILED}, "ask", 1, {"choice": "later"})
        self.assertNotIn("choice", steps["ask"][0])
        self.assertEqual(steps["ask"][1], {**b.FAILED, "choice": "later"})
        self.assertEqual(steps["ask"][2], b.FAILED)

    def test_an_answer_takes_the_place_of_the_one_a_case_gave(self):
        steps = {"ask": [{**b.FAILED, "choice": "again"}, {"receipt": {}}]}
        self.assertEqual(b.with_answer(steps, "ask", 0, {"expired": True})["ask"][0], {**b.FAILED, "expired": True})
        self.assertEqual(b.with_answer(steps, "ask", 0, {"choice": "stop"})["ask"][0], {**b.FAILED, "choice": "stop"})
        self.assertEqual(steps["ask"][0]["choice"], "again", "the case itself is left as it was")

    def test_an_answer_to_a_sub_flow_goes_where_the_runner_reads_it(self):
        # tamma's runner: "<flow>/<stage>" wins over the stage id, so an answer under the stage id alone is never read.
        steps = {"kid/ask": {"receipt": {"result": "some_missing"}}, "ask": b.FAILED}
        got = b.with_answer(steps, "ask", 3, {"choice": "file_missing"}, "kid", 0)
        self.assertEqual(got["kid/ask"][0], {"receipt": {"result": "some_missing"}, "choice": "file_missing"})
        self.assertEqual(got["ask"], b.FAILED, "the stage id's own entry is for the other flows")
        self.assertEqual(b.with_answer({"ask": b.FAILED}, "ask", 1, {"choice": "no"})["ask"][1], {**b.FAILED, "choice": "no"})
        # The stage id's entry counts only the questions it answers: kid's goes to kid/ask, so the root's is its first.
        events = [{"type": "bridge.directive", "run_flow_id": by, "decision": {"kind": "await_human", "body": {"stage_id": "ask",
                   "options": [{"id": "yes"}, {"id": "no"}]}}} for by in ("kid", None)]
        runs = {name: steps for name, _, steps, _ in b.follow_ups("v3, x", [], {"kid/ask": {"receipt": {}}}, events)}
        self.assertEqual(runs["v3, x, ask (time 2) answered no"]["ask"][0]["choice"], "no")

    def test_a_sub_flow_question_is_answered_as_its_run_is_named(self):
        self.put(flow(asked_by="kid"))
        (self.expected / "alpha/cases").mkdir(parents=True)
        (self.expected / "alpha/cases/1.0.0.json").write_text(json.dumps({"kid is told": {"kid/approve": {"receipt": {}}}}), encoding="utf-8")
        self.assertEqual(self.check(record=True), "")
        runs = json.loads((self.expected / "alpha/1.0.0.json").read_text(encoding="utf-8"))["runs"]
        self.assertEqual(runs["v3, kid is told, approve answered no"][-1], "finished: no")
        self.assertEqual(runs["v3, pass, approve answered no"][-1], "finished: no")

    def test_a_run_whose_answer_was_not_read_is_wrong(self):
        self.put(flow(asked_by="kid"))
        (self.expected / "alpha/cases").mkdir(parents=True)
        (self.expected / "alpha/cases/1.0.0.json").write_text(json.dumps({"kid is told": {"kid/approve": {"receipt": {}}}}), encoding="utf-8")

        def lost(steps, stage, n, answer, flow=None, m=None):  # the recorder before: always under the stage id
            return {**steps, stage: [{"receipt": {}}] * n + [answer]}
        with unittest.mock.patch.object(b, "with_answer", lost):
            out = self.check(record=True)
        self.assertIn("v3, kid is told, approve answered no: approve is answered under its stage id, which the runner "
                      "does not read where it was asked (kid/approve is named)", out)
        self.assertFalse((self.expected / "alpha/1.0.0.json").exists(), "a wrong run is never recorded")

    def test_a_follow_up_is_held_to_the_answer_its_name_gives(self):
        events = [{"type": "bridge.directive", "run_flow_id": "kid", "decision": {"kind": "await_human", "body": {"stage_id": "ask"}}},
                  {"type": "client.reply", "kind": "answer", "choice": "leave"}]
        self.assertIsNone(b.not_as_named(events, "ask", 0, "leave"))
        self.assertEqual(b.not_as_named(events, "ask", 0, "file_missing"),
                         "kid/ask (question 1) was to be answered file_missing, but the run answered leave")
        self.assertEqual(b.not_as_named(events, "ask", 1, "leave"), "ask (question 2) was to be answered leave, but the run did not ask it")

    def test_a_case_answer_the_run_did_not_give_is_named(self):
        def ask(by, choice):
            return [{"type": "bridge.directive", "run_flow_id": by, "decision": {"kind": "await_human", "body": {"stage_id": "ask"}}},
                    {"type": "client.reply", "kind": "answer", "choice": choice}]
        events = ask(None, "leave") + ask("kid", "leave")
        self.assertEqual(b.unanswered({"ask": [{"choice": "leave"}, {"choice": "leave"}]}, events), [])
        self.assertEqual(b.unanswered({"kid/ask": {"choice": "file_missing"}}, events),
                         ["kid/ask (question 1) was to be answered file_missing, but the run answered leave"])
        self.assertEqual(b.unanswered({"ask": [{}, {"choice": "again"}]}, events),
                         ["ask (question 2) was to be answered again, but the run answered leave"])
        hidden = {"kid/ask": {"receipt": {"result": "some_missing"}}, "ask": {"choice": "file_missing"}}
        self.assertEqual(b.unanswered(hidden, ask("kid", "leave")),
                         ["ask is answered under its stage id, which the runner does not read where it was asked "
                          "(kid/ask is named)"])
        self.assertEqual(b.unanswered({"ask": {"expired": True}, "*": {"choice": "x"}}, ask(None, None)),
                         ["ask (question 1) was to be answered expired, but the run answered nothing"])

    def test_generated_ids_of_any_length_are_left_out(self):
        for wait in ("wait-e54720fb14b", "wait-e54720fb1"):
            self.assertEqual(b.clean({"wait_id": wait, "elsa_instance_id": "4f5a1bbaffab11"}, {}, {}),
                             {"wait_id": "<generated>", "elsa_instance_id": "<id 1>"})
        for wait in ("wait-design-1", "wait-triage.mark-2"):
            self.assertEqual(b.clean({"wait_id": wait}, {}, {}), {"wait_id": wait})
        refusal = {"refusal_id": "rf-bf56465f3153b49d", "code": "tests_not_passing", "step_seq": 3, "dispute_allowed": True}
        self.assertEqual(b.clean({"refusal": refusal}, {}, {}), {"refusal": {**refusal, "refusal_id": "<generated>"}})
        for other in ("rf-bf56465f3153b49", "rf-of-mine", "0123456789abcdef"):
            self.assertEqual(b.clean({"refusal_id": other}, {}, {}), {"refusal_id": other})

    def test_a_child_run_keeps_one_name_for_its_ids(self):
        # The engine gives a child run a new instance id each time; the parent's step and the fan-in both name it.
        got = b.clean({"child_instance_ids": ["a1", "b2"], "children": [{"child_run_id": "b2"}, {"child_run_id": "a1"}]}, {}, {})
        self.assertEqual(got, {"child_instance_ids": ["<id 1>", "<id 2>"], "children": [{"child_run_id": "<id 2>"}, {"child_run_id": "<id 1>"}]})

    def test_the_same_directive_keeps_its_name(self):
        t = b.Trace()
        def ask(text, run): return {"kind": "stage", "body": {"stage_id": "s", "text": text, "run_id": run, "ref": "ab" * 10}}
        self.assertEqual([t.directive(ask(*x), {}) for x in (("a", "1"), ("b", "1"), ("a", "2"))], ["s #1", "s #2", "s #1"])



class StepFindings(unittest.TestCase):
    """A dry run's steps, read as tools/step_outputs.py reads a flow's stages."""

    @staticmethod
    def turn(stage, brief, role="po"):
        return {"type": "bridge.directive", "decision": {"kind": "execute", "body": {
            "stage_id": stage, "role": role, "brief": brief, "exact_calls": [{"type": "provider_turn"}]}}}

    def test_a_fill_brief_gets_the_stage_it_names(self):
        events = [self.turn("scan", "Scan it.", "pentester"), self.turn("rank", {"fill": "Rank the findings: {scan.items}"})]
        self.assertEqual(b.step_findings(events, "x", "1.0.0", {}), [])
        events[1] = self.turn("rank", {"fill": "Rank the findings."})
        self.assertEqual(len(b.step_findings(events, "x", "1.0.0", {})), 1, "without the placeholder it gets nothing")


class Fetch(unittest.TestCase):
    """The raw file host answers 503 now and then; one such answer must not fail a whole CI run."""

    def fetched(self, *answers):
        opened = unittest.mock.MagicMock(side_effect=list(answers))
        with unittest.mock.patch.object(b.urllib.request, "urlopen", opened), unittest.mock.patch("time.sleep"):
            return opened, b.fetch("o/r", "c", "p")

    def body(self, text):
        r = unittest.mock.MagicMock()
        r.__enter__.return_value.read.return_value = text.encode()
        return r

    def error(self, code):
        return b.urllib.error.HTTPError("u", code, "x", {}, None)

    def test_a_busy_host_is_asked_again(self):
        opened, got = self.fetched(self.error(503), b.urllib.error.URLError("reset"), self.body("ok"))
        self.assertEqual((got, opened.call_count), ("ok", 3))

    def test_it_gives_up_after_four_tries(self):
        opened = unittest.mock.MagicMock(side_effect=[self.error(503) for _ in range(5)])
        with unittest.mock.patch.object(b.urllib.request, "urlopen", opened), unittest.mock.patch("time.sleep"):
            with self.assertRaises(b.urllib.error.HTTPError):
                b.fetch("o/r", "c", "p")
        self.assertEqual(opened.call_count, 4)

    def test_a_connection_dropped_while_reading_is_asked_again(self):
        opened, got = self.fetched(b.http.client.RemoteDisconnected("x"), TimeoutError(), self.body("ok"))
        self.assertEqual((got, opened.call_count), ("ok", 3))

    def test_a_missing_file_fails_at_once(self):
        with self.assertRaises(b.urllib.error.HTTPError):
            self.fetched(self.error(404), self.body("never"))


if __name__ == "__main__":
    unittest.main()

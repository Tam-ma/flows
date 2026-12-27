import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check as cr  # noqa: E402
from layout import run_git  # noqa: E402


def brain(id="alpha", v="1.0.0", n=1, **more):
    """n: Elsa's version, the place in the flow's history (tools/bump.py)."""
    return json.dumps({"definitionId": id, "name": "Alpha", "version": n, "customProperties": {"tamma:flowVersion": v},
                       **more}).encode()


def lite(id="pack", v="1.0.0"):
    return json.dumps({"pack_id": id, "version": v}).encode()


class CheckRepo(unittest.TestCase):
    def ok(self, base, head):
        self.assertEqual(cr.problems(base, head), [])

    def bad(self, base, head, text):
        found = cr.problems(base, head)
        self.assertTrue(any(text in p for p in found), found)

    def test_a_full_title_is_1_to_256_characters_on_one_line(self):
        """The gateway leaves a Full flow out of the catalog when its title (the definition's name) is not."""
        msg = "brain/alpha/1.0.0.json: name, its Full catalog title, is 1 to 256 characters"
        for title in ("", "x" * 257, "First line\nsecond line"):
            found = cr.problems({}, {"brain/alpha/1.0.0.json": brain(name=title)})
            self.assertEqual([p for p in found if "catalog title" in p], [msg + " with no line break or other control character"],
                             repr(title))
            if title:
                self.assertNotIn(title[:20], json.dumps(found))  # the message names the file and the field, not the value
        self.ok({}, {"brain/alpha/1.0.0.json": brain(name="x" * 256)})

    def test_every_published_full_title_fits(self):
        root = Path(__file__).resolve().parent.parent
        names = [json.loads(p.read_text("utf-8")).get("name") for p in (root / "brain").glob("*/*.json")]
        self.assertTrue(names)
        self.assertTrue(all(cr.full_title_ok(n) for n in names))

    def test_good(self):
        base = {"brain/alpha/1.0.0.json": brain()}
        self.ok({}, {**base, "lite/pack/1.0.0.json": lite(), "README.md": b"x"})
        self.ok(base, {**base, "brain/alpha/1.0.1.json": brain(v="1.0.1", n=2, description="a patch")})

    @unittest.mock.patch.object(cr.step_outputs, "READS_STAGES", False)
    def test_steps_that_read_what_desktop_would_not_pass_are_notes(self):
        # Before Desktop forwards reads_stages (READS_STAGES off): findings are notes. The next test has it on.
        def flow(v, *stages):
            return json.dumps({"customProperties": {"tamma:flowVersion": v, "tamma:catalogSpec": {"stages": [
                {"stage_id": s, "role": r, "kind": "work", "brief": t} for s, r, t in stages]}}}).encode()
        old = flow("1.0.0", ("scan", "pentester", "Scan."), ("file", "orchestrator", "File the findings."))
        new = flow("1.1.0", ("scan", "pentester", "Scan."), ("rank", "orchestrator", "Rank."))
        base = {"brain/alpha/1.0.0.json": old}
        summary = "newest published Brain versions and 0 Lite playbooks have a step that reads"
        self.assertEqual(len(cr.step_output_problems(base, base, {})[1]), 1)
        self.assertIn("1 " + summary, cr.step_output_problems(base, base, {})[1][0])
        self.assertEqual(cr.step_output_problems(base, base, {"brain/alpha/1.0.0": {}}), ([], []))
        failed, notes = cr.step_output_problems(base, {**base, "brain/alpha/1.1.0.json": new}, {"brain/alpha/1.1.0": {"rank": ["scan"]}})
        self.assertEqual(failed, [])
        self.assertEqual(notes, ["brain/alpha/1.1.0.json: step rank (orchestrator) reads the output of scan; a real Desktop "
                                 "passes it nothing"], "the new version is checked instead of the published one")
        notes = cr.step_output_problems(base, {**base, "brain/alpha/1.1.0.json": new}, {})[1]
        self.assertEqual(notes, ["brain/alpha/1.1.0.json: no reading in review/step-reads.json; its steps are judged by "
                                 "their briefs' wording"])

    def test_once_desktop_forwards_reads_stages_a_new_version_with_a_finding_fails(self):
        def flow(v, declared=None):
            file = {"stage_id": "file", "role": "orchestrator", "kind": "work", "brief": "File the findings.",
                    **({"reads_stages": declared} if declared else {})}
            return json.dumps({"customProperties": {"tamma:flowVersion": v, "tamma:catalogSpec": {"stages": [
                {"stage_id": "scan", "role": "pentester", "kind": "work", "brief": "Scan."}, file]}}}).encode()
        base = {"brain/alpha/1.0.0.json": flow("1.0.0")}
        readings = {"brain/alpha/1.0.0": {"file": ["scan"]}, "brain/alpha/1.1.0": {"file": ["scan"]}}
        new = {**base, "brain/alpha/1.1.0.json": flow("1.1.0")}
        with unittest.mock.patch.object(cr.step_outputs, "READS_STAGES", False):
            failed, notes = cr.step_output_problems(base, new, readings)
            self.assertEqual(failed, [], "off until Desktop forwards reads_stages")
            self.assertIn("brain/alpha/1.1.0.json: step file (orchestrator) reads the output of scan; "
                          "a real Desktop passes it nothing", notes, "a note instead")
        with unittest.mock.patch.object(cr.step_outputs, "READS_STAGES", True):
            failed, notes = cr.step_output_problems(base, new, readings)
            self.assertEqual(failed, ["brain/alpha/1.1.0.json: step file (orchestrator) reads the output of scan; "
                                      "a real Desktop passes it nothing"])
            self.assertEqual(cr.step_output_problems(base, base, readings)[0], [], "a published version only counts")
            declared = {**base, "brain/alpha/1.1.0.json": flow("1.1.0", ["scan"])}
            self.assertEqual(cr.step_output_problems(base, declared, readings)[0], [])

    @unittest.mock.patch.object(cr.step_outputs, "READS_STAGES", True)
    def test_a_new_pack_fails_only_for_what_the_version_before_it_did_not_have(self):
        turn = [{"type": "provider_turn"}]

        def pack(v, **playbooks):  # {playbook: its version}: 2.0.0's second step reads the first one's output
            return json.dumps({"pack_id": "pack", "version": v, "workflows": [
                {"workflow_id": f, "version": pv, "entry": "scan", "stages": [
                    {"stage_id": "scan", "role": "tester", "kind": "work", "template": "Scan.", "exact_calls": turn, "on_pass": {"goto": "sum"}},
                    {"stage_id": "sum", "role": "planner", "kind": "work", "template": "Sum.", "exact_calls": turn, "on_pass": "complete"}]}
                for f, pv in playbooks.items()]}).encode()
        reads = {f"lite/{f}/2.0.0": {"sum": ["scan"]} for f in ("one", "two")}
        first = {"lite/pack/1.0.0.json": pack("1.0.0", one="1.0.0", two="1.0.0")}
        base = {**first, "lite/pack/1.1.0.json": pack("1.1.0", one="2.0.0", two="1.0.0")}
        failed, notes = cr.step_output_problems(base, {**base, "lite/pack/1.2.0.json": pack("1.2.0", one="2.0.0", two="1.0.0")}, reads)
        self.assertEqual(failed, [])
        self.assertIn("lite/pack/1.2.0.json (as in 1.1.0): one: step sum (planner) reads the output of scan", " ".join(notes))
        failed, _ = cr.step_output_problems(base, {**base, "lite/pack/1.2.0.json": pack("1.2.0", one="2.0.0", two="2.0.0")}, reads)
        self.assertEqual([f.split(";")[0] for f in failed], ["lite/pack/1.2.0.json: two: step sum (planner) reads the output of scan"])
        self.assertEqual(len(cr.step_output_problems(first, base, reads)[0]), 1, "new in this pack")
        edited = json.loads(base["lite/pack/1.1.0.json"]) | {"version": "1.2.0"}
        edited["workflows"][0]["title"] = "Another"
        self.assertEqual(cr.step_output_problems(base, {**base, "lite/pack/1.2.0.json": json.dumps(edited).encode()}, reads)[0], [], "that step is as before")
        edited["workflows"][0]["stages"][1]["template"] = "Sum it up."
        self.assertEqual(len(cr.step_output_problems(base, {**base, "lite/pack/1.2.0.json": json.dumps(edited).encode()}, reads)[0]), 1, "the step changed")
        self.assertEqual(len(cr.step_output_problems({}, {"lite/pack/1.1.0.json": base["lite/pack/1.1.0.json"]}, reads)[0]), 1, "a first pack")

    def test_published_versions_never_change_or_go(self):
        base = {"brain/alpha/1.0.0.json": brain()}
        self.bad(base, {"brain/alpha/1.0.0.json": brain() + b"\n"}, "was published and must not change")
        self.bad(base, {}, "was published and must not be removed")

    def test_new_version_must_be_the_newest(self):
        base = {"brain/alpha/1.10.0.json": brain(v="1.10.0")}
        self.bad(base, {**base, "brain/alpha/1.9.0.json": brain(v="1.9.0")}, "not newer than")

    def test_path_and_content_agree(self):
        self.bad({}, {"brain/alpha/1.0.0.json": brain("beta")}, "does not match the path")
        self.bad({}, {"brain/alpha/1.0.0.json": brain(v="1.0.1")}, "does not match the path")
        self.bad({}, {"lite/pack/1.0.0.json": lite(v="2.0.0")}, "does not match the path")

    def test_messages_name_no_value_from_the_file(self):
        doc = json.dumps({"definitionId": "SECRET-ID", "name": "SECRET-NAME\n" * 30, "version": 1, "customProperties": {"tamma:flowVersion": "SECRET-V"},
                          "requires": {"engine": "SECRET-R"}}).encode()
        found = cr.problems({}, {"brain/alpha/1.0.0.json": doc})
        self.assertEqual(len(found), 3, found)
        self.assertFalse(any("SECRET" in p for p in found), found)

    def test_bad_files(self):
        for path in ("brain/alpha.json", "brain/alpha/v1.json", "brain/Alpha/1.0.0.json", "brain/a/b/1.0.0.json",
                     "brain/alpha/01.0.0.json", "lite/notes.txt"):
            with self.subTest(path=path):
                self.bad({}, {path: brain()}, "<id>/<major.minor.patch>.json")
        self.bad({}, {"brain/alpha/1.0.0.json": b"{"}, "not valid JSON")
        self.bad({}, {"brain/alpha/1.0.0.json": b"[]"}, "not a JSON object")
        self.bad({}, {"brain/alpha/1.0.0.json": brain().replace(b"}", b"}\r\n")}, "line endings")
        self.bad({}, {"brain/alpha/1.0.0.json": b'{"definitionId":"x","definitionId":"alpha"}'}, "duplicate key")

    def test_a_tier_without_product_checks_takes_no_flows(self):
        for tier in ("shared", "local"):
            self.bad({}, {f"{tier}/a/1.0.0.json": b"{}"}, "no product checks")

    def test_desktop_ids_have_a_dot(self):
        for tier in ("shared", "local"):
            for flow, count in (("note", 1), ("sample.note", 0)):
                doc = json.dumps({"id": flow, "version": "1.0.0", "requires": {"engine": ">=2", "flows": {"repo.find": "^1.2"}}}).encode()
                found = cr.problems({}, {f"{tier}/{flow}/1.0.0.json": doc}, ("shared", "local"))
                self.assertEqual(sum("has a dot" in p for p in found), count)
                self.assertEqual(len(found), count, found)

    def test_requires(self):
        pack = {"pack_id": "pack", "version": "1.0.0", "workflows": [
            {"requires": {"engine": ">=2", "gateway": ">=0.10.0"}}, {"requires": {"engine": ">=10", "gateway": ">=0.9.0"}}, {}]}
        self.assertEqual(cr.requires("lite", pack), {"engine": ">=10", "gateway": ">=0.10.0"})
        self.bad({}, {"lite/pack/1.0.0.json": json.dumps({**pack, "workflows": [{"requires": {"engine": "3"}}]}).encode()}, "bad requires")

    def test_a_released_product_is_not_offered_versions_it_cannot_run(self):
        def doc(v, n):
            return json.dumps({"definitionId": "alpha", "customProperties": {"tamma:flowVersion": v}, "requires": {"engine": f">={n}"}}).encode()
        tree = {"brain/alpha/1.0.0.json": doc("1.0.0", 1), "brain/alpha/1.1.0.json": doc("1.1.0", 2), "lite/pack/1.0.0.json": lite()}
        self.assertEqual(sorted(cr.runnable(tree, "brain", {"engine": "1"})), ["brain/alpha/1.0.0.json", "lite/pack/1.0.0.json"])
        self.assertEqual(cr.runnable(tree, "brain", {"engine": "2"}), tree)
        pack = {"pack_id": "pack", "version": "1.1.0", "workflows": [{"requires": {"engine": ">=3", "gateway": ">=0.3.0"}}]}
        tree = {"lite/pack/1.0.0.json": lite(), "lite/pack/1.1.0.json": json.dumps(pack).encode()}
        self.assertEqual(sorted(cr.runnable(tree, "lite", {"engine": "3", "gateway": "0.2.0"})), ["lite/pack/1.0.0.json"])

    def test_every_version_reaches_the_products_main(self):
        self.assertEqual(cr.runs("a", "a"), [("main", "a")])
        self.assertEqual(cr.runs("a", "b"), [("released", "a"), ("main", "b")])

    def test_a_main_older_than_the_released_pin_is_not_checked(self):
        """A PR's main is the one the last run of main saw: when that is an ancestor of the released pin, it can tell
        nothing the pin does not. The pin is checked once, as main is: every version, and the expected results."""
        self.assertEqual(cr.runs("a", "b", main_older=True), [("main", "a")])
        self.assertEqual(cr.runs("a", "a", main_older=True), [("main", "a")])
        self.assertEqual(cr.runs("a", "b", main_older=False), [("released", "a"), ("main", "b")])

    def test_whether_main_is_older_than_the_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                   "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
            def commit(msg):
                subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", msg], cwd=repo, check=True, env=env)
                return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True,
                                      text=True).stdout.strip()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            old, pin = commit("old main"), commit("the pin")
            subprocess.run(["git", "checkout", "-q", "-b", "side", old], cwd=repo, check=True)
            side = commit("a main the pin does not contain")
            self.assertTrue(cr.main_older(repo, old, pin))       # the cache is older than the pin
            self.assertFalse(cr.main_older(repo, pin, old))      # main is newer: it is checked as before
            self.assertFalse(cr.main_older(repo, pin, pin))      # the same commit has its one run
            self.assertFalse(cr.main_older(repo, side, pin))     # main has work the pin lacks
            self.assertFalse(cr.main_older(repo, "0" * 40, pin)) # a commit the clone does not have: checked as before

    def test_dry_runs_cover_every_new_version_or_the_newest_of_each_flow(self):
        a, b, c = (f"brain/alpha/1.{n}.0.json" for n in (0, 9, 10))
        tree = dict.fromkeys((a, b, c, "brain/beta/1.0.0.json", "lite/pack/1.0.0.json"), b"")
        self.assertEqual(cr.to_run({a: b""}, {a: b"", b: b"", c: b""}, "brain"), [(b, c), (a, b)])
        self.assertEqual(cr.to_run(tree, tree, "brain"), [(b, c), (None, "brain/beta/1.0.0.json")])

    def test_how_a_dry_run_may_end(self):
        def end(code, status, detail="complete", *before):
            lines = [*before, {"type": "run.finished", "status": status, "detail": detail}]
            return cr.dry_run_end(code, b"\n".join(json.dumps(x).encode() for x in lines))
        self.assertEqual(end(0, "finished"), "finished")
        self.assertEqual(end(2, "not_a_root"), "not_a_root")
        for code, status in ((4, "client_stopped"), (4, "bridge_error"), (4, "max_interactions"), (3, "needs_newer_cell"),
                             (1, "finished"), (0, "not_a_root"), (0, "aborted")):
            self.assertIsNone(end(code, status), (code, status))
        self.assertIsNone(cr.dry_run_end(0, b""))
        self.assertIsNone(end(0, "finished", "escalate:needs_person"))
        self.assertIsNone(end(0, "finished", "complete", {"type": "stub.undeclared", "stage_id": "x"}))

    def test_sub_flows_started_and_listed_have_to_agree(self):
        done = {"type": "run.finished", "status": "finished", "detail": "complete"}

        def check(listed, plain, fanned, end=(0, done)):
            def run(cmd, **_):
                out = cmd[-4:] == list(cr.FAN_OUT)
                code, last = end if out else (0, done)
                events = [{"type": "bridge.directive", "run_flow_id": i} for i in ("a", *(fanned if out else plain))] + [last]
                return subprocess.CompletedProcess(cmd, code, b"\n".join(json.dumps(e).encode() for e in events), b"")
            with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(cr.subprocess, "run", run):
                (Path(tmp) / "a").mkdir()
                (Path(tmp) / "a/1.0.0.json").write_text(json.dumps({"requires": {"flows": dict.fromkeys(listed, "^1.0.0")}}), encoding="utf-8")
                cr.dry_run(Path(tmp), Path(tmp), None, "brain/a/1.0.0.json")
        check("bc", "b", "c")
        check("", "", "")
        for case in (("b", "b", "c"), ("c", "b", "c"), ("", "", "c"), ("bcd", "b", "c")):
            with self.subTest(case=case), self.assertRaises(subprocess.CalledProcessError):
                check(*case)
        with self.assertRaises(subprocess.CalledProcessError):
            check("bc", "b", "c", (4, {"type": "run.finished", "status": "bridge_error", "detail": "500 fan_out_failed"}))

    def test_a_dry_run_cannot_start_the_flows_of_a_disputed_refusal(self):
        coding = "Tamma.BrainCell.DesktopCodingInitActivity"

        def given(routes, type="Literal", key="refusalRoutes", activity=coding):
            return {"type": activity, key: {"typeName": "String", "expression": {"type": type, "value": json.dumps(routes)}}}

        def doc(*listed, activities=(), stages=(), **more):
            return {"requires": {"flows": dict.fromkeys(listed, "^1.0.0")}, "root": {"activities": list(activities)},
                    "customProperties": {"tamma:catalogSpec": {"workflow_id": "a", "stages": list(stages)}}, **more}
        routes = {"tool_missing": "flow:b", "real_bug": "flow:desktop-debug", "refusal_agreed": "same_stage"}
        self.assertEqual(cr.flow_list_problems(doc("b", activities=[given(routes)]), set()), (set(), set()))
        nested = {"type": "Elsa.Sequence", "activities": [given(routes)]}
        self.assertEqual(cr.flow_list_problems(doc("b", activities=[nested]), set()), (set(), set()))
        self.assertEqual(cr.flow_list_problems(doc("b", "c", activities=[given(routes)]), set()), (set(), {"c"}))  # only the routed ones
        self.assertEqual(cr.flow_list_problems(doc("b", activities=[given({})]), set()), (set(), {"b"}))
        self.assertEqual(cr.flow_list_problems(doc(activities=[given(routes)]), {"b"}), ({"b"}, set()))  # still has to be listed
        debug = {"real_bug": "flow:desktop-debug"}
        self.assertEqual(cr.flow_list_problems(doc("desktop-debug", activities=[given(debug)]), set()), (set(), {"desktop-debug"}))

        # tamma reads the routes in one place only, so a flow named anywhere else has to be started.
        child = {"stage_id": "s", "sub_flow": {"workflow_id": "b", "version": "^1.0.0"}}
        elsewhere = doc("b")
        elsewhere["customProperties"]["refusalRoutes"] = routes
        not_routes = {
            "customProperties": elsewhere,
            "a variable of that name": doc("b", variables=[{"name": "RefusalRoutes", "value": json.dumps(routes)}]),
            "an expression, another case, another activity": doc("b", activities=[given(routes, "JavaScript", "REFUSALROUTES", "Elsa.SetVariable")]),
            "an expression": doc("b", activities=[given(routes, type="JavaScript")]),
            "another case": doc("b", activities=[given(routes, key="RefusalRoutes")]),
            "another activity": doc("b", activities=[given(routes, activity="Elsa.SetVariable")]),
            "not in the root": doc("b", other=[given(routes)]),
            "also the flow of a stage": doc("b", activities=[given(routes)], stages=[child]),
        }
        for name, d in not_routes.items():
            with self.subTest(where=name):
                self.assertEqual(cr.flow_list_problems(d, set()), (set(), {"b"}))

    def test_a_new_version_is_replayed_against_one_that_escalated(self):
        def out(code, **event):
            return subprocess.CompletedProcess([], code, json.dumps(event).encode(), b"")

        def replays(old):
            calls = []

            def run(cmd, **_):
                calls.append(cmd[2])
                if cmd[2] == "replay":
                    return out(1, type="replay.summary", differences=2, run_status=["finished", "finished"])
                return old if len(calls) == 3 else out(0, type="run.finished", status="finished", detail="complete")
            with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(cr.subprocess, "run", run):
                (Path(tmp) / "a").mkdir()
                for v in ("1.0.0", "1.0.1"):
                    (Path(tmp) / f"a/{v}.json").write_text("{}", encoding="utf-8")
                cr.dry_run(Path(tmp), Path(tmp), "brain/a/1.0.0.json", "brain/a/1.0.1.json")
            return calls.count("replay")
        self.assertEqual(replays(out(0, type="run.finished", status="finished", detail="escalate:x")), 1)
        self.assertEqual(replays(out(4, type="run.finished", status="bridge_error", detail="x")), 0)

    def test_a_replay_that_broke_is_not_a_difference(self):
        def diff(code, *status):
            return cr.replay_differences(code, json.dumps({"type": "replay.summary", "differences": 3, "run_status": status}).encode())
        self.assertEqual(diff(1, "finished", "finished"), 3)
        self.assertEqual(diff(1, "finished", "client_stopped"), 3)
        for status in (("finished", "bridge_error"), ("bridge_error", "finished"), ("client_stopped", "finished"), ("finished", "max_interactions")):
            self.assertIsNone(diff(1, *status), status)
        self.assertIsNone(diff(134, "finished", "finished"))
        self.assertIsNone(cr.replay_differences(1, b""))

    def test_the_gateway_has_to_start_the_newest_lite_packs(self):
        head = {f"lite/p/{v}.json": json.dumps({"pack_id": "p", "version": v, "workflows": []}).encode() for v in ("1.0.0", "1.1.0")}
        real, calls = subprocess.run, []

        def check(starts):
            def run(cmd, **kw):
                if cmd[0] != "tool":
                    return real(cmd, **kw)
                calls.append(cmd[cmd.index("--channel") + 1])
                self.assertTrue((Path(cmd[2]) / calls[-1] / "index.json").is_file())
                self.assertEqual(os.environ.get("FLOWS_SIGNING_KEY"), "mine:x")
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"packs": starts}).encode())
            with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(cr.subprocess, "run", run), \
                    unittest.mock.patch.dict(os.environ, FLOWS_SIGNING_KEY="mine:x"):
                cr.check_lite_store(["tool"], Path(tmp), head)
        check({"p": "1.1.0"})
        self.assertEqual(calls, ["staging", "production"])
        for starts in ({"p": "1.0.0"}, {}):
            with self.assertRaises(subprocess.CalledProcessError):
                check(starts)

    def test_lite_packs_are_checked_against_the_base_and_as_a_store(self):
        new = {"lite/audit.log/1.0.0.json": b"old", "lite/audit.log/1.1.0.json": b"new", "brain/b/1.0.0.json": b"{}"}
        tool = ["cargo", "run", "-q", "--locked", "-p", "tamma-brain-flows", "--"]
        for base, first in ({"lite/audit.log/1.0.0.json": b"old"}, []), ({"brain/b/1.0.0.json": b"{}"}, ["--first"]):
            calls = []
            with self.subTest(base=base), tempfile.TemporaryDirectory() as tmp:
                clone = Path(tmp)
                run_git(tmp, "init", "-q", check=True)
                (clone / ".gitignore").write_text("*.log\n", encoding="utf-8")  # as tamma-brain's

                def run(cmd, cwd):
                    if cmd[0] == "git":
                        return run_git(cwd, *cmd[1:], check=True, capture_output=True)
                    calls.append(cmd)
                    self.assertEqual(cr.commit_tree(clone, "HEAD"), {p: d for p, d in base.items() if p.startswith("lite/")})
                    self.assertEqual({p.relative_to(clone).as_posix(): p.read_bytes() for p in (clone / "lite").rglob("*.json")},
                                     {p: d for p, d in new.items() if p.startswith("lite/")})
                with unittest.mock.patch.object(cr, "run", run), unittest.mock.patch.object(cr, "check_lite_store") as store:
                    cr.check_lite(clone, base, new, False)
                self.assertEqual(calls, [[*tool, "validate", "--packs", "lite"],
                                         [*tool, "versions", "--packs", "lite", "--base", "HEAD", *first]])
                self.assertIs(store.call_args.args[2], new)

    def test_names_windows_cannot_store(self):
        for id in ("con", "nul", "com1", "aux.x"):
            self.bad({}, {f"brain/{id}/1.0.0.json": brain(id)}, "Windows")

    def test_every_source_has_one_target(self):
        layout = cr.load_layout()
        cr.check_layout(layout)
        desktop, lite = layout["targets"]["desktop"], layout["targets"]["lite"]
        for change in ({"desktop": {**desktop, "sources": []}}, {"desktop": {**desktop, "bucket": lite["bucket"]}},
                       {"lite": {**lite, "public": "flows.tamma.dev"}}, {"lite": {**lite, "sources": ["lite", "brain"]}}):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                cr.check_layout({**layout, "targets": {**layout["targets"], **change}})
        with self.assertRaises(SystemExit):
            cr.check_layout({**layout, "targets": {k: v for k, v in layout["targets"].items() if k != "lite"}})
        for said, good in (({"read_by_product": True, "note": None}, True), ({"read_by_product": False, "note": "Not yet."}, True),
                           ({"read_by_product": False, "note": None}, False), ({"read_by_product": True, "note": "Not yet."}, False),
                           ({"read_by_product": "no", "note": "Not yet."}, False), ({"read_by_product": None, "note": None}, False)):
            changed = {**layout, "targets": {**layout["targets"], "brain": {**layout["targets"]["brain"], **said}}}
            if good:
                cr.check_layout(changed)
            else:
                with self.assertRaises(SystemExit):
                    cr.check_layout(changed)

    def test_shared_and_local_have_one_tooling(self):
        layout = cr.load_layout()
        local = {**layout["sources"]["local"], "tooling": {**layout["sources"]["local"]["tooling"], "released": "0" * 40}}
        with self.assertRaises(SystemExit):
            cr.check_layout({**layout, "sources": {**layout["sources"], "local": local}})

    def test_a_shared_id_is_used_nowhere_else(self):
        head = {"shared/alpha/1.0.0.json": b"{}", "brain/alpha/1.0.0.json": brain()}
        found = cr.problems({}, head, ("shared", "brain"))
        self.assertTrue(any("also a shared flow" in p for p in found), found)

    def test_this_repository_is_consistent(self):
        layout = cr.load_layout()
        self.assertEqual(set(layout["sources"]), set(cr.SOURCES))

    def test_files_left_by_the_system_or_the_editor_are_not_flows(self):
        flows = ["brain/a/1.0.0.json", "brain/desktop.ini/1.0.0.json", "brain/thumbs.db/1.0.0.json"]
        left = [f"brain/a/{n}" for n in (".DS_Store", "Thumbs.db", "desktop.ini", ".flow-editor/1.0.0.json")]
        for any_case in ("true", "false"):
            with self.subTest(any_case=any_case), tempfile.TemporaryDirectory() as tmp:
                run_git(tmp, "init", "-q", check=True)
                # Without the ignore rules of whoever runs this.
                for setting in (("core.excludesFile", str(Path(tmp) / "none")), ("core.ignoreCase", any_case)):
                    run_git(tmp, "config", *setting, check=True)
                (Path(tmp) / ".gitignore").write_bytes((cr.ROOT / ".gitignore").read_bytes())
                for name in (*flows, *left, "brain/a/notes.txt"):
                    f = Path(tmp) / name
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.touch()
                self.assertEqual(sorted(cr.work_tree(Path(tmp))), sorted([".gitignore", "brain/a/notes.txt", *flows]))

    def test_a_flow_branch_changes_only_flows(self):
        base = {"brain/alpha/1.0.0.json": brain(), "README.md": b"x", "expected/brain/alpha/cases.json": b"{}"}
        good = {**base, "brain/alpha/1.0.1.json": brain(v="1.0.1"), "expected/brain/alpha/1.0.1.json": b"{}",
                "expected/brain/alpha/1.0.0.json": b"{}", "expected/brain/pools.json": b"{}"}
        self.assertEqual(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, good, {}), [])
        own = {**good, "expected/brain/alpha/cases/1.0.1.json": b"{}"}
        self.assertEqual(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, own, {}), [], "a version's own cases")
        for other in ("README.md", "flows.json", "tools/x.py", ".github/workflows/check.yml", "keys.json",
                      "expected/brain/alpha/cases.json", "brain/alpha/notes.txt", "expected/brain/Alpha/1.0.0.json",
                      "expected/brain/alpha/01.0.0.json", "expected/brain/alpha/cases/x.json", "expected/brain/alpha/cases/cases.json"):
            head = {**good, other: b"new"}
            self.assertEqual(len(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, head, {})), 1, other)
            self.assertEqual(cr.beyond_a_publish("flows-tooling", base, head, {}), [])
        self.assertEqual(len(cr.beyond_a_publish("flow/x", base, {k: v for k, v in good.items() if k != "README.md"}, {})), 1)

    def test_a_flow_branch_keeps_its_own_known_findings_and_procedure_steps(self):
        """A flow/* branch may take out the known-findings.json entries of the versions its new ones replace, and add
        procedure-steps.json entries for its own new versions: #155's check asks for both in the same change. Nothing
        else in either file."""
        def kf(flows): return json.dumps({"schema": "flows.known-findings.v2", "flows": flows}).encode()
        def ps(flows): return json.dumps({"schema": "flows.procedure-steps.v1", "flows": flows}).encode()
        old = {"alpha": {"1.0.0": {"s": ["stops"]}}, "beta": {"1.0.0": {"t": ["acceptance"]}}}
        steps = {"beta": {"1.0.0": {"t": {"held": "proven"}}}}
        base = {"brain/alpha/1.0.0.json": brain(), "brain/beta/1.0.0.json": brain("beta"),
                "known-findings.json": kf(old), "procedure-steps.json": ps(steps)}
        new = {**base, "brain/alpha/1.0.1.json": brain(v="1.0.1"), "expected/brain/alpha/1.0.1.json": b"{}"}
        mine = {"alpha": {"1.0.1": {"s": {"by_procedure": "deploy.dev"}}}}
        for ok in ({"known-findings.json": kf({"beta": old["beta"]})},
                   {"procedure-steps.json": ps({**steps, **mine})},
                   {"known-findings.json": kf({"beta": old["beta"]}), "procedure-steps.json": ps({**steps, **mine})}):
            with self.subTest(ok=sorted(ok)):
                self.assertEqual(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, {**new, **ok}, {}), [])
        for bad, why in (({"known-findings.json": kf({"alpha": old["alpha"]})}, "takes out a flow it adds no version of"),
                         ({"known-findings.json": kf({**old, "gamma": {"1.0.0": {"u": ["stops"]}}})}, "adds an entry"),
                         ({"known-findings.json": kf({"alpha": {"1.0.0": {"s": ["stops", "nothing"]}}, "beta": old["beta"]})}, "adds a rule"),
                         ({"known-findings.json": b"not json"}, "not JSON"),
                         ({"procedure-steps.json": ps({})}, "takes out an old version's entry"),
                         ({"procedure-steps.json": ps({"beta": {"1.0.0": {"t": {"held": "all"}}}})}, "changes an old version's entry"),
                         ({"procedure-steps.json": ps({**steps, "beta": {**steps["beta"], "1.0.1": {"t": {"held": "all"}}}})},
                          "adds an entry for a version the branch does not add"),
                         ({"procedure-steps.json": ps({**steps, **mine, "zzz": {}})}, "adds an empty flow key"),
                         ({"procedure-steps.json": b"[]"}, "not the file's shape")):
            with self.subTest(why):
                self.assertEqual(len(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, {**new, **bad}, {})), 1, why)
                self.assertEqual(cr.beyond_a_publish("t3/x", base, {**new, **bad}, {}), [])
        # Both files are kept by Brain flow: a version added in another tier gives no say over a Brain flow's entries.
        twin = {**base, "lite/beta/1.0.1.json": b"{}"}
        for bad in ({"known-findings.json": kf({"alpha": old["alpha"]})},
                    {"procedure-steps.json": ps({"beta": {**steps["beta"], "1.0.1": {"t": {"held": "all"}}}})}):
            with self.subTest(twin=sorted(bad)):
                self.assertEqual(len(cr.beyond_a_publish("flow/lite-beta-1.0.1", base, {**twin, **bad}, {})), 1)
        # Taking out a replaced version's entries needs no new version of another flow: removing both is refused.
        both = {"known-findings.json": kf({})}
        self.assertEqual(len(cr.beyond_a_publish("flow/brain-alpha-1.0.1", base, {**new, **both}, {})), 1)

    def test_a_flow_branch_changes_no_modes_links_or_submodules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def g(*args): run_git(tmp, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args, check=True, capture_output=True)
            g("init", "-q")
            (root / "README.md").write_text("x", encoding="utf-8")
            g("add", "-A"); g("commit", "-q", "-m", "base")
            (root / "brain/alpha").mkdir(parents=True)
            (root / "brain/alpha/1.0.0.json").write_bytes(brain())
            g("add", "-A")
            def found(): return cr.beyond_a_publish("flow/x", cr.commit_tree(root, "HEAD"), cr.work_tree(root), cr.changed_modes(root, "HEAD"))
            self.assertEqual(found(), [])
            # Set in the index and committed, as the files are in CI.
            g("update-index", "--chmod=+x", "README.md", "brain/alpha/1.0.0.json")
            g("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",vendor/foo")
            g("commit", "-q", "-m", "head")
            g("checkout", "-q", "-f", "HEAD")
            self.assertEqual([p.split(":")[0] for p in cr.beyond_a_publish("flow/x", {}, {}, cr.changed_modes(root, "HEAD^"))],
                             ["README.md", "brain/alpha/1.0.0.json", "vendor/foo"])

    def test_jobs(self):
        # One job a tier: it builds the product once and runs every check of that tier from the build. Brain's is
        # split: its tests at each commit in one part, and its versions over shards that run side by side.
        self.assertEqual(cr.ci_jobs(["brain", "lite"], {"brain": "b", "lite": "l"}, shards=2),
                         [{"n": 0, "tier": "brain", "main": "b", "part": "tests"},
                          {"n": 1, "tier": "brain", "main": "b", "part": "0/2", "shard": 0},
                          {"n": 2, "tier": "brain", "main": "b", "part": "1/2", "shard": 1},
                          {"n": 3, "tier": "lite", "main": "l"}])
        self.assertEqual([j["part"] for j in cr.ci_jobs(["brain"], {"brain": "b"})],
                         ["tests", *(f"{k}/{cr.SHARDS}" for k in range(cr.SHARDS))])
        self.assertEqual(cr.ci_jobs([], {}), [])

    def test_different_results_are_reported_apart_from_failures(self):
        for error, only in ((cr.ResultsDiffer(1, "x"), True), (subprocess.CalledProcessError(1, "x"), False)):
            with unittest.mock.patch.object(cr, "run"), unittest.mock.patch.object(cr, "engine_checks"), \
                    unittest.mock.patch.dict(cr.CHECKS, brain=unittest.mock.Mock(side_effect=error)):
                self.assertEqual(cr.product_check("brain", Path("."), "0" * 40, False, {}, {}), {"status": "failed", "only_results_differ": only})

    def test_changed_tiers(self):
        base = {"brain/alpha/1.0.0.json": brain()}
        self.assertEqual(cr.changed_tiers(base, {**base, "lite/pack/1.0.0.json": lite()}), ["lite"])
        self.assertEqual(cr.changed_tiers(base, {**base, "expected/brain/alpha/1.0.0.json": b""}), ["brain"])
        # A prompt that lists `required` runs Brain's check, which asks whether its tamma reads the key; one that does
        # not runs no product check.
        listed = b"---\nversion: 1\nvariables: a\nrequired: a\n---\n[a]\n{{a}}\n[/a]\n"
        plain = b"---\nversion: 1\nvariables: a\n---\n[a]\n{{a}}\n[/a]\n"
        self.assertEqual(cr.changed_tiers(base, {**base, "prompts/security/x.md": listed}), ["brain"])
        self.assertEqual(cr.changed_tiers(base, {**base, "prompts/security/x.md": plain}), [])
        self.assertEqual(cr.changed_tiers({**base, "prompts/security/x.md": plain}, {**base, "prompts/security/x.md": listed}),
                         ["brain"])
        self.assertEqual(cr.changed_tiers(base, {**base, "prompts/security/x.md": listed}, tiers=("lite",)), [])
        self.assertEqual(cr.changed_tiers(base, {**base, "docs/x.md": b""}), [])
        # No flow names a prompt yet: a change only under prompts/ runs no product check, and no Brain version.
        prompts = {**base, "prompts/brain/review.md": b"x", "prompts/README.md": b"x"}
        self.assertEqual(cr.changed_tiers(base, prompts, ("brain", "lite", "shared", "local")), [])
        self.assertEqual(cr.brain_versions(base, prompts), set())
        # Tooling that is not part of the product checks, and the tests, run no product build.
        for other in ("tools/flow_review.py", "tools/ci_report.py", "tests/test_check.py", "review/x.html", "README.md",
                      ".github/workflows/deploy.yml"):
            self.assertEqual(cr.changed_tiers(base, {**base, other: b""}), [], other)
        # A change to the checks themselves, or to a pin, runs every product's checks.
        for checker in cr.CHECKER:
            self.assertEqual(cr.changed_tiers(base, {**base, checker: b"x"}), ["brain", "lite"], checker)

    def test_a_change_to_prompts_alone_runs_no_product_check(self):
        # The product checks read flow files and pins, never a prompt; the structure check covers prompts.
        base = {"brain/alpha/1.0.0.json": brain(), "prompts/security/_system.md": b"---\nversion: 1\n---\nx\n"}
        head = {**base, "prompts/security/_system.md": b"---\nversion: 2\n---\ny\n", "prompts/security/new.md": b"---\nversion: 1\n---\nz\n"}
        self.assertEqual(cr.changed_tiers(base, head), [])
        self.assertEqual(cr.brain_versions(base, head), set())
        self.assertIn("tools/prompts.py", cr.CHECKER)

    def test_the_structure_check_covers_prompts(self):
        stage = {"stage_id": "s", "kind": "agent", "prompt": {"role": "security", "action": "scan"}}
        flow = json.dumps({"id": "team.scan", "version": "1.0.0", "requires": {"engine": ">=1"}, "stages": [stage]}).encode()
        tree = {"shared/team.scan/1.0.0.json": flow, "prompts/security/_system.md": b"---\nversion: 1\n---\nYou scan.\n",
                "prompts/security/scan.md": b"---\nversion: 1\n---\nScan.\n"}
        gone = {k: v for k, v in tree.items() if k != "prompts/security/scan.md"}
        found = cr.problems(tree, gone, ("shared",))
        self.assertTrue(any("cannot be removed or renamed" in p for p in found), found)

    def test_the_checker_list_has_every_file_the_product_checks_use(self):
        tools = cr.ROOT / "tools"
        seen, todo = set(), ["check"]
        while todo:
            name = todo.pop()
            if name in seen or not (tools / f"{name}.py").exists():
                continue
            seen.add(name)
            text = (tools / f"{name}.py").read_text(encoding="utf-8")
            todo += re.findall(r"^\s*import (\w+)", text, re.M) + re.findall(r"^\s*from (\w+) import", text, re.M)
            todo += [f"__mjs__{m}" for m in re.findall(r"(\w[\w-]*)\.mjs", text)]
        mjs = {n[len("__mjs__"):] for n in todo if n.startswith("__mjs__")}
        used = {f"tools/{n}.py" for n in seen} | {f"tools/{n}.mjs" for n in mjs if (tools / f"{n}.mjs").exists()}
        self.assertLessEqual(used, set(cr.CHECKER))
        for path in ("tools/check.py", "tools/brain_scenarios.py", "tools/sign.mjs", ".github/workflows/check.yml"):
            self.assertIn(path, cr.CHECKER)

    def test_only_the_brain_versions_a_change_can_alter_run(self):
        caller = json.dumps({"definitionId": "cycle", "customProperties": {"tamma:flowVersion": "1.0.0"},
                             "requires": {"flows": {"alpha": "^1.0.0"}}}).encode()
        top = json.dumps({"definitionId": "top", "customProperties": {"tamma:flowVersion": "1.0.0"},
                          "requires": {"flows": {"cycle": "^1.0.0"}}}).encode()
        base = {"brain/alpha/1.0.0.json": brain(), "brain/beta/1.0.0.json": brain("beta"),
                "brain/cycle/1.0.0.json": caller, "brain/top/1.0.0.json": top}
        v = cr.brain_versions
        self.assertEqual(v(base, base), set())
        self.assertEqual(v(base, {**base, "brain/beta/1.1.0.json": brain("beta", "1.1.0")}), {"beta@1.1.0"})
        # A flow that starts a changed one, and so on up, runs too.
        self.assertEqual(v(base, {**base, "brain/alpha/1.1.0.json": brain(v="1.1.0")}),
                         {"alpha@1.1.0", "cycle@1.0.0", "top@1.0.0"})
        self.assertEqual(v(base, {**base, "expected/brain/beta/1.0.0.json": b"{}"}), {"beta@1.0.0"})
        two = {**base, "brain/beta/1.1.0.json": brain("beta", "1.1.0")}
        self.assertEqual(v(two, {**two, "expected/brain/beta/cases.json": b"{}"}), {"beta@1.0.0", "beta@1.1.0"})
        # A version's own cases select that version, and every version that starts its flow, even when they are not JSON.
        self.assertEqual(v(two, {**two, "expected/brain/beta/cases/1.1.0.json": b"{not json"}), {"beta@1.1.0"})
        alpha2 = {**base, "brain/alpha/1.1.0.json": brain(v="1.1.0")}
        self.assertEqual(v(alpha2, {**alpha2, "expected/brain/alpha/cases/1.1.0.json": b"{}"}),
                         {"alpha@1.1.0", "cycle@1.0.0", "top@1.0.0"})
        # Cases of a version that does not exist select the flow's versions, so the check says they belong to none.
        self.assertEqual(v(two, {**two, "expected/brain/beta/cases/0.9.0.json": b"{}"}), {"beta@1.0.0", "beta@1.1.0"})
        self.assertEqual(v(base, {**base, "expected/brain/pools.json": b"{}"}), set())  # checked on every run
        self.assertEqual(v(base, {**base, "docs/x.md": b"", "tools/flow_review.py": b""}), set())
        self.assertIsNone(v(base, {**base, "tools/brain_scenarios.py": b""}))  # every one
        self.assertIsNone(v(base, {**base, "flows.json": b"{}"}))

    def test_a_dry_run_excuses_only_a_flow_that_is_offered_and_never_a_child(self):
        spec = {"stages": [{"stage_id": "a", "routes": {"pass": {"end": "done", "next_flow": "later"}}}]}
        doc = {"requires": {"flows": {"later": "1.0.0"}}, "customProperties": {"tamma:catalogSpec": spec}}
        self.assertEqual(cr.flow_list_problems(doc, set()), (set(), set()))
        # The spec as a JSON string, and one written on an InitCatalogFlow activity, are read too.
        self.assertEqual(cr.flow_list_problems({**doc, "customProperties": {"tamma:catalogSpec": json.dumps(spec)}}, set()), (set(), set()))
        literal = {"requires": doc["requires"], "root": {"type": "Tamma.BrainCell.InitCatalogFlow",
                                                         "specJson": {"expression": {"type": "Literal", "value": json.dumps(spec)}}}}
        self.assertEqual(cr.flow_list_problems(literal, set()), (set(), set()))
        # A child a stage starts is no offer, even when an end also names it: a dry run has to start it.
        both = {"stages": [{"stage_id": "a", "sub_flow": {"workflow_id": "later", "version": "1.0.0"},
                            "routes": {"pass": {"end": "done", "next_flow": "later"}}}]}
        self.assertEqual(cr.flow_list_problems({**doc, "customProperties": {"tamma:catalogSpec": both}}, set()), (set(), {"later"}))
        self.assertEqual(cr.flow_list_problems({**doc, "customProperties": {"tamma:catalogSpec": both}}, {"later"}), (set(), set()))
        self.assertEqual(cr.flow_list_problems({"requires": {}}, {"other"}), ({"other"}, set()))

    def test_one_desktop_check_covers_shared_and_local(self):
        desktop = ("shared", "local", "brain")
        self.assertEqual(cr.changed_tiers({}, {"local/a.b/1.0.0.json": b""}, desktop), ["local"])
        self.assertEqual(cr.changed_tiers({}, {"local/a.b/1.0.0.json": b"", "shared/c.d/1.0.0.json": b""}, desktop), ["shared"])
        self.assertEqual(cr.changed_tiers({}, {"tools/check.py": b""}, desktop), ["shared", "brain"])
        # The samples are checked with the app's rules too.
        self.assertEqual(cr.changed_tiers({}, {"examples/flows/local/a.b/1.0.0.json": b""}, desktop), ["shared", "brain"])

    def test_a_released_desktop_is_not_offered_versions_it_cannot_run(self):
        def doc(i, v, n):
            return json.dumps({"id": i, "version": v, "requires": {"engine": f">={n}"}}).encode()
        tree = {"shared/a.b/1.0.0.json": doc("a.b", "1.0.0", 1), "local/c.d/1.0.0.json": doc("c.d", "1.0.0", 2), "brain/alpha/1.0.0.json": brain()}
        self.assertEqual(sorted(cr.runnable(tree, "shared", {"engine": "1"})), ["brain/alpha/1.0.0.json", "shared/a.b/1.0.0.json"])

    def test_tamma_flow_check(self):
        sha = lambda d: cr.sha256(d)  # noqa: E731
        one = json.dumps({"id": "a.b", "version": "1.0.0", "requires": {"engine": ">=1"}}).encode()
        new = json.dumps({"id": "a.b", "version": "1.1.0", "requires": {"engine": ">=9"}}).encode()
        files = cr.desktop_files({"shared/a.b/1.0.0.json": one, "local/a.b/1.1.0.json": new, "brain/x/1.0.0.json": brain()})
        self.assertEqual(sorted(files), [("a.b", "1.0.0"), ("a.b", "1.1.0")])
        ok = {"id": "a.b", "version": "1.0.0", "sha256": sha(one)}
        too_new = {"code": "engine_too_new", "flow": "a.b", "version": "1.1.0", "needs": ">=9", "sha256": sha(new)}

        def run(code, report, files=files, offer=None):
            out = unittest.mock.Mock(returncode=code, stdout=report if isinstance(report, bytes) else json.dumps(report).encode())
            with unittest.mock.patch.object(cr.subprocess, "run", return_value=out):
                cr.desktop_check(Path("."), [], files, offer)

        both, engine = {("a.b", "1.0.0"): files["a.b", "1.0.0"]}, {"engine": "1"}
        run(0, {"checked": [ok], "findings": []}, both)
        run(1, {"checked": [ok], "findings": [too_new]}, files, engine)
        for code, report, fs, offer in (
            (1, {"checked": [ok], "findings": [too_new]}, files, None),  # without an offer, too new is a finding
            (1, {"checked": [ok], "findings": [{**too_new, "sha256": "0" * 64}]}, files, engine),  # refused some other file
            (1, {"checked": [ok], "findings": [{**too_new, "code": "schema"}]}, files, engine),  # refused, not for its engine
            (1, {"checked": [ok], "findings": [too_new, {**too_new, "code": "schema"}]}, files, engine),  # and for more
            (0, {"checked": [ok], "findings": []}, files, engine),  # not refused at all
            (1, {"checked": [], "findings": [{"code": "schema", "flow": "a.b", "version": "1.0.0", "at": "/stages"}]}, both, None),
            (0, {"checked": [], "findings": []}, both, None),  # not checked at all
            (0, {"checked": [{**ok, "sha256": "0" * 64}], "findings": []}, both, None),  # checked something else
            (1, {"checked": [ok], "findings": []}, both, None),  # an exit code that does not agree
            (2, b"", both, None), (0, b"not json", both, None)):
            with self.subTest(report=report), self.assertRaises(subprocess.CalledProcessError):
                run(code, report, fs, offer)

    def test_only_names_either_desktop_folder(self):
        with unittest.mock.patch.object(cr, "changed_tiers", return_value=["shared"]), \
             unittest.mock.patch.object(cr, "product_check", return_value={"status": "passed", "only_results_differ": False}) as pc, \
             unittest.mock.patch.object(cr, "problems", return_value=[]), unittest.mock.patch.object(cr, "changed_modes", return_value={}):
            self.assertEqual(cr.main(["--only", "local", "--product", "released", "--tooling", "local=x", "--main", "m"]), 0)
            self.assertEqual(pc.call_args[0][0], "local")


    def test_review_118_an_older_main_checks_the_pin_as_main(self):
        """The pin is checked in main's place: as main (released=False), so the expected results are still compared."""
        released = cr.load_layout(cr.ROOT)["sources"]["local"]["tooling"]["released"]
        with unittest.mock.patch.object(cr, "changed_tiers", return_value=["shared"]), \
             unittest.mock.patch.object(cr, "main_older", return_value=True), \
             unittest.mock.patch.object(cr, "product_check", return_value={"status": "passed", "only_results_differ": False}) as pc, \
             unittest.mock.patch.object(cr, "problems", return_value=[]), unittest.mock.patch.object(cr, "changed_modes", return_value={}):
            self.assertEqual(cr.main(["--only", "local", "--tooling", "local=x", "--main", "m"]), 0)
            self.assertEqual(len(pc.call_args_list), 1)
            tier, _, commit, is_released = pc.call_args[0][:4]
            self.assertEqual((tier, is_released), ("local", False))
            self.assertEqual(commit, released)

class LargeMaps(unittest.TestCase):
    PATH = "brain/sample/1.0.0.json"

    @staticmethod
    def flow(stages=0, activities=0, inside=0, ends=(), text=False):
        chart = lambda n, more=(): {"type": "Elsa.Flowchart", "activities": [{"id": str(i)} for i in range(n)] + [*more]}
        spec = {"stages": [{"kind": "work"}] * stages}
        return json.dumps({"customProperties": {"tamma:catalogSpec": json.dumps(spec) if text else spec},
                           "root": chart(activities, [chart(inside)] * bool(inside) + [{"type": t} for t in ends])}).encode()

    def test_a_new_large_flow_is_a_warning(self):
        for steps, doc in {"15 stages": (0, self.flow(stages=15)), "16 stages": (16, self.flow(stages=16)),
                           "the spec as a JSON string": (16, self.flow(stages=16, text=True)),
                           "16 activities": (16, self.flow(activities=16)),
                           "start and end are not steps": (0, self.flow(activities=15, ends=("Elsa.Start", "Elsa.Finish"))),
                           "a map inside": (17, self.flow(activities=7, inside=17)),
                           "two maps are not added up": (0, self.flow(stages=9, activities=8)),
                           "other lists": (0, json.dumps({"stages": [1] * 20, "root": {"notes": {"activities": [1] * 20}}}).encode()),
                           "not a definition": (0, b"[]"), "not JSON": (0, b"{"), "too deep": (0, b"[" * 200_000)}.items():
            with self.subTest(steps):
                count, doc = doc
                found = cr.large_maps({}, {self.PATH: doc})
                self.assertEqual(len(found), 1 if count else 0, found)
                if count:
                    self.assertIn(f"{self.PATH}: {count} steps on one map", found[0])

    def test_only_new_full_versions(self):
        large = self.flow(stages=16)
        self.assertEqual(cr.large_maps({self.PATH: large}, {self.PATH: large}), [], "a published version stays")
        for path in ("lite/sample/1.0.0.json", "local/sample/1.0.0.json"):
            self.assertEqual(cr.large_maps({}, {path: large}), [], path)

    def test_it_never_fails_the_check(self):
        self.assertEqual([p for p in cr.problems({}, {self.PATH: self.flow(stages=16)}) if "one map" in p], [])


class BrainShards(unittest.TestCase):
    """CI splits Brain's check into its tests and shards of its versions. Together they are the one check."""

    @staticmethod
    def head() -> dict:
        head = {}
        for i in range(40):
            for v in ("1.0.0", "1.1.0", "2.0.0")[: 1 + i % 3]:
                head[f"brain/f{i:02}/{v}.json"] = brain(f"f{i:02}", v)
        return head

    def test_each_version_is_in_exactly_one_shard_by_its_name_alone(self):
        names = sorted({f"{m[2]}@{m[3]}" for p in [*cr.work_tree(cr.ROOT), *self.head()]
                        if (m := cr.FLOW_PATH.fullmatch(p)) and m[1] == "brain"})
        self.assertGreater(len(names), 50)
        for shards in (1, 2, cr.SHARDS):
            parts = [{v for v in names if cr.shard_of(v, shards) == k} for k in range(shards)]
            self.assertEqual(sum(map(len, parts)), len(names), "disjoint")
            self.assertEqual(set().union(*parts), set(names), "every version")
        # The same shard whatever else runs, so a shard's kept runs are the ones it runs again.
        self.assertEqual([cr.shard_of(n) for n in names], [cr.shard_of(n) for n in reversed(names)][::-1])
        self.assertTrue(all(sum(cr.shard_of(n) == k for n in names) for k in range(cr.SHARDS)), "no shard is empty")

    def parts_of(self, part, versions, released=False):
        """What check_brain does as one part: (commands it runs, dry runs, (versions, whole) of the scenario check)."""
        ran, dry, scenarios = [], [], []
        base = {}
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(cr, "run", lambda cmd, cwd, **env: ran.append(tuple(cmd))), \
                unittest.mock.patch.object(cr, "build_runner", lambda clone: ran.append(("build",))), \
                unittest.mock.patch.object(cr, "dry_run", lambda clone, definitions, old, new: dry.append((old, new))), \
                unittest.mock.patch.object(cr, "check_brain_results",
                                           lambda clone, definitions, record, chosen, whole=True, elsewhere=frozenset():
                                           scenarios.append((None if chosen is None else sorted(chosen), whole))):
            clone = Path(tmp)
            (clone / "apps/tamma-elsa/tools/Tamma.FlowRunner").mkdir(parents=True)
            cr.check_brain(clone, base, self.head(), released, versions=versions, part=part)
        return ran, dry, scenarios

    def test_the_parts_run_exactly_what_one_check_runs(self):
        everything = sorted(f"f{i:02}@{v}" for i in range(40) for v in ("1.0.0", "1.1.0", "2.0.0")[: 1 + i % 3])
        for versions in (None, {"f01@1.0.0", "f01@1.1.0", "f07@1.0.0", "f29@2.0.0"}):
            self.assertLessEqual(versions or set(), set(everything), "a subset of versions there are")
            for released in (False, True):
                with self.subTest(versions=versions, released=released):
                    ran, dry, scenarios = self.parts_of(None, versions, released)
                    parts = [self.parts_of(p, versions, released) for p in ("tests", *(f"{k}/{cr.SHARDS}" for k in range(cr.SHARDS)))]
                    tests = [c for r, _, _ in parts for c in r if c[:2] == ("dotnet", "test")]
                    self.assertEqual(tests, [c for c in ran if c[:2] == ("dotnet", "test")])
                    self.assertEqual(len(tests), 1, "the tests run once, in the tests part")
                    self.assertEqual([c for c in parts[0][0] if c[:2] == ("dotnet", "test")], tests)
                    self.assertNotIn(("build",), parts[0][0], "the tests part needs no runner")
                    shard_dry = [d for _, ds, _ in parts[1:] for d in ds]
                    self.assertEqual(sorted(shard_dry, key=str), sorted(dry, key=str), "every dry run, once")
                    self.assertTrue(dry)
                    self.assertEqual(len(set(shard_dry)), len(shard_dry))
                    self.assertEqual(parts[0][1], [])
                    if released:  # the expected results are main's: no scenarios at the released commit
                        self.assertEqual([s for _, _, ss in parts for s in ss], [])
                        continue
                    self.assertEqual(len(scenarios), 1)
                    want = everything if versions is None else sorted(versions)
                    got = [v for _, _, ss in parts[1:] for chosen, _ in ss for v in chosen]
                    self.assertEqual(sorted(got), want, "every version's scenarios, once")
                    self.assertEqual(len(got), len(set(got)))
                    self.assertEqual([whole for _, _, ss in parts[1:] for _, whole in ss],
                                     [True] + [False] * (cr.SHARDS - 1), "the whole-tier files: in shard 0 alone")

    def test_the_shards_of_the_scenario_check_find_what_the_whole_finds(self):
        """The real brain_scenarios.check, with a runner's manifest and run_version standing in for the runs."""
        import brain_scenarios as b
        runner_py = (
            "import json, pathlib, sys\n"
            "d = pathlib.Path(sys.argv[sys.argv.index('--flows') + 1])\n"
            "docs = {(f.parent.name, f.stem): json.loads(f.read_text()) for f in sorted(d.glob('*/*.json'))}\n"
            "flows = [{'flow_id': f, 'version': v, 'pools': ['desktop']} for (f, v), doc in docs.items() if not doc.get('unlisted')]\n"
            "names = sorted({f for (f, _), doc in docs.items() if not doc.get('child') and not doc.get('orphan')})\n"
            "roots = [{'workflow_id': n, 'flow_id': n} for n in names] + [{'workflow_id': 'w', 'flow_id': 'ghost'}]\n"
            "children = [{'workflow_id': f, 'flow_id': f} for (f, _), doc in docs.items() if doc.get('child')]\n"
            "print(json.dumps({'flows': flows, 'roots': roots, 'children': children}))\n")

        def run_version(runner, definitions, flow, version, cases, pool, readings=None, memo=None, known=None):
            if flow == "broken":
                raise b.Broken("it broke")
            name = f"{flow}@{version}"
            refusals = [("odd_call", f"{name}: refused odd_call")] if flow in ("caller", "held") else []
            return ({"directives": {}, "receipts": {}, "runs": {"v3, pass": [name, json.dumps(cases, sort_keys=True)]}},
                    [f"{name}: reads an output"] if version == "1.0.0" else [], refusals)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            definitions, expected = root / "definitions", root / "expected"
            (root / "runner.py").write_text(runner_py, encoding="utf-8")
            runner = [sys.executable, str(root / "runner.py")]

            def put(flow, version, **doc):
                f = definitions / flow / f"{version}.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(doc), encoding="utf-8")
            for i in range(24):
                for v in ("1.0.0", "1.1.0")[: 1 + i % 2]:
                    put(f"f{i:02}", v)
            put("kid", "1.0.0", child=True)          # only other flows start it
            put("orphan", "1.0.0", orphan=True)      # nothing starts it: wrong
            put("unlisted", "1.0.0", unlisted=True)  # the runner does not list it: wrong
            put("broken", "1.0.0")                   # its runs fail
            put("caller", "1.0.0")                   # a refused call: wrong
            put("held", "1.0.0")                     # a refused call of a disabled flow: a note
            put("badcases", "1.0.0")
            for name, text in (("f01/cases.json", '{"build": {"receipt": {"x": 1}}}'),
                               ("f03/cases/1.1.0.json", '{"build": {"receipt": {"y": 2}}}'),
                               ("badcases/cases.json", "{not json")):
                (expected / name).parent.mkdir(parents=True, exist_ok=True)
                (expected / name).write_text(text, encoding="utf-8")

            def check(only=None, whole=True, record=False):
                actual = root / "actual"
                wrong, different, notes = b.check(runner, definitions, expected, actual, record, only, held={"held"},
                                                  calls=set(), whole=whole)
                got = {f.relative_to(actual).as_posix(): f.read_bytes() for f in actual.rglob("*.json")}
                return sorted(wrong), sorted(different), sorted(notes), got

            with unittest.mock.patch.object(b, "run_version", run_version), \
                    unittest.mock.patch("sys.stderr", new=unittest.mock.MagicMock()):
                check(record=True)
                (expected / "f05/1.0.0.json").write_text("{}\n", encoding="utf-8")    # differs
                (expected / "f06/1.0.0.json").unlink()               # missing
                (expected / "f07/0.1.0.json").write_text("{}\n", encoding="utf-8")    # of no version
                (expected / "pools.json").write_text("{}\n", encoding="utf-8")        # differs
                whole = check()
                self.assertTrue(all(whole[:3]), "the fixture finds something wrong, different and noted")
                for text in ("ghost", "orphan@1.0.0", "unlisted@1.0.0", "broken@1.0.0", "caller@1.0.0",
                             "badcases@1.0.0", "f07/0.1.0.json"):
                    self.assertTrue(any(text in w for w in whole[0]), text)
                for versions in (None, {"f01@1.0.0", "f03@1.1.0", "f05@1.0.0", "kid@1.0.0", "broken@1.0.0"}):
                    with self.subTest(versions=versions):
                        want = whole if versions is None else check(sorted(versions))
                        parts = [check(sorted(cr.shard_versions(definitions, versions, (k, cr.SHARDS))), whole=k == 0)
                                 for k in range(cr.SHARDS)]
                        for i in range(3):
                            self.assertEqual(sorted(x for p in parts for x in p[i]), want[i])
                        files = [f for p in parts for f in p[3]]
                        self.assertEqual(len(files), len(set(files)), "each result file from one part")
                        self.assertEqual({f: c for p in parts for f, c in p[3].items()}, want[3])

    def test_a_part_is_brain_and_well_formed(self):
        for wrong in (["--part", "tests"], ["--only", "lite", "--part", "0/6"], ["--only", "brain", "--part", "6/6"],
                      ["--only", "brain", "--part", "x"], ["--only", "brain", "--part", "0/0"]):
            with self.subTest(wrong), self.assertRaises(SystemExit), \
                    unittest.mock.patch("sys.stderr", new=unittest.mock.MagicMock()):
                cr.main(wrong)

    def test_a_kept_runner_is_named_by_its_commit_and_how_it_is_built(self):
        name = cr.runner_name("c" * 40)
        self.assertTrue(name.startswith("c" * 40 + "-"))
        with unittest.mock.patch.object(cr, "RUNNER_BUILD", [*cr.RUNNER_BUILD, "-p:Other=true"]):
            self.assertNotEqual(cr.runner_name("c" * 40), name)
        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(cr, "CACHE", tmp), \
                unittest.mock.patch.object(cr, "git", return_value=b"c" * 40 + b"\n"), \
                unittest.mock.patch.object(cr, "run") as run:
            kept = Path(tmp) / "runners" / name
            kept.mkdir(parents=True)
            (kept / "Tamma.FlowRunner.dll").write_text("x", encoding="utf-8")
            clone = Path(tmp) / "clone"
            cr.build_runner(clone)
            run.assert_not_called()
            self.assertTrue((clone / "runner/Tamma.FlowRunner.dll").is_file())
            (kept / "Tamma.FlowRunner.dll").unlink()  # another recipe's runner is never used
            (Path(tmp) / "runners" / ("c" * 40) / "Tamma.FlowRunner.dll").parent.mkdir()
            (Path(tmp) / "runners" / ("c" * 40) / "Tamma.FlowRunner.dll").write_text("old", encoding="utf-8")
            cr.build_runner(clone)
            run.assert_called_once()


class BrainReadsRequired(unittest.TestCase):
    def test_a_brain_check_fails_when_its_tamma_would_drop_a_prompt(self):
        head = {"prompts/security/_system.md": b"---\nversion: 1\n---\nYou are it.\n",
                "prompts/security/x.md": b"---\nversion: 1\nvariables: a\nrequired: a\n---\n[a]\n{{a}}\n[/a]\n"}
        for source, fails in (('    _ => false,', True), ('    "required" => true,\n    _ => false,', False)):
            with self.subTest(reads_required=not fails), tempfile.TemporaryDirectory() as tmp, \
                    unittest.mock.patch.object(cr, "run", lambda cmd, cwd, **env: None), \
                    unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                clone = Path(tmp)
                (clone / "apps/tamma-elsa/flows/brain").mkdir(parents=True)
                reader = clone / cr.prompts.PUBLISHED_PROMPT
                reader.parent.mkdir(parents=True)
                reader.write_text(source, encoding="utf-8")
                if fails:
                    with self.assertRaises(subprocess.CalledProcessError):
                        cr.check_brain(clone, {}, head, released=True)
                    self.assertIn("prompts/security/x.md: lists required", err.getvalue())
                else:
                    cr.check_brain(clone, {}, head, released=True)


class DotnetPin(unittest.TestCase):
    """tamma pins its .NET SDK in apps/tamma-elsa/global.json; dotnet finds that file only from that folder down."""

    def test_builds_and_tests_run_where_the_sdk_pin_is_seen(self):
        calls = []
        with tempfile.TemporaryDirectory() as tmp, \
                unittest.mock.patch.object(cr, "run", lambda cmd, cwd, **env: calls.append((cmd, cwd))):
            clone = Path(tmp)
            (clone / "apps/tamma-elsa/flows/brain").mkdir(parents=True)
            cr.check_brain(clone, {}, {}, released=True)  # a release with no flow runner stops after the tests
            cr.build_runner(clone)
        elsa = clone / "apps/tamma-elsa"
        dotnet = [(cmd, cwd) for cmd, cwd in calls if cmd[0] == "dotnet"]
        self.assertTrue(dotnet)
        for cmd, cwd in dotnet:
            self.assertEqual(cwd, elsa, cmd)
            self.assertFalse(any(a.startswith("apps/") for a in cmd), cmd)
        self.assertIn(["dotnet", "--version"], [cmd for cmd, _ in dotnet])
        self.assertTrue(any(cmd[1] == "test" and cmd[2] == "tests/Tamma.Activities.Tests" for cmd, _ in dotnet))
        self.assertTrue(any(cmd[1] == "build" and cmd[2] == "tools/Tamma.FlowRunner" for cmd, _ in dotnet))


if __name__ == "__main__":
    unittest.main()


class HeldBrainVersions(unittest.TestCase):
    """An unknown call is a note only while the pins keep the version inactive (check.held_brain)."""

    @staticmethod
    def registry(desktop="0.1.68", brain_engine="2", step_outputs="0.1.69") -> bytes:
        r = json.loads((Path(__file__).resolve().parent.parent / "engine-features.json").read_text("utf-8"))
        r["targets"]["desktop"].update(release=desktop, floor=desktop)
        r["targets"]["brain"]["engine"] = brain_engine
        r["features"]["step-outputs"]["desktop"] = step_outputs
        return json.dumps(r).encode()

    @staticmethod
    def version(v="1.1.0", needs=None, engine=1) -> bytes:
        props = {"tamma:flowVersion": v, **({"tamma:needsEngine": needs} if needs is not None else {})}
        return json.dumps({"definitionId": "alpha", "requires": {"engine": f">={engine}"}, "customProperties": props}).encode()

    def tree(self, **pins) -> dict:
        return {"engine-features.json": self.registry(**pins), "brain/alpha/1.0.0.json": self.version("1.0.0"),
                "brain/alpha/1.1.0.json": self.version(needs=["step-outputs"]),
                "brain/alpha/1.2.0.json": self.version("1.2.0", needs=["file-issue"]),
                "brain/alpha/1.3.0.json": self.version("1.3.0", engine=12)}

    def test_a_version_is_held_while_the_pins_lack_what_it_needs(self):
        self.assertEqual(cr.held_brain(self.tree()), {"alpha@1.1.0": ["step-outputs"], "alpha@1.2.0": ["file-issue"],
                                                      "alpha@1.3.0": ["engine >=12"]})

    def test_moving_a_pin_or_editing_the_registry_makes_it_active(self):
        self.assertNotIn("alpha@1.1.0", cr.held_brain(self.tree(desktop="0.1.69")), "a newer Desktop has step-outputs")
        self.assertNotIn("alpha@1.1.0", cr.held_brain(self.tree(step_outputs="0.1.68")), "the feature came earlier")
        self.assertNotIn("alpha@1.3.0", cr.held_brain(self.tree(brain_engine="12")), "tamma runs engine 12")
        self.assertIn("alpha@1.2.0", cr.held_brain(self.tree(desktop="9.9.9")), "no Desktop has file-issue yet")
        # Such a change runs every Brain version, so the call is checked again as one of an active version.
        self.assertIsNone(cr.brain_versions(self.tree(), self.tree(desktop="0.1.69")))

    def test_a_tree_it_cannot_read_holds_nothing(self):
        self.assertEqual(cr.held_brain({**self.tree(), "engine-features.json": b"{"}), {})
        self.assertEqual(cr.held_brain({**self.tree(), "brain/alpha/1.1.0.json": b"["}),
                         {"alpha@1.2.0": ["file-issue"], "alpha@1.3.0": ["engine >=12"]})

    def test_the_brain_check_fails_when_tammas_coded_flows_cannot_be_read(self):
        with unittest.mock.patch.object(cr, "work_tree", return_value=self.tree()), \
                unittest.mock.patch.object(cr.brain_scenarios, "check", side_effect=AssertionError("ran")), \
                unittest.mock.patch.object(cr.action_keys, "coded_in_tamma", return_value=None), \
                unittest.mock.patch.object(cr, "CACHE", None), \
                unittest.mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
            with self.assertRaises(subprocess.CalledProcessError):
                cr.check_brain_results(Path("clone"), Path("definitions"), False, None)
        self.assertIn("coded workflows", err.getvalue())

    def test_the_brain_check_passes_the_held_versions_of_this_tree(self):
        got = {}

        def check(*args, **kwargs):
            got.update(kwargs)
            return [], [], []
        with unittest.mock.patch.object(cr, "work_tree", return_value=self.tree()), \
                unittest.mock.patch.object(cr.brain_scenarios, "check", check), \
                unittest.mock.patch.object(cr.brain_scenarios, "known_calls", return_value=set()), \
                unittest.mock.patch.object(cr.action_keys, "coded_in_tamma", return_value={"desktop-coding"}), \
                unittest.mock.patch.object(cr, "CACHE", None):
            cr.check_brain_results(Path("clone"), Path("definitions"), False, None)
        self.assertEqual(got["waiting"], cr.held_brain(self.tree()))
        self.assertEqual(got["coded"], {"desktop-coding"}, "the coded flows of the tamma the runner is built from")
        self.assertNotIn("pool_list", got, "pools come from each flow's own file (tamma#817): no list of tamma's is read")
        self.assertEqual(got["excused"], cr.brain_scenarios.EXCUSED, "EXCUSED is passed as before")


class DesktopReaderPin(unittest.TestCase):
    """The store reader deploy.store_problems follows is checked at the released Desktop commit, where the whole
    source is; the structure job's --desktop holds only a few files of Desktop's main."""

    def test_the_released_desktop_must_have_the_reader_deploy_follows(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp)
            src = clone / cr.deploy.DESKTOP_STORE_SOURCE
            src.parent.mkdir(parents=True)
            src.write_text('fn prompt_entry(key: &str, p: &Value) -> Option<ListedPrompt> {\n    p["prompts"];\n}\n', encoding="utf-8")
            with unittest.mock.patch.object(cr, "desktop_check") as ran, \
                    unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                with self.assertRaises(subprocess.CalledProcessError):
                    cr.check_desktop(clone, {}, {}, released=True)
            ran.assert_not_called()
            self.assertIn("not the one deploy.store_problems follows", err.getvalue())

    def test_main_and_a_release_without_a_prompt_reader_are_not_held_to_it(self):
        for released, source in ((True, "fn entry(id: &str) -> Option<Entry> {\n    None\n}\n"),  # 0.1.69
                                 (False, "fn prompt_entry(key: &str) -> Option<ListedPrompt> {\n    None\n}\n")):
            with self.subTest(released=released), tempfile.TemporaryDirectory() as tmp:
                clone = Path(tmp)
                src = clone / cr.deploy.DESKTOP_STORE_SOURCE
                src.parent.mkdir(parents=True)
                src.write_text(source, encoding="utf-8")
                with unittest.mock.patch.object(cr, "desktop_check") as ran, \
                        unittest.mock.patch.object(cr, "desktop_offer"), unittest.mock.patch.object(cr, "place"):
                    cr.check_desktop(clone, {}, {}, released=released)
                self.assertTrue(ran.called)

    def test_the_structure_check_does_not_read_the_reader_from_its_few_files(self):
        self.assertNotIn("reader_pin_problems(Path(desktop))", (cr.ROOT / "tools/check.py").read_text("utf-8"))

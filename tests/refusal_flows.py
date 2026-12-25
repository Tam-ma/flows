"""What the tests of the flows a disputed refusal starts share (tamma engine 22: requirement-question, tool-availability).

Only another flow starts them, so the runner records nothing for them alone. Their tests hold them to the contract
tamma's bridge document gives ("The two flows"): each case in expected/brain/<flow>/cases.json is followed along the
flow's own routes to the way it ends, and every way to the outcomes that matter is looked at, not only the cases' ones."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import features as ft  # noqa: E402
import routes  # noqa: E402, F401  (test_tool_availability.py uses it)
from layout import semver  # noqa: E402

NOT_SHOWN = "missing_stage_output"  # what the client reports, not an answer: it could not show the question


def newest(flow):
    """The version a cell starts for a refusal."""
    return max((p.stem for p in (ROOT / "brain" / flow).glob("*.json")), key=semver)


def load(flow, version=None):
    version = version or newest(flow)
    doc = json.loads((ROOT / "brain" / flow / f"{version}.json").read_text("utf-8"))
    return doc, doc["customProperties"]["tamma:catalogSpec"]


def cases(flow, version=None):
    """The flow's cases, which hold for every version of it, and those only this version (its newest) can take: they set
    reply fields an older one does not declare, so they are in fixtures/<flow>-<version>-cases.json. They cannot be in
    expected/brain/<flow>/cases/: the runner records nothing for a flow only others start, so the check refuses a file there."""
    found = json.loads((ROOT / "expected/brain" / flow / "cases.json").read_text("utf-8"))
    own = ROOT / "tests/fixtures" / f"{flow}-{version or newest(flow)}-cases.json"
    more = json.loads(own.read_text("utf-8")) if own.exists() else {}
    assert not found.keys() & more.keys(), "a case is in both files"
    return {**found, **more}


def ruled(output, report):
    """The result after `output.rules`, as tamma's JudgeOutput takes it: the first rule that holds. A bool the stub leaves
    out is true, as in the runner's normal reply. Only the two kinds of rule these flows use."""
    for rule in output.get("rules", []):
        (op, (field, value)), = rule["if"].items()
        if report.get(field, True) is value if op == "is" else report.get(field) in value:
            return rule["result"]
    return report.get(output["result_from"])


def follow(spec, stubs, taken_routes=None):
    """How a run with these stubs ends: (the end, what took it there: result, gate, ask, timed_out or failed; the stages)."""
    stages = {s["stage_id"]: s for s in spec["stages"]}
    order = list(stages)
    visits, counts, path, tries = {}, {}, [], {}

    def stub(sid, kind):
        entry = stubs.get(sid, {})
        if not isinstance(entry, list):
            entry = [entry] * 99
        mine = [e for e in entry if ("receipt" in e) == (kind == "receipt")]
        n = visits[sid, kind] = visits.get((sid, kind), -1) + 1
        return mine[n] if n < len(mine) else {}

    def take(sid, route, by, at=()):
        while True:
            if taken_routes is not None:
                taken_routes.add((sid, *at))
            if route == "next":
                return order[order.index(sid) + 1], by
            if route == "retry":
                return sid, by
            if isinstance(route, str):
                return (route,), by
            if "end" in route:
                return (route["end"],), by
            if "ask" in route:
                ask, a = route["ask"], stub(sid, "answer")
                if a.get("expired"):
                    assert ask.get("timeout") != "none", "a wait without a deadline cannot expire"
                    return ("wait_expired",), "timed_out"
                route, by, at = ask["choices"][a["choice"]], "ask", (*at, a["choice"])
                continue
            loop = route.get("loop")
            for r in route.get("reset", []):
                counts.pop(r, None)
            if loop and counts.get(loop, 0) >= spec["loops"][loop].get("max", 99):
                route, at = route["else"], (*at, "else")
                continue
            counts[loop] = counts.get(loop, 0) + 1
            return route["goto"], by

    at, by = order[0], None
    while isinstance(at, str):
        path.append(at)
        assert len(path) < 50, path
        s, taken = stages[at], stages[at]["routes"]
        if s["kind"] == "gate":
            a = stub(at, "answer")
            key = "timed_out" if a.get("expired") else "failed" if a["choice"] == NOT_SHOWN else a["choice"]
            assert key != "timed_out" or s.get("timeout") != "none", "a gate without a deadline cannot expire"
            at, by = take(at, taken[key], key if key in ("timed_out", "failed") else "gate", (key,))
            continue
        receipt = stub(at, "receipt").get("receipt", {})
        status = receipt.get("status", "succeeded")
        if receipt.get("action_outcome") == "denied":
            key = "denied"
        elif status != "succeeded":
            key = status
        else:
            key = ruled(s["output"], receipt.get("report", {})) or s["result"][0]
        # The cell tries again by itself first, but gives a stage those tries only once: after a choice it gets one.
        if key == "failed" and tries.get(at, 0) < s["max_retries"]:
            tries[at] = tries.get(at, 0) + 1
            continue
        at, by = take(at, taken[key], "result" if status == "succeeded" else key, (key,))
    return at[0], by, path


def ends(spec):
    """Every way a stage of the spec can end the run: (outcome, stage, how it is reached, where). Where is "gate" for a
    choice on the question the stage itself shows, "ask" for one on the question that comes when something went wrong,
    and None when nobody chose."""
    out = []

    def walk(stage, key, route, where):
        if isinstance(route, str):
            if route in ("escalate", "halt", "complete"):
                out.append((route, stage["stage_id"], key, where))
            return
        if "end" in route:
            out.append((route["end"], stage["stage_id"], key, where))
        if "else" in route:
            walk(stage, key, route["else"], where)
        for name, r in route.get("ask", {}).get("choices", {}).items():
            walk(stage, name, r, "ask")  # an end is never the Orchestrator's, whatever the ask says

    for s in spec["stages"]:
        for key, route in s["routes"].items():
            walk(s, key, route, "gate" if key in s.get("choices", {}) else None)
    return out


def reachable(spec, stage, key=None):
    """Every stage the run can still come to after `stage` (after its route `key`)."""
    stages = {s["stage_id"]: s for s in spec["stages"]}
    order, seen = list(stages), set()

    def targets(sid, route):
        if route == "next":
            yield order[order.index(sid) + 1]
        elif route == "retry":
            yield sid
        elif isinstance(route, dict):
            if "goto" in route:
                yield route["goto"]
            for r in [route.get("else"), *route.get("ask", {}).get("choices", {}).values()]:
                yield from targets(sid, r)

    def visit(sid, routes_):
        for to in {t for r in routes_ for t in targets(sid, r)} - seen:
            seen.add(to)
            visit(to, stages[to]["routes"].values())

    visit(stage, [stages[stage]["routes"][key]] if key else stages[stage]["routes"].values())
    return seen


def asks(node):
    """Every ask in the routes of a spec."""
    if isinstance(node, dict):
        if isinstance(node.get("ask"), dict):
            yield node["ask"]
        node = list(node.values())
    if isinstance(node, list):
        for v in node:
            yield from asks(v)


class Contract:
    """The rules both flows keep. A test case of a flow gives FLOW, OUTCOMES, CODES (what the cell sends) and ENGINE."""

    def setUp(self):
        self.doc, self.spec = load(self.FLOW)
        self.stages = {s["stage_id"]: s for s in self.spec["stages"]}

    def test_the_outcomes_are_the_ones_the_cell_reads_and_each_ends_complete(self):
        self.assertEqual(self.spec["outcomes"], {o: "complete" for o in self.OUTCOMES})
        self.assertEqual({e[0] for e in ends(self.spec)}, self.OUTCOMES)

    def test_the_cell_sends_only_codes_and_what_the_client_adds_is_not_required(self):
        inputs = self.doc["customProperties"]["tamma:subflow"]["inputs"]
        self.assertEqual([i["name"] for i in inputs if i["required"]], self.CODES)
        self.assertEqual([i["name"] for i in inputs if not i["required"]], self.ADDED)

    def test_it_starts_with_its_own_read_only_step(self):
        first = self.spec["stages"][0]
        self.assertEqual((first["kind"], first.get("read_only")), ("work", True))
        self.assertFalse(any(k in first for k in ("human_approval_action", "sub_flow", "when")))

    def test_no_step_can_change_anything(self):
        reads = {"read", "grep", "glob", "git_read"}
        for s in self.spec["stages"]:
            self.assertFalse({"call", "after", "action_key", "sub_flow", "for_each"} & s.keys(), s["stage_id"])
            self.assertLessEqual(set(s.get("allowed_tools", [])), reads | {"bash"} if s.get("read_only") else reads, s["stage_id"])

    def test_a_step_is_given_every_stage_its_brief_reads(self):
        """A step sees only the stages in reads_stages. One its brief names but that list leaves out is silently absent."""
        for s in self.spec["stages"]:
            named = set(re.findall(r"`([^`]+)`", s.get("brief", ""))) & set(self.stages)
            if s["kind"] == "work":
                self.assertEqual(named, set(s.get("reads_stages", [])), s["stage_id"])

    def test_every_step_is_read_only(self):
        for s in self.spec["stages"]:
            if s["kind"] == "work":
                self.assertIs(s.get("read_only"), True, s["stage_id"])

    def test_a_wait_for_the_person_has_no_deadline(self):
        for s in self.spec["stages"]:
            self.assertNotIn("timeout_seconds", s)
            self.assertNotIn("timed_out", s["routes"])
            if s["kind"] == "gate":
                self.assertEqual(s.get("timeout"), "none", s["stage_id"])
        self.assertTrue(all(a.get("timeout") == "none" for a in asks(self.spec)))

    def test_no_stage_runs_at_the_end(self):
        for s in self.spec["stages"]:
            self.assertNotIn("finally", s)  # a step after the person's choice would undo that it was theirs

    def test_a_question_that_could_not_be_shown_offers_none_of_its_own_choices(self):
        """The person has not seen what they would be choosing."""
        for s in self.spec["stages"]:
            if s["kind"] == "gate":
                choices = s["routes"]["failed"]["ask"]["choices"]
                self.assertEqual(set(choices), {"again", "leave"}, s["stage_id"])
                self.assertEqual(choices["leave"], {"end": self.LEFT}, s["stage_id"])

    def test_it_is_held_for_the_desktop_that_can_run_it_and_is_off(self):
        self.assertEqual(self.doc["requires"], {"engine": self.ENGINE})
        self.assertIn("refusal-flows", self.doc["customProperties"][ft.BRAIN_KEY])
        self.assertIn("desktop", self.doc["customProperties"]["tamma:pools"])
        self.assertIs(json.loads((ROOT / "enabled.json").read_text("utf-8"))["brain"][self.FLOW], False)
        self.assertIn("refusal-flows", json.loads((ROOT / "engine-features.json").read_text("utf-8"))["features"])

    def test_every_case_ends_as_it_says(self):
        """Each case ends as its name says, after 'ends as'."""
        found = cases(self.FLOW)
        for name, stubs in found.items():
            with self.subTest(case=name):
                self.assertEqual(follow(self.spec, stubs)[0], name.rsplit(" ends as ", 1)[1])
        self.assertEqual({n.rsplit(" ends as ", 1)[1] for n in found}, self.OUTCOMES)

    def test_every_route_and_every_choice_has_a_case(self):
        taken, wanted = set(), set()
        for stubs in cases(self.FLOW).values():
            follow(self.spec, stubs, taken)

        def want(sid, at, route):
            wanted.add((sid, *at))
            if isinstance(route, dict):
                if "else" in route:
                    want(sid, (*at, "else"), route["else"])
                for name, r in route.get("ask", {}).get("choices", {}).items():
                    want(sid, (*at, name), r)

        for s in self.spec["stages"]:
            for key, route in s["routes"].items():
                want(s["stage_id"], (key,), route)
        self.assertEqual(wanted - taken, set())

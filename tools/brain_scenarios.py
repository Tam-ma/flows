"""What each Brain flow version does, run by run, compared with the expected results in expected/brain/.

Every version a person can start runs on tamma's flow runner with a stubbed client: on each protocol with every
step passing, failing, blocked, and recovering after trouble; with sub-flows; and once for each other answer to,
and the expiry of, each question a v3 run asks. check.py calls this at the product's main.

An expected file lists each directive once under "directives" (texts, limits, options) and each receipt under
"receipts", and under "runs" what happened in order, by those names. `check.py --record` rewrites the files, and a check that finds a
difference leaves what it got in actual/brain/ (an artifact of the CI run). Review the difference.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

# What a client that could not do a step reports, over the step's normal outputs.
TROUBLE = {"tests_passed": False, "lint_passed": False, "review_approved": False, "changed": False, "outcome": None,
           "acceptance": {"criteria": 2, "met": 1, "unmet": 1, "untested": 0}}
FAILED = {"receipt": {**TROUBLE, "status": "failed"}}
BLOCKED = {"receipt": {**TROUBLE, "status": "blocked"}}
DENIED = {"receipt": {**TROUBLE, "status": "failed", "action_outcome": "denied"}}
REVISE = {"receipt": {**TROUBLE, "status": "needs_revision"}}
PROFILES = {"pass": [{"receipt": {}}], "fail": FAILED, "blocked": BLOCKED, "denied": DENIED, "recover": [REVISE, FAILED, {"receipt": {}}]}
PROTOCOLS = {"v1": ["--protocol", "v1"], "v2": ["--protocol", "v2"], "v3": ["--protocol", "v3", "--capability", "full_v3"]}
SUB_FLOWS = {"sub-flows": ["--label", "fanout"], "sub-flows, docs": ["--label", "fanout", "--label", "docs"]}
# Each run is a process of its own. Only CI, which has the machine to itself, uses every core.
WORKERS = (os.cpu_count() or 2) if os.environ.get("CI") else 2
# Different in every run, or the number the engine gives a version.
UNSTABLE = {"bookmark_token", "run_id", "workflow_version", "seq", "event_id", "at_ms", "started_at_ms", "updated_at_ms"}
INSTANCES = {"elsa_instance_id", "child_instance_ids"}
REFUSED = ("bridge_error", "422 protocol_v2_required")  # how a flow that needs v2 answers a v1 client


class Broken(Exception):
    """A run that did not work, which is never an expected result."""


def scenarios(has_sub_flows: bool) -> list[tuple[str, list[str], dict]]:
    """(name, runner options, stubbed steps) of the runs that don't depend on what a flow does."""
    runs = [(f"{p}, {profile}", args, {"*": answers}) for p, args in PROTOCOLS.items() for profile, answers in PROFILES.items()]
    if has_sub_flows:
        runs += [(f"v3, {profile}, {name}", PROTOCOLS["v3"] + labels, {"*": answers})
                 for name, labels in SUB_FLOWS.items() for profile, answers in PROFILES.items()]
    return runs


def one_bad_step(passing: list[dict]) -> list[tuple[str, list[str], dict]]:
    """For each step of a passing run: it keeps failing, or keeps rejecting, while the others pass."""
    steps = {e["stage_id"]: e["receipt"] for e in passing if e["type"] == "client.reply" and e["kind"] == "receipt"}
    kinds = [(step, "fails", FAILED) for step in steps]
    kinds += [(step, "rejects", {"receipt": {"review_approved": False}}) for step, r in steps.items() if r.get("review_approved")]
    kinds += [(step, "finds failing tests", {"receipt": {"tests_passed": False}}) for step, r in steps.items() if r.get("tests_passed")]
    return [(f"v3, {step} {what}", PROTOCOLS["v3"], {step: answer}) for step, what, answer in kinds]


def questions(events: list[dict]) -> list[tuple[str, int, dict, str | None]]:
    """(stage, how many times it asked before, the question, the answer it got) for each question of a run."""
    out, count = [], {}
    for e in events:
        decision = e.get("decision") or {}
        if e["type"] == "bridge.directive" and decision.get("kind") == "await_human":
            stage = decision["body"]["stage_id"]
            count[stage] = count.get(stage, -1) + 1
            out.append([stage, count[stage], decision["body"], None])
        elif e["type"] == "client.reply" and e["kind"] == "answer" and out:
            out[-1][3] = e.get("choice")
    return [tuple(q) for q in out]


def follow_ups(name: str, args: list[str], steps: dict, events: list[dict]):
    """The same run again for each other answer to each question it met, and for the expiry of the question."""
    for stage, n, question, given in questions(events):
        again = f"{name}, {stage}" + (f" (time {n + 1})" if n else "")
        for option in question.get("options") or []:
            if option["id"] != given:
                yield f"{again} answered {option['id']}", args, with_answer(steps, stage, n, {"choice": option["id"]})
        yield f"{again} expired", args, with_answer(steps, stage, n, {"expired": True})


def with_answer(steps: dict, stage: str, n: int, answer: dict) -> dict:
    """The same steps, with `answer` to the question `stage` asks after `n` others."""
    entry = steps.get(stage, steps.get("*", {"receipt": {}}))  # a named step no longer gets "*"
    entries = list(entry) if isinstance(entry, list) else [entry] * 50
    entries += [{"receipt": {}}] * (n + 1 - len(entries))
    entries[n] = {**entries[n], **answer}
    return {**steps, stage: entries}


def with_deadlines(definitions: Path, target: Path) -> None:
    """A copy of the flows in which every question has a deadline. Most have none, and then never expire."""
    def walk(value):
        if isinstance(value, dict):
            if str(value.get("type", "")).endswith(".WaitForHumanResponseActivity") and value["timeoutSeconds"]["expression"]["type"] != "Literal":
                value["timeoutSeconds"]["expression"] = {"type": "Literal", "value": 3600}
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
    for f in definitions.glob("*/*.json"):
        doc = json.loads(f.read_bytes())
        walk(doc)
        out = target / f.parent.name / f.name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc), "utf-8")


class Trace:
    """The events of the runs of one flow version, without what differs between two runs of the same thing."""

    def __init__(self):
        self.directives: dict[str, object] = {}
        self.receipts: dict[str, object] = {}

    @staticmethod
    def name(known: dict[str, object], what: str, content) -> str:
        """A short name for this content; the same content always has the same one."""
        n = 1
        while known.setdefault(name := f"{what} #{n}", content) != content:
            n += 1
        return name

    def directive(self, decision: dict, asked: dict[str, int]) -> str:
        return self.name(self.directives, decision.get("body", {}).get("stage_id") or decision["kind"], clean(decision, {}, asked))

    def named(self, value, asked: dict[str, int]):
        if isinstance(value, dict):
            return {k: self.directive(v, asked) if k == "decision" and isinstance(v, dict) else self.named(v, asked) for k, v in value.items()}
        return [self.named(v, asked) for v in value] if isinstance(value, list) else value

    def lines(self, events: list[dict], views: bool) -> list:
        ids: dict[str, str] = {}
        asked = asked_at(events)
        out = []
        for e in events:
            kind = e["type"]
            if kind == "run.started":
                out.append(f"started as {e['protocol_version']}")
            elif kind == "bridge.directive":
                who = "" if e["root"] else f"{e['run_flow_id']}@{e['run_flow_version']}: "
                out.append(f"{who}{self.directive(e['decision'], asked)}" if e.get("decision") else {"error": e["error"]})
            elif kind == "client.reply" and e["kind"] == "receipt":
                name = self.name(self.receipts, f"{e['stage_id']} {e['receipt']['status']}", clean(e["receipt"], {}, asked))
                out.append(f"  -> {name}")
            elif kind == "client.reply":
                out.append(f"  -> {'expired' if e.get('expired') else e.get('choice') or e.get('answer')}")
            elif kind == "bridge.fan_in":
                out.append({"sub-flows ended": clean(e["children"], ids, asked)})
            elif kind in ("bridge.active", "bridge.events") and (views or "error" in e):
                out.append({kind: clean(self.named(e.get("response", e.get("error")), asked), ids, asked)})
            elif kind == "run.finished":
                out.append(f"{e['status']}: {e.get('detail')}")
        return out


def asked_at(value) -> dict[str, int]:
    """When each question was asked, in ms, by its wait id: the earliest time any view gives it."""
    out: dict[str, int] = {}

    def note(wait, at) -> None:
        if wait and at:
            out[wait] = min(at, out.get(wait, at))

    def walk(v) -> None:
        if isinstance(v, dict):
            note(v.get("wait_id"), v.get("at_ms"))
            if isinstance(v.get("decision"), dict):
                note((v["decision"].get("body") or {}).get("wait_id"), v.get("updated_at_ms"))
        for x in v.values() if isinstance(v, dict) else v if isinstance(v, list) else ():
            walk(x)
    walk(value)
    return out


def clean(value, ids: dict[str, str], asked: dict[str, int]):
    """Without what differs in every run. Only named fields, so that every text, hash and reference is compared."""
    if isinstance(value, list):
        return [clean(v, ids, asked) for v in value]
    if not isinstance(value, dict):
        return value
    out = {}
    for k, v in value.items():
        if k in UNSTABLE:
            continue
        if k in INSTANCES:
            def number(i): return ids.setdefault(i, f"<id {len(ids) + 1}>")
            v = [number(i) for i in v] if isinstance(v, list) else number(v) if v else v
        elif k == "wait_id" and v:
            v = re.sub(r"^wait-[0-9a-f]{6,16}$", "<generated>", v)  # shorter when the random id starts with zeros
        elif k == "expires_at_ms":  # to the nearest 10 s, as asking takes a moment
            k, v = "expires", f"after {round((v - asked[value['wait_id']]) / 10_000) * 10} s" if v else "never"
        else:
            v = clean(v, ids, asked)
        out[k] = v
    return out


def run_version(runner: list[str], definitions: Path, flow: str, version: str, cases: dict, pool: ThreadPoolExecutor) -> dict:
    """What this version does in every scenario. `definitions` has to be a folder of that name."""
    requires = json.loads((definitions / flow / f"{version}.json").read_bytes()).get("requires") or {}
    done: dict[str, list[dict]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        expiring = Path(tmp) / "definitions"
        with_deadlines(definitions, expiring)

        def run(job: tuple[int, tuple[str, list[str], dict]]) -> list[dict]:
            n, (name, args, steps) = job
            f = Path(tmp) / f"stubs-{n}.json"
            f.write_text(json.dumps({"steps": steps}), "utf-8")
            folder = expiring if name.endswith(" expired") else definitions
            r = subprocess.run([*runner, "dry-run", "--definition", str(folder / flow / f"{version}.json"), "--views",
                                "--stubs", str(f), *args],
                               cwd=tmp, capture_output=True, timeout=300)  # it leaves lock files where it runs
            events = [json.loads(x) for x in r.stdout.splitlines() if x.startswith(b"{")]
            end = events[-1] if events else {}
            worked = (end.get("status"), r.returncode) == ("finished", 0) or (
                name.startswith("v1") and (end.get("status"), end.get("detail"), r.returncode) == (*REFUSED, 4))
            if end.get("type") != "run.finished" or not worked or any(e["type"] == "stub.undeclared" for e in events):
                raise Broken(f"{name}: exit {r.returncode}, {end.get('status')} ({end.get('detail')}): "
                             f"{r.stderr.decode(errors='replace')[-1000:]}")
            return events

        def run_all(jobs: list) -> None:
            running = [pool.submit(run, job) for job in enumerate(jobs, len(done))]
            wait(running)  # all of them, also when one fails: they use the temp folder
            done.update((job[0], f.result()) for job, f in zip(jobs, running))

        sub_flows = bool(requires.get("flows"))
        jobs = scenarios(sub_flows)
        run_all(jobs)
        # v1 has limits of its own, but some flows refuse it.
        protocols = [p for p in ("v1", "v3") if done[f"{p}, pass"][-1]["status"] == "finished"]
        more = [(f"{p}, {name}", PROTOCOLS[p], steps) for p in protocols for name, steps in cases.items()]
        if sub_flows:
            more += [(f"{p}, {name}, {what}", PROTOCOLS[p] + labels, steps)
                     for p in protocols for what, labels in SUB_FLOWS.items() for name, steps in cases.items()]
        more += one_bad_step(done["v3, pass"])
        run_all(more)
        run_all([again for name, args, steps in jobs + more if name.startswith("v3")
                 for again in follow_ups(name, args, steps, done[name])])
    trace = Trace()
    runs = {name: trace.lines(events, views=re.fullmatch(r"v[123], pass(, sub-flows)?", name) is not None)
            for name, events in done.items()}
    return {"directives": trace.directives, "receipts": trace.receipts, "runs": runs}


def text(result: dict) -> str:
    return json.dumps(result, indent=1, ensure_ascii=False) + "\n"


def flow_list(manifest: dict) -> tuple[dict[str, dict[str, list[str]]], list[str], list[str]]:
    """(the pools each version lists, the flows the bridge starts, what is wrong) of a runner's manifest."""
    pools: dict[str, dict[str, list[str]]] = {}
    for f in manifest["flows"]:
        pools.setdefault(f["flow_id"], {})[f["version"]] = f["pools"]
    missing = [f"the bridge starts {r['workflow_id']}, and no flow here is {r['flow_id']}"
               for r in manifest["roots"] + manifest["children"] if r["flow_id"] not in pools]
    return pools, [r["flow_id"] for r in manifest["roots"]], missing


def starts_alone(runner: list[str], definitions: Path, flow: str) -> bool:
    """Whether the runner starts this flow by itself. Its manifest lists only the bridge's first seven roots; the
    flows of tamma's catalog are roots too, and only the runner knows which."""
    version = sorted(p.stem for p in (definitions / flow).glob("*.json"))[-1]
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([*runner, "dry-run", "--definition", str(definitions / flow / f"{version}.json")],
                           cwd=tmp, capture_output=True, timeout=300)
    events = [json.loads(x) for x in r.stdout.splitlines() if x.startswith(b"{")]
    end = events[-1] if events else {}
    if end.get("type") != "run.finished":
        raise Broken(f"{flow}: exit {r.returncode} and no end: {r.stderr.decode(errors='replace')[-1000:]}")
    if (end.get("status") == "not_a_root") != (r.returncode == 2):  # the runner's own word for it, both ways
        raise Broken(f"{flow}: exit {r.returncode} with {end.get('status')}")
    return end.get("status") != "not_a_root"


def probe_roots(runner: list[str], definitions: Path, flows: list[str]) -> tuple[list[str], list[str], list[str]]:
    """(the flows the runner starts by itself, those it says only another flow starts, what broke)."""
    def probe(flow: str) -> bool | str:
        try:
            return starts_alone(runner, definitions, flow)
        except (Broken, subprocess.TimeoutExpired, ValueError) as e:  # ValueError: output that is not JSON
            return f"{flow}: {e}" if isinstance(e, ValueError) else str(e)
    alone, not_alone, broken = [], [], []
    with ThreadPoolExecutor(WORKERS) as probes:
        for flow, said in zip(flows, probes.map(probe, flows)):
            (broken if isinstance(said, str) else alone if said else not_alone).append(said if isinstance(said, str) else flow)
    return alone, not_alone, broken


def check(runner: list[str], definitions: Path, expected: Path, actual: Path, record: bool, part: str = "") -> tuple[list[str], list[str]]:
    """(what is wrong, what differs from the expected results or has none yet), as text to show. The new results go to
    `actual`; with `record` the expected ones are rewritten instead. `part` is one version to run, as id@version, or
    "checks" for all but the runs; without it, everything."""
    if not os.environ.get("CI") and shutil.which("nice"):
        runner = ["nice", "-n", "15", *runner]
    r = subprocess.run([*runner, "manifest", "--flows", str(definitions)], capture_output=True, timeout=300)
    if r.returncode:
        return [f"manifest: exit {r.returncode}: {r.stderr.decode(errors='replace')[-1000:]}"], []
    manifest = json.loads(r.stdout)
    pools, roots, wrong = flow_list(manifest)
    # What the runner itself says only another flow starts. A part that runs nothing has to be one of these.
    started_by_others = {c["flow_id"] for c in manifest["children"]}
    whole = part in ("", "checks")
    candidates = set(pools) if whole else {part.partition("@")[0]} & set(pools)
    alone, not_alone, broken = probe_roots(runner, definitions, sorted(candidates - set(roots)))
    roots += alone
    started_by_others |= set(not_alone)
    wrong += broken
    results = {"pools.json": pools} if whole else {}
    shutil.rmtree(actual, ignore_errors=True)  # an earlier check's
    versions = [(flow, version) for flow in sorted(set(roots) & set(pools)) for version in pools[flow]]
    known = {"pools.json"} | {f"{flow}/{version}.json" for flow, version in versions}
    if part:
        versions = [v for v in versions if "@".join(v) == part]
        flow, _, version = part.partition("@")
        if not whole and version not in pools.get(flow, {}):
            wrong.append(f"{part}: the runner does not list it")
        elif not whole and not versions and flow in started_by_others:
            print(f"{part}: only other flows start it, so it runs in their jobs", file=sys.stderr)
        elif not whole and not versions:
            wrong.append(f"{part}: runs nothing, and the runner does not say that only other flows start it")
    with ThreadPoolExecutor(WORKERS) as pool, ThreadPoolExecutor(max(1, len(versions))) as flows:
        def one(job: tuple[str, str]) -> dict | str:
            flow, version = job
            extra = expected / flow / "cases.json"
            cases = json.loads(extra.read_bytes()) if extra.exists() else {}
            try:
                return run_version(runner, definitions, flow, version, cases, pool)
            except (Broken, subprocess.TimeoutExpired) as e:
                return f"{flow}@{version}, {e}"
        for (flow, version), result in zip(versions, flows.map(one, versions)):
            if isinstance(result, str):
                wrong.append(result)
                continue
            results[f"{flow}/{version}.json"] = result
            print(f"{flow}@{version}: {len(result['runs'])} scenarios", file=sys.stderr, flush=True)
    different = []
    for name, result in results.items():
        f, got = expected / name, text(result)
        want = f.read_text("utf-8") if f.exists() else None
        if want == got:
            continue
        to = (expected if record else actual) / name
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(got.encode())
        if record:
            continue
        if want is None:
            different.append(f"{f} does not exist; record it")
        else:
            lines = difflib.unified_diff(want.splitlines(), got.splitlines(), f"{f} (expected)", "this run", lineterm="", n=2)
            different.append("\n".join(list(lines)[:80]))
    if whole:
        kept = {expected / name for name in known} | set(expected.glob("*/cases.json"))
        wrong += [f"{f} belongs to no flow version" for f in sorted(set(expected.rglob("*.json")) - kept)]
    return wrong, different

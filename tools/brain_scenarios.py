"""What each Brain flow version does, run by run, compared with the expected results in expected/brain/.

Every version a person can start runs on tamma's flow runner with a stubbed client: on each protocol with every
step passing, failing, blocked, and recovering after trouble; with sub-flows; and once for each other answer to,
and the expiry of, each question a v3 run asks. check.py calls this at the product's main.

Each run also passes its steps' outputs on as a real Desktop would, which is none but what tools/step_outputs.py
lists: the stubbed client has no output to pass, and a step that needs an earlier output Desktop would not pass
it is a note of the check, not a silent pass.

The stand-in also refuses every call a step sends whose type the real gateway or Desktop doesn't know, by their
published protocol files at their released commits (flows.json): `known_calls`. A Full run passes both, so a type
counts only when both list it. A version that sends another type fails the check, unless the flow is disabled
(enabled.json) or the pins keep the version inactive (engine-features.json, check.held_brain): then it is a note. So is a call type EXCUSED names for a flow, whose path with it is being fixed.

An expected file lists each directive once under "directives" (texts, limits, options) and each receipt under
"receipts", and under "runs" what happened in order, by those names. `check.py --record` rewrites the files, and a check that finds a
difference leaves what it got in actual/brain/ (an artifact of the CI run). Review the difference.
"""
from __future__ import annotations

import difflib
import hashlib
import http.client
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import step_outputs
from layout import clean_env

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
INSTANCES = {"elsa_instance_id", "child_instance_ids", "child_run_id"}
REFUSED = ("bridge_error", "422 protocol_v2_required")  # how a flow that needs v2 answers a v1 client


INPUTS = "$inputs"  # in a case: the flow's inputs to start with, as the runner's --input. No stage id has a $.
CAPABILITIES = "$capabilities"  # in a case: what the client declares besides its protocol's, as the runner's --capability


def started(case: dict) -> tuple[list[str], dict]:
    """(the runner options, the stubbed steps) of a case."""
    inputs = case.get(INPUTS) or {}
    options = [x for k, v in inputs.items() for x in ("--input", f"{k}={v}")]
    options += [x for c in case.get(CAPABILITIES) or [] for x in ("--capability", c)]
    return options, {k: v for k, v in case.items() if k not in (INPUTS, CAPABILITIES)}


# The published protocol files that list the call types, in each product's repository.
PROTOCOL_FILES = {"desktop": ("shared", "crates/tamma-brain-client/src/protocol.rs"),
                  "gateway": ("lite", "schemas/flows/v1/lite-catalog.json")}


def desktop_call_types(protocol_rs: str) -> set[str]:
    """The call types Desktop's client reads: ExactCall::kind in tamma-brain-client's protocol.rs."""
    i = protocol_rs.find("impl ExactCall")
    body = protocol_rs[i:protocol_rs.find("\n}", i)] if i >= 0 else ""
    return set(re.findall(r'ExactCall::\w+[^=]*=>\s*"([a-z_]+)"', body))


def gateway_call_types(catalog_json: str) -> set[str]:
    """The call types the gateway relays: the `actions` of its published Lite catalog."""
    return {a["id"] for a in json.loads(catalog_json).get("actions") or [] if isinstance(a, dict) and isinstance(a.get("id"), str)}


def fetch(repository: str, commit: str, path: str) -> str:
    """A file of a public product repository at a commit. Never a clone: nothing local is changed."""
    url = f"https://raw.githubusercontent.com/{repository}/{commit}/{path}"
    for wait_seconds in (2, 8, 20, None):  # the host answers 503 or 429 when busy
        try:
            with urllib.request.urlopen(url, timeout=60) as r:  # noqa: S310 (a fixed https host)
                return r.read().decode("utf-8")
        except (OSError, http.client.HTTPException) as e:  # URLError and HTTPError are OSErrors
            code = getattr(e, "code", None)
            if wait_seconds is None or (code is not None and code != 429 and code < 500):
                raise
            print(f"fetching {path} failed ({e}), trying again in {wait_seconds}s", file=sys.stderr)
            time.sleep(wait_seconds)


def known_calls(layout: dict, read=fetch) -> set[str]:
    """The call types both the released gateway and the released Desktop know, read from their protocol files."""
    got = {}
    for who, (source, path) in PROTOCOL_FILES.items():
        tool = layout["sources"][source]["tooling"]
        text = read(tool["repository"], tool["released"], path)
        got[who] = desktop_call_types(text) if who == "desktop" else gateway_call_types(text)
        if not got[who]:
            raise ValueError(f"no call types in {tool['repository']} {path} at {tool['released'][:12]}")
    return got["desktop"] & got["gateway"]


def refused(events: list[dict], known: set[str]) -> list[tuple[str, str]]:
    """(call type, what) for each step of a run that sends a call type the real gateway or Desktop doesn't know."""
    out = []
    for e in events:
        decision = e.get("decision") if e.get("type") == "bridge.directive" else None
        if isinstance(decision, dict) and decision.get("kind") == "execute":
            body = decision.get("body") or {}
            for c in body.get("exact_calls") or []:
                kind = c.get("type") if isinstance(c, dict) else None
                if kind not in known:
                    who = "" if e.get("root", True) else f"{e.get('run_flow_id')}@{e.get('run_flow_version')}: "
                    out.append((kind, f"{who}step {body.get('stage_id', '')} sends {kind}, which the released gateway or Desktop doesn't know"))
    return list(dict.fromkeys(out))


# Enabled flows whose rare path with this call type breaks, and is being fixed: file_issue on a deferred review
# finding, which tamma-brain's gateway is adding.
EXCUSED = {f: {"file_issue"} for f in ("desktop-coding", "desktop-issue-cycle", "desktop-debug")}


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


def questions(events: list[dict]) -> list[tuple[str, int, dict, str | None, str | None, int]]:
    """(stage, how many times it asked before, the question, the answer it got, the flow that asked, how many times that
    flow's stage asked before) for each question of a run. The answer is "expired" when its deadline passed."""
    out, count, per = [], {}, {}
    for e in events:
        decision = e.get("decision") or {}
        if e["type"] == "bridge.directive" and decision.get("kind") == "await_human":
            stage, flow = decision["body"]["stage_id"], e.get("run_flow_id")
            count[stage] = count.get(stage, -1) + 1
            per[flow, stage] = per.get((flow, stage), -1) + 1
            out.append([stage, count[stage], decision["body"], None, flow, per[flow, stage]])
        elif e["type"] == "client.reply" and e["kind"] == "answer" and out and e.get("stage_id", out[-1][0]) == out[-1][0]:
            out[-1][3] = "expired" if e.get("expired") else e.get("choice")  # an answer to a question no line showed is no answer to this one
    return [tuple(q) for q in out]


def follow_ups(name: str, args: list[str], steps: dict, events: list[dict]):
    """The same run again for each other answer to each question it met, and for the expiry of a question that has
    a deadline. A question without one never expires, so its expiry is no run of the flow."""
    bare: dict[str, int] = {}  # the questions of each stage the runner answers by the stage id, as it counts them
    for stage, n, question, given, flow, m in questions(events):
        if answer_key(steps, stage, flow) == stage:
            bare[stage] = bare.get(stage, -1) + 1
            m = bare[stage]
        again = f"{name}, {stage}" + (f" (time {n + 1})" if n else "")
        for option in question.get("options") or []:
            if option["id"] != given:
                yield (f"{again} answered {option['id']}", args, with_answer(steps, stage, n, {"choice": option["id"]}, flow, m),
                       (stage, n, option["id"]))
        if question.get("expires_at_ms"):
            yield f"{again} expired", args, with_answer(steps, stage, n, {"expired": True}, flow, m), (stage, n, "expired")


def not_as_named(events: list[dict], stage: str, n: int, want: str) -> str | None:
    """Why a follow-up run did not answer as its name says: the question `stage` asks after `n` others got another
    answer, or none; None when it got `want`."""
    for s, k, _, given, flow, _ in questions(events):
        if (s, k) == (stage, n):
            if given == want:
                return None
            return (f"{f'{flow}/' if flow else ''}{stage} (question {n + 1}) was to be answered {want}, but the run "
                    f"answered {given or 'nothing'}")
    return f"{stage} (question {n + 1}) was to be answered {want}, but the run did not ask it"


def answer_key(steps: dict, stage: str, flow: str | None) -> str:
    """The key of `steps` the runner answers this flow's stage by: `<flow>/<stage>` wins over the stage id (tamma's
    FlowRunner README, "Stub overrides")."""
    return f"{flow}/{stage}" if flow and f"{flow}/{stage}" in steps else stage


def with_answer(steps: dict, stage: str, n: int, answer: dict, flow: str | None = None, m: int | None = None) -> dict:
    """The same steps, with `answer` to the question `stage` asks after `n` others: under the key the runner reads for
    `flow`'s stage, where it is the question after `m` others that key answers."""
    key = answer_key(steps, stage, flow)
    n = m if m is not None else n
    entry = steps.get(key, steps.get("*", {"receipt": {}}))  # a named step no longer gets "*"
    entries = list(entry) if isinstance(entry, list) else [entry] * 50
    entries += [{"receipt": {}}] * (n + 1 - len(entries))
    given = {k: v for k, v in entries[n].items() if k not in ("choice", "answer", "expired")}  # the answer replaces the case's
    entries[n] = {**given, **answer}
    return {**steps, key: entries}


def unanswered(steps: dict, events: list[dict]) -> list[str]:
    """Each answer `steps` gives a question the run asked that is not the answer the run recorded: a stub the runner
    never read, so the run's name or its case would say what did not happen."""
    asked = questions(events)
    stages = {q[0] for q in asked}
    wrong = []
    for key, entry in steps.items():
        flow, _, stage = key.rpartition("/")
        if key == "*" or stage not in stages:
            continue
        mine = [q for q in asked if q[0] == stage and (q[4] == flow if flow else answer_key(steps, stage, q[4]) == stage)]
        entries = entry if isinstance(entry, list) else [entry]
        if not flow and not mine and any(isinstance(e, dict) and ("choice" in e or "expired" in e) for e in entries):
            others = sorted({f"{q[4]}/{stage}" for q in asked if q[0] == stage})
            wrong.append(f"{stage} is answered under its stage id, which the runner does not read where it was asked "
                         f"({', '.join(others)} is named)")
        for i, q in enumerate(mine):
            e = (entry[i] if i < len(entry) else None) if isinstance(entry, list) else entry
            want = None if not isinstance(e, dict) else "expired" if e.get("expired") else e.get("choice")
            if want is not None and q[3] != want:
                where = f"{q[4]}/{stage}" if q[4] and flow else stage
                wrong.append(f"{where} (question {i + 1}) was to be answered {want}, but the run answered {q[3] or 'nothing'}")
    return wrong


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
        elif k == "refusal_id" and v:
            v = re.sub(r"^rf-[0-9a-f]{16}$", "<generated>", v)  # the engine makes it from the run's own id
        elif k == "expires_at_ms":  # to the nearest 10 s, as asking takes a moment
            k, v = "expires", f"after {round((v - asked[value['wait_id']]) / 10_000) * 10} s" if v else "never"
        else:
            v = clean(v, ids, asked)
        out[k] = v
    return out


def step_findings(events: list[dict], flow: str, version: str, readings: dict) -> list[str]:
    """What the steps of one run read from earlier steps that a real Desktop would not pass them. Each flow run
    (the root, each sub-flow) keeps its own outputs."""
    runs: dict[tuple, list[step_outputs.Step]] = {}
    for e in events:
        decision = e.get("decision") if e["type"] == "bridge.directive" else None
        if not isinstance(decision, dict) or decision.get("kind") != "execute":
            continue
        body = decision.get("body") or {}
        who = (flow, version, "") if e.get("root", True) else (e.get("run_flow_id"), e.get("run_flow_version"), e.get("elsa_instance_id"))
        ai = any(c.get("type") == "provider_turn" for c in body.get("exact_calls") or [])
        earlier = [s.stage for s in runs.get(who, [])]
        runs.setdefault(who, []).append(step_outputs.step(
            body.get("stage_id", ""), body.get("role", ""), body.get("brief"), ai, body.get("reads_stages"),
            readings.get(f"brain/{who[0]}/{who[1]}"), filled=step_outputs.fills(body, earlier)))
    return [("" if who[0] == flow else f"{who[0]}@{who[1]}: ") + step_outputs.text(f)
            for who, steps in runs.items() for f in step_outputs.run_findings(steps)]


def run_code() -> str:
    """The code that decides which runs a version gets and how they are started; not what is made of their events."""
    code = [inspect.getsource(f) for f in (scenarios, one_bad_step, questions, follow_ups, not_as_named, answer_key,
                                                       with_answer, unanswered, runs_of, started)]
    # In the order they are written: the scenarios follow it, and so do the names and numbers in their results.
    return json.dumps([code, TROUBLE, PROFILES, PROTOCOLS, SUB_FLOWS, REFUSED, INPUTS, CAPABILITIES])


def engine_id(runner: Path) -> str:
    """What a built runner is, by its files. tamma's runner builds to the same bytes from the same code wherever it is
    built (check.build_runner), except two files that name the folder."""
    h = hashlib.sha256()
    for f in sorted(f for f in runner.rglob("*") if f.is_file() and ".staticwebassets." not in f.name):
        h.update(f"{f.relative_to(runner).as_posix()}\0".encode() + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def memo_key(engine: str, definitions: Path, flow: str, version: str, cases: dict) -> str:
    """What decides the events of a version's runs: the engine (engine_id), the code that starts the runs, the
    version, its cases, and every version of the flows it may start, and of those they may start, and so on."""
    h = hashlib.sha256(json.dumps([engine, flow, version, cases, run_code()]).encode())
    seen, todo, files = set(), [definitions / flow / f"{version}.json"], set()
    while todo:
        f = todo.pop()
        if f in files:
            continue
        files.add(f)
        for child in (json.loads(f.read_bytes()).get("requires") or {}).get("flows") or {}:
            if child not in seen:
                seen.add(child)
                todo += sorted((definitions / child).glob("*.json"))
    for f in sorted(files, key=lambda f: (f.parent.name, f.name)):
        h.update(f"{f.parent.name}/{f.name}\0".encode() + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def run_version(runner: list[str], definitions: Path, flow: str, version: str, cases: dict, pool: ThreadPoolExecutor,
                readings: dict | None = None, memo: tuple[Path, str] | None = None,
                known: set[str] | None = None) -> tuple[dict, list[str], list[tuple[str, str]]]:
    """(what this version does in every scenario, what its steps read that a real Desktop would not pass them, the
    calls the stand-in refuses: `refused`, by `known`, when given). `definitions` has to be a folder of that name. With
    `memo` (a folder, the engine's id) the runs' events are kept there, and the same inputs at the same engine are not
    run again: everything after the runs still is."""
    requires = json.loads((definitions / flow / f"{version}.json").read_bytes()).get("requires") or {}
    kept = memo[0] / f"{memo_key(memo[1], definitions, flow, version, cases)}.json" if memo else None
    done: dict[str, list[dict]] = json.loads(kept.read_bytes()) if kept and kept.exists() else {}
    if done:
        kept.touch()  # CI drops what no run used for a week
    else:
        done = runs_of(runner, definitions, flow, version, cases, pool, requires)
        if kept:
            kept.parent.mkdir(parents=True, exist_ok=True)
            kept.write_text(json.dumps(done), "utf-8")
    trace = Trace()
    runs = {name: trace.lines(events, views=re.fullmatch(r"v[123], pass(, sub-flows)?", name) is not None)
            for name, events in done.items()}
    found = dict.fromkeys(f for events in done.values() for f in step_findings(events, flow, version, readings or {}))
    if f"brain/{flow}/{version}" not in (readings or {}):
        found = {"no reading in review/step-reads.json; its steps are judged by their briefs' wording": None, **found}
    refusals = dict.fromkeys(r for events in done.values() for r in refused(events, known)) if known is not None else {}
    return ({"directives": trace.directives, "receipts": trace.receipts, "runs": runs}, [f"{flow}@{version}: {f}" for f in found],
            [(kind, f"{flow}@{version}: {r}") for kind, r in refusals])


_BATCHES: dict[tuple[str, ...], bool] = {}
_ASKING = threading.Lock()  # each version's thread asks; the runner is asked once
# One batch at a time, each running WORKERS side by side: as many runs at once as one process a run had.
_ONE_BATCH = threading.Lock()


def redact(text: str) -> str:
    """Runner output for a message, without the value of any secret-looking variable this process has."""
    for name, value in os.environ.items():
        if len(value) >= 8 and re.search(r"TOKEN|SECRET|KEY|PASSWORD|CREDENTIAL", name, re.I):
            text = text.replace(value, f"<{name}>")
    return text


def batches(runner: list[str]) -> bool:
    """Whether this runner has the batch command (tamma#801): many runs in one process, each with its own output."""
    key = tuple(runner)
    with _ASKING:
        return _BATCHES[key] if key in _BATCHES else _ask(runner, key)


def _ask(runner: list[str], key: tuple[str, ...]) -> bool:
    """An empty batch: exit 0 with the command, and the runner's usage error naming it without. Anything else is a
    runner that does not work, never a reason to run another way."""
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run([*runner, "batch", "--out", str(Path(tmp) / "out")], input=b"", cwd=tmp,
                           env=clean_env(), capture_output=True, timeout=120)
    err = r.stderr.decode(errors="replace")
    if r.returncode not in (0, 2) or (r.returncode == 2 and "unknown command 'batch'" not in err):
        raise Broken(redact(f"the runner's batch command: exit {r.returncode}: {err}")[-1500:])
    _BATCHES[key] = r.returncode == 0
    print("brain: " + ("the runs of each round go through the runner's batch command" if _BATCHES[key]
                           else "this runner has no batch command; one process a run"), file=sys.stderr)
    return _BATCHES[key]


def runs_of(runner: list[str], definitions: Path, flow: str, version: str, cases: dict, pool: ThreadPoolExecutor,
            requires: dict) -> dict[str, list[dict]]:
    """The events of every scenario of a version, by scenario."""
    done: dict[str, list[dict]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        def args_of(n: int, name: str, args: list[str], steps: dict) -> list[str]:
            f = Path(tmp) / f"stubs-{n}.json"
            f.write_text(json.dumps({"steps": steps}), "utf-8")
            return ["dry-run", "--definition", str(definitions / flow / f"{version}.json"), "--views", "--stubs", str(f), *args]

        def judge(name: str, code: int, out: bytes, err: str, steps: dict) -> list[dict]:
            events = [json.loads(x) for x in out.splitlines() if x.startswith(b"{")]
            end = events[-1] if events else {}
            worked = (end.get("status"), code) == ("finished", 0) or (
                name.startswith("v1") and (end.get("status"), end.get("detail"), code) == (*REFUSED, 4))
            if end.get("type") != "run.finished" or not worked or any(e["type"] == "stub.undeclared" for e in events):
                raise Broken(redact(f"{name}: exit {code}, {end.get('status')} ({end.get('detail')}): {err}")[-1500:])
            wrong = unanswered(steps, events)
            if wrong:  # names and stage ids only: no runner output
                raise Broken(f"{name}: " + "; ".join(wrong))
            return events

        def run(job: tuple[int, tuple[str, list[str], dict]]) -> list[dict]:
            n, (name, args, steps) = job
            r = subprocess.run([*runner, *args_of(n, name, args, steps)],
                               cwd=tmp, env=clean_env(), capture_output=True, timeout=300)  # it leaves lock files where it runs
            return judge(name, r.returncode, r.stdout, r.stderr.decode(errors="replace"), steps)

        def run_batch(jobs: list[tuple[int, tuple[str, list[str], dict]]]) -> list[list[dict] | Broken]:
            """The runs in one runner process (its batch command), which starts the engine once for all of them."""
            out = Path(tmp) / f"batch-{jobs[0][0]}"
            lines = "".join(json.dumps({"id": f"r{n}", "args": args_of(n, *job)}) + "\n" for n, job in jobs)
            with _ONE_BATCH:
                r = subprocess.run([*runner, "batch", "--out", str(out), "--parallel", str(WORKERS)], input=lines.encode(),
                                   cwd=tmp, env=clean_env(), capture_output=True, timeout=300 + 60 * len(jobs))
            if r.returncode:
                raise Broken(redact(f"batch: exit {r.returncode}: {r.stderr.decode(errors='replace')}")[-1500:])
            ends: dict[str, dict] = {}
            for e in (json.loads(x) for x in r.stdout.splitlines() if x.startswith(b"{")):
                if e.get("id") in ends or e.get("id") not in {f"r{n}" for n, _ in jobs}:  # each run ends once
                    raise Broken(redact(f"batch: a line for {e.get('id')!r}, which is not one run of this batch or has one already")[:300])
                ends[e["id"]] = e
            results: list[list[dict] | Broken] = []
            for n, (name, _, steps) in jobs:
                end, f = ends.get(f"r{n}"), out / f"r{n}.jsonl"
                try:
                    if end is None or not f.is_file():
                        raise Broken(f"{name}: the batch says nothing of this run")
                    results.append(judge(name, end["exit"], f.read_bytes(), end.get("stderr") or "", steps))
                except Broken as e:
                    results.append(e)
            return results

        def run_all(jobs: list) -> None:
            if not jobs:
                return
            numbered = list(enumerate(jobs, len(done)))
            if batches(runner):
                results = pool.submit(run_batch, numbered).result()
            else:
                running = [pool.submit(run, job) for job in numbered]
                wait(running)  # all of them, also when one fails: they use the temp folder
                results = [f.exception() or f.result() for f in running]
            for (_, (name, _, _)), result in zip(numbered, results):
                if isinstance(result, BaseException):
                    raise result
                done[name] = result

        sub_flows = bool(requires.get("flows"))
        jobs = scenarios(sub_flows)
        run_all(jobs)
        # v1 has limits of its own, but some flows refuse it.
        protocols = [p for p in ("v1", "v3") if done[f"{p}, pass"][-1]["status"] == "finished"]
        cases = {name: started(case) for name, case in cases.items()}
        more = [(f"{p}, {name}", PROTOCOLS[p] + inputs, steps) for p in protocols for name, (inputs, steps) in cases.items()]
        if sub_flows:
            more += [(f"{p}, {name}, {what}", PROTOCOLS[p] + labels + inputs, steps)
                     for p in protocols for what, labels in SUB_FLOWS.items() for name, (inputs, steps) in cases.items()]
        more += one_bad_step(done["v3, pass"])
        run_all(more)
        again = [a for name, args, steps in jobs + more if name.startswith("v3") for a in follow_ups(name, args, steps, done[name])]
        run_all([a[:3] for a in again])
        for name, _, _, (stage, n, want) in again:
            why = not_as_named(done[name], stage, n, want)
            if why:  # names and stage ids only: no runner output
                raise Broken(f"{name}: {why}")
    return done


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


def sub_flow(definitions: Path, flow: str, version: str) -> bool:
    """A version only other flows start: customProperties["tamma:subflow"] (tamma#817, BrainFlowFile.OnlyForFlows)."""
    try:
        doc = json.loads((definitions / flow / f"{version}.json").read_bytes())
        return "tamma:subflow" in (doc.get("customProperties") or {})
    except (OSError, ValueError, AttributeError):
        return False


def check(runner: list[str], definitions: Path, expected: Path, actual: Path, record: bool, only=None,
          readings: dict | None = None, memo: tuple[Path, str] | None = None, calls: set[str] | None = None,
          held: set[str] = frozenset(), excused: dict[str, set[str]] | None = None,
          waiting: dict[str, list[str]] | None = None, whole: bool = True,
          coded: set[str] | frozenset = frozenset(),
          elsewhere: set[str] | frozenset = frozenset()) -> tuple[list[str], list[str], list[str]]:
    """(what is wrong, what differs from the expected results or has none yet, notes), as text to show. The new
    results go to `actual`; with `record` the expected ones are rewritten instead. `only` is the versions to run, as
    id@version; without it, every one. The list of pools and the files of expected/ are checked either way. The notes
    are the steps that read an earlier step's output a real Desktop would not pass them, by `readings`
    (step_outputs.load_readings()). `memo` is run_version's. With `calls` (known_calls()), a call of another type is
    refused: wrong, or a note for a flow in `held` (disabled), for a version `waiting` (id@version: what the pins
    lack for it) keeps inactive, or for a call type `excused` names for its flow. With `whole` false this is one part
    of a check split by version (check.SHARDS), and another part checks what belongs to no one version: the flows the
    bridge starts, pools.json, and the files of expected/ that belong to no version. `coded` is tamma's coded flows
    (RootWorkflows and ChildWorkflows, action_keys.coded_in_tamma) at the commit the runner is built from. `elsewhere`
    are versions (id@version) not placed here because another run checks them (check.py's run at Brain's next): their
    files of expected/ belong to a version all the same."""
    if not os.environ.get("CI") and shutil.which("nice"):
        runner = ["nice", "-n", "15", *runner]
    r = subprocess.run([*runner, "manifest", "--flows", str(definitions)], env=clean_env(), capture_output=True, timeout=300)
    if r.returncode:
        return [f"manifest: exit {r.returncode}: {r.stderr.decode(errors='replace')[-1000:]}"], [], []
    manifest = json.loads(r.stdout)
    pools, roots, wrong = flow_list(manifest)
    if not whole:
        wrong = []
    # What the runner itself says only another flow starts. A part that runs nothing has to be one of these.
    started_by_others = {c["flow_id"] for c in manifest["children"]}
    results = {"pools.json": pools} if whole else {}
    shutil.rmtree(actual, ignore_errors=True)  # an earlier check's
    # tamma's runner (since #817) sorts a catalog flow into roots or children by its newest version, but runs each
    # version by its own file: one with tamma:subflow ends alone as not_a_root, any other runs. A coded flow is sorted
    # by tamma's code, never by its file (BrainCellFlowRegistry.IsOnlyForFlows): a coded root runs every version alone,
    # even one tamma also lists as a child (desktop-coding), and a coded child that is no root (desktop-subtask) none.
    def only_for_flows(flow: str, version: str) -> bool:
        return flow not in roots if flow in coded else sub_flow(definitions, flow, version)

    catalog_children = {f for f in started_by_others - set(coded) for v in pools.get(f, {}) if sub_flow(definitions, f, v)}
    versions = [(flow, version) for flow in sorted((set(roots) | catalog_children) & set(pools)) for version in pools[flow]
                if not only_for_flows(flow, version)]
    runs = set(versions)
    known = ({"pools.json"} | {f"{flow}/{version}.json" for flow, version in versions}
             | {"/".join(v.partition("@")[::2]) + ".json" for v in elsewhere})
    if only is not None:
        only = sorted(set(only))
        versions = [v for v in versions if "@".join(v) in only]
    # Every version named, or with none named every one here, is one the runner lists, and runs or is only started by
    # other flows.
    for name in only if only is not None else sorted(f"{f.parent.name}@{f.stem}" for f in definitions.glob("*/*.json")):
        flow, _, version = name.partition("@")
        if version not in pools.get(flow, {}):
            wrong.append(f"{name}: the runner does not list it")
        elif (flow, version) in runs:
            continue
        elif flow in started_by_others or only_for_flows(flow, version):
            if only is not None:
                print(f"{name}: only other flows start it, so it runs in the flows that start it", file=sys.stderr)
        else:
            wrong.append(f"{name}: runs nothing, and the runner does not say that only other flows start it")
    notes: list[str] = []
    with ThreadPoolExecutor(WORKERS) as pool, ThreadPoolExecutor(max(1, len(versions))) as flows:
        def one(job: tuple[str, str]) -> tuple[dict, list[str], list[str]] | str:
            flow, version = job
            own = expected / flow / "cases" / f"{version}.json"  # a version's own cases replace the flow's
            extra = own if own.exists() else expected / flow / "cases.json"
            try:
                cases = json.loads(extra.read_bytes()) if extra.exists() else {}
            except ValueError:  # never its text: the logs are public
                return f"{flow}@{version}: its cases are not JSON"
            try:
                return run_version(runner, definitions, flow, version, cases, pool, readings=readings, memo=memo,
                                   known=calls)
            except (Broken, subprocess.TimeoutExpired) as e:
                return f"{flow}@{version}, {e}"
        for (flow, version), result in zip(versions, flows.map(one, versions)):
            if isinstance(result, str):
                wrong.append(result)
                continue
            result, found, refusals = result
            notes += found
            for kind, r in refusals:
                if flow in held:
                    notes.append(f"{r} (disabled)")
                elif (waiting or {}).get(f"{flow}@{version}"):  # never started while it waits
                    notes.append(f"{r} (held: waits for {', '.join(waiting[f'{flow}@{version}'])})")
                elif kind in (excused or {}).get(flow, ()):
                    notes.append(f"{r} (excepted: being fixed)")
                else:
                    wrong.append(r)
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
            different.append(f"{name} does not exist; record it")  # from expected/, never an absolute path
        else:
            lines = difflib.unified_diff(want.splitlines(), got.splitlines(), f"{name} (expected)", "this run", lineterm="", n=2)
            different.append("\n".join(list(lines)[:80]))
    kept = ({expected / name for name in known} | {expected / Path(name).parent / "cases" / Path(name).name for name in known}
            | set(expected.glob("*/cases.json")))
    # Named from expected/ with forward slashes: the logs are public, so never an absolute or temporary path.
    if whole:
        wrong += [f"{f.relative_to(expected).as_posix()} belongs to no flow version" for f in sorted(set(expected.rglob("*.json")) - kept)]
    return wrong, different, notes

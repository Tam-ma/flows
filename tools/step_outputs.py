"""Which earlier step outputs a step gets on a real Desktop, and which steps need one they would not get.

A Brain or Lite step runs on Desktop. The server only has a hash of each step's output, so a later step sees an
earlier output only when Desktop adds it to the step's input. Today that is `cloud_turn_inputs` in tamma-desktop's
crates/tamma-workflows/src/cloud_inputs.rs. It keeps the last 32 outputs of AI turns in a run and passes, by the
role the step runs as (the issue-cycle rows of `inputs::needs`):

- the plan, the newest output of a `planner` step that is not `clarify`: to `tester`, `implementer`, `repairer`
  and `reviewer` steps;
- the test spec, the newest `tester` output: to `implementer` steps;
- the newest `reviewer` output: to an `implementer` step when no change was made after it, and to every
  `reviewer` step (its own earlier review).

Desktop also gives reviewer and repairer steps its own test and lint output of the change, but that is not a
step's output: a verify step's written report (coverage before and after, a test report) does not reach them.

That is for a run Desktop starts as a workflow of its own. Released Desktop (fd3fbabd) does that for a Lite playbook
only for WORKFLOW_PLAYBOOKS (orc.rs:2929-2932, engine.rs:748-760, flow_roles.rs:77-79). Every other playbook runs
standalone, through brain.run.start. Since tamma-desktop#1060 (eb38a500, in 0.1.80) that run too has a workflow row of
its own (ipc/brain.rs, create_cloud_workflow_for_brain_run), so a step there gets the stages its `reads_stages`
names. Here it gets those and nothing by its role: a read a standalone playbook does not declare stays a finding.

Nothing else. A step that runs as `architect`, `developer`, `devops`, `sre`, `pentester` or any other role gets no
earlier output; nor does a step that is an action, not an AI turn. The summary a Lite gateway puts in
`{{prior.summary}}` is Desktop's `<role> turn output`, not the output. `passed` is that rule, the one place to
change when Desktop does. Desktop also forwards the stages a step names in an explicit `reads_stages` field.

A `fill` (a call's params, a brief or a question given as {"fill": "... {stage.field} ..."}) is filled by the client
itself from the stages it names (engine 9, calls-and-fill): a step gets what its fills name, AI turn or not. So is a
call's `items` (engine 14, {"items": {"from": "stage.field"}}): the client reads that list from its own output of the
stage.

Desktop 0.1.69 (tamma-desktop#1056) released that forwarding, and the pull request that moved `released` for
tamma-desktop in flows.json to it set READS_STAGES = True. It does two things: Desktop's forwarding of declared
stages is assumed, and (`fails_new_versions`) check.py fails a new flow version with a finding instead of noting
it. A published version's findings stay notes.

What a step reads is two things kept apart:
- declared: the stages its own `reads_stages` names. Only these are ever forwarded;
- inferred: what review/step-reads.json records for its flow version (read by hand; {} means none), else, for a
  Lite stage whose template uses `{{prior.…}}`, the step that ran just before it, else, when its brief refers to
  earlier work (`REFERS_BACK`), some earlier step. Briefs are terse, so the last catches only some.
A step that reads an output, declared or inferred, that it would not get is a finding: so with READS_STAGES on,
an inferred stage the step does not declare stays one. A brief's unnamed earlier step is not held against a step
that declares what it reads. Findings name stage ids and roles, never a brief.

`run_findings` takes the steps of one run in the order they ran (a stand-in's dry run); `findings` walks a Brain
catalog flow's stages in order, or each Lite playbook along its transitions.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, NamedTuple

# Desktop forwards a step's declared `reads_stages`: since 0.1.69 (tamma-desktop#1056).
READS_STAGES = True
# The Lite playbooks released Desktop starts as a workflow of its own; the others run standalone and get
# only the stages a step declares.
WORKFLOW_PLAYBOOKS = frozenset({"issue-to-pr", "bugfix-fast", "parallel-feature"})
KEPT = 32  # cloud_inputs.rs MAX_STEPS: the newest outputs Desktop keeps per run
PLAN_READERS = frozenset({"tester", "implementer", "repairer", "reviewer"})  # issue-cycle rows with Plan
SPEC_READERS = frozenset({"implementer"})  # the row with TestSpec
CHANGERS = frozenset({"implementer", "repairer"})
READINGS = Path(__file__).resolve().parent.parent / "review" / "step-reads.json"
EARLIER = "an earlier step"
PRIOR = re.compile(r"\{\{\s*prior\.")
# A brief that works on what an earlier step produced: something already there that only an earlier step made.
REFERS_BACK = re.compile(
    r"\b(?:the|each|every|all|any)\s+(?:[\w-]+\s+){0,3}?"
    r"(?:drafted|approved|accepted|verified|selected|ranked|identified|detected|gathered|computed|recorded|captured"
    r"|proposed|planned|agreed|confirmed|refined|reviewed|compiled|classified|chosen|located|measured|reported"
    r"|resolved|validated|published|prepared)\b"
    r"|\b(?:from|using|against|with)\s+the\s+(?:[\w-]+\s+){0,2}?(?:plan|findings|inventory|report|audit|review|draft"
    r"|baseline|design|spec|specification|estimate|verdict|ranking|timeline|results?|evidence|proof|analysis"
    r"|assessment|scenario|hypothesis|threshold)s?\b"
    r"|\b(?:findings|verdicts?|panel|candidates|estimates?|dry-run|baseline|reviewer approved|drafted|bisect log"
    r"|prior step|previous step|earlier step|above)\b",
    re.I)


class Step(NamedTuple):
    stage: str
    role: str
    reads: tuple[str, ...] | None = None  # inferred: the stages its version's reading records for it
    prior: bool = False  # inferred: a Lite template that reads {{prior.…}}
    refers_back: bool = False  # inferred: a brief that refers to earlier work
    ai: bool = True  # an AI turn. Desktop keeps and adds outputs for turns only.
    declared: tuple[str, ...] | None = None  # its own reads_stages: the only stages Desktop is ever asked to forward
    filled: tuple[str, ...] = ()  # the stages its fills name: the client fills those in itself


def fails_new_versions() -> bool:
    """Whether check.py fails a new flow version with a finding: once Desktop forwards reads_stages, a flow can
    declare what it reads, so a finding is a mistake to fix, not a limit of Desktop's."""
    return READS_STAGES


def load_readings(path: Path = READINGS) -> dict[str, dict[str, list[str]]]:
    """'<tier>/<id>/<version>' -> {stage: [stages it reads]}."""
    return json.loads(path.read_text("utf-8"))["versions"] if path.exists() else {}




FIELD = re.compile(r"[a-z][a-z0-9_-]{0,31}")  # CatalogIds.IsValid


def split(path) -> tuple[str, str] | None:
    """tamma's CatalogPlaceholders.Split (5444175a): (stage, field) of "stage.field", split at the last dot. A stage id
    may hold dots; a field is an id; neither is empty. None for anything else."""
    if not isinstance(path, str) or path.rfind(".") <= 0 or not FIELD.fullmatch(path[path.rfind(".") + 1:]):
        return None
    return path[:path.rfind(".")], path[path.rfind(".") + 1:]


def fills(value, ids: Iterable[str] = ()) -> tuple[str, ...]:
    """The stages the `fill` texts and the `items` lists anywhere in `value` (a stage, or part of one) name. A
    placeholder names the longest of the flow's stage `ids` it starts with; without one, what comes before its
    first dot. An `items` list's `from` is split at its last dot, as tamma does (split)."""
    ids = tuple(ids)
    found: list[str] = []

    def source(body: str) -> str:
        known = [i for i in ids if body.startswith(i + ".")]
        return max(known, key=len) if known else body.split(".", 1)[0]

    def walk(v) -> None:
        if isinstance(v, dict):
            for k, x in v.items():
                if k == "fill" and isinstance(x, str):
                    found.extend(source(m.group(0)[1:-1]) for m in re.finditer(r"\{[A-Za-z0-9._:-]+\.[A-Za-z0-9_]+\}", x))
                elif k == "items" and isinstance(x, dict) and (path := split(x.get("from"))):
                    found.append(path[0])
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(value)
    return tuple(dict.fromkeys(s for s in found if s != "input"))


def step(stage: str, role: str, brief, ai: bool, declared, reading: dict | None, prior: bool = False,
         filled: tuple[str, ...] = ()) -> Step:
    """A step with what it declares, and what it is inferred to read: its version's reading, else its text. A brief
    given as a fill is read by its text."""
    declared = tuple(declared) if isinstance(declared, list) else None
    if isinstance(brief, dict):
        brief = brief.get("fill") if isinstance(brief.get("fill"), str) else None
    if reading is not None:
        return Step(stage, role, tuple(reading[stage]) if stage in reading else None, False, False, ai, declared, filled)
    return Step(stage, role, None, prior, bool(brief and REFERS_BACK.search(brief)), ai, declared, filled)


def passed(role: str, earlier: Iterable[Step], reads: Iterable[str] = ()) -> list[str]:
    """The stages whose output Desktop puts in the input of an AI step that runs as `role`, after `earlier`
    (oldest first, this run's steps only)."""
    kept = [s for s in earlier if s.ai][-KEPT:]
    out = []
    plan = next((s for s in reversed(kept) if s.role == "planner" and s.stage != "clarify"), None)
    if plan and role in PLAN_READERS:
        out.append(plan.stage)
    spec = next((s for s in reversed(kept) if s.role == "tester"), None)
    if spec and role in SPEC_READERS:
        out.append(spec.stage)
    last_review = next((i for i in range(len(kept) - 1, -1, -1) if kept[i].role == "reviewer"), None)
    last_change = next((i for i in range(len(kept) - 1, -1, -1) if kept[i].role in CHANGERS), None)
    if last_review is not None and (role == "reviewer" or (
            role == "implementer" and (last_change is None or last_change < last_review))):
        out.append(kept[last_review].stage)
    if READS_STAGES:
        wanted = set(reads)
        out += [s.stage for s in kept if s.stage in wanted]
    return list(dict.fromkeys(out))


def run_findings(steps: list[Step], standalone: bool = False) -> list[dict]:
    """For one run's steps in the order they ran: each step that reads an earlier output Desktop would not pass.
    A `standalone` run (a Lite playbook not in WORKFLOW_PLAYBOOKS) is passed only what a step declares."""
    out = []
    for n, s in enumerate(steps):
        ran = [e for e in steps[:n] if e.ai]
        got = passed(s.role, ran, s.declared or ()) if s.ai else []
        if standalone:
            got = [g for g in got if READS_STAGES and g in (s.declared or ())]
        got += [e.stage for e in steps[:n] if e.stage in s.filled and e.stage not in got]
        named = [*(s.declared or ()), *(s.reads or ())]
        gone = [r for r in named if any(e.stage == r for e in ran) and r not in got]
        if s.reads is None and s.prior:  # the template only reaches an AI turn, and only an AI turn has an output
            before = steps[n - 1] if n else None
            gone += [before.stage] if s.ai and before and before.ai and before.stage not in (s.stage, *got) else []
        elif s.reads is None and s.refers_back and s.declared is None:
            gone += [EARLIER] if ran and not got else []
        if gone:
            gone = list(dict.fromkeys(gone))
            out.append({"stage": s.stage, "role": s.role, "reads": gone, "desktop_passes": got})
    return out


def text(f: dict) -> str:
    return (f"step {f['stage']} ({f['role']}) reads the output of {', '.join(f['reads'])}; "
            f"a real Desktop passes it {', '.join(f['desktop_passes']) or 'nothing'}")


def brain_steps(doc: dict, reading: dict | None) -> list[Step] | None:
    """A Brain catalog flow's steps in the order it runs them (gates ask a person), or None without a catalog spec."""
    spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec")
    if not isinstance(spec, dict):
        return None
    ids = [s.get("stage_id") for s in spec.get("stages", []) if isinstance(s.get("stage_id"), str)]
    return [step(s["stage_id"], s.get("role", ""), s.get("brief"), s.get("kind") in ("work", "review_vote"),
                 s.get("reads_stages"), reading, filled=fills(s, ids))
            for s in spec.get("stages", []) if s.get("kind") != "gate"]


def lite_steps(playbook: dict, reading: dict | None) -> dict[str, Step]:
    return {s["stage_id"]: step(s["stage_id"], s.get("role", ""), None,
                                any(c.get("type") == "provider_turn" for c in s.get("exact_calls") or []),
                                s.get("reads_stages"), reading, bool(PRIOR.search(s.get("template") or "")))
            for s in playbook.get("stages", [])}


def lite_paths(playbook: dict, limit: int = 500) -> list[list[str]]:
    """Each path from the entry stage along the transitions, a stage at most twice on a path (one loop round)."""
    stages = {s["stage_id"]: s for s in playbook.get("stages", [])}
    out: list[list[str]] = []

    def nexts(s: dict) -> list[str]:
        targets = [v["goto"] for k in ("on_pass", "on_fail", "on_revise", "on_denied", "on_exhausted")
                   if isinstance(v := s.get(k), dict) and isinstance(v.get("goto"), str)]
        return [t for t in dict.fromkeys(targets) if t in stages]

    def walk(path: list[str]) -> None:
        if len(out) >= limit:
            return
        ahead = [t for t in nexts(stages[path[-1]]) if path.count(t) < 2]
        if not ahead:
            out.append(path)
        for t in ahead:
            walk(path + [t])
    if playbook.get("entry") in stages:
        walk([playbook["entry"]])
    return out


def item_sources(stage: dict) -> list:
    """The `items` param of each of a stage's calls (`call` and `after`) that has one, as written."""
    calls = [stage.get("call"), *(stage.get("after") if isinstance(stage.get("after"), list) else [])]
    return [c["params"]["items"] for c in calls
            if isinstance(c, dict) and isinstance(c.get("params"), dict) and "items" in c["params"]]


def item_findings(doc: dict) -> list[str]:
    """What tamma refuses in a call's items (CatalogFlowPolicy.Calls.cs ValidateParam, 5444175a): anything but an
    object whose one property, from, is stage.field; a stage not in the calling stage's reads_stages; a gate, one with
    questions_from too. Also a stage the flow does not have. Whether the stage can run before the call is left to the
    reads_stages rules (features.reads_stages_problems, or routes in a routed flow), as the engine leaves it: a stage
    after the call that a revise sends back to it is read on the next round. Stage ids only."""
    spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec")
    stages = [s for s in (spec.get("stages") or []) if isinstance(s, dict)] if isinstance(spec, dict) else []
    ids = [s.get("stage_id") for s in stages]
    out = []
    for s in stages:
        reads = s.get("reads_stages") if isinstance(s.get("reads_stages"), list) else []
        for items in item_sources(s):
            source = items.get("from") if isinstance(items, dict) and set(items) == {"from"} else None
            path = split(source) if isinstance(source, str) else None
            at = f"step {s.get('stage_id')}: its call's items"
            if path is None:
                out.append(f'{at} are not {{"from": "stage.field"}} and nothing else')
            elif path[0] not in ids:
                out.append(f"{at} name {path[0]}, a stage the flow does not have")
            elif path[0] not in reads:
                out.append(f"{at} name {path[0]}, which is not in its reads_stages")
            elif stages[ids.index(path[0])].get("kind") == "gate":
                out.append(f"{at} name {path[0]}, a gate, which has no list")
    return out


def findings(tier: str, doc: dict, readings: dict[str, dict] | None = None, name: str = "") -> list[str]:
    """The step-output findings of a Brain flow version (`name` is '<id>/<version>') or a Lite pack, as text: with a
    Brain version, first what is wrong with its calls' items (item_findings)."""
    readings = readings or {}
    seen: dict[str, None] = {}
    if tier == "brain":
        for f in item_findings(doc):
            seen[f] = None
        for f in run_findings(brain_steps(doc, readings.get(f"brain/{name}")) or []):
            seen[text(f)] = None
    elif tier == "lite":
        for wf in doc.get("workflows", []):
            steps = lite_steps(wf, readings.get(f"lite/{wf.get('workflow_id')}/{wf.get('version')}"))
            alone = wf.get("workflow_id") not in WORKFLOW_PLAYBOOKS
            for path in lite_paths(wf):
                for f in run_findings([steps[s] for s in path], alone):
                    seen[f"{wf['workflow_id']}: {text(f)}"] = None
    return list(seen)

"""Which earlier step outputs a step gets on a real Desktop, and which steps need one they would not get.

A Brain or Lite step runs on Desktop. The server only has a hash of each step's output, so a later step sees an
earlier output only when Desktop adds it to the step's input. Today that is `cloud_turn_inputs` in tamma-desktop's
crates/tamma-workflows/src/cloud_inputs.rs. It keeps the last 32 outputs of AI turns in a run and passes, by the
role the step runs as (the issue-cycle rows of `inputs::needs`):

- the plan, the newest output of a `planner` step that is not `clarify`: to `tester`, `implementer`, `repairer`
  and `reviewer` steps;
- the test spec, the newest `tester` output: to `implementer` steps;
- the newest `reviewer` output: to an `implementer` step when no change was made after it, and to every
  `reviewer` step (its own earlier review);
- Tamma's own test and lint output of the change, which stands for a Lite `verify` step's report: to `reviewer`
  and `repairer` steps.

Nothing else. A step that runs as `architect`, `developer`, `devops`, `sre`, `pentester` or any other role gets no
earlier output; nor does a step that is an action, not an AI turn. The summary a Lite gateway puts in
`{{prior.summary}}` is Desktop's `<role> turn output`, not the output. `passed` is that rule, the one place to
change when Desktop does. Desktop has been asked to also forward the stages a step names in an explicit
`reads_stages` field; when that ships, set READS_STAGES.

What a step reads, the first that applies:
1. the stages its own `reads_stages` names;
2. what review/step-reads.json records for its flow version (read by hand; {} means it reads none);
3. for a Lite stage whose template uses `{{prior.…}}`, the step that ran just before it;
4. when its brief refers to earlier work (`REFERS_BACK`), some earlier step. Briefs are terse, so this catches only
   some: record a reading for every version that runs.
A step that reads an output it would not get is a finding. Findings name stage ids and roles, never a brief.

`run_findings` takes the steps of one run in the order they ran (a stand-in's dry run); `findings` walks a Brain
catalog flow's stages in order, or each Lite playbook along its transitions.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, NamedTuple

# Desktop forwards a step's declared `reads_stages` (asked for in tamma-desktop; not shipped yet).
READS_STAGES = False
KEPT = 32  # cloud_inputs.rs MAX_STEPS: the newest outputs Desktop keeps per run
PLAN_READERS = frozenset({"tester", "implementer", "repairer", "reviewer"})  # issue-cycle rows with Plan
SPEC_READERS = frozenset({"implementer"})  # the row with TestSpec
CHANGERS = frozenset({"implementer", "repairer"})
CHECK_READERS = frozenset({"reviewer", "repairer"})  # brain_exec.rs gives review operations and repairs the checks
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
    reads: tuple[str, ...] | None = None  # the stages it reads, when declared or recorded
    prior: bool = False  # a Lite template that reads {{prior.…}}
    refers_back: bool = False  # a brief that refers to earlier work
    ai: bool = True  # an AI turn. Desktop keeps and adds outputs for turns only.
    checks: bool = False  # a Lite verify step: its report is the test and lint output Desktop has itself


def load_readings(path: Path = READINGS) -> dict[str, dict[str, list[str]]]:
    """'<tier>/<id>/<version>' -> {stage: [stages it reads]}."""
    return json.loads(path.read_text("utf-8"))["versions"] if path.exists() else {}


def step(stage: str, role: str, brief: str | None, ai: bool, declared, reading: dict | None, prior: bool = False,
         checks: bool = False) -> Step:
    """A step, reading what it declares, else what its version's reading records, else what its text says."""
    if isinstance(declared, list):
        return Step(stage, role, tuple(declared), False, False, ai, checks)
    if reading is not None:
        return Step(stage, role, tuple(reading[stage]) if stage in reading else None, False, False, ai, checks)
    return Step(stage, role, None, prior, bool(brief and REFERS_BACK.search(brief)), ai, checks)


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
    checks = next((s for s in reversed(list(earlier)) if s.checks), None)
    if checks and role in CHECK_READERS:
        out.append(checks.stage)
    if READS_STAGES:
        wanted = set(reads)
        out += [s.stage for s in kept if s.stage in wanted]
    return list(dict.fromkeys(out))


def run_findings(steps: list[Step]) -> list[dict]:
    """For one run's steps in the order they ran: each step that reads an earlier output Desktop would not pass."""
    out = []
    for n, s in enumerate(steps):
        ran = [e for e in steps[:n] if e.ai]
        got = passed(s.role, ran, s.reads or ()) if s.ai else []
        if s.reads is not None:
            gone = [r for r in s.reads if any(e.stage == r for e in ran) and r not in got]
        elif s.prior:  # the template only reaches an AI turn, and only an AI turn has an output to read
            before = steps[n - 1] if n else None
            gone = [before.stage] if s.ai and before and before.ai and before.stage not in (s.stage, *got) else []
        elif s.refers_back:
            gone = [EARLIER] if ran and not got else []
        else:
            gone = []
        if gone:
            out.append({"stage": s.stage, "role": s.role, "reads": list(dict.fromkeys(gone)), "desktop_passes": got})
    return out


def text(f: dict) -> str:
    return (f"step {f['stage']} ({f['role']}) reads the output of {', '.join(f['reads'])}; "
            f"a real Desktop passes it {', '.join(f['desktop_passes']) or 'nothing'}")


def brain_steps(doc: dict, reading: dict | None) -> list[Step] | None:
    """A Brain catalog flow's steps in the order it runs them (gates ask a person), or None without a catalog spec."""
    spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec")
    if not isinstance(spec, dict):
        return None
    return [step(s["stage_id"], s.get("role", ""), s.get("brief"), s.get("kind") in ("work", "review_vote"),
                 s.get("reads_stages"), reading)
            for s in spec.get("stages", []) if s.get("kind") != "gate"]


def lite_steps(playbook: dict, reading: dict | None) -> dict[str, Step]:
    return {s["stage_id"]: step(s["stage_id"], s.get("role", ""), None,
                                any(c.get("type") == "provider_turn" for c in s.get("exact_calls") or []),
                                s.get("reads_stages"), reading, bool(PRIOR.search(s.get("template") or "")),
                                s.get("kind") == "verify")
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


def findings(tier: str, doc: dict, readings: dict[str, dict] | None = None, name: str = "") -> list[str]:
    """The step-output findings of a Brain flow version (`name` is '<id>/<version>') or a Lite pack, as text."""
    readings = readings or {}
    seen: dict[str, None] = {}
    if tier == "brain":
        for f in run_findings(brain_steps(doc, readings.get(f"brain/{name}")) or []):
            seen[text(f)] = None
    elif tier == "lite":
        for wf in doc.get("workflows", []):
            steps = lite_steps(wf, readings.get(f"lite/{wf.get('workflow_id')}/{wf.get('version')}"))
            for path in lite_paths(wf):
                for f in run_findings([steps[s] for s in path]):
                    seen[f"{wf['workflow_id']}: {text(f)}"] = None
    return list(seen)

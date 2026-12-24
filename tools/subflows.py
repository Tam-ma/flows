#!/usr/bin/env python3
"""Shared sub-flows: pinned calls, declared inputs and outputs, the copy check, and Lite pack assembly.

  subflows.py lock [--base REV]       pin the exact version each new caller gets, in subflows/lock.json
  subflows.py assemble PACK...        build Lite packs (lite/<pack>/<version>.json) from subflows/lite/, in place
  subflows.py copies [--all] [--top N]
                                      steps that copy a shared sub-flow instead of calling it; --all compares
                                      every step with every other, to find what is worth sharing

tools/check.py runs the same rules: a call's sub-flow has to be here, fit its range and take the inputs it is
given; a sub-flow declares its inputs and outputs; every caller has its exact versions in the lock; a new
Lite pack is exactly what `assemble` makes of it. The copy check only warns. README.md, "Shared sub-flows",
says where each tier keeps what.

Messages name ids, versions, engines, step ids and input names, never another value or a brief.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402
import routes  # noqa: E402
from features import catalog_specs  # noqa: E402
from layout import FLOW_PATH, ID, ROOT, VERSION, Tree, commit_tree, minimum, requires, semver, work_tree  # noqa: E402

LOCK = "subflows/lock.json"
LOCK_SCHEMA = "tamma.subflow-lock.v1"
# Desktop's shared flows keep their declaration beside them; a Lite sub-flow's source carries its own.
SOURCE = re.compile(rf"subflows/(shared|lite)/({ID})/({VERSION})\.json")
BRAIN_KEY = "tamma:subflow"
LITE_KEY = "subflow"

# The closed sets agreed with Desktop and tamma-brain (2026-12-21): how an item or a run ends, and why.
STATUSES = ("succeeded", "failed", "skipped", "unknown", "failed_and_undone")
REASON_CODES = ("failed", "skipped_after_failure", "approval_denied", "plan_changed", "missing_stage_output",
                "truncated_stage_output", "cancelled", "interrupted", "timed_out", "unreachable", "governance_denied",
                "unknown_state", "too_many_items")
CODES = frozenset(STATUSES + REASON_CODES)

# Lite's SpawnDef refuses any key it lacks. The Lite engine that added each key (tamma-brain's lite-catalog.json,
# field:SpawnDef.*; inputs and reads_stages are agreed for engines 6 and 5). CI's Lite check at the released commit
# fails when this is out of date. The released engine itself is the pin in engine-features.json (lite_engine).
LITE_SPAWN_FIELDS = {"workflow_id": 1, "role": 1, "label": 1, "version": 2, "reads_stages": 5, "inputs": 6}
# Agreed with tamma-brain for later engines and not in its lite-catalog.json yet: the catalog check skips them.
LITE_AGREED = frozenset({"reads_stages", "inputs"})
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")

# Two steps with the same role and the same tools or action are copies when their briefs are this similar
# (difflib's ratio over words, placeholders left out). On main, December 2026, such pairs at 0.85 or more are
# one template with a noun changed (Lite's push and verify steps, 0.85-0.97); at 0.80 and below the steps
# share a verb but check different things ("merge the verified revert / CI optimization pull request").
THRESHOLD = 0.85
MIN_WORDS = 4  # shorter texts say too little to compare


class Problem(Exception):
    pass


# --- versions -------------------------------------------------------------------

class Range:
    """tamma-brain's semver::Range: ^1.2 / ^1.2.3 / ^1, ~1.2 / ~1.2.3, or exact 1.2.3 / =1.2.3."""

    def __init__(self, lo: tuple[int, int, int], hi: tuple[int, int, int] | None):
        self.lo, self.hi = lo, hi
        self.exact = hi is None

    @classmethod
    def parse(cls, text) -> "Range | None":
        if not isinstance(text, str):
            return None
        num = r"(?:0|[1-9][0-9]*)"
        m = re.fullmatch(rf"([\^~])({num})(?:\.({num})(?:\.({num}))?)?", text)
        if m:
            a, b, c = int(m[2]), m[3] and int(m[3]), m[4] and int(m[4])
            lo = (a, b or 0, c or 0)
            if m[1] == "~":
                return cls(lo, (a, b + 1, 0) if b is not None else (a + 1, 0, 0))
            if a > 0:
                hi = (a + 1, 0, 0)
            elif b:
                hi = (0, b + 1, 0)
            elif b is not None and c is not None:
                hi = (0, 0, c + 1)
            elif b is not None:
                hi = (0, 1, 0)
            else:
                hi = (1, 0, 0)
            return cls(lo, hi)
        m = re.fullmatch(rf"=?({num}\.{num}\.{num})", text)
        return cls(semver(m[1]), None) if m else None

    def matches(self, version: str) -> bool:
        v = semver(version)
        return v == self.lo if self.hi is None else self.lo <= v < self.hi

    def best(self, versions) -> str | None:
        return max((v for v in versions if self.matches(v)), key=semver, default=None)


ANY = Range((0, 0, 0), (1 << 62, 0, 0))  # a Lite spawn from before engine 2 names no version: the one in its pack


def range_of(tier: str, c: "Call") -> Range | None:
    return ANY if tier == "lite" and c.version is None and c.key == "spawn" else Range.parse(c.version)


# --- calls ------------------------------------------------------------------------

class Call(NamedTuple):
    where: str          # "step review", "lite-coding step review" or "requires.flows"
    workflow_id: str
    version: object     # as written; a Range parses it
    inputs: object      # None when the call passes none
    key: str            # sub_flow, spawn or requires
    keys: tuple = ()    # the keys the call has


def stages_of(tier: str, doc: dict) -> list[tuple[str, dict]]:
    """(prefix, stage) for every step a flow has, in the format its tier uses."""
    if tier == "lite":
        out = []
        for w in doc.get("workflows") or []:
            if isinstance(w, dict):
                out += [(f"{w.get('workflow_id')} ", s) for s in w.get("stages") or [] if isinstance(s, dict)]
        return out
    if tier == "brain":  # every catalog spec, in customProperties or on an InitCatalogFlow activity, object or JSON string
        return [("", s) for spec in catalog_specs(doc) if isinstance(spec.get("stages"), list)
                for s in spec["stages"] if isinstance(s, dict)]
    return [("", s) for s in doc.get("stages") or [] if isinstance(s, dict)]


def calls(tier: str, doc: dict) -> list[Call]:
    """Every sub-flow a version starts: its sub_flow and spawn keys, and requires.flows. A flow a Brain end only offers
    (next_flow) is listed in requires.flows but never started, so it is no call, unless a step also starts it."""
    out = []
    for prefix, st in stages_of(tier, doc):
        where = f"{prefix}step {st.get('stage_id')}"
        found = []
        if "sub_flow" in st:
            found.append(("sub_flow", st["sub_flow"]))
        spawn = st.get("spawn")
        found += [("spawn", s) for s in (spawn if isinstance(spawn, list) else [spawn] if spawn is not None else [])]
        for key, c in found:
            c = c if isinstance(c, dict) else {}
            out.append(Call(where, c.get("workflow_id"), c.get("version"), c.get("inputs"), key, tuple(c)))
    if tier != "lite":
        flows = (doc.get("requires") or {}).get("flows") or {}
        offered = offer_only(tier, doc, {c.workflow_id for c in out})
        out += [Call("requires.flows", k, v, None, "requires") for k, v in flows.items()
                if k not in offered] if isinstance(flows, dict) else []
    return out


def offer_only(tier: str, doc: dict, started: set) -> set[str]:
    """The flows a Brain version's ends only offer (next_flow) and no step of it starts."""
    if tier != "brain":
        return set()
    offered = set().union(*(routes.offered_flows(spec) for spec in catalog_specs(doc)))
    return offered - started


def load(data: bytes):
    try:
        doc = json.loads(data.decode("utf-8"))
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


def flow_versions(tree: Tree) -> dict[str, tuple[str, str, str]]:
    """path: (tier, id, version) for every flow version."""
    return {p: m.groups() for p in tree if (m := FLOW_PATH.fullmatch(p))}


def candidates(tree: Tree, tier: str, child: str, doc: dict) -> tuple[str, list[str]]:
    """(the tier the child is in, its versions). A Lite child is in the caller's pack; a Local one may be shared."""
    if tier == "lite":
        return "lite", [w.get("version") for w in doc.get("workflows") or []
                        if isinstance(w, dict) and w.get("workflow_id") == child and isinstance(w.get("version"), str)
                        and re.fullmatch(VERSION, w["version"])]
    found = {t: [v for p, (t2, i, v) in flow_versions(tree).items() if t2 == t and i == child] for t in (tier, "shared")}
    return (tier, found[tier]) if found[tier] or tier != "local" else ("shared", found["shared"])


def interface(tree: Tree, tier: str, child: str, version: str):
    """What a sub-flow declares about its inputs and outputs, or None."""
    if tier == "brain":
        doc = load(tree.get(f"brain/{child}/{version}.json", b"")) or {}
        return (doc.get("customProperties") or {}).get(BRAIN_KEY)
    if tier == "shared":
        doc = load(tree.get(f"subflows/shared/{child}/{version}.json", b""))
        return doc and {k: v for k, v in doc.items() if k not in ("id", "version")}
    if tier == "lite":
        return (load(tree.get(f"subflows/lite/{child}/{version}.json", b"")) or {}).get(LITE_KEY)
    return None


def interface_problems(decl) -> list[str]:
    if not isinstance(decl, dict):
        return ["its inputs and outputs are not an object"]
    if not {"inputs", "outputs"} <= decl.keys():
        return ["the declaration needs inputs and outputs"]
    out = [f"unknown key {k} in the declaration" for k in sorted(decl.keys() - {"inputs", "outputs"}) if NAME.fullmatch(k)]
    out += ["an unknown key in the declaration"] * sum(not NAME.fullmatch(k) for k in decl.keys() - {"inputs", "outputs"})

    def items(kind: str, keys: set, optional: set) -> list[dict]:
        rows = decl[kind + "s"]
        if not isinstance(rows, list):
            out.append(f"{kind}s is not a list")
            return []
        seen, good = set(), []
        for n, row in enumerate(rows):
            if not isinstance(row, dict) or not keys <= row.keys() or row.keys() - keys - optional:
                names = [k for k in ("name", "meaning", "required") if k in keys]
                out.append(f"{kind} {n} needs {', '.join(names[:-1])} and {names[-1]}"
                           + (f" (and may have {', '.join(sorted(optional))})" if optional else "") + ", nothing else")
                continue
            if not isinstance(row["name"], str) or not NAME.fullmatch(row["name"]):
                out.append(f"{kind} {n}: name is not an id (a-z, 0-9, _)")
                continue
            if not isinstance(row["meaning"], str) or not row["meaning"].strip():
                out.append(f"{kind} {n}: meaning is empty")
            if row["name"] in seen:
                out.append(f"{kind} {row['name']} is declared twice")
            seen.add(row["name"])
            good.append((n, row))
        return good

    for n, row in items("input", {"name", "meaning", "required"}, set()):
        if not isinstance(row["required"], bool):
            out.append(f"input {n}: required is not true or false")
    outputs = items("output", {"name", "meaning"}, {"codes"})

    def closed(codes) -> bool:
        return isinstance(codes, list) and bool(codes) and all(isinstance(c, str) and c in CODES for c in codes)
    if isinstance(decl["outputs"], list) and not decl["outputs"]:
        out.append("declares no outputs")
    elif outputs and not any(closed(row.get("codes")) for _, row in outputs):
        out.append("no output has codes: one says how it ended, as a list from the closed status and reason codes")
    for n, row in outputs:
        if "codes" not in row:
            continue
        codes = row["codes"]
        if not isinstance(codes, list) or not codes:
            out.append(f"output {n}: codes is empty" if codes == [] else f"output {n}: codes is not a list")
            continue
        for c in sorted({c for c in codes if isinstance(c, str) and codes.count(c) > 1}):
            out.append(f"output {n}: code {c} is listed twice")
        for c in codes:
            if c not in CODES:
                out.append(f"output {n}: code {c} is not in the closed set" if isinstance(c, str) and NAME.fullmatch(c)
                           else f"output {n}: a code is not in the closed set")
    return out


def fixed(value) -> bool:
    """A value written in the flow, not one a run fills in: a string with no template marker, a number, true or
    false, or a list of those. No object, so no key can carry a template or a reference like {"from_stage": ...}."""
    def literal(v) -> bool:
        if isinstance(v, str):
            return "{{" not in v and "}}" not in v
        return isinstance(v, (bool, int, float))
    return all(map(literal, value)) if isinstance(value, list) else literal(value)


def lite_engine(tree: Tree) -> int | None:
    """The released Lite engine: targets.lite.engine in the tree's engine-features.json, which CI checks against the
    released tamma-brain commit. None when the tree pins none (or its registry is not valid; check.py reports that)."""
    try:
        pin = (features.registry(tree)["targets"].get("lite") or {}).get("engine")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    return int(pin) if isinstance(pin, str) and pin.isdigit() else None


def released(engine: int | None) -> str:
    return f"the released engine is {engine}" if engine is not None else f"{features.REGISTRY} pins no Lite engine"


def call_problems(tree: Tree, tier: str, doc: dict, pins: dict[str, str]) -> list[str]:
    out = []
    engine = lite_engine(tree) if tier == "lite" else None
    listed = (doc.get("requires") or {}).get("flows") or {}
    for c in calls(tier, doc):
        child = c.workflow_id
        if not isinstance(child, str) or not re.fullmatch(ID, child):
            out.append(f"{c.where}: a {c.key} call names no flow id")
            continue
        if tier == "lite" and c.key == "sub_flow":
            out.append(f"{c.where}: Lite calls a sub-flow through spawn, not sub_flow")
            continue
        if tier == "lite":
            for k in c.keys:
                need = LITE_SPAWN_FIELDS.get(k)
                if need is None:
                    out.append(f"{c.where}: {k} is not a spawn key" if NAME.fullmatch(k) else f"{c.where}: a key is not a spawn key")
                elif engine is None and need > 1 or engine is not None and need > engine:
                    out.append(f"{c.where}: spawn key {k} needs Lite engine {need}; {released(engine)}")
        if c.key != "requires" and tier != "lite":
            if not isinstance(listed, dict) or child not in listed:
                out.append(f"{c.where}: calls {child}, which is not in requires.flows")
            elif listed[child] != c.version:
                out.append(f"{c.where}: calls {child} at a version other than requires.flows lists")
        rng = range_of(tier, c)
        if rng is ANY:
            out.append(f"{c.where}: calls {child} without a version; name an exact version or a range")
        elif not rng:
            out.append(f"{c.where}: the version it calls {child} at is not an exact version or a range")
            continue
        where, versions = candidates(tree, tier, child, doc)
        if not versions:
            out.append(f"{c.where}: calls {child}, which is not a {'local or shared' if tier == 'local' else tier} flow here"
                       + (" (a Lite child is in its caller's pack)" if tier == "lite" else ""))
            continue
        best = rng.best(versions)
        if not best:
            out.append(f"{c.where}: no version of {child} fits {c.version}")
            continue
        if c.key == "requires":
            continue
        pinned = pins.get(child) if pins.get(child) in versions and rng.matches(pins[child]) else best
        decl = interface(tree, where, child, pinned)
        if decl is None:
            out.append(f"{c.where}: {child}@{pinned} declares no inputs and outputs, so it cannot be called as a sub-flow")
            continue
        if interface_problems(decl):
            out.append(f"{c.where}: {child}@{pinned} does not declare its inputs and outputs properly")
            continue
        declared = {i["name"]: i["required"] for i in decl["inputs"]}
        given = c.inputs if c.inputs is not None else {}
        if not isinstance(given, dict):
            out.append(f"{c.where}: inputs is not an object")
            continue
        for name in given:
            if name not in declared:
                out.append(f"{c.where}: passes input {name}, which {child}@{pinned} does not declare" if NAME.fullmatch(name)
                           else f"{c.where}: passes an input {child}@{pinned} does not declare")
            elif not fixed(given[name]):
                out.append(f"{c.where}: input {name} is not a fixed value; a sub-flow takes only values written in the flow")
        for name, required in declared.items():
            if required and name not in given:
                out.append(f"{c.where}: leaves out input {name}, which {child}@{pinned} requires")
    return out


# --- what tamma's engine 6 refuses in a Brain sub_flow ------------------------------------
# Tam-ma/tamma#798: CatalogFlowPolicy.SubFlows.cs (the stage) and BrainFlowSubflows.cs (the tree). Same rules,
# same words, so a flow fails here before it fails tamma's check.

OWN_STEP_FIELDS = ("skill", "allowed_tools", "recommended_tier", "brief", "acceptance_checks", "output_schema", "proof_kind",
                   "action_key", "human_approval_action", "human_approval_question", "on_revise_stage", "result", "choices")
BRAIN_RANGE = re.compile(rf"[\^~]?{VERSION}")
BRAIN_MAX_INPUTS, BRAIN_MAX_INPUT = 16, 500
BRAIN_MAX_DEPTH = 3  # a run a client started, its child, and the child's child
NOT_FINISHED = ("escalated", "halted")


def brain_stage_problems(doc: dict) -> list[str]:
    out = []
    stages = [st for _, st in stages_of("brain", doc)]
    ids = [st.get("stage_id") for st in stages]
    for i, st in enumerate(stages):
        target = st.get("on_revise_stage")
        back = ids.index(target) if isinstance(target, str) and target in ids else -1
        # Going back over it would run the child a second time without anyone asking for it.
        if back >= 0 and any("sub_flow" in s for s in stages[back:i]):
            out.append(f"stage '{st.get('stage_id')}': on_revise_stage cannot go back over a stage with sub_flow")
    for _, st in stages_of("brain", doc):
        if "sub_flow" not in st:
            continue
        at, sub = f"step {st.get('stage_id')}", st["sub_flow"] if isinstance(st["sub_flow"], dict) else {}
        if not isinstance(sub.get("version"), str) or not BRAIN_RANGE.fullmatch(sub["version"]):
            out.append(f"{at}: sub_flow.version is x.y.z, ^x.y.z or ~x.y.z")
        inputs = sub.get("inputs")
        if isinstance(inputs, dict):
            if len(inputs) > BRAIN_MAX_INPUTS:
                out.append(f"{at}: sub_flow.inputs holds at most {BRAIN_MAX_INPUTS}")
            for value in inputs.values():
                if not isinstance(value, str) or len(value) > BRAIN_MAX_INPUT or any(ord(c) < 32 or 127 <= ord(c) < 160 for c in value):
                    out.append(f"{at}: sub_flow.inputs: a value is fixed text of one line, at most {BRAIN_MAX_INPUT} characters")
                elif "{" in value or "}" in value:
                    out.append(f"{at}: sub_flow.inputs: a value may not hold {{ or }}; the cell passes no run-time data to a child")
        if st.get("only_on_fail"):
            out.append(f"{at}: an only_on_fail stage cannot run another flow yet")
        if st.get("finally"):
            out.append(f"{at}: a finally stage cannot run another flow yet")
        if st.get("kind") not in ("work", "bookkeeping"):
            out.append(f"{at}: with sub_flow, kind must be work or bookkeeping")
        out += [f"{at}: {f} cannot be used with sub_flow: the stage runs no step of its own"
                for f in OWN_STEP_FIELDS if st.get(f) is not None]
        if st.get("reads_stages") is not None:
            out.append(f"{at}: reads_stages cannot be used with sub_flow; use sub_flow.reads_stages")
    return list(dict.fromkeys(out))


def uses_routes(spec: dict) -> bool:
    """CatalogFlowSpec.UsesRoutes."""
    return (spec.get("loops") is not None or spec.get("outcomes") is not None
            or any(isinstance(s, dict) and (s.get("routes") is not None or s.get("result") is not None
                                           or s.get("choices") is not None or s.get("finally")) for s in spec.get("stages") or []))


def answer_rule(routes: bool, depth: int, choices: bool) -> str:
    """CatalogFlowPolicy.PendingApprovalOf: whose answer an approval takes. Only a run a client started itself
    (depth 1) without routes keeps the old rule; a child's approval needs an explicit person."""
    return "unrouted" if not routes and depth <= 1 else "plain_approval" if not choices else "person_only"


def answer_allowed(rule: str, by: str | None, choice: str) -> bool:
    """CatalogAnswerRules.Allows: by is "user", "auto" or None (no one said who, which is not a person)."""
    if by == "user":
        return True
    if rule == "plain_approval":
        return by == "auto" and choice == "decline"
    if rule == "unrouted":
        return by != "auto" or choice != "approve"
    return False


def child_approval_notes(tree: Tree, path: str, doc: dict, lock: dict) -> list[str]:
    """Each approval in a child a version pins: only a person's explicit answer approves it there."""
    out, pins = [], brain_pins(tree, path, doc, lock)
    for _, st in stages_of("brain", doc):
        sub = st.get("sub_flow")
        child = sub.get("workflow_id") if isinstance(sub, dict) else None
        pin = pins.get(child) if isinstance(child, str) else None
        child_doc = load(tree.get(f"brain/{child}/{pin}.json", b"")) if pin else None
        for _, c in stages_of("brain", child_doc or {}):
            if c.get("kind") == "gate" or str(c.get("human_approval_action") or "").strip():
                out.append(f"step {st.get('stage_id')}: {child}@{pin} asks for approval at stage {c.get('stage_id')}; as a sub-flow "
                           "only a person's explicit answer approves it (an automatic answer may only decline)")
    return out


def brain_pins(tree: Tree, path: str, doc: dict, lock: dict) -> dict[str, str]:
    pins = lock.get(path)
    return pins if isinstance(pins, dict) else resolve(tree, "brain", doc) or {}


def brain_tree_problems(tree: Tree, path: str, doc: dict, lock: dict, chain: tuple[str, ...]) -> list[str]:
    """What the flows below a Brain version break: a cycle, more than three levels, or a child that starts with
    an approval or another flow, or declares an outcome that already means a flow did not finish."""
    out, pins = [], brain_pins(tree, path, doc, lock)
    for _, st in stages_of("brain", doc):
        sub = st.get("sub_flow")
        child = sub.get("workflow_id") if isinstance(sub, dict) else None
        pin = pins.get(child) if isinstance(child, str) else None
        if not pin:
            continue  # call_problems says why
        at = f"step {st.get('stage_id')}" + (f" (in {chain[-1]})" if len(chain) > 1 else "")
        if child in chain:
            out.append(f"{at}: a cycle back to {child}")
            continue
        if len(chain) >= BRAIN_MAX_DEPTH:
            out.append(f"{at}: a run has at most {BRAIN_MAX_DEPTH} levels")
            continue
        child_path = f"brain/{child}/{pin}.json"
        child_doc = load(tree.get(child_path, b""))
        if child_doc is None:
            continue
        stages = [s for _, s in stages_of("brain", child_doc)]
        first = next((s for s in stages if not s.get("only_on_fail") and not s.get("finally")), None)
        if (first is None or first.get("kind") == "gate" or str(first.get("human_approval_action") or "").strip()
                or "sub_flow" in first):
            out.append(f"{at}: {child}@{pin} must start with a step of its own, not with an approval or another flow")
        outcomes = {o for spec in catalog_specs(child_doc) if isinstance(spec.get("outcomes"), dict) for o in spec["outcomes"]}
        out += [f"{at}: {child}@{pin} declares the outcome {o}, which already means that a flow did not finish"
                for o in NOT_FINISHED if o in outcomes]
        out += brain_tree_problems(tree, child_path, child_doc, lock, (*chain, child))
    return out


# --- the lock -------------------------------------------------------------------------

def callers(tree: Tree) -> dict[str, tuple[str, dict]]:
    """path: (tier, document) for every flow version that starts a sub-flow."""
    out = {}
    for path, (tier, _, _) in flow_versions(tree).items():
        doc = load(tree[path])
        if doc and calls(tier, doc):
            out[path] = tier, doc
    return out


def resolve(tree: Tree, tier: str, doc: dict) -> dict[str, str] | None:
    """The newest version of each called flow that fits its range; None when one has none."""
    out: dict[str, str] = {}
    for c in calls(tier, doc):
        rng = range_of(tier, c)
        best = rng and isinstance(c.workflow_id, str) and rng.best(candidates(tree, tier, c.workflow_id, doc)[1])
        if not best:
            return None
        if out.get(c.workflow_id, best) != best:
            return None
        out[c.workflow_id] = best
    return dict(sorted(out.items()))


def read_lock(data: bytes | None) -> dict[str, dict[str, str]]:
    doc = load(data) if data else None
    return doc.get("calls") if doc and isinstance(doc.get("calls"), dict) else {}


def lock_bytes(entries: dict) -> bytes:
    return json.dumps({"schema": LOCK_SCHEMA, "calls": entries}, indent=2, sort_keys=True).encode() + b"\n"


def lock_for(base: Tree, head: Tree) -> dict[str, dict[str, str]]:
    """What subflows/lock.json says: published entries as they were, the others resolved now."""
    was = read_lock(base.get(LOCK))
    out = {}
    for path, (tier, doc) in sorted(callers(head).items()):
        if path in base and path in was:
            out[path] = was[path]
        elif (got := resolve(head, tier, doc)) is not None:
            out[path] = got
    return out


def lock_problems(base: Tree, head: Tree) -> list[str]:
    raw = head.get(LOCK)
    have, was, want = read_lock(raw), read_lock(base.get(LOCK)), lock_for(base, head)
    out = []
    if raw is not None and (load(raw) or {}).get("schema") != LOCK_SCHEMA or raw is not None and raw != lock_bytes(have):
        out.append(f"{LOCK} is not as tools/subflows.py lock writes it")
    found = callers(head)
    for path in sorted(have.keys() - found.keys()):
        out.append(f"{path} is in {LOCK} but calls nothing" if FLOW_PATH.fullmatch(path) else f"{LOCK} has an entry that is no flow version")
    for path in sorted(found):
        pins = have.get(path)
        if pins is None:
            out.append(f"{path} is not in {LOCK}: run tools/subflows.py lock")
            continue
        published = path in base and path in was
        expect = was[path] if published else want.get(path)
        if expect is None or pins == expect:
            continue  # nothing to compare with: what it calls has no version that fits, which call_problems says
        if not isinstance(pins, dict):
            out.append(f"{path}: its pins are not an object" + ("; its pins never change" if published else ""))
            continue
        called = {c.workflow_id for c in calls(found[path][0], found[path][1])}
        for child in sorted(pins.keys() | expect.keys(), key=str):
            have_v, want_v = pins.get(child), expect.get(child)
            if have_v == want_v and (child in pins) == (child in expect):
                continue
            name = child if re.fullmatch(ID, child) else "a flow"
            shown = have_v if isinstance(have_v, str) and re.fullmatch(VERSION, have_v) else None
            if published:
                out.append(f"{path} was published " + (f"with {name}@{want_v}" if want_v else f"without {name}")
                           + "; its pins never change")
            elif child not in called:
                out.append(f"{path} pins {name}, which it does not call")
            elif shown:
                out.append(f"{path} pins {name}@{shown}, but the newest that fits is {want_v}")
            else:
                out.append(f"{path} pins {name} wrongly; the newest that fits is {want_v}")
    return out


# --- sources in subflows/ ------------------------------------------------------------

def source_problems(base: Tree, head: Tree) -> list[str]:
    out = []
    for path in sorted(p for p in base if p.startswith("subflows/") and p != LOCK):
        if path not in head:
            out.append(f"{path} was published and must not be removed")
        elif head[path] != base[path]:
            out.append(f"{path} was published and must not change; add a new version")
    for path in sorted(p for p in head if p.startswith("subflows/") and p != LOCK and p not in base):
        m = SOURCE.fullmatch(path)
        if not m:
            out.append(f"{path}: only {LOCK}, subflows/shared/<id>/<version>.json and subflows/lite/<id>/<version>.json belong in subflows/")
            continue
        tier, flow, version = m.groups()
        doc = load(head[path])
        if doc is None:
            out.append(f"{path}: not a JSON object")
            continue
        if tier == "shared":
            if (doc.get("id"), doc.get("version")) != (flow, version):
                out.append(f"{path}: the id or version inside does not match the path")
            if f"shared/{flow}/{version}.json" not in head:
                out.append(f"{path} names no flow version here: it declares shared/{flow}/{version}.json")
            decl = {k: v for k, v in doc.items() if k not in ("id", "version")}
        else:
            if (doc.get("workflow_id"), doc.get("version")) != (flow, version):
                out.append(f"{path}: the id or version inside does not match the path")
            if doc.get("child_only") is not True:
                out.append(f"{path}: a Lite sub-flow is child_only: true; it goes into every pack that calls it, and a "
                           "playbook a person can start is in one pack only")
            if LITE_KEY not in doc:
                out.append(f"{path}: declares no inputs and outputs (its \"{LITE_KEY}\" key)")
                continue
            decl = doc[LITE_KEY]
            engine = lite_engine(head)
            if (engine or 0) < LITE_SPAWN_FIELDS["inputs"] and isinstance(decl, dict) and decl.get("inputs"):
                out.append(f"{path}: a Lite sub-flow declares no inputs until Lite engine {LITE_SPAWN_FIELDS['inputs']} "
                           f"is released ({released(engine)}): no caller could pass them")
        out += [f"{path}: {p}" for p in interface_problems(decl)]
    return out


# --- Lite pack assembly ------------------------------------------------------------

def lite_sources(tree: Tree) -> dict[str, dict[str, dict]]:
    out: dict[str, dict[str, dict]] = {}
    for path in tree:
        m = SOURCE.fullmatch(path)
        if m and m[1] == "lite" and (doc := load(tree[path])) is not None:
            out.setdefault(m[2], {})[m[3]] = doc
    return out


def spawns(workflow: dict) -> list[tuple[str, object]]:
    return [(c.workflow_id, c.version) for c in calls("lite", {"workflows": [workflow]}) if isinstance(c.workflow_id, str)]


def assemble(pack: dict, tree: Tree) -> bytes:
    """The pack with the version of each sub-flow it calls that fits every call, from subflows/lite/.

    The pack's own playbooks stay as they are, in their order; the sub-flows follow, by id, without their
    declaration. Assembling an assembled pack gives the same bytes.
    """
    sources = lite_sources(tree)
    shared = [{k: v for k, v in doc.items() if k != LITE_KEY} for versions in sources.values() for doc in versions.values()]
    own = []
    for w in pack.get("workflows") or []:
        if isinstance(w, dict) and w.get("workflow_id") in sources:
            if w not in shared:  # an earlier assembly's copy is dropped and chosen again; anything else is the pack's own
                raise Problem(f"the pack's own workflow {w.get('workflow_id')} has the id of a shared sub-flow in "
                              "subflows/lite/: rename one of them")
            continue
        own.append(w)

    def ranges_of(chosen: dict[str, str]) -> dict[str, list[Range]]:
        out: dict[str, list] = {}
        for w in own + [sources[c][v] for c, v in chosen.items()]:
            for child, version in spawns(w):
                if child in sources:
                    r = ANY if version is None else Range.parse(version)
                    if not r:
                        raise Problem(f"a call of {child} has a version that is not an exact version or a range")
                    out.setdefault(child, []).append(r)
        return out

    direct = ranges_of({})
    for child, rs in sorted(direct.items()):
        if not any(all(r.matches(v) for r in rs) for v in sources[child]):
            raise Problem(f"no version of {child} fits every call in the pack")

    def search(chosen: dict[str, str]) -> dict[str, str] | None:
        """Sub-flows in id order, each from its newest version down; the first choice that fits every call
        wins, the calls of the chosen versions included. A pack has a handful of sub-flows, so this is quick."""
        ranges = ranges_of(chosen)
        if any(not all(r.matches(v) for r in ranges.get(c, [])) for c, v in chosen.items()):
            return None
        pending = sorted(ranges.keys() - chosen.keys())
        if not pending:
            return chosen
        child = pending[0]
        for v in sorted((v for v in sources[child] if all(r.matches(v) for r in ranges[child])), key=semver, reverse=True):
            if (found := search({**chosen, child: v})) is not None:
                return found
        return None

    chosen = search({})
    if chosen is None:
        raise Problem("the calls in the pack fit no one version of each sub-flow, the sub-flows' own calls included")
    children = [{k: v for k, v in sources[c][chosen[c]].items() if k != LITE_KEY} for c in sorted(chosen)]
    return json.dumps({**pack, "workflows": own + children}, indent=2).encode() + b"\n"


def assemble_paths(paths, base: Tree, head: Tree) -> dict[str, bytes]:
    """The assembled bytes of each pack. A published pack is never built again, so it is refused."""
    out = {}
    for path in paths:
        m = FLOW_PATH.fullmatch(path)
        if not m or m[1] != "lite":
            raise Problem(f"{path} is not a Lite pack (lite/<pack>/<version>.json)")
        if path in base:
            raise Problem(f"{path} is published: assemble a new version instead")
        doc = load(head.get(path, b""))
        if doc is None:
            raise Problem(f"{path} is not a JSON object here")
        out[path] = assemble(doc, head)
    return out


def lite_catalog_problems(catalog: dict) -> list[str]:
    """What tamma-brain's lite-catalog.json, at the released commit, says that LITE_SPAWN_FIELDS doesn't. The catalog
    lists each field under engine.features, as features.py reads it. The engine itself is the pin in engine-features.json, which features.pin_problems checks against the same catalog."""
    features = catalog.get("engine", {}).get("features") if isinstance(catalog.get("engine"), dict) else None
    if not isinstance(features, dict) or not features:
        return ["Lite's catalog has no engine.features, where tools/subflows.py reads the SpawnDef fields"]
    out = []
    listed = {}
    for feature, engine in sorted(features.items()):
        if feature.startswith("field:SpawnDef."):
            listed[key := feature.split(".", 1)[1]] = engine
            if LITE_SPAWN_FIELDS.get(key) != engine:
                out.append(f"Lite's catalog adds SpawnDef.{key} in engine {engine}; LITE_SPAWN_FIELDS in tools/subflows.py "
                           f"says {LITE_SPAWN_FIELDS.get(key)}")
    for key, engine in sorted(LITE_SPAWN_FIELDS.items()):
        if key not in listed and key not in LITE_AGREED:
            out.append(f"Lite's catalog no longer lists SpawnDef.{key}, which LITE_SPAWN_FIELDS in tools/subflows.py "
                       f"puts at engine {engine}")
    return out


def assembly_problems(path: str, data: bytes, tree: Tree) -> list[str]:
    doc, ids = load(data), lite_sources(tree).keys()
    if not doc or not ids:
        return []
    uses = any(isinstance(w, dict) and (w.get("workflow_id") in ids or any(c in ids for c, _ in spawns(w)))
               for w in doc.get("workflows") or [])
    if not uses:
        return []
    try:
        built = assemble(doc, tree)
    except Problem as e:
        return [f"{path}: {e}"]
    return [] if built == data else [f"{path} is not assembled from subflows/lite/: run tools/subflows.py assemble {path}"]


# --- all rules -------------------------------------------------------------------------

def problems(base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(failures, notes). A failure is in something new; the same in a published version is a note."""
    fail, notes = source_problems(base, head) + lock_problems(base, head), []
    pins = read_lock(head.get(LOCK))
    try:
        needs = features.side_needs(head)
    except ValueError:
        needs = {}  # check.py names it
    for path, (tier, flow, version) in sorted(flow_versions(head).items()):
        doc = load(head[path])
        if doc is None:
            continue  # check.py says what is wrong with it
        found = [f"{path}: {p}" for p in call_problems(head, tier, doc, pins[path] if isinstance(pins.get(path), dict) else {})]
        if tier == "brain":
            found += [f"{path}: {p}" for p in brain_stage_problems(doc)]
            found += [f"{path}: {p}" for p in brain_tree_problems(head, path, doc, pins, (flow,))]
            notes += [f"{path}: {n}" for n in child_approval_notes(head, path, doc, pins)]
        if tier == "brain" and BRAIN_KEY in (doc.get("customProperties") or {}):
            found += [f"{path}: {p}" for p in interface_problems(doc["customProperties"][BRAIN_KEY])]
        found += [f"{path}: {p}" for p in floor_problems(head, path, doc, pins, needs)]
        if path not in base:
            if tier == "lite":
                found += assembly_problems(path, head[path], head)
            fail += found
        else:
            notes += [f"{p} (published)" for p in found]
    failed, said = engine_problems(base, head, pins)
    fail, notes = fail + failed, notes + said
    return list(dict.fromkeys(fail)), list(dict.fromkeys(notes))


# --- what a caller has to declare ---------------------------------------------------------
# A caller declares at least what every version it pins needs, nested pins included: the engine (`requires`), Desktop
# features and, for a Lite playbook, `min_protocol`. The engine is also at least that of a flow it only offers
# (next_flow) or sends a refusal to (refusalRoutes): engine_problems. Then a version that pins a held sub-flow is held
# by the same rule, and a product that cannot run the sub-flow never chooses the caller (docs/STORE.md).

def floor(needs: list[str]) -> tuple[int, ...] | None:
    """The highest of `>=N` needs, or None when none can be read (check.py names a bad one)."""
    got = []
    for n in needs:
        try:
            got.append(minimum(n))
        except (ValueError, TypeError):  # TypeError: not a text, or none
            pass
    return max(got, default=None)


def pinned_paths(tree: Tree, path: str, lock: dict) -> list[str]:
    """The files of the versions a Brain or Desktop version pins in subflows/lock.json."""
    tier = FLOW_PATH.fullmatch(path)[1]
    pins = lock.get(path) if isinstance(lock.get(path), dict) else {}
    out = []
    for child, pin in sorted(pins.items()):
        for t in (tier, "shared"):
            if f"{t}/{child}/{pin}.json" in tree:
                out.append(f"{t}/{child}/{pin}.json")
                break
    return out


def pinned_below(tree: Tree, path: str, lock: dict) -> list[str]:
    """The files of every version `path` pins, nested pins included, `path` itself left out (brain_tree_problems
    names a cycle)."""
    found: dict[str, None] = {}
    todo = pinned_paths(tree, path, lock)
    while todo:
        child = todo.pop(0)
        if child != path and child not in found:
            found[child] = None
            todo += pinned_paths(tree, child, lock)
    return list(found)


REFUSAL_ROUTES = "refusalroutes"  # tamma refuses another case, but reads the name in any (BrainFlowValidator.RefusalRouteProblems)
# A refusal route to debugging starts no flow: that is the parent's or the client's to do (tamma's DesktopRefusals.FlowOf,
# DesktopRefusals.cs:138 at 5d2dfb9).
DEBUGGING = "desktop-debug"


def refusal_flows(doc: dict) -> set[str]:
    """The flows a coded flow's `refusalRoutes` starts for a disputed refusal: its "flow:<id>" targets but debugging. It
    is a JSON object or the text of one, on an activity as {"expression": {"value": ...}}, or the default of an input
    or variable."""
    found: set[str] = set()

    def read(value) -> None:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return
        if not isinstance(value, dict):
            return
        for inner in ("expression", "value", "default", "defaultValue"):
            read(value.get(inner))
        found.update(m[1] for v in value.values() if isinstance(v, str) and (m := re.fullmatch(rf"flow:({ID})", v)))

    for o in features.objects(doc):
        for key, value in o.items():
            if key.lower() == REFUSAL_ROUTES:
                read(value)
        if isinstance(o.get("name"), str) and o["name"].lower() == REFUSAL_ROUTES:
            read({k: v for k, v in o.items() if k != "name"})
    return found - {DEBUGGING}


CODING_INIT = "Tamma.BrainCell.DesktopCodingInitActivity"


def coded_refusal_flows(doc: dict) -> set[str]:
    """The flows tamma starts for a disputed refusal: the "flow:<id>" targets, but debugging, of a Literal under exactly
    `refusalRoutes` on the coding init activity in the root (BrainFlowValidator.RefusalFlowsOf at 4f6b6f9). refusal_flows
    reads more, so that a floor is never too low; this reads no more than tamma, so that nothing is excused by mistake."""
    found: set[str] = set()
    for o in features.objects({"root": doc.get("root")}):
        given = o.get("refusalRoutes") if o.get("type") == CODING_INIT else None
        says = given.get("expression") if isinstance(given, dict) else None
        if not isinstance(says, dict) or says.get("type") != "Literal" or not isinstance(says.get("value"), str):
            continue
        try:
            routed = json.loads(says["value"])
        except ValueError:
            continue
        if isinstance(routed, dict):
            found.update(m[1] for v in routed.values() if isinstance(v, str) and (m := re.fullmatch(rf"flow:({ID})", v)))
    return found - {DEBUGGING}


def run_pinned(tier: str, doc: dict) -> set[str]:
    """The flows a version runs at the exact version subflows/lock.json pins. A Brain cell does so only for a flow a
    `sub_flow` stage of the spec it runs starts (tamma's BrainFlowSubflows.PinOf, BrainFlowSubflows.cs:30-45 at
    5d2dfb9); for any other in requires.flows it takes the newest version in range that runs in its pool
    (BrainCellBridgeService.PinSubflowsAsync), whatever the lock says. Desktop resolves no range."""
    if tier != "brain":
        return {c.workflow_id for c in calls(tier, doc) if isinstance(c.workflow_id, str)}
    stages = (features.effective_spec(doc) or {}).get("stages")
    subs = [s["sub_flow"] for s in stages if isinstance(s, dict) and isinstance(s.get("sub_flow"), dict)] if isinstance(stages, list) else []
    return {s["workflow_id"] for s in subs if isinstance(s.get("workflow_id"), str)}


class Callees(NamedTuple):
    started: dict[str, list[str]]  # {flow id: the files of the versions it may be}: what a run of the version starts
    offered: dict[str, list[str]]  # the same, of the flows its ends only offer (next_flow)
    exact: set[str]                # of started: run_pinned
    refusals: set[str]             # of started: the flows of its refusalRoutes
    unlisted: set[str]             # offered, or in refusalRoutes, and not in requires.flows: nothing starts them


def callees(tree: Tree, path: str, doc: dict, lock: dict) -> Callees:
    """The flows a Brain or Desktop version starts (calls, refusalRoutes) or offers, whatever their pools. An empty list:
    no version of it that fits is here."""
    tier = FLOW_PATH.fullmatch(path)[1]
    listed = (doc.get("requires") or {}).get("flows")
    listed = listed if isinstance(listed, dict) else {}
    pins = lock.get(path) if isinstance(lock.get(path), dict) else {}
    exact, refusals, offers = run_pinned(tier, doc), refusal_flows(doc), offer_only(tier, doc, set())

    def files(named) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for child, version in named:
            if not isinstance(child, str):
                continue  # call_problems names it
            found = out.setdefault(child, [])
            rng = ANY if version is None else Range.parse(version)
            where, versions = candidates(tree, tier, child, doc)
            fit = [v for v in versions if rng and rng.matches(v)]
            # Without a pin the product picks among all that fit, by its pool and by what it can run, so each counts and
            # the highest engine is the floor: a lower one would hold only until it picks that version. It is not
            # always the newest version's.
            for v in [pins[child]] if child in exact and pins.get(child) in fit else fit:
                if (file := f"{where}/{child}/{v}.json") != path and file not in found:
                    found.append(file)
        return out

    # Neither a refusal route nor an offer has a version of its own: requires.flows says it. tamma pins only what is
    # listed there, and its validator refuses a version that names another. (It refuses an offer with a range too:
    # BrainFlowSubflows.NextPinOf wants an exact version.)
    return Callees(files([(c.workflow_id, c.version) for c in calls(tier, doc)] + [(f, listed[f]) for f in sorted(refusals & listed.keys())]),
                   files((f, listed[f]) for f in sorted(offers & listed.keys())),
                   exact, refusals & listed.keys(), (refusals | offers) - listed.keys())


def pools_of(tier: str, doc: dict) -> frozenset[str]:
    """The pools whose cells run a Brain version. Both for one that names none, which tamma does not load. Desktop has none."""
    says = (doc.get("customProperties") or {}).get("tamma:pools") if tier == "brain" else ["desktop"]
    says = frozenset(p for p in says if isinstance(p, str)) if isinstance(says, list) else frozenset()
    return says or frozenset({"desktop", "saas"})


def run_with(path: str, pool: str, direct: dict[str, Callees], pools: dict[str, frozenset[str]]) -> set[str]:
    """The files of every version a run of `path` in a cell of `pool` may start, below what it starts too, as
    PinSubflowsAsync goes down (BrainCellBridgeService.cs:2696-2735 at 5d2dfb9): only versions for that pool; and of a
    flow no `sub_flow` stage and no refusal route starts, only the flows of its own refusalRoutes."""
    seen: set[tuple[str, bool]] = set()
    todo = [(path, False)]
    while todo:
        at, refusals_only = todo.pop()
        its = direct[at]
        for flow, files in its.started.items():
            refusal = flow in its.refusals
            if refusals_only and not refusal:
                continue
            for step in ((f, flow not in its.exact and not refusal) for f in files if pool in pools.get(f, ())):
                if step[0] != path and step not in seen:
                    seen.add(step)
                    todo.append(step)
    return {f for f, _ in seen}


LOWEST = (1,)


def shown(engine: tuple[int, ...]) -> str:
    return ">=" + ".".join(map(str, engine))


def named(path: str) -> str:
    return "@".join(FLOW_PATH.fullmatch(path).group(2, 3))


def engine_problems(base: Tree, head: Tree, lock: dict) -> tuple[list[str], list[str]]:
    """(failures, notes): requires.engine of a Brain or Desktop version is at least that of every flow version it starts,
    offers or sends a refusal to. The cell applies a flow's rules by the engine that version itself declares, so with a
    lower one it runs, and silently loses the rules the other flow counts on.

    Only a version that runs in a pool of the caller counts: a cell runs in one, and picks only versions for it. A flow
    below one it starts counts where it is part of the same run (run_with), through published versions as well. What a
    flow below only offers does not: the offer is of a run after that one ends, and starts nothing in this one.

    A published version cannot be changed, so there it is a note; and a new version of the other flow that a published
    one may pick fails instead, for it is the change that lowers the published one below what it starts."""
    fail, notes = [], []
    docs = {p: doc for p, (tier, _, _) in sorted(flow_versions(head).items()) if tier != "lite" and (doc := load(head[p])) is not None}
    direct = {p: callees(head, p, doc, lock) for p, doc in docs.items()}
    pools = {p: pools_of(FLOW_PATH.fullmatch(p)[1], doc) for p, doc in docs.items()}
    engines: dict[str, tuple | None] = {}  # None: declared, and cannot be read
    for p, doc in docs.items():
        says = requires(FLOW_PATH.fullmatch(p)[1], doc).get("engine")
        engines[p] = LOWEST if says is None else floor([says])

    def say(about: str, text: str) -> None:
        if about in base:
            notes.append(f"{about}: {text} (published)")
        else:
            fail.append(f"{about}: {text}")

    for path in docs:
        its = direct[path]
        own_picks = {f for files in (*its.started.values(), *its.offered.values()) for f in files if f in docs and pools[f] & pools[path]}
        reach = own_picks.union(*(run_with(path, pool, direct, pools) for pool in pools[path]))
        own = engines[path] or LOWEST
        says = shown(own) if engines[path] and requires(FLOW_PATH.fullmatch(path)[1], docs[path]) else "no engine"
        tops: dict[str, str] = {}  # {flow id: its version with the highest engine}
        for file in sorted(reach):
            if engines[file] is None:
                say(file, f"requires.engine of {named(file)} cannot be read, so {named(path)} cannot be checked against it")
                continue
            flow, rank = FLOW_PATH.fullmatch(file)[2], lambda f: (engines[f], semver(FLOW_PATH.fullmatch(f)[3]))
            tops[flow] = max(tops.get(flow, file), file, key=rank)
        for _, top in sorted(tops.items()):
            if own < engines[top]:
                say(path, "requires.engine is lower than a flow it starts, offers or routes to needs: "
                          f"{named(path)} declares {says}, {named(top)} needs {shown(engines[top])}")
        if path in base:
            # Only what it may pick itself: a new version that breaks it from further down breaks one in between too.
            for file in sorted(own_picks - base.keys()):
                if engines[file] and own < engines[file]:
                    fail.append(f"{file}: requires.engine is higher than a published flow that may pick it declares: {named(file)} "
                                f"needs {shown(engines[file])}, {named(path)} declares {says}; publish it outside that range")
        for flow in sorted(its.unlisted):
            notes.append(f"{path}: offers or routes to {flow}, which requires.flows does not list: its engine is not checked")
        called = {c.workflow_id for c in calls(FLOW_PATH.fullmatch(path)[1], docs[path])}
        for flow, files in sorted({**its.started, **its.offered}.items()):
            if not files and flow not in called and flow != FLOW_PATH.fullmatch(path)[2]:  # call_problems names a call of one
                notes.append(f"{path}: offers or routes to {flow}, and no version of it that fits is here: its engine is not checked")
            elif files and not own_picks.intersection(files):
                notes.append(f"{path}: starts, offers or routes to {flow}, and no version of it that fits runs in its pools: "
                             "its engine is not checked")
    return fail, notes


def lite_floor_problems(doc: dict) -> list[str]:
    """A playbook's `min_protocol` and `requires` are at least those of every playbook it spawns, nested."""
    flows = [w for w in doc.get("workflows") or [] if isinstance(w, dict)]
    by_id = {w.get("workflow_id"): w for w in flows}

    def playbook(w: dict) -> str:
        return f"{w.get('workflow_id')}@{w.get('version')}"

    def below(w: dict, seen: frozenset) -> tuple[int, dict[str, tuple[tuple, str]]]:
        """(the highest min_protocol, {requirement: (the highest need, the playbook that has it)})."""
        proto, reqs = 0, {}
        for child_id, _ in spawns(w):
            child = by_id.get(child_id)
            if child is None or child_id in seen:
                continue
            p, r = below(child, seen | {child_id})
            own = child.get("min_protocol") if type(child.get("min_protocol")) is int else 0
            proto = max(proto, p, own)
            for k, (need, who) in [*((k, (floor([v]), playbook(child))) for k, v in (child.get("requires") or {}).items()), *r.items()]:
                if need and (k not in reqs or need > reqs[k][0]):
                    reqs[k] = need, who
        return proto, reqs

    out = []
    for w in flows:
        if not spawns(w):
            continue
        proto, reqs = below(w, frozenset({w.get("workflow_id")}))
        at = f"{w.get('workflow_id')}"
        mine = w.get("min_protocol") if type(w.get("min_protocol")) is int else 0
        if mine < proto:
            out.append(f"{at}: min_protocol is lower than a playbook it spawns needs")
        have = w.get("requires") or {}
        for k in sorted(reqs):
            got = floor([have[k]]) if isinstance(have.get(k), str) else None
            need, who = reqs[k]
            if got is None or got < need:
                out.append(f"{at}: requires.{k} is lower than a playbook it spawns needs: "
                           f"{playbook(w)} declares {shown(got) if got else f'no {k}'}, {who} needs {shown(need)}")
    return out


def floor_problems(tree: Tree, path: str, doc: dict, lock: dict, needs: dict) -> list[str]:
    """What a caller declares below what the versions it pins need: Desktop features, and all of it in a Lite pack
    (engine_problems has the engines of the others)."""
    tier, flow, version = FLOW_PATH.fullmatch(path).groups()
    if tier == "lite":
        return lite_floor_problems(doc)
    out = []
    feats = set().union(*(features.declared(*FLOW_PATH.fullmatch(p).groups(), load(tree[p]) or {}, needs)
                          for p in pinned_below(tree, path, lock)))
    if feats - set(features.declared(tier, flow, version, doc, needs)):
        field = f'customProperties["{features.BRAIN_KEY}"]' if tier == "brain" else f'{features.NEEDS} "{tier}/{flow}@{version}"'
        out.append(f"{field} lacks a Desktop feature a sub-flow it pins needs, nested pins included")
    return out


# --- the copy check ----------------------------------------------------------------------

def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", re.sub(r"\{\{[^}]*\}\}", " ", text.lower()))


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, words(a), words(b), autojunk=False).ratio()


class Step(NamedTuple):
    group: str    # brain, lite or desktop: a step is compared only within its group
    flow: str     # "brain/add-logging@1.2.0", "lite/reference@1.4.0 lite-coding", or a sub-flow's "review-and-fix@1.1.0"
    stage: str
    kind: tuple   # role, then the tools or the action: what has to be the same
    text: str
    approval: object = None  # a Brain step's human_approval_action: compared apart, and only reported


def text_of(brief) -> str:
    """A brief's words: plain text, or a Brain brief's fill text; anything else is no text."""
    if isinstance(brief, dict):
        brief = brief.get("fill")
    return brief if isinstance(brief, str) else ""


def step_of(tier: str, st: dict) -> tuple[tuple, str, object] | None:
    """(what has to be the same, the words to compare, the approval). A Brain step's approval metadata is left out of
    the comparison: the same step with another approval is still a copy, and the warning says the approvals differ."""
    if "sub_flow" in st or st.get("spawn"):
        return None  # a call, not a copy
    if tier == "brain":
        return ((st.get("role"), st.get("kind"), tuple(sorted(map(str, st.get("allowed_tools") or []))), st.get("action_key")),
                text_of(st.get("brief")) or text_of(st.get("human_approval_question")), st.get("human_approval_action"))
    if tier == "lite":
        acts = sorted((str(c.get("type")), str(c.get("action_key"))) for c in st.get("exact_calls") or [] if isinstance(c, dict))
        return (st.get("role"), st.get("kind"), tuple(acts)), st.get("template") or "", None
    if st.get("kind") == "model":  # local engine 3 (Desktop 0.1.70)
        return (st.get("kind"), st.get("role"), st.get("tools", "read_only")), text_of(st.get("brief")), None
    return (st.get("kind"), st.get("action")), json.dumps(st.get("params") or {}, sort_keys=True), None


def newest(tree: Tree) -> dict[tuple[str, str], str]:
    """(tier, id): the path of its newest version."""
    out: dict = {}
    for path, (tier, flow, version) in sorted(flow_versions(tree).items(), key=lambda x: semver(x[1][2])):
        out[tier, flow] = path
    return out


def steps(tree: Tree) -> tuple[list[Step], dict[str, list[Step]]]:
    """(steps of the newest version of every flow that is not a sub-flow, steps of each sub-flow by group).
    A group is a tier's sub-flows: brain, lite, or desktop (shared sub-flows, called from shared and local)."""
    group = {"brain": "brain", "lite": "lite", "shared": "desktop", "local": "desktop"}
    lite_ids = lite_sources(tree)
    flows: list[Step] = []
    subs: dict[str, list[Step]] = {}
    for (tier, flow), path in sorted(newest(tree).items()):
        doc = load(tree[path]) or {}
        version = FLOW_PATH.fullmatch(path)[3]
        is_sub = tier != "lite" and interface(tree, tier, flow, version) is not None
        for prefix, st in stages_of(tier, doc):
            got = step_of(tier, st)
            owner = prefix.strip()
            if not got or (tier == "lite" and owner in lite_ids):
                continue
            s = Step(group[tier], f"{flow}@{version}" if is_sub else f"{tier}/{flow}@{version}" + (f" {owner}" if owner else ""),
                     str(st.get("stage_id")), *got)
            (subs.setdefault(group[tier], []) if is_sub else flows).append(s)
    for child, versions in sorted(lite_ids.items()):
        v = max(versions, key=semver)
        for _, st in stages_of("lite", {"workflows": [versions[v]]}):
            if got := step_of("lite", st):
                subs.setdefault("lite", []).append(Step("lite", f"{child}@{v}", str(st.get("stage_id")), *got))
    return flows, subs


def alike(a: Step, b: Step) -> float | None:
    """How alike two steps of the same kind are, or None when they say too little to compare. A Desktop step is
    its action and parameters, so the same action with the same parameters is a copy even with no words ({})."""
    if a.group == "desktop" and a.text == b.text:
        return 1.0
    if len(words(a.text)) < MIN_WORDS or len(words(b.text)) < MIN_WORDS:
        return None
    return similarity(a.text, b.text)


def copies(tree: Tree, threshold: float = THRESHOLD) -> list[str]:
    """Steps that do what a step of a shared sub-flow does, instead of calling it. Advisory: word overlap cannot
    see that one "not" turns a step around, so a person reads each one."""
    flows, subs = steps(tree)
    out = []
    for s in flows:
        scored = ((alike(s, t), t) for t in subs.get(s.group, []) if t.kind == s.kind)
        best = max(((r, t) for r, t in scored if r is not None), key=lambda x: x[0], default=None)
        if best and best[0] >= threshold:
            differs = "; its human_approval_action differs from the sub-flow step's" if s.approval != best[1].approval else ""
            out.append(f"{s.flow} step {s.stage} is like sub-flow {best[1].flow} step {best[1].stage} "
                       f"({best[0]:.2f}): call the sub-flow instead{differs}")
    return out


def similar_pairs(tree: Tree, threshold: float = THRESHOLD) -> list[tuple[float, Step, Step]]:
    """Every pair of steps in different flows, as similar as a copy: what would be worth a shared sub-flow."""
    flows, subs = steps(tree)
    every = flows + [s for g in subs.values() for s in g]
    by: dict = {}
    for s in every:
        by.setdefault((s.group, s.kind), []).append(s)
    out = []
    for group in by.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.flow != b.flow and (r := alike(a, b)) is not None and r >= threshold:
                    out.append((r, a, b))
    return sorted(out, key=lambda x: (-x[0], x[1].flow, x[1].stage, x[2].flow, x[2].stage))


# --- the command ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    lk = sub.add_parser("lock")
    lk.add_argument("--base", default="origin/main")
    asm = sub.add_parser("assemble")
    asm.add_argument("--base", default="origin/main", help="what is published: a pack there is never built again")
    asm.add_argument("packs", nargs="+", type=Path)
    cp = sub.add_parser("copies")
    cp.add_argument("--all", action="store_true")
    cp.add_argument("--top", type=int, default=0)
    a = ap.parse_args(argv)
    head = work_tree(ROOT)
    if a.cmd == "lock":
        base = commit_tree(ROOT, a.base)
        entries = lock_for(base, head)
        missing = sorted(callers(head).keys() - entries.keys())
        (ROOT / LOCK).parent.mkdir(exist_ok=True)
        (ROOT / LOCK).write_bytes(lock_bytes(entries))
        for path in missing:
            print(f"{path}: a sub-flow it calls has no version that fits; tools/check.py says which", file=sys.stderr)
        return 1 if missing else 0
    if a.cmd == "assemble":
        try:
            built = assemble_paths([f.resolve().relative_to(ROOT).as_posix() for f in a.packs], commit_tree(ROOT, a.base), head)
        except (Problem, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
        for rel, data in built.items():  # nothing is written unless every pack assembles
            (ROOT / rel).write_bytes(data)
            print(f"assembled {rel}", file=sys.stderr)
        return 0
    if a.all:
        pairs = similar_pairs(head)
        print(f"{len(pairs)} pairs of steps in different flows at {THRESHOLD} or more")
        for r, x, y in pairs[:a.top or None]:
            print(f"{r:.2f}  {x.flow} step {x.stage}  ~  {y.flow} step {y.stage}")
        return 0
    found = copies(head)
    print(f"{len(found)} steps copy a shared sub-flow")
    for w in found[:a.top or None]:
        print(w)
    return 0


if __name__ == "__main__":
    sys.exit(main())

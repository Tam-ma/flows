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

Messages name ids, versions, step ids and input names, never a value or a brief.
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
from layout import FLOW_PATH, ID, ROOT, VERSION, Tree, commit_tree, semver, work_tree  # noqa: E402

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


def stages_of(tier: str, doc: dict) -> list[tuple[str, dict]]:
    """(prefix, stage) for every step a flow has, in the format its tier uses."""
    if tier == "lite":
        out = []
        for w in doc.get("workflows") or []:
            if isinstance(w, dict):
                out += [(f"{w.get('workflow_id')} ", s) for s in w.get("stages") or [] if isinstance(s, dict)]
        return out
    if tier == "brain":
        spec = (doc.get("customProperties") or {}).get("tamma:catalogSpec") or {}
        return [("", s) for s in spec.get("stages") or [] if isinstance(s, dict)]
    return [("", s) for s in doc.get("stages") or [] if isinstance(s, dict)]


def calls(tier: str, doc: dict) -> list[Call]:
    """Every sub-flow a version starts: its sub_flow and spawn keys, and requires.flows."""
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
            out.append(Call(where, c.get("workflow_id"), c.get("version"), c.get("inputs"), key))
    if tier != "lite":
        flows = (doc.get("requires") or {}).get("flows") or {}
        out += [Call("requires.flows", k, v, None, "requires") for k, v in flows.items()] if isinstance(flows, dict) else []
    return out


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
    if isinstance(decl["outputs"], list) and not decl["outputs"]:
        out.append("declares no outputs")
    elif outputs and not any("codes" in row for _, row in outputs):
        out.append("no output has codes: one says how it ended, from the closed status and reason codes")
    for n, row in outputs:
        codes = row.get("codes")
        if codes is None:
            continue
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
    """A value written in the flow, not one a run fills in."""
    if isinstance(value, str):
        return "{{" not in value
    if isinstance(value, list):
        return all(map(fixed, value))
    if isinstance(value, dict):
        return all(map(fixed, value.values()))
    return True


def call_problems(tree: Tree, tier: str, doc: dict, pins: dict[str, str]) -> list[str]:
    out = []
    listed = (doc.get("requires") or {}).get("flows") or {}
    for c in calls(tier, doc):
        child = c.workflow_id
        if not isinstance(child, str) or not re.fullmatch(ID, child):
            out.append(f"{c.where}: a {c.key} call names no flow id")
            continue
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
        elif path in base and path in was:
            out += [f"{path} was published with {child}@{v}; its pins never change"
                    for child, v in sorted(was[path].items()) if pins.get(child) != v]
        elif path in want and pins != want[path]:
            for child in sorted(pins.keys() | want[path].keys()):
                if pins.get(child) != want[path].get(child):
                    out.append(f"{path} pins {child}@{pins.get(child)}, but the newest that fits is {want[path].get(child)}"
                               if isinstance(pins.get(child), str) and re.fullmatch(VERSION, pins.get(child) or "")
                               else f"{path} pins {child} wrongly; the newest that fits is {want[path].get(child)}")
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
    own = [w for w in pack.get("workflows") or [] if not (isinstance(w, dict) and w.get("workflow_id") in sources)]
    chosen: dict[str, str] = {}
    for _ in range(len(sources) + 2):  # the calls of a chosen child count too; this settles in a few rounds
        ranges: dict[str, list] = {}
        for w in own + [sources[c][v] for c, v in chosen.items()]:
            for child, version in spawns(w):
                if child in sources:
                    ranges.setdefault(child, []).append(version)
        now = {}
        for child, rs in sorted(ranges.items()):
            parsed = [ANY if r is None else Range.parse(r) for r in rs]
            if not all(parsed):
                raise Problem(f"a call of {child} has a version that is not an exact version or a range")
            fits = [v for v in sources[child] if all(r.matches(v) for r in parsed)]
            if not fits:
                raise Problem(f"no version of {child} fits every call in the pack")
            now[child] = max(fits, key=semver)
        if now == chosen:
            break
        chosen = now
    else:
        raise Problem("the sub-flows' calls do not settle on one version each")
    children = [{k: v for k, v in sources[c][chosen[c]].items() if k != LITE_KEY} for c in sorted(chosen)]
    return json.dumps({**pack, "workflows": own + children}, indent=2).encode() + b"\n"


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
    for path, (tier, flow, version) in sorted(flow_versions(head).items()):
        doc = load(head[path])
        if doc is None:
            continue  # check.py says what is wrong with it
        found = [f"{path}: {p}" for p in call_problems(head, tier, doc, pins.get(path) or {})]
        if tier == "brain" and BRAIN_KEY in (doc.get("customProperties") or {}):
            found += [f"{path}: {p}" for p in interface_problems(doc["customProperties"][BRAIN_KEY])]
        if path not in base:
            if tier == "lite":
                found += assembly_problems(path, head[path], head)
            fail += found
        else:
            notes += [f"{p} (published)" for p in found]
    return list(dict.fromkeys(fail)), list(dict.fromkeys(notes))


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


def step_of(tier: str, st: dict) -> tuple[tuple, str] | None:
    if "sub_flow" in st or st.get("spawn"):
        return None  # a call, not a copy
    if tier == "brain":
        return ((st.get("role"), st.get("kind"), tuple(sorted(map(str, st.get("allowed_tools") or []))),
                 st.get("action_key"), st.get("human_approval_action")),
                st.get("brief") or st.get("human_approval_question") or "")
    if tier == "lite":
        acts = sorted((str(c.get("type")), str(c.get("action_key"))) for c in st.get("exact_calls") or [] if isinstance(c, dict))
        return (st.get("role"), st.get("kind"), tuple(acts)), st.get("template") or ""
    return (st.get("kind"), st.get("action")), json.dumps(st.get("params") or {}, sort_keys=True)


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


def copies(tree: Tree, threshold: float = THRESHOLD) -> list[str]:
    """Steps that do what a step of a shared sub-flow does, instead of calling it."""
    flows, subs = steps(tree)
    out = []
    for s in flows:
        if len(words(s.text)) < MIN_WORDS:
            continue
        best = max(((similarity(s.text, t.text), t) for t in subs.get(s.group, [])
                    if t.kind == s.kind and len(words(t.text)) >= MIN_WORDS), key=lambda x: x[0], default=None)
        if best and best[0] >= threshold:
            out.append(f"{s.flow} step {s.stage} is like sub-flow {best[1].flow} step {best[1].stage} "
                       f"({best[0]:.2f}): call the sub-flow instead")
    return out


def similar_pairs(tree: Tree, threshold: float = THRESHOLD) -> list[tuple[float, Step, Step]]:
    """Every pair of steps in different flows, as similar as a copy: what would be worth a shared sub-flow."""
    flows, subs = steps(tree)
    every = [s for s in flows + [s for g in subs.values() for s in g] if len(words(s.text)) >= MIN_WORDS]
    by: dict = {}
    for s in every:
        by.setdefault((s.group, s.kind), []).append(s)
    out = []
    for group in by.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a.flow != b.flow and (r := similarity(a.text, b.text)) >= threshold:
                    out.append((r, a, b))
    return sorted(out, key=lambda x: (-x[0], x[1].flow, x[1].stage, x[2].flow, x[2].stage))


# --- the command ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    lk = sub.add_parser("lock")
    lk.add_argument("--base", default="origin/main")
    asm = sub.add_parser("assemble")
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
        for f in a.packs:
            f = f.resolve()
            rel = f.relative_to(ROOT).as_posix()
            m = FLOW_PATH.fullmatch(rel)
            if not m or m[1] != "lite":
                ap.error(f"{rel} is not a Lite pack")
            try:
                f.write_bytes(assemble(json.loads(f.read_bytes()), head))
            except Problem as e:
                print(f"{rel}: {e}", file=sys.stderr)
                return 1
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

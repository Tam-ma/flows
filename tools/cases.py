"""The Brain cases (expected/brain/<flow>/cases.json, cases/<version>.json) set what the engine reads, and reach it.

A case stubs a step's reply (tamma's FlowRunner `--stubs`: apps/tamma-elsa/tools/Tamma.FlowRunner/README.md). The
runner merges `receipt` into the normal stub reply, so a key the engine does not read for that stage changes nothing,
and one that clashes with the stage's declared output gets the reply refused as `output_invalid`: the run then takes
the stage's failed route, and the case proves nothing about the result it is named for. Two rules:

1. A case sets only receipt keys the engine reads for that stage:
   - `result`: a stage with `seats`, or one that lists `result`s without a declared output (`output.result_from`).
     With a declared output the result is `receipt.report.<result_from>`.
   - `votes`: a stage with `seats`. `items`: one with `for_each`. `calls`: one with `after`.
   - `receipt.report.<field>`: only on a stage whose `output.report` declares fields, only those fields, and only a
     value their `enum` lists. A wrong value is refused as `output_invalid` too, and a failed route that asks with
     its own reason, or a silent retry, hides that in the recorded runs: so it is checked here, by the case itself.
   A stage id is looked up in the version, then in every Brain version (a sub-flow's stages answer to their plain
   id too); `<flow>/<stage>` in that flow's versions. A key is refused only when no stage found with that id reads it.
   Ids found nowhere, `*`, `$inputs` and `$capabilities` are left alone.
2. No run of a case ends a reply in `output_invalid`, unless the case's name says it is for that (`output_invalid`). A run
   belongs to the case whose name follows its protocol (`v3, <case>` or `v3, <case>, ...`), the longest when two do.

Files that cannot be read are left to the checks that read them.
"""
from __future__ import annotations

import json
import re

from features import catalog_specs
from layout import Tree

CASES = re.compile(r"expected/brain/([^/]+)/(?:cases/([^/]+)|cases)\.json")
EXPECTED = re.compile(r"expected/brain/([^/]+)/(\d+\.\d+\.\d+)\.json")
VERSION = re.compile(r"brain/([^/]+)/(\d+\.\d+\.\d+)\.json")
INVALID = "output_invalid"
SHAPED = {"votes": "seats", "items": "for_each", "calls": "after"}


def _json(tree: Tree, path: str):
    try:
        return json.loads(tree[path])
    except (KeyError, ValueError, TypeError):
        return None


def _stages(tree: Tree) -> dict[tuple[str, str], dict[str, dict]]:
    out = {}
    for path in tree:
        m = VERSION.fullmatch(path)
        doc = _json(tree, path) if m else None
        if isinstance(doc, dict):
            out[m.groups()] = {s["stage_id"]: s for spec in catalog_specs(doc) for s in (spec.get("stages") or [])
                               if isinstance(s, dict) and isinstance(s.get("stage_id"), str)}
    return out


def _cases(tree: Tree) -> dict[tuple[str, str], tuple[str, dict]]:
    """{(flow, version): (its cases file, the cases)}: a version's own file, else its flow's."""
    files = {}
    for path in tree:
        m = CASES.fullmatch(path)
        doc = _json(tree, path) if m else None
        if isinstance(doc, dict):
            files[m.groups()] = (path, doc)
    versions = {k for k in _stages(tree)}
    return {(f, v): files.get((f, v)) or files[f, None] for f, v in versions if (f, v) in files or (f, None) in files}


def _why_not(stage: dict, key: str, value) -> str | None:
    """Why the engine does not read `receipt.<key>` = value at this stage, or None when it does."""
    output = stage.get("output") if isinstance(stage.get("output"), dict) else {}
    result_from, declared = output.get("result_from"), output.get("report")
    if key == "result":
        if stage.get("seats") or (stage.get("result") and not result_from):
            return None
        return (f"set receipt.report.{result_from}" if result_from else "the stage declares no result to set")
    if key in SHAPED:
        return None if stage.get(SHAPED[key]) else f"only a stage with {SHAPED[key]} reads it"
    if key == "report":
        if not isinstance(declared, dict) or not declared:
            return "the stage declares no report; leave receipt.report out"
        if not isinstance(value, dict):
            return None
        extra = sorted(set(value) - set(declared))
        if extra:
            return f"{', '.join('receipt.report.' + f for f in extra)}: set receipt.report.<field> only for {', '.join(sorted(declared))}"
        wrong = sorted(f for f, v in value.items() if isinstance(declared[f], dict)
                       and isinstance(declared[f].get("enum"), list) and v not in declared[f]["enum"])
        if wrong:
            return f"{', '.join('receipt.report.' + f for f in wrong)} is not a value the stage declares for it"
    return None


def _receipts(entry) -> list[dict]:
    entries = entry if isinstance(entry, list) else [entry]
    return [e["receipt"] for e in entries if isinstance(e, dict) and isinstance(e.get("receipt"), dict)]


def receipt_problems(tree: Tree) -> list[str]:
    stages = _stages(tree)
    by_id: dict[str, list[dict]] = {}
    for ss in stages.values():
        for sid, s in ss.items():
            by_id.setdefault(sid, []).append(s)
    out, seen = [], set()
    for (flow, version), (path, doc) in sorted(_cases(tree).items()):
        for name, case in doc.items():
            if not isinstance(case, dict):
                continue
            for key, entry in case.items():
                if key in ("*", "$inputs", "$capabilities"):
                    continue
                if "/" in key:
                    owner, sid = key.split("/", 1)
                    found = [ss[sid] for (f, _), ss in stages.items() if f == owner and sid in ss]
                else:
                    sid = key
                    own = stages.get((flow, version), {}).get(sid)
                    found = [own] if own else by_id.get(sid, [])
                if not found:
                    continue
                for receipt in _receipts(entry):
                    for k, v in receipt.items():
                        why = [_why_not(s, k, v) for s in found]
                        if all(why):
                            line = (f"{path}: case '{name}': {key}: the engine does not read receipt.{k} there; {why[0]}"
                                    if k != "report" else f"{path}: case '{name}': {key}: {why[0]}")
                            if line not in seen:
                                seen.add(line)
                                out.append(line)
    return out


def _owner(run: str, names: list[str]) -> str | None:
    rest = run.split(", ", 1)[1] if ", " in run else ""
    owners = [n for n in names if rest == n or rest.startswith(n + ", ")]
    return max(owners, key=len) if owners else None


def run_problems(tree: Tree) -> list[str]:
    cases = _cases(tree)
    out = []
    for path in sorted(tree):
        m = EXPECTED.fullmatch(path)
        doc = _json(tree, path) if m else None
        if not isinstance(doc, dict) or m.groups() not in cases:
            continue
        names = [n for n in cases[m.groups()][1] if isinstance(n, str)]
        directives = doc.get("directives") if isinstance(doc.get("directives"), dict) else {}
        for run, lines in (doc.get("runs") or {}).items():
            case = _owner(run, names) if isinstance(lines, list) else None
            if case is None or INVALID in case:
                continue
            for line in lines:
                d = directives.get(line) if isinstance(line, str) else None
                body = d.get("body") if isinstance(d, dict) and isinstance(d.get("body"), dict) else {}
                if body.get("reason_code") == INVALID:
                    out.append(f"{path}: run '{run}': {body.get('stage_id')}'s reply was refused as {INVALID}, so case "
                               f"'{case}' does not reach the result it sets")
                    break
    return out


def problems(tree: Tree) -> list[str]:
    return receipt_problems(tree) + run_problems(tree)

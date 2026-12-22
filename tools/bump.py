"""The version bump a new Brain version needs, as tamma's test of every flow history checks it
(BrainFlows/FlowBumpRules.cs; BrainFlowDefinitionFileTests.Each_flow_history_is_linear_and_every_change_has_the_bump_it_needs,
at Tam-ma/tamma 69db5bf). The structure check runs it, so a wrong bump fails before the Brain product check:

- major: a workflow input, output or outcome, or a step (an id with a type anywhere under root), removed or changed;
- minor: one added; a higher engine (requires.engine); other pools (customProperties["tamma:pools"]); other
  sub-flow pins (requires.flows);
- patch: anything else. A version that changes nothing is refused, and one that names tamma:rollbackOf with exactly
  that earlier version's content needs only a patch.

Each version's `version` (Elsa's), a whole number, is its place in the flow's history: 1, 2, 3, ...
"""
from __future__ import annotations

import json
import re

from layout import FLOW_PATH, Tree, semver

ORDER = ("none", "patch", "minor", "major")
ROLLBACK_OF = "tamma:rollbackOf"
FLOW_VERSION = "tamma:flowVersion"


class Num(str):
    """A JSON number as written: tamma compares a number's own text (1.0 is not 1.00)."""


def _load(data) -> object:
    return json.loads(data, parse_int=Num, parse_float=Num)


def _json(o, sort: bool) -> str:
    """JSON text of a value with numbers as written; keys sorted for a canonical form (FlowBumpRules.Canonical) or
    in their own order (ToJsonString)."""
    if isinstance(o, dict):
        items = sorted(o.items()) if sort else o.items()
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + _json(v, sort) for k, v in items) + "}"
    if isinstance(o, list):
        return "[" + ",".join(_json(v, sort) for v in o) + "]"
    if isinstance(o, Num):
        return str(o)
    return json.dumps(o, ensure_ascii=False)


def _engine(doc: dict) -> int:
    """BrainFlowCatalog.ParseEngineRequirement: ">=N" or ">=N.M...", raised to N+1 when a later part is not 0."""
    text = (doc.get("requires") or {}).get("engine") if isinstance(doc.get("requires"), dict) else None
    if not isinstance(text, str) or not text.startswith(">="):
        return 0
    parts = text[2:].split(".")
    if not all(re.fullmatch(r"[0-9]+", p) for p in parts) or any(int(p) > 2**31 - 1 for p in parts):
        return 0
    n = [int(p) for p in parts]
    return n[0] + 1 if any(n[1:]) and n[0] < 2**31 - 1 else n[0]


def _pools(doc: dict) -> list[str]:
    pools = (doc.get("customProperties") or {}).get("tamma:pools")
    return [str(p) for p in pools] if isinstance(pools, list) else []


def _subflows(doc: dict) -> str:
    flows = (doc.get("requires") or {}).get("flows")
    flows = flows if isinstance(flows, dict) else {}
    return ";".join(f"{k}={str(v).strip()}" for k, v in sorted(flows.items()))


def content(doc: dict) -> str:
    """The definition with its version markers taken out, canonical (FlowBumpRules.Content)."""
    doc = {k: v for k, v in doc.items() if k not in ("$schema", "version")}
    if isinstance(doc.get("customProperties"), dict):
        doc["customProperties"] = {k: v for k, v in doc["customProperties"].items() if k not in (FLOW_VERSION, ROLLBACK_OF)}
    return _json(doc, sort=True)


def _type(o: dict) -> str:
    """o["type"]?.ToJsonString() ?? o["typeName"]?.ToJsonString() ?? "": a null is as good as absent."""
    for k in ("type", "typeName"):
        if o.get(k) is not None:
            return _json(o[k], sort=False)
    return ""


def _named(items) -> dict[str, str]:
    return {o["name"]: _type(o) for o in items if isinstance(o, dict)
            and isinstance(o.get("name"), str)} if isinstance(items, list) else {}


def _steps(node, out: dict[str, str]) -> dict[str, str]:
    if isinstance(node, dict):
        if isinstance(node.get("id"), str) and isinstance(node.get("type"), str):
            out[node["id"]] = node["type"]
        for v in node.values():
            _steps(v, out)
    elif isinstance(node, list):
        for v in node:
            _steps(v, out)
    return out


def _contract(doc: dict) -> dict[str, dict[str, str]]:
    outcomes = doc.get("outcomes")
    return {"workflow input": _named(doc.get("inputs")), "workflow output": _named(doc.get("outputs")),
            "workflow outcome": {str(o): "" for o in outcomes} if isinstance(outcomes, list) else {},
            "step": _steps(doc.get("root"), {})}


def required(previous: dict, nxt: dict, earlier: list[dict] = ()) -> tuple[str, list[str]]:
    """(the bump nxt needs over previous, why), as FlowBumpRules.Required."""
    target = (nxt.get("customProperties") or {}).get(ROLLBACK_OF)
    if isinstance(target, str):
        match = next((e for e in earlier if (e.get("customProperties") or {}).get(FLOW_VERSION) == target), None)
        if match is not None and content(match) == content(nxt):
            return "patch", [f"rollback to {target}"]
    bump, why = "none", []

    def need(b: str, reason: str):
        nonlocal bump
        why.append(f"{b}: {reason}")
        if ORDER.index(b) > ORDER.index(bump):
            bump = b
    a, b = _contract(previous), _contract(nxt)
    for what in a:
        for key, t in a[what].items():
            if key not in b[what]:
                need("major", f"{what} '{key}' removed")
            elif b[what][key] != t:
                need("major", f"{what} '{key}' changed")
        for key in b[what].keys() - a[what].keys():
            need("minor", f"{what} '{key}' added")
    e0, e1 = _engine(previous), _engine(nxt)
    if e1 != e0:
        need("minor" if e1 > e0 else "patch", f"requires engine {e0} → {e1}")
    if sorted(_pools(previous)) != sorted(_pools(nxt)):
        need("minor", f"pools [{', '.join(_pools(previous))}] → [{', '.join(_pools(nxt))}]")
    if _subflows(previous) != _subflows(nxt):
        need("minor", "sub-flow pins (requires.flows) changed")
    if bump == "none" and content(previous) != content(nxt):
        need("patch", "steps' values, wiring or text changed")
    return bump, why


def bump_of(old: tuple, new: tuple) -> str:
    """FlowSemVer.BumpTo."""
    return "none" if new <= old else "major" if new[0] > old[0] else "minor" if new[1] > old[1] else "patch"


def problems(base: Tree, head: Tree) -> list[str]:
    """Each new Brain version whose bump is smaller than its change needs, or whose `version` is not its place."""
    flows: dict[str, list[tuple[tuple, str]]] = {}
    for path in head:
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] == "brain":
            flows.setdefault(m[2], []).append((semver(m[3]), path))
    out = []
    for flow, found in sorted(flows.items()):
        found.sort()
        docs = []
        for _, path in found:
            try:
                doc = _load(head[path])
            except ValueError:
                doc = None
            docs.append(doc if isinstance(doc, dict) else None)
        for i, (version, path) in enumerate(found):
            if path in base or docs[i] is None:
                continue
            elsa = json.loads(head[path]).get("version")
            if type(elsa) is not int or elsa != i + 1:
                out.append(f"{path}: version (Elsa's) is {i + 1}, its place in the history of {flow}")
            if i == 0 or docs[i - 1] is None:
                continue
            need, why = required(docs[i - 1], docs[i], [d for d in docs[:i - 1] if d is not None])
            have = bump_of(found[i - 1][0], version)
            if need == "none":
                out.append(f"{path} changes nothing over {found[i - 1][1]}")
            elif ORDER.index(have) < ORDER.index(need):
                out.append(f"{path}: a {need} bump over {'.'.join(map(str, found[i - 1][0]))} is needed ({'; '.join(why)})")
    return out

"""The stage fields the pinned tamma knows, and that no Brain version carries another.

tamma reads a catalog spec's stages into CatalogStageSpec (apps/tamma-elsa/src/Tamma.ElsaServer/BrainCell/
CatalogFlowPolicy.cs). From engine 17 it refuses a version that declares that engine and carries a stage field it
does not know; before, it leaves such a field out. Either way a field of ours on a stage does nothing in a run, so a
fact the flows repository keeps about a step goes beside the flow (procedure-steps.json), never on the stage.

contracts/tamma/stage-fields.json is the list: the JSON names of CatalogStageSpec at the tamma commit flows.json
releases Brain flows against, and `known`, the published versions that already carry another field ({path: {stage:
[fields]}}), left as they are. Every Brain version, whatever engine it declares, has only fields in the list, or in
its `known` entry when it is published. At that commit the product check reads the record again and compares.

`later`, when there is one, names fields a later tamma commit adds, each with the engine that adds them
({"commit": <full commit>, "fields": {name: engine}}). A version may carry one only when its requires.engine is at
least that engine: the brain target's pinned engine (engine-features.json) then holds the version, so no cell of the
pinned engine runs it. At tamma's main the product check reads the record and finds each of them there. When the
pin moves to a commit that has them, they move into `fields`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from features import catalog_specs
from layout import FLOW_PATH, Tree

FILE = "contracts/tamma/stage-fields.json"
SCHEMA = "flows.tamma-stage-fields.v1"
PATH = "apps/tamma-elsa/src/Tamma.ElsaServer/BrainCell/CatalogFlowPolicy.cs"
REPOSITORY = "Tam-ma/tamma"
RECORD = "public sealed record CatalogStageSpec"
NAME = re.compile(r'\[JsonPropertyName\("([^"]+)"\)\]')


class Invalid(Exception):
    pass


def read(tree: Tree) -> dict:
    try:
        doc = json.loads(tree[FILE])
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    t = doc.get("tamma") if isinstance(doc, dict) else None
    fields = doc.get("fields") if isinstance(doc, dict) else None
    known = doc.get("known") if isinstance(doc, dict) else None
    later = doc.get("later", {"commit": "0" * 40, "fields": {}}) if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and set(doc) - {"later"} == {"schema", "tamma", "fields", "known"} and doc["schema"] == SCHEMA
            and isinstance(later, dict) and set(later) == {"commit", "fields"} and isinstance(later["commit"], str)
            and re.fullmatch(r"[0-9a-f]{40}", later["commit"]) and isinstance(later["fields"], dict)
            and all(isinstance(k, str) and type(v) is int and v > 0 for k, v in later["fields"].items())
            and isinstance(t, dict) and set(t) == {"repository", "path", "commit"} and t["repository"] == REPOSITORY
            and t["path"] == PATH and isinstance(t["commit"], str) and re.fullmatch(r"[0-9a-f]{40}", t["commit"])
            and isinstance(fields, list) and fields and all(isinstance(f, str) for f in fields)
            and isinstance(known, dict) and all(isinstance(v, dict) and all(isinstance(x, list) and all(isinstance(f, str) for f in x)
                                                                           for x in v.values()) for v in known.values())):
        raise Invalid(f'{FILE}: {{"schema": "{SCHEMA}", "tamma": {{"repository": "{REPOSITORY}", "path": "{PATH}", '
                      '"commit": <full commit>}, "fields": [names], "known": {path: {stage: [fields]}}, optionally '
                      '"later": {"commit": <full commit>, "fields": {name: engine}}}')
    return doc


def released(tree: Tree) -> str | None:
    try:
        return json.loads(tree["flows.json"])["sources"]["brain"]["tooling"]["released"]
    except (KeyError, ValueError, TypeError):
        return None


def problems(base: Tree, head: Tree) -> list[str]:
    """The list is the pinned tamma's, and every Brain version in `head` has only its fields. A tree that never had
    the file (a made-up one in a test) has nothing to check."""
    if FILE not in head:
        return [f"{FILE} was removed: it lists the stage fields the pinned tamma knows"] if FILE in base else []
    try:
        doc = read(head)
    except Invalid as e:
        return [str(e)]
    want = released(head)
    if doc["tamma"]["commit"] != want:
        return [f"{FILE}: tamma.commit is {doc['tamma']['commit']}, and flows.json releases Brain flows against {want}: "
                "copy the stage fields at that commit"]
    out, fields = [], set(doc["fields"])
    later = (doc.get("later") or {}).get("fields") or {}
    for f in sorted(set(later) & fields):
        out.append(f"{FILE}: later names {f}, which the pinned tamma already has: take it out of later")
    for path in sorted(doc["known"]):
        if path not in base:
            out.append(f"{FILE}: known names {path}, which is not published: a new version carries no unknown field")
    for path in sorted(head):
        m = FLOW_PATH.fullmatch(path)
        if not (m and m[1] == "brain"):
            continue
        try:
            flow = json.loads(head[path])
        except ValueError:
            continue  # check.py says so
        allowed = doc["known"].get(path, {}) if path in base else {}
        for spec in catalog_specs(flow) if isinstance(flow, dict) else []:
            for st in spec.get("stages") if isinstance(spec.get("stages"), list) else []:
                if not isinstance(st, dict):
                    continue
                if "read_only" in st:
                    out += [f"{path}: stage {st.get('stage_id')}: {e}" for e in read_only_problems(st, engine_of(flow))]
                for f in sorted(set(st) - fields - set(allowed.get(st.get("stage_id"), []))):
                    if f in later:
                        if engine_of(flow) < later[f]:
                            out.append(f"{path}: stage {st.get('stage_id')}: {f} is a stage field from engine {later[f]}; "
                                       f"its requires.engine has to be at least >={later[f]}, so the pinned engine holds it")
                        continue
                    out.append(f"{path}: stage {st.get('stage_id')}: {f} is no stage field of the pinned tamma ({FILE}); "
                               "keep a fact of ours in procedure-steps.json")
    return out


READ_ONLY_TOOLS = ("read", "grep", "glob", "bash")  # s_readOnlyTools (CatalogFlowPolicy.ReadOnly.cs at f61e0c2)
# Tam-ma/tamma#853 (engine 18) lets a read_only stage read Git, the code host and the tracker too, with no engine of its own.
READ_TOOLS_ENGINE = 18
READ_ONLY_READ_TOOLS = READ_ONLY_TOOLS + ("git_read", "forge_read", "tracker_read")


def read_only_problems(st: dict, engine: int = 1) -> list[str]:
    """tamma's ValidateReadOnly for a stage that writes read_only: read, grep, glob and bash
    (CatalogFlowPolicy.ReadOnly.cs at f61e0c2), and in a version for engine 18 or later also git_read, forge_read and
    tracker_read (CatalogFlowPolicy.ReadOnly.cs:9 at 74cb1fb, Tam-ma/tamma#853)."""
    out = []
    allowed = READ_ONLY_READ_TOOLS if engine >= READ_TOOLS_ENGINE else READ_ONLY_TOOLS
    if st.get("read_only") is not True:
        out.append("read_only is true or left out")
    if st.get("kind") not in ("work", "review_vote"):
        out.append("read_only is only allowed on work and review_vote stages")
    tools = st.get("allowed_tools")
    if isinstance(tools, list) and any(x not in allowed for x in tools):
        out.append(f"with read_only, allowed_tools has only {', '.join(allowed)}"
                   + ("" if allowed is READ_ONLY_READ_TOOLS else
                      f" (git_read, forge_read and tracker_read too from engine {READ_TOOLS_ENGINE})"))
    if st.get("proof_kind") == "action_done":
        out.append("read_only cannot be used with proof_kind action_done")
    for f in ("human_approval_action", "action_key"):
        if st.get(f) is not None:
            out.append(f"read_only cannot be used with {f}")
    return out


def engine_of(flow: dict) -> int:
    """The lowest engine a version's requires.engine takes, as tamma reads it (BrainFlowIndex.ParseEngineRequirement
    at 2b7ab196): `>=` and then whole numbers split by dots, with nothing around them; a part after the first that is
    not 0 needs the next engine (>=17.1 takes 18). 1 when it says none, or nothing tamma reads."""
    r = flow.get("requires")
    text = r.get("engine") if isinstance(r, dict) else None
    if not isinstance(text, str) or not re.fullmatch(r">=[0-9]+(\.[0-9]+)*", text):
        return 1
    parts = [int(p) for p in text[2:].split(".")]
    return parts[0] + 1 if any(parts[1:]) else parts[0]


def fields_in(source: str) -> list[str] | None:
    """The JSON names of CatalogStageSpec's properties in a C# source, sorted; None when the record is not there."""
    i = source.find(RECORD)
    j = source.find("{", i) if i >= 0 else -1
    if j < 0:
        return None
    depth = 0
    for k in range(j, len(source)):
        depth += {"{": 1, "}": -1}.get(source[k], 0)
        if depth == 0:
            return sorted(set(NAME.findall(source[j:k])))
    return None


def tamma_problems(tree: Tree, clone: Path) -> list[str]:
    """At tamma's released commit (clone): the list is CatalogStageSpec's."""
    try:
        doc = read(tree)
    except (Invalid, KeyError) as e:
        return [str(e) if isinstance(e, Invalid) else f"{FILE}: missing"]
    f = clone / PATH
    got = fields_in(f.read_text("utf-8")) if f.is_file() else None
    if got is None:
        return [f"tamma has no CatalogStageSpec in {PATH}"]
    if got == sorted(doc["fields"]):
        return []
    more, less = sorted(set(got) - set(doc["fields"])), sorted(set(doc["fields"]) - set(got))
    says = "; ".join(x for x in (f"it also has {', '.join(more)}" if more else "", f"it has no {', '.join(less)}" if less else "") if x)
    return [f"{FILE}: the pinned tamma's stage fields differ: {says}"]


def later_problems(tree: Tree, clone: Path) -> list[str]:
    """At tamma's main (clone): every field `later` names is in CatalogStageSpec."""
    try:
        doc = read(tree)
    except (Invalid, KeyError) as e:
        return [str(e) if isinstance(e, Invalid) else f"{FILE}: missing"]
    later = sorted((doc.get("later") or {}).get("fields") or {})
    if not later:
        return []
    f = clone / PATH
    got = fields_in(f.read_text("utf-8")) if f.is_file() else None
    if got is None:
        return [f"tamma has no CatalogStageSpec in {PATH}"]
    gone = [x for x in later if x not in got]
    return [f"{FILE}: later names {', '.join(gone)}, which tamma's main has no stage field of"] if gone else []

#!/usr/bin/env python3
"""The engine each call of a Brain step needs, and that a version which makes it declares at least that engine.

  call_engines.py --tamma DIR [--main REV]     write contracts/tamma/call-engines.json from a clone of Tam-ma/tamma

A Brain step sends calls, as its `call` or in `after`: a type (git_action, tracker_action, ...), mostly with a key.
tamma's activity catalog says from which engine a cell takes each (`calls[].keys[].since_engine`), and its validator
refuses a version that declares less (CatalogFlowPolicy.EngineOfFields, CatalogFlowPolicy.cs:643 at 5d2dfb9), but that
runs only in the product check. contracts/tamma/call-engines.json is a copy of those engines, so that the structure
check says it too, with no clone.

The table takes the catalogs of three commits together: the released one and `next` in flows.json, and tamma's main when
it was written. The released one alone lacks the calls of a newer engine. A key that names no engine has its type's, so
no key is ever without one. Some keys moved to another type (`moved_to`): from the engine of the move on, tamma refuses
the old type (CatalogFlowPolicy.OldCallProblems, CatalogFlowPolicy.Calls.cs:186 at 4f6b6f9), and so does this. A move of either pin needs the table written again: the structure check says so, and the
product check compares it with tamma's catalogs at the commits it names (tamma_problems).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import catalog_specs, stage_calls  # noqa: E402
from layout import FLOW_PATH, ROOT, Tree, git  # noqa: E402
from stage_fields import engine_of  # noqa: E402

FILE = "contracts/tamma/call-engines.json"
SCHEMA = "flows.tamma-call-engines.v1"
REPOSITORY = "Tam-ma/tamma"
PATH = "apps/tamma-elsa/flows/brain/catalog/activity-catalog.json"
PINS = ("released", "next")
NAME = re.compile(r"[a-z][a-zA-Z0-9_.-]{0,99}")  # what a message may repeat from a flow


class Invalid(Exception):
    pass


# --- the table ------------------------------------------------------------------------------

def combined(catalogs: list) -> dict:
    """tamma's catalogs together:
      calls        {type: {"engine": n, "keys": {key: n}}}
      local_flows  {type: {key: {flow: n}}}: for a key that runs a shared flow of the client, which its params.flow names
      moved        {type: {key: {"type": the new one, "engine": n}}}: from n on, this type is refused for the key
    An engine never changes once it is released. If two catalogs do differ, whichever comes first, the higher engine
    counts for a call and the lower one for a move, which is right for both."""
    calls: dict[str, dict] = {}
    flows: dict[str, dict] = {}
    moved: dict[str, dict] = {}

    def engine(entry: dict, otherwise=None) -> int:
        n = entry.get("since_engine", otherwise)
        if type(n) is not int or n < 1:
            raise Invalid("a call has no engine")
        return n
    try:
        for catalog in catalogs:
            if not catalog["calls"]:
                raise Invalid("no calls")
            for c in catalog["calls"]:
                kind = calls.setdefault(c["type"], {"engine": 0, "keys": {}})
                kind["engine"] = max(kind["engine"], engine(c))
                for k in c.get("keys") or []:
                    kind["keys"][k["key"]] = max(kind["keys"].get(k["key"], 0), engine(k, c["since_engine"]))
                    if "flows" in k:
                        runs = flows.setdefault(c["type"], {}).setdefault(k["key"], {})
                        for f in k["flows"]:
                            runs[f["flow"]] = max(runs.get(f["flow"], 0), engine(f, engine(k, c["since_engine"])))
                    if k.get("moved_to"):
                        to = {"type": k["moved_to"]["type"], "engine": engine({"since_engine": k["moved_to"].get("engine")})}
                        was = moved.setdefault(c["type"], {}).setdefault(k["key"], to)
                        if was["type"] != to["type"]:
                            raise Invalid("a call moved to two types")
                        was["engine"] = min(was["engine"], to["engine"])
    except (KeyError, TypeError, AttributeError) as e:
        raise Invalid(f"not the calls of tamma's catalog ({type(e).__name__})") from None
    return {"calls": calls, "local_flows": flows, "moved": moved}


def table_bytes(commits: dict[str, str], table: dict) -> bytes:
    return json.dumps({"schema": SCHEMA, "tamma": {"repository": REPOSITORY, "path": PATH, "commits": commits}, **table},
                      indent=2, sort_keys=True).encode() + b"\n"


def read(data: bytes) -> dict:
    """The file's document; Invalid unless it is byte for byte as table_bytes writes one."""
    def engine(n) -> bool:
        return type(n) is int and n > 0
    try:
        doc = json.loads(data)
        commits, calls, flows, moved = doc["tamma"]["commits"], doc["calls"], doc["local_flows"], doc["moved"]
        good = (data == table_bytes(commits, {"calls": calls, "local_flows": flows, "moved": moved}) and calls
                and {"released", "main"} <= set(commits) <= {*PINS, "main"}
                and all(re.fullmatch(r"[0-9a-f]{40}", c) for c in commits.values())
                and all(set(c) == {"engine", "keys"} and all(map(engine, [c["engine"], *c["keys"].values()])) for c in calls.values())
                and all(engine(n) for keys in flows.values() for runs in keys.values() for n in runs.values())
                and all(set(to) == {"type", "engine"} and to["type"] in calls and engine(to["engine"])
                        for keys in moved.values() for to in keys.values()))
    except (ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise Invalid(f"{FILE} is not as tools/call_engines.py writes it")
    return doc


def pins_of(flows_json: bytes) -> dict[str, str]:
    tool = json.loads(flows_json)["sources"]["brain"]["tooling"]
    return {p: tool[p] for p in PINS if tool.get(p)}


# --- what a version needs -------------------------------------------------------------------

def call_need(call: dict, table: dict) -> tuple[str, int | None]:
    """(the call, as a message names it; the engine it needs, or None when the table has no such call)."""
    kind, key = call.get("type"), call.get("key")
    parts = [x for x in (kind, key) if x is not None]
    said = " ".join(parts) if all(isinstance(x, str) and NAME.fullmatch(x) for x in parts) else ""
    known = table["calls"].get(kind) if isinstance(kind, str) else None
    if known is None:
        return said, None
    if not known["keys"]:  # a type without keys (verify_gate)
        return said, known["engine"]
    need = known["keys"].get(key) if isinstance(key, str) else None
    flows = table["local_flows"].get(kind, {}).get(key) if need is not None else None
    if flows is None:
        return said, need
    params = call.get("params")
    flow = params.get("flow") if isinstance(params, dict) else None
    runs = flows.get(flow) if isinstance(flow, str) else None
    if isinstance(flow, str) and NAME.fullmatch(flow):
        said += f" of {flow}"
    return said, None if runs is None else max(need, runs)


def version_problems(doc: dict, table: dict) -> list[str]:
    """Each call of a Brain version its declared engine is too low for, each that has another type by that engine, and each
    the table does not have: that one is never read as one that needs nothing."""
    have, out = engine_of(doc), []
    for spec in catalog_specs(doc):
        for stage in spec.get("stages") if isinstance(spec.get("stages"), list) else []:
            for call in stage_calls(stage) if isinstance(stage, dict) else []:
                said, need = call_need(call, table)
                if need is None:
                    out.append((f"uses the call {said}, which is" if said else "a call a stage makes is")
                               + f" in no tamma catalog {FILE} was written from, so the engine it needs is not known")
                elif have < need:
                    out.append(f"uses the call {said}, from engine {need}; its requires.engine is >={have}")
                elif (to := table["moved"].get(call["type"], {}).get(call.get("key"))) and have >= to["engine"]:
                    out.append(f"uses the call {said}, which is a {to['type']} from engine {to['engine']} on; "
                               f"its requires.engine is >={have}")
    return list(dict.fromkeys(out))


def problems(base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(failures, notes): the table is for the pins in flows.json, and each Brain version declares the engine of every
    call it makes, by the type it has then. A published version cannot be changed, so there it is a note. A tree that never had the table (a
    made-up one in a test) has nothing to check."""
    if FILE not in head:
        return ([f"{FILE} was removed: it says which engine each call needs"] if FILE in base else []), []
    try:
        doc = read(head[FILE])
    except Invalid as e:
        return [str(e)], []
    says, want = {p: c for p, c in doc["tamma"]["commits"].items() if p in PINS}, pins_of(head["flows.json"])
    fail = [f"{FILE} is not for the {p} commit in flows.json: run tools/call_engines.py" for p in PINS if says.get(p) != want.get(p)]
    notes = []
    for path in sorted(head):
        m = FLOW_PATH.fullmatch(path)
        if not (m and m[1] == "brain"):
            continue
        try:
            found = version_problems(json.loads(head[path]), doc)
        except (ValueError, AttributeError, TypeError):
            continue  # check.py says what is wrong with it
        if path in base:
            notes += [f"{path}: {f} (published)" for f in found]
        else:
            fail += [f"{path}: {f}" for f in found]
    return fail, notes


# --- with a tamma clone ---------------------------------------------------------------------

def catalog_at(clone: Path, commit: str) -> dict:
    try:
        return json.loads(git(clone, "show", f"{commit}:{PATH}"))
    except (SystemExit, ValueError):
        raise Invalid(f"{FILE}: tamma's catalog at {commit[:12]} cannot be read") from None


def flat(table: dict) -> dict[str, int]:
    """Every engine of the table, by what it is of: "git_action", "git_action push", "tracker_action local_flow.run of x",
    "tracker_action forge.pr.comment moved to forge_action"."""
    return {**{t: c["engine"] for t, c in table["calls"].items()},
            **{f"{t} {k}": n for t, c in table["calls"].items() for k, n in c["keys"].items()},
            **{f"{t} {k} of {f}": n for t, keys in table["local_flows"].items() for k, runs in keys.items() for f, n in runs.items()},
            **{f"{t} {k} moved to {to['type']}": to["engine"] for t, keys in table["moved"].items() for k, to in keys.items()}}


def differences(mine: dict, theirs: dict, all_of_them: bool = True) -> list[str]:
    """What the table (mine) says otherwise than tamma. Without all_of_them, a call only the table has is right."""
    a, b = flat(mine), flat(theirs)
    out = [f"it lacks {', '.join(sorted(b.keys() - a.keys()))}"] if b.keys() - a.keys() else []
    if all_of_them and a.keys() - b.keys():
        out.append(f"no catalog has {', '.join(sorted(a.keys() - b.keys()))}")
    return out + [f"{k} is from engine {b[k]}, not {a[k]}" for k in sorted(a.keys() & b.keys()) if a[k] != b[k]]


def tamma_problems(head: Tree, clone: Path, main: str) -> tuple[list[str], list[str]]:
    """(failures, notes): the table is what tamma's catalogs say at the commits it names. What tamma's main brought since
    is a note: main moves without this repository, and a version that makes a newer call fails until the table has it."""
    if FILE not in head:
        return [], []  # problems() says so when it was removed
    try:
        doc = read(head[FILE])
        wrong = differences(doc, combined([catalog_at(clone, c) for c in dict.fromkeys(doc["tamma"]["commits"].values())]))
        since = differences(doc, combined([catalog_at(clone, main)]), all_of_them=False)
    except Invalid as e:
        return [str(e)], []
    return ([f"{FILE} differs from tamma's catalogs: {'; '.join(wrong)}; run tools/call_engines.py"] if wrong else [],
            [f"{FILE}: tamma's main {main[:12]} differs: {'; '.join(since)}; run tools/call_engines.py to take that in"]
            if since and not wrong else [])


def written(flows_json: bytes, clone: Path, main: str) -> bytes:
    commits = {**pins_of(flows_json), "main": main}
    return table_bytes(commits, combined([catalog_at(clone, c) for c in dict.fromkeys(commits.values())]))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=f"Write {FILE} from tamma's catalogs at the pins in flows.json and at main.")
    ap.add_argument("--tamma", required=True, metavar="DIR", help="a clone of Tam-ma/tamma, fetched")
    ap.add_argument("--main", default="refs/remotes/origin/main", metavar="REV", help="tamma's main (default: the clone's origin/main)")
    a = ap.parse_args(argv)
    commit = git(Path(a.tamma), "rev-parse", "--verify", f"{a.main}^{{commit}}").decode().strip()
    try:
        data = written((ROOT / "flows.json").read_bytes(), Path(a.tamma), commit)
    except Invalid as e:
        raise SystemExit(str(e)) from None
    (ROOT / FILE).write_bytes(data)
    print(f"{FILE}: written")
    return 0


if __name__ == "__main__":
    sys.exit(main())

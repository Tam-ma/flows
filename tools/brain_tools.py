"""The tool names a Brain step may list, and whether the released Desktop runs them.

Desktop resolves each Brain step's `allowed_tools` before the step runs (tamma-desktop
crates/tamma-workflows/src/brain_tools.rs, resolve_step_tools): a harness tool name, or an action of its action matrix
by id, underscore name or alias. A name it marks no_tool_yet, or one it does not know, stops the step. It exports the
list it accepts as crates/tamma-workflows/flows/brain-allowed-tools.v1.json (tamma.brain-allowed-tools.v1):
`accepted_names` are the names it runs, `no_tool_yet_names` the ones it knows and refuses.

brain-tools.json pins that file by repository, path, commit and sha256, and brain-tools.desktop.json is its copy. The
commit is the Desktop release flows.json releases shared and local flows against: a change of that pin brings the
copy of the new release with it. Every Brain version added names only tools in the copy's accepted_names; versions
published before are left as they are. At the released commit the product check compares the copy with Desktop's file.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from features import catalog_specs
from layout import FLOW_PATH, Tree

FILE = "brain-tools.json"
COPY = "brain-tools.desktop.json"
SCHEMA = "flows.brain-tools.v1"
DESKTOP_SCHEMA = "tamma.brain-allowed-tools.v1"
PATH = "crates/tamma-workflows/flows/brain-allowed-tools.v1.json"
PIN = ("repository", "path", "commit", "sha256")
REPOSITORY = "Tam-ma/tamma-desktop"


class Invalid(Exception):
    pass


def read_pin(tree: Tree) -> dict:
    """brain-tools.json's desktop pin, its shape checked."""
    try:
        doc = json.loads(tree[FILE])
    except KeyError:
        raise Invalid(f"{FILE}: missing")
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    d = doc.get("desktop") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and set(doc) == {"schema", "desktop"} and doc["schema"] == SCHEMA
            and isinstance(d, dict) and set(d) == set(PIN) and all(isinstance(d[k], str) for k in PIN)
            and re.fullmatch(r"[0-9a-f]{40}", d["commit"]) and re.fullmatch(r"[0-9a-f]{64}", d["sha256"])):
        raise Invalid(f'{FILE}: {{"schema": "{SCHEMA}", "desktop": {{{", ".join(PIN)}}}}}: a full commit and a sha256 '
                      "in lower-case hex")
    if d["repository"] != REPOSITORY:
        raise Invalid(f"{FILE}: desktop.repository is {d['repository']}; the file is tamma-desktop's, {REPOSITORY}")
    if "\\" in d["path"] or d["path"].startswith("/") or ":" in d["path"] or any(p in ("", ".", "..") for p in d["path"].split("/")):
        raise Invalid(f"{FILE}: desktop.path is a path in Desktop's repository: relative, with no . or .. part")
    return d


def names(tree: Tree) -> tuple[set[str], set[str]]:
    """(accepted_names, no_tool_yet_names) of the copy. Invalid if it is not Desktop's file's shape."""
    if COPY not in tree:
        raise Invalid(f"{COPY}: missing")
    try:
        doc = json.loads(tree[COPY])
    except ValueError:
        doc = None
    lists = [doc.get(k) for k in ("accepted_names", "no_tool_yet_names")] if isinstance(doc, dict) else []
    if not (isinstance(doc, dict) and doc.get("schema") == DESKTOP_SCHEMA
            and all(isinstance(v, list) and all(isinstance(n, str) and n for n in v) for v in lists)):
        raise Invalid(f"{COPY}: not {DESKTOP_SCHEMA} with accepted_names and no_tool_yet_names, lists of names")
    return set(lists[0]), set(lists[1])


def released(tree: Tree) -> str | None:
    try:
        return json.loads(tree["flows.json"])["sources"]["shared"]["tooling"]["released"]
    except (KeyError, ValueError, TypeError):
        return None


def step_findings(path: str, doc: dict, accepted: set[str], refused: set[str]) -> list[str]:
    out = []
    for spec in catalog_specs(doc):
        for s in spec.get("stages") if isinstance(spec.get("stages"), list) else []:
            tools = s.get("allowed_tools") if isinstance(s, dict) else None
            if not isinstance(tools, list):
                continue
            at = f"{path}: step {s.get('stage_id')}: allowed_tools"
            for t in tools:
                if not isinstance(t, str):
                    out.append(f"{at} holds a value that is not a name")
                elif t in refused and t not in accepted:
                    out.append(f"{at} names {t}, which the released Desktop marks no_tool_yet in {COPY}: the step would stop")
                elif t not in accepted:
                    out.append(f"{at} names {t}, which the released Desktop does not know ({COPY}): the step would stop")
    return out


def problems(base: Tree, head: Tree) -> list[str]:
    """The pin and its copy, and the tools of every Brain version `head` adds. A tree that never had the pin (a made-up
    one in a test) has nothing to check."""
    if FILE not in head:
        return [f"{FILE} was removed: it says which tools a Brain step may list"] if FILE in base else []
    try:
        d = read_pin(head)
        accepted, refused = names(head)
    except Invalid as e:
        return [str(e)]
    if hashlib.sha256(head[COPY]).hexdigest() != d["sha256"]:
        return [f"{COPY}: not the file {FILE} pins (its sha256 differs)"]
    want = released(head)
    if d["commit"] != want:
        return [f"{FILE}: desktop.commit is {d['commit']}, and flows.json releases shared and local flows against {want}: "
                "copy Desktop's file at that commit"]
    out = []
    for path in sorted(p for p in head if p not in base):
        m = FLOW_PATH.fullmatch(path)
        if not (m and m[1] == "brain"):
            continue
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # check.py says so
        if isinstance(doc, dict):
            out += step_findings(path, doc, accepted, refused)
    return out


def desktop_problems(tree: Tree, clone: Path) -> list[str]:
    """At Desktop's released commit (clone): its file is the copy pinned here."""
    try:
        d = read_pin(tree)
    except Invalid as e:
        return [str(e)]
    f = clone / d["path"]
    try:
        inside = f.resolve().is_relative_to(clone.resolve())
    except OSError:
        inside = False
    if not inside:
        return [f"Desktop's file at {d['path']} is outside its checkout"]
    if not f.is_file():
        return [f"Desktop has no file at {d['path']}, which {FILE} pins"]
    if hashlib.sha256(f.read_bytes()).hexdigest() != d["sha256"]:
        return [f"Desktop's file at {d['path']} is not the copy {FILE} pins"]
    return []

"""Whether a person may start a flow: enabled.json, the one place for it.

enabled.json has a section per index target (brain, lite, desktop), each mapping the id a person starts to true or
false: a Full flow id, a Lite workflow id (not a pack id), or a shared or local flow id. A missing section or id is
true. Deploy copies the flag into the signed index (docs/STORE.md, "The index"):

- brain and desktop: each flow entry has `enabled`, a JSON boolean, always written;
- lite: each pack entry has `workflows`, with `{"enabled": <boolean>}` for every workflow id in its active version,
  always written. A pack entry never has `enabled` of its own: Lite doesn't read one.

The products refuse new starts of a flow that is false. To open one, change false to true in a pull request that
shows it runs. Nothing here is computed.
"""
from __future__ import annotations

import json

from layout import FLOW_PATH, Tree, semver

FILE = "enabled.json"
TARGETS = {"brain": ("brain",), "lite": ("lite",), "desktop": ("shared", "local")}


class Invalid(Exception):
    pass


def target_of(sources) -> str:
    """The index target whose flags apply to these sources."""
    return next(t for t, s in TARGETS.items() if set(sources) <= set(s))


def read(tree: Tree) -> dict[str, dict[str, bool]]:
    """enabled.json as it is, or {} when there is none. Invalid when it isn't one."""
    if FILE not in tree:
        return {}

    def no_duplicates(pairs):
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError("a key is there twice")
        return dict(pairs)
    try:
        doc = json.loads(tree[FILE].decode("utf-8"), object_pairs_hook=no_duplicates)
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    if not isinstance(doc, dict) or not set(doc) <= set(TARGETS) or not all(isinstance(v, dict) for v in doc.values()):
        raise Invalid(f"{FILE}: an object with the targets {', '.join(TARGETS)}, each of ids")
    bad = sorted(f"{t} {i}" for t, ids in doc.items() for i, v in ids.items() if not isinstance(v, bool))
    if bad:
        raise Invalid(f"{FILE}: {', '.join(bad)}: a flag is true or false")
    return doc


def workflows(pack: bytes) -> list[str]:
    """A Lite pack's workflow ids."""
    try:
        found = json.loads(pack).get("workflows") or []
        return [w["workflow_id"] for w in (found.values() if isinstance(found, dict) else found)]
    except (ValueError, AttributeError, KeyError, TypeError):
        return []  # check.py says what is wrong with the pack


def startable(tree: Tree) -> dict[str, set[str]]:
    """The ids a person can start, by target: Full and Desktop flow ids, and the workflow ids of each newest pack."""
    out: dict[str, set[str]] = {t: set() for t in TARGETS}
    newest: dict[str, tuple] = {}
    for path in tree:
        m = FLOW_PATH.fullmatch(path)
        if not m:
            continue
        target = target_of((m[1],))
        if target == "lite":
            if m[2] not in newest or semver(m[3]) > newest[m[2]][0]:
                newest[m[2]] = (semver(m[3]), path)
        else:
            out[target].add(m[2])
    for _, path in newest.values():
        out["lite"] |= set(workflows(tree[path]))
    return out


def problems(tree: Tree) -> list[str]:
    """What is wrong with enabled.json: its shape, and an id no flow (or, for lite, no workflow of a newest pack) has."""
    try:
        doc = read(tree)
    except Invalid as e:
        return [str(e)]
    real = startable(tree)
    return [f"{FILE}: {t} {i}: no {'workflow in the newest Lite pack' if t == 'lite' else t + ' flow'} has this id"
            for t, ids in sorted(doc.items()) for i in sorted(ids) if i not in real[t]]


def flag(tree: Tree, target: str, flow_id: str) -> bool:
    return read(tree).get(target, {}).get(flow_id, True)


def apply(tree: Tree, sources, flows: dict, packs: dict[str, bytes]) -> dict:
    """The index's `flows` with each entry's flag. `packs` holds each Lite pack's active version."""
    target = target_of(sources)
    doc = read(tree).get(target, {})
    for flow, e in flows.items():
        if target == "lite":
            e["workflows"] = {w: {"enabled": doc.get(w, True)} for w in workflows(packs[flow])}
        else:
            e["enabled"] = doc.get(flow, True)
    return flows


def entry_problems(target: str, flows: dict) -> list[str]:
    """The index's flags as its readers take them: a non-boolean flag makes Lite refuse the whole index, and a pack
    entry never has `enabled` (Lite reads only its workflows')."""
    out = []
    for flow, e in flows.items():
        if target == "lite":
            if "enabled" in e:
                out.append(f"{flow}: a Lite pack entry has no enabled; its workflows have")
            ws = e.get("workflows", {})
            if not isinstance(ws, dict) or not all(isinstance(w, dict) and set(w) == {"enabled"} and isinstance(w["enabled"], bool)
                                                   for w in ws.values()):
                out.append(f"{flow}: each workflow is {{\"enabled\": true|false}}")
        elif not isinstance(e.get("enabled"), bool):
            out.append(f"{flow}: enabled is true or false")
    return out

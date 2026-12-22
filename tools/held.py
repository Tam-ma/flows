"""Flows a person must not start until their rewritten version is live: held.json, and the holds document made from it.

held.json is the only list. Each entry is keyed by the id a person starts (a Full flow id, or a Lite workflow id inside
a pack) and gives `tier` ("brain" or "lite"), `reason` (a short sentence for the owner, never published) and
`until_version`. Deploy turns it into the signed holds document in the Lite store (docs/STORE.md, "Holds"), which
Tamma's gateway uses to refuse those starts. An entry clears by itself once its active version is at `until_version`.
"""
from __future__ import annotations

import json
import re

from layout import FLOW_PATH, VERSION, Tree, semver

FILE = "held.json"
TIERS = ("brain", "lite")
HOLDS_KEY = "{channel}/holds.json"  # in the Lite store, next to the index
HOLDS_SCHEMA = "tamma.flow-holds.v1"
REASON = "being rewritten"  # the only reason clients are shown: what is wrong with a flow stays here
MAX_REASON = 200  # of the owner's note in held.json
# The gateway's limits on the document.
HOLD_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
MAX_PER_TIER, MAX_HOLDS = 256, 64 << 10
PRINTABLE = re.compile(r"[\x20-\x7e]{1,64}")


class Invalid(Exception):
    pass


def read(tree: Tree) -> dict:
    """held.json as it is, or {} when there is none."""
    if FILE not in tree:
        return {}

    def no_duplicates(pairs):
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError("an id is there twice")
        return dict(pairs)
    try:
        doc = json.loads(tree[FILE].decode("utf-8"), object_pairs_hook=no_duplicates)
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    if not isinstance(doc, dict):
        raise Invalid(f"{FILE}: not a JSON object of held ids")
    return doc


def active_versions(tree: Tree) -> dict[tuple[str, str], str]:
    """The version a new run of each (tier, id) starts on: the one deploy makes `active`.

    This is the one place that decides it, so a change to how deploy chooses `active` changes only this. Today that
    is the newest version of each flow (tools/deploy.py, build_flows). For Lite, an id is a workflow in a pack, and
    its version is the workflow's own `version` in the newest pack.
    """
    newest: dict[tuple[str, str], tuple[str, str]] = {}
    for path in tree:
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] in TIERS and ((m[1], m[2]) not in newest or semver(m[3]) > semver(newest[m[1], m[2]][0])):
            newest[m[1], m[2]] = (m[3], path)
    out = {}
    for (tier, flow), (version, path) in newest.items():
        if tier == "brain":
            out[tier, flow] = version
            continue
        try:
            workflows = json.loads(tree[path]).get("workflows") or []
            for w in workflows.values() if isinstance(workflows, dict) else workflows:
                out[tier, w["workflow_id"]] = w["version"]
        except (ValueError, AttributeError, KeyError, TypeError):
            continue  # check.py says what is wrong with the pack
    return out


def cleared(until_version: str, active: str) -> bool:
    """The clearing rule: a hold ends once the version new runs start on is at `until_version` or above."""
    return semver(active) >= semver(until_version)


def problems(tree: Tree, base: Tree | None = None) -> list[str]:
    """What is wrong with held.json in `tree`. With `base`, entries added or changed since it must also hold
    something now: their `until_version` is above the active version."""
    try:
        held = read(tree)
    except Invalid as e:
        return [str(e)]
    try:
        before = read(base) if base is not None else None
    except Invalid:
        before = {}  # every entry is new
    active = active_versions(tree)
    out = []
    for flow, e in sorted(held.items()):
        where = f"{FILE}: {flow}"
        if not isinstance(e, dict) or set(e) != {"tier", "reason", "until_version"}:
            out.append(f"{where}: an entry has exactly tier, reason and until_version")
            continue
        tier, reason, until = e["tier"], e["reason"], e["until_version"]
        if tier not in TIERS:
            out.append(f"{where}: tier is brain or lite")
            continue
        if not HOLD_ID.fullmatch(flow):
            out.append(f"{where}: not an id the gateway reads")
        if not isinstance(reason, str) or not reason.strip():
            out.append(f"{where}: reason is empty")
        elif len(reason) > MAX_REASON or not reason.isprintable():
            out.append(f"{where}: reason is one line of at most {MAX_REASON} characters")
        if not isinstance(until, str) or not re.fullmatch(VERSION, until):
            out.append(f"{where}: until_version is major.minor.patch")
            continue
        if (tier, flow) not in active:
            out.append(f"{where}: no {'Full flow' if tier == 'brain' else 'workflow in the newest Lite pack'} has this id")
            continue
        other = "lite" if tier == "brain" else "brain"
        if (other, flow) in active:
            out.append(f"{where}: it is also a {other} id, and the gateway would hold both")
        if before is not None and before.get(flow) != e and not semver(until) > semver(active[tier, flow]):
            out.append(f"{where}: until_version {until} is not above the active {active[tier, flow]}, so it holds nothing")
    if not out:
        for tier in TIERS:
            if sum(e["tier"] == tier for e in held.values()) > MAX_PER_TIER:
                out.append(f"{FILE}: more than {MAX_PER_TIER} {tier} ids")
    return out


def stale(tree: Tree) -> list[str]:
    """Entries that no longer hold anything, and can be deleted."""
    if problems(tree):
        return []
    active = active_versions(tree)
    return [f"{FILE}: {flow} is stale and can be deleted: its active version {active[e['tier'], flow]} is at "
            f"until_version {e['until_version']}"
            for flow, e in sorted(read(tree).items())
            if (e["tier"], flow) in active and cleared(e["until_version"], active[e["tier"], flow])]


def holding(tree: Tree) -> dict[str, dict[str, dict[str, str]]]:
    """The holds in force, by tier: `held` of the holds document."""
    found = problems(tree)
    if found:
        raise Invalid("; ".join(found))
    active = active_versions(tree)
    out: dict = {tier: {} for tier in TIERS}
    for flow, e in sorted(read(tree).items()):
        if not cleared(e["until_version"], active[e["tier"], flow]):
            out[e["tier"]][flow] = {"until_version": e["until_version"]}
    return out


def payload(held: dict, channel: str, seq: int, commit: str) -> dict:
    return {"schema": HOLDS_SCHEMA, "channel": channel, "seq": seq, "commit": commit, "reason": REASON, "held": held}


def payload_problems(doc: dict) -> list[str]:
    """The gateway's limits on a holds document's payload."""
    out = []
    if set(doc) != {"schema", "channel", "seq", "commit", "reason", "held"} or doc["schema"] != HOLDS_SCHEMA:
        return ["holds: not a tamma.flow-holds.v1 payload"]
    if doc["channel"] not in ("staging", "production"):
        out.append("holds: channel is staging or production")
    if not (isinstance(doc["seq"], int) and doc["seq"] >= 0) or not re.fullmatch(r"[0-9a-f]{40}", str(doc["commit"])):
        out.append("holds: seq is a number and commit a full commit id")
    if not isinstance(doc["reason"], str) or not PRINTABLE.fullmatch(doc["reason"]):
        out.append("holds: reason is 1 to 64 printable characters")
    held = doc["held"]
    if not isinstance(held, dict) or not set(held) <= set(TIERS):
        return out + ["holds: held has only the tiers brain and lite"]
    for tier, ids in held.items():
        if not isinstance(ids, dict) or len(ids) > MAX_PER_TIER:
            out.append(f"holds: {tier} holds at most {MAX_PER_TIER} ids")
            continue
        for flow, e in ids.items():
            if not HOLD_ID.fullmatch(flow):
                out.append(f"holds: {tier} {flow!r} is not 1 to 128 of A-Z a-z 0-9 . _ : -")
            if not isinstance(e, dict) or not set(e) <= {"until_version"} or (
                    "until_version" in e and not re.fullmatch(VERSION, str(e["until_version"]))):
                out.append(f"holds: {tier} {flow} has only an optional until_version, as major.minor.patch")
    if len(encode(doc)) > MAX_HOLDS:
        out.append(f"holds: the payload is over {MAX_HOLDS} bytes")
    return out


def encode(doc: dict) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()

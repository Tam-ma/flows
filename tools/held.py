"""Flows a person must not start until their rewritten version is live: held.json, and the holds document made from it.

held.json is the only list, by tier and then by the id a person starts (a Full flow id, or a Lite workflow id inside a
pack). Each entry gives `reason` (a short sentence for the owner, never published) and, optionally, `until_version`.
Deploy turns it into the signed holds document in the Lite store (docs/STORE.md, "Holds"), which Tamma's gateway uses
to refuse those starts.

A hold lifts by itself only where the product reads its store (`read_by_product` in flows.json), and only once the
version published and read back in that tier's store, on the same channel, in the same deploy, is at `until_version`.
Elsewhere someone lifts it by removing the entry.
"""
from __future__ import annotations

import json
import re

from layout import FLOW_PATH, ROOT, VERSION, Tree, load_layout, semver

FILE = "held.json"
TIERS = ("brain", "lite")
# Made-up ids held only to test the gateway's refusal. They are allowed because no flow has them, and must never be
# a real id in any tier.
CHECK_IDS = ("hold-check",)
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
            raise ValueError("a key is there twice")
        return dict(pairs)
    try:
        doc = json.loads(tree[FILE].decode("utf-8"), object_pairs_hook=no_duplicates)
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    if not isinstance(doc, dict) or not set(doc) <= set(TIERS) or not all(isinstance(v, dict) for v in doc.values()):
        raise Invalid(f"{FILE}: an object with the tiers brain and lite, each of held ids")
    return doc


def entries(tree: Tree) -> list[tuple[str, str, dict]]:
    return [(tier, flow, e) for tier, ids in sorted(read(tree).items()) for flow, e in sorted(ids.items())]


def reads_store(tree: Tree) -> set[str]:
    """The tiers whose product reads its store, from the tree's flows.json (or this repository's)."""
    layout = json.loads(tree["flows.json"]) if "flows.json" in tree else load_layout(ROOT)
    return {t for t in TIERS if layout["targets"][t]["read_by_product"] is True}


def active_versions(tree: Tree) -> dict[tuple[str, str], str]:
    """The version a new run of each (tier, id) would start on, by the files in `tree`: what deploy makes `active`.

    Deploy decides holds from what its stores read back instead (tools/deploy.py, published_versions); this is for the
    check. Today `active` is the newest version of each flow (tools/deploy.py, build_flows). For Lite, an id is a
    workflow in a pack, and its version is the workflow's own `version` in the newest pack.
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
        else:
            out.update((("lite", w), v) for w, v in workflows(tree[path]).items())
    return out


def workflows(pack: bytes) -> dict[str, str]:
    """A Lite pack's workflow ids and their versions."""
    try:
        found = json.loads(pack).get("workflows") or []
        return {w["workflow_id"]: w["version"] for w in (found.values() if isinstance(found, dict) else found)}
    except (ValueError, AttributeError, KeyError, TypeError):
        return {}  # check.py says what is wrong with the pack


def every_id(tree: Tree) -> set[str]:
    """Every flow id in every tier, every Lite pack id, and every workflow id of every pack."""
    out = set()
    for path in tree:
        m = FLOW_PATH.fullmatch(path)
        if m:
            out.add(m[2])
            if m[1] == "lite":
                out |= workflows(tree[path]).keys()
    return out


def cleared(until_version: str, active: str) -> bool:
    """The clearing rule: a hold ends once the version new runs start on is at `until_version` or above."""
    return semver(active) >= semver(until_version)


def problems(tree: Tree, base: Tree | None = None) -> list[str]:
    """What is wrong with held.json in `tree`. With `base`, entries added or changed since it must also hold
    something now: an `until_version` they give is above the active version."""
    try:
        found = entries(tree)
    except Invalid as e:
        return [str(e)]
    try:
        before = read(base) if base is not None else None
    except Invalid:
        before = {}  # every entry is new
    active, real = active_versions(tree), every_id(tree)
    out = []
    for tier, flow, e in found:
        where = f"{FILE}: {tier} {flow}"
        if not isinstance(e, dict) or not {"reason"} <= set(e) <= {"reason", "until_version"}:
            out.append(f"{where}: an entry has a reason, and may have an until_version")
            continue
        reason, until = e["reason"], e.get("until_version")
        if not HOLD_ID.fullmatch(flow):
            out.append(f"{where}: not an id the gateway reads")
        if not isinstance(reason, str) or not reason.strip():
            out.append(f"{where}: reason is empty")
        elif len(reason) > MAX_REASON or not reason.isprintable():
            out.append(f"{where}: reason is one line of at most {MAX_REASON} characters")
        if until is not None and (not isinstance(until, str) or not re.fullmatch(VERSION, until)):
            out.append(f"{where}: until_version is major.minor.patch")
            continue
        if flow in CHECK_IDS:
            if flow in real:
                out.append(f"{where}: a check id must not be a real flow id, and a flow has this one")
            continue
        if (tier, flow) not in active:
            out.append(f"{where}: no {'Full flow' if tier == 'brain' else 'workflow in the newest Lite pack'} has this id")
            continue
        other = "lite" if tier == "brain" else "brain"
        if (other, flow) in active:
            out.append(f"{where}: it is also a {other} id, and holds must not mix them up")
        if (until and before is not None and (before.get(tier) or {}).get(flow) != e
                and not semver(until) > semver(active[tier, flow])):
            out.append(f"{where}: until_version {until} is not above the active {active[tier, flow]}, so it holds nothing")
    if not out:
        for tier in TIERS:
            if len(read(tree).get(tier, {})) > MAX_PER_TIER:
                out.append(f"{FILE}: more than {MAX_PER_TIER} {tier} ids")
    return out


def stale(tree: Tree) -> list[str]:
    """Notes on entries whose rewritten version is active by the files here: delete the entry, or lift it by hand."""
    if problems(tree):
        return []
    active, reads, out = active_versions(tree), reads_store(tree), []
    for tier, flow, e in entries(tree):
        until, now = e.get("until_version"), active.get((tier, flow))
        if until and now and cleared(until, now):
            out.append(f"{FILE}: {flow} is stale and can be deleted: its active version {now} is at until_version {until}"
                       if tier in reads else
                       f"{FILE}: {flow}: rewritten version {now} is active in the store; remove from {FILE} once Brain runs it")
    return out


def holding(tree: Tree, published: dict[tuple[str, str], str], reads: set[str]) -> dict[str, dict[str, dict[str, str]]]:
    """The holds in force, by tier: `held` of the holds document.

    `published` is the version new runs start on in each tier's store, as this deploy read it back for the channel;
    a tier whose deploy did not succeed is not in it. `reads` holds the tiers whose product reads its store. A hold
    lifts only for a tier in `reads`, with its published version at `until_version`.
    """
    found = problems(tree)
    if found:
        raise Invalid("; ".join(found))
    out: dict = {tier: {} for tier in TIERS}
    for tier, flow, e in entries(tree):
        until, now = e.get("until_version"), published.get((tier, flow))
        if until and now and tier in reads and cleared(until, now):
            continue
        out[tier][flow] = {"until_version": until} if until else {}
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

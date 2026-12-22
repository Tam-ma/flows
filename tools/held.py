"""Flows a person must not start until their rewritten version is live: held.json, and the holds document made from it.

held.json is the only list, by tier and then by the id a person starts (a Full flow id, or a Lite workflow id inside a
pack). Each entry gives `reason` (a short sentence for the owner, never published) and, optionally, `until_version`.
Deploy turns it into the signed holds document in the Lite store (docs/STORE.md, "Holds"), which Tamma's gateway uses
to refuse those starts.

A hold lifts by itself only where the product reads its store (`read_by_product` in flows.json), and only once the
version published and read back in that tier's store, on the same channel, in the same deploy, is at `until_version`.
Elsewhere someone lifts it by removing the entry.

Full flows are also held by rule (`rule`, `computed`): a Full flow is held when its active version needs something
the released Desktop or the released cell lacks. Each part of the rule is named by what matches:
- `tools`: a step's allowed_tools names a tool the released Desktop's Brain executor doesn't take (the list pinned
  in engine-features.json, targets.desktop.tools);
- `unpassed-outputs`: a step reads an earlier step's output Desktop doesn't pass (tools/step_outputs.py), and the flow
  acts on production, data, access, money or releases (ACTS_ON, on its action keys and tools);
- `engine`: its `requires` is above the cell's pinned engine (targets.brain.engine);
- a feature id from engine-features.json: it uses, declares, or (a coded flow, by engine-needs.json) needs a
  feature the pinned Desktop or gateway lacks (tools/features.py, supported).
Exceptions: NOT_HELD (only a path being fixed breaks), CHILD_ONLY (never started by a person), and IN_USE (live
and in use: the rule holding one is a problem to decide by hand, never a silent hold). A hand entry in held.json
wins over the rule for its reason and until_version. `entries` is the one list of both.

A computed hold lifts only when the rule stops matching: the pins moved, or the flow got a version that doesn't need
the feature. Brain's servers don't read the store, so the check prints each one that would lift (`lifts`) for a
person to confirm, as it does for hand holds.
"""
from __future__ import annotations

import json
import re

import features
import step_outputs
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


# Full flows the rule never holds. Only their file_issue path breaks (a deferred review finding), and the gateway
# is adding file_issue.
NOT_HELD = {"desktop-coding": "file-issue", "desktop-issue-cycle": "file-issue", "desktop-debug": "file-issue"}
# Started only by another flow (the issue cycle), never by a person: never startable, so never held on its own.
CHILD_ONLY = ("desktop-subtask",)
# Live and in use. If the rule would hold one, that is a problem: the rule is wrong or a flow in use is broken, and a
# person decides. A hand entry in held.json is that decision.
IN_USE = ("desktop-requirements", "desktop-triage")
# Action keys and tools (a tool `deploy_production` is the key `deploy.production`) that act on production, data,
# access, money or releases.
ACTS_ON = re.compile(r"(^|\.)production(\.|$)|userdata|user_data|^secret\.|^access\.|^cert\.|^infra\.(apply|destroy)"
                     r"|^dns\.|^deploy\.|^git\.release|^pkg\.publish|^(billing|payment|money)\.")
# The call type each feature a NOT_HELD flow is excepted for sends: the Brain dry runs note it instead of failing.
CALLS = {"file-issue": "file_issue", "tracker-action": "tracker_action"}


def excused() -> dict[str, set[str]]:
    return {f: {CALLS[feature]} for f, feature in NOT_HELD.items() if feature in CALLS}


COMPUTED = "Held by rule: its active version needs what the released app or cell lacks ({parts})."
READINGS = "review/step-reads.json"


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


def hand_entries(tree: Tree) -> list[tuple[str, str, dict]]:
    """The entries held.json has."""
    return [(tier, flow, e) for tier, ids in sorted(read(tree).items()) for flow, e in sorted(ids.items())]


def entries(tree: Tree) -> list[tuple[str, str, dict]]:
    """Every hold: held.json's entries, and the Full flows held by rule. A hand entry wins for its id. A computed
    entry has a `reason` naming the rule parts, `rule` (the parts), and never an until_version."""
    hand = hand_entries(tree)
    mine = {(tier, flow) for tier, flow, _ in hand}
    found = [("brain", flow, {"reason": COMPUTED.format(parts=", ".join(parts)), "rule": parts})
             for flow, parts in computed(tree).items() if ("brain", flow) not in mine]
    return sorted(hand + found, key=lambda e: (e[0], e[1]))


def acts_on(spec: dict) -> list[str]:
    """The action keys and tools of a catalog flow that act on production, data, access, money or releases."""
    keys = set()
    for s in spec.get("stages") or []:
        if isinstance(s, dict):
            keys |= {k for k in (s.get("human_approval_action"), s.get("action_key")) if isinstance(k, str)}
            keys |= {t.replace("_", ".") for t in s.get("allowed_tools") or [] if isinstance(t, str)}
    return sorted(k for k in keys if ACTS_ON.search(k))


def needs(flow: str, version: str, doc: dict, reg: dict, side: dict, readings: dict) -> list[str]:
    """The rule parts that hold this Full flow version (the module's docstring), sorted. [] when none does."""
    parts = set()
    specs = features.catalog_specs(doc)
    tools = features.desktop_list(reg, "tools")
    for spec in specs:
        for s in spec.get("stages") or []:
            if (tools is not None and isinstance(s, dict) and s.get("kind") in features.AI_KINDS
                    and any(isinstance(t, str) and t not in tools for t in s.get("allowed_tools") or [])):
                parts.add("tools")
        if step_outputs.findings("brain", {"customProperties": {"tamma:catalogSpec": spec}}, readings, f"{flow}/{version}") and acts_on(spec):
            parts.add("unpassed-outputs")
    why = features.held("brain", "brain", flow, version, doc, reg, side) or {}
    if why.get("requires"):
        parts.add("engine")
    wanted = set(features.used("brain", doc, reg)) | set(features.declared("brain", flow, version, doc, side))
    wanted |= set(side.get(f"brain/{flow}@{version}") or [])
    parts |= {f for f in wanted if f in reg["features"]} - features.supported(reg, "brain")
    return sorted(parts)


def rule(tree: Tree) -> dict[str, list[str]]:
    """{Full id: the rule parts its active version matches}, for every Full flow the rule matches, exceptions or not.
    Invalid when the registry or the side file can't be read."""
    try:
        reg = features.registry(tree)
        side = features.side_needs(tree)
        readings = json.loads(tree[READINGS])["versions"] if READINGS in tree else {}
    except (ValueError, KeyError, TypeError) as e:
        raise Invalid(f"the rule can't read {features.REGISTRY}, {features.NEEDS} or {READINGS}: {type(e).__name__}")
    if not isinstance(side, dict):
        raise Invalid(f"{features.NEEDS}: not a JSON object")
    out = {}
    for (tier, flow), version in sorted(active_versions(tree).items()):
        if tier != "brain":
            continue
        try:
            doc = json.loads(tree[f"brain/{flow}/{version}.json"])
            parts = needs(flow, version, doc, reg, side, readings) if isinstance(doc, dict) else []
        except (ValueError, AttributeError, TypeError, KeyError):
            parts = []  # check.py says what is wrong with the file
        if parts:
            out[flow] = parts
    return out


def computed(tree: Tree) -> dict[str, list[str]]:
    """The Full flows held by rule: `rule` without NOT_HELD, CHILD_ONLY and IN_USE (in_use_problems says those)."""
    return {f: p for f, p in rule(tree).items() if f not in NOT_HELD and f not in CHILD_ONLY and f not in IN_USE}


def in_use_problems(tree: Tree) -> list[str]:
    """An IN_USE flow the rule would hold, with no hand entry deciding it."""
    hand = (read(tree).get("brain") or {})
    return [f"{FILE}: brain {f}: live and in use, but the rule would hold it ({', '.join(p)}): the rule is wrong or the "
            f"flow is broken; decide by hand, with an entry in {FILE} if it is to be held"
            for f, p in rule(tree).items() if f in IN_USE and f not in hand]


def lifts(base: Tree, head: Tree) -> list[str]:
    """The Full holds by rule that this change lifts, for a person to confirm: Brain's servers don't read the store,
    so a lift is right only once they run what the change says."""
    try:
        before, now = computed(base), computed(head)
    except Invalid:
        return []
    hand = read(head).get("brain") or {}
    return [f"{FILE}: brain {f} lifts: the rule no longer holds it (it held it for {', '.join(p)}). Brain's servers don't "
            "read the store: confirm they run what this change says before it deploys"
            for f, p in sorted(before.items()) if f not in now and f not in hand]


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
        found = hand_entries(tree)
        by_rule = computed(tree)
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
        if tier == "brain" and flow in CHILD_ONLY:
            out.append(f"{where}: only another flow starts it, so no person can, and it is never held on its own")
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
    out += in_use_problems(tree)
    if not out:
        for tier in TIERS:
            if len(read(tree).get(tier, {}).keys() | (by_rule.keys() if tier == "brain" else set())) > MAX_PER_TIER:
                out.append(f"{FILE}: more than {MAX_PER_TIER} {tier} ids, with those held by rule")
    return out


def stale(tree: Tree) -> list[str]:
    """Notes on entries whose rewritten version is active by the files here: delete the entry, or lift it by hand."""
    if problems(tree):
        return []
    active, reads, out = active_versions(tree), reads_store(tree), []
    for tier, flow, e in hand_entries(tree):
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

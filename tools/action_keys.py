"""The calls a flow makes the computer run, and whether the pinned Desktop release can run them.

A Brain cell or Lite's gateway sends each step's exact calls to Desktop, which runs them. A flow version's keys are
those calls, as <type>:<key>:

- a Brain bookkeeping stage's action_key, which tamma sends as a tracker_action (CatalogFlowPolicy.cs, engine 13 and
  before); a stage's `call` and a work stage's `after` (engine 14): <type>:<key>, and a verify_gate as one
  verify_gate:<check> for each of its checks; and the keys of each Brain sub-flow version it pins;
- a Lite workflow's exact_calls: a git_action's action_key, a verify_gate's required_checks, an mcp_tool as
  mcp_tool:<server>.<tool>. A provider_turn is the model's turn, not a key.

A shared or local flow's actions are not counted here: Desktop's own check (tamma flow check) refuses one the app lacks.

When a flow is switched on (its enabled.json flag goes from false to true) or a flow that is on gets a new version,
each key of it has to be one the Desktop release can run; Desktop keeps its own refusal too. What it can run comes from
action-keys.json:

- `desktop`: the key file Desktop exports, pinned by repository, path, commit (the Desktop commit flows.json releases
  against) and sha256, with its copy here at action-keys.desktop.json. The product check compares the copy with
  Desktop's file at that commit.
- Until Desktop exports one (`desktop` is null), a key counts as runnable only if the newest version of a flow that is on
  in the base already uses it.

A coded flow (`coded_flows`: tamma's RootWorkflows and ChildWorkflows) runs tamma code that sends keys its flow file
does not show, so its keys are unknown here: it cannot be switched on, nor can a flow that pins it as a sub-flow, until
Desktop's file names its keys under `flows`. The Brain product check compares the list with tamma's at the released
commit.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import deploy
import enabled
import features
import prompts
import subflows
from layout import FLOW_PATH, Tree, semver

FILE = "action-keys.json"
COPY = "action-keys.desktop.json"
SCHEMA = "flows.action-keys.v1"
PIN = ("repository", "path", "commit", "sha256")
CODED_IN = "apps/tamma-elsa/src/Tamma.ElsaServer/BrainCell/"


class Invalid(Exception):
    pass


@dataclass
class Found:
    keys: set[str]  # the keys its files show
    coded: set[str]  # the coded flows it is or pins: they send keys no flow file shows


@dataclass
class Supported:
    source: str  # "desktop" or "enabled"
    keys: set[str]
    coded: set[str]  # flow ids whose keys come from tamma code
    named: dict[str, set[str]] = field(default_factory=dict)  # coded flow: its keys, as the Desktop file names them


def _key(call) -> list[str]:
    """One call's keys. Brain's (type, key) and Lite's (type, action_key) spellings both."""
    if not isinstance(call, dict) or not isinstance(call.get("type"), str):
        return []
    t = call["type"]
    if t == "provider_turn":
        return []
    if t == "verify_gate":
        checks = call.get("checks", call.get("required_checks"))
        return [f"verify_gate:{c}" for c in checks if isinstance(c, str)] if isinstance(checks, list) else []
    if t == "mcp_tool":
        return [f"mcp_tool:{call.get('server')}.{call.get('tool')}"]
    key = call.get("key", call.get("action_key", call.get("action")))
    return [f"{t}:{key}"] if isinstance(key, str) else [f"{t}:"]


def _brain_stage(s: dict) -> list[str]:
    out = []
    if s.get("kind") == "bookkeeping" and isinstance(s.get("action_key"), str):
        out.append(f"tracker_action:{s['action_key']}")
    out += _key(s.get("call"))
    after = s.get("after")
    for c in after if isinstance(after, list) else []:
        out += _key(c)
    return out


def version_keys(tier: str, doc: dict) -> dict[str, set[str]]:
    """{the id a person starts: its keys} for one version file, sub-flows left out (keys_of adds them)."""
    if tier == "brain":
        stages = [s for spec in features.catalog_specs(doc) for s in (spec.get("stages") or []) if isinstance(s, dict)]
        return {doc.get("definitionId"): {k for s in stages for k in _brain_stage(s)}}
    if tier == "lite":
        found = doc.get("workflows") or []
        out = {}
        for w in found.values() if isinstance(found, dict) else found:
            if isinstance(w, dict) and isinstance(w.get("workflow_id"), str):
                out[w["workflow_id"]] = {k for s in w.get("stages") or [] if isinstance(s, dict)
                                         for c in s.get("exact_calls") or [] for k in _key(c)}
        return out
    return {doc.get("id"): set()}


def keys_of(tree: Tree, path: str, pin: dict, seen: frozenset = frozenset()) -> dict[str, Found]:
    """version_keys of the file at path, with those of each Brain sub-flow version it pins, and the coded flows it is
    or pins (directly or further down), whose keys are unknown here."""
    m = FLOW_PATH.fullmatch(path)
    try:
        doc = json.loads(tree[path])
    except (KeyError, ValueError):
        return {}
    if not isinstance(doc, dict):
        return {}
    coded = set(pin["coded_flows"]["flows"])
    if m[1] == "brain" and m[2] in coded:
        return {m[2]: Found(set(), {m[2]})}
    mine = version_keys(m[1], doc)
    if m[1] != "lite":  # the id its flag and path use; check.py refuses a file whose own id differs
        mine = {m[2]: set().union(*mine.values())}
    out = {i: Found(set(k), set()) for i, k in mine.items()}
    if m[1] == "brain":
        pins = subflows.brain_pins(tree, path, doc, subflows.read_lock(tree.get(subflows.LOCK)))
        for call in sorted(prompts._calls(doc, pins)):
            child, _, version = call.partition("@")
            sub = f"brain/{child}/{version}.json"
            if sub in seen:
                continue
            for found in keys_of(tree, sub, pin, seen | {path}).values():
                for mine in out.values():
                    mine.keys |= found.keys
                    mine.coded |= found.coded
            if child in coded:
                for mine in out.values():
                    mine.coded.add(child)
    return out


def read_pin(tree: Tree) -> dict:
    """action-keys.json, its shape checked. Invalid if it isn't one."""
    try:
        doc = json.loads(tree[FILE])
    except KeyError:
        raise Invalid(f"{FILE}: missing")
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    coded = doc.get("coded_flows") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and doc.get("schema") == SCHEMA and set(doc) == {"schema", "desktop", "coded_flows"}
            and isinstance(coded, dict) and isinstance(coded.get("from"), str) and isinstance(coded.get("flows"), list)
            and all(isinstance(f, str) for f in coded["flows"])):
        raise Invalid(f"{FILE}: {{\"schema\": \"{SCHEMA}\", \"desktop\": null or the pin, "
                      "\"coded_flows\": {\"from\": ..., \"flows\": [ids]}}")
    d = doc["desktop"]
    if d is not None and not (isinstance(d, dict) and set(d) == set(PIN) and all(isinstance(d[k], str) for k in PIN)
                              and re.fullmatch(r"[0-9a-f]{40}", d["commit"]) and re.fullmatch(r"[0-9a-f]{64}", d["sha256"])):
        raise Invalid(f"{FILE}: desktop is null or {{{', '.join(PIN)}}}: a full commit and a sha256 in lower-case hex")
    if d is not None and not _inside(d["path"]):
        raise Invalid(f"{FILE}: desktop.path is a path in Desktop's repository: relative, with no . or .. part")
    return doc


def _inside(path: str) -> bool:
    return (bool(path) and "\\" not in path and not path.startswith("/") and ":" not in path
            and all(p not in ("", ".", "..") for p in path.split("/")))


def _key_lists(obj, what: str) -> set[str]:
    if not (isinstance(obj, dict) and all(isinstance(v, list) and all(isinstance(k, str) for k in v) for v in obj.values())):
        raise Invalid(f"{COPY}: {what} is {{type: [key, ...]}}")
    return {f"{t}:{k}" for t, ks in obj.items() for k in ks}


def desktop_file(data: bytes) -> tuple[set[str], dict[str, set[str]]]:
    """(the keys, {coded flow: its keys}) of Desktop's key file: {"keys": {type: [key]}, "flows": {id: {type: [key]}}}."""
    try:
        doc = json.loads(data)
    except ValueError as e:
        raise Invalid(f"{COPY}: not valid JSON ({e})")
    if not isinstance(doc, dict) or "keys" not in doc or not isinstance(doc.get("flows", {}), dict):
        raise Invalid(f"{COPY}: an object with keys, and flows if any")
    named = {f: _key_lists(v, f"flows.{f}") for f, v in doc.get("flows", {}).items()}
    empty = sorted(f for f, keys in named.items() if not keys)
    if empty:
        raise Invalid(f"{COPY}: flows.{empty[0]} names no key; a coded flow's entry lists the keys it sends")
    return _key_lists(doc["keys"], "keys"), named


def pin_problems(tree: Tree) -> list[str]:
    if FILE not in tree:
        return [f"{COPY}: there is no {FILE} to pin it"] if COPY in tree else []  # problems() refuses removing it
    try:
        pin = read_pin(tree)
    except Invalid as e:
        return [str(e)]
    d = pin["desktop"]
    if d is None:
        return [f"{COPY}: there is no Desktop key file pinned in {FILE}"] if COPY in tree else []
    if COPY not in tree:
        return [f"{FILE} pins Desktop's key file: its copy belongs at {COPY}"]
    out = []
    if hashlib.sha256(tree[COPY]).hexdigest() != d["sha256"]:
        out.append(f"{COPY}: its sha256 is not the one {FILE} pins")
    try:
        desktop_file(tree[COPY])
    except Invalid as e:
        out.append(str(e))
    try:
        tooling = json.loads(tree["flows.json"])["sources"]["shared"]["tooling"]
    except (KeyError, ValueError, TypeError):
        tooling = {}
    if (d["repository"], d["commit"]) != (tooling.get("repository"), tooling.get("released")):
        out.append(f"{FILE}: Desktop's key file is pinned at the commit flows.json releases Desktop against "
                   "(sources.shared.tooling): the keys are the ones that release runs")
    return out


def _current(tree: Tree) -> dict[tuple[str, str], list[str]]:
    """{(target, id): the paths of its versions a person starts now}: a Brain or Desktop flow's newest version and the
    one deploy makes active (a newer one can be held back); a Lite workflow's newest and active packs."""
    newest: dict[tuple[str, str], str] = {}
    for path in tree:
        m = FLOW_PATH.fullmatch(path)
        if m and ((m[1], m[2]) not in newest or semver(m[3]) > semver(FLOW_PATH.fullmatch(newest[m[1], m[2]])[3])):
            newest[m[1], m[2]] = path
    out: dict[tuple[str, str], list[str]] = {}
    for (tier, flow), path in newest.items():
        if tier != "lite":
            out.setdefault((enabled.target_of((tier,)), flow), []).append(path)
    for target, sources in (("brain", ("brain",)), ("desktop", ("shared", "local"))):
        try:
            flows = deploy.build_flows(tree, sources, target)[0]
        except (deploy.Failed, ValueError, KeyError, TypeError, AttributeError):
            continue  # the check says what is wrong; the newest is still checked
        for flow, e in flows.items():
            path = f"{e['source']}/{flow}/{e['active']}.json"
            if path not in out.get((target, flow), []):
                out.setdefault((target, flow), []).append(path)
    active = enabled.active_packs(tree)
    for (tier, flow), path in newest.items():
        if tier == "lite":
            for p in dict.fromkeys([path, active.get(flow, path)]):
                for w in enabled.workflows(tree[p]):
                    out.setdefault(("lite", w), []).append(p)
    return out


def _on(flags: dict, target: str, i: str) -> bool:
    return flags.get(target, {}).get(i, True)


def supported(base: Tree, head: Tree | None = None) -> Supported:
    """What the Desktop release of the change (head) runs: its pinned key file, or, with none pinned, the keys the
    flows on in the base use."""
    head = base if head is None else head
    pin = read_pin(head if FILE in head else base)
    coded = set(pin["coded_flows"]["flows"])
    if pin["desktop"] is not None:
        keys, named = desktop_file(head[COPY])
        return Supported("desktop", keys, coded, named)
    if FILE in base:
        pin = read_pin(base)
    flags, keys = enabled.read(base), set()
    for (target, i), paths in _current(base).items():
        if _on(flags, target, i):
            for p in paths:
                found = keys_of(base, p, pin).get(i)
                keys |= found.keys if found else set()
    return Supported("enabled", keys, coded)


def problems(base: Tree, head: Tree) -> list[str]:
    """What this change switches on, or adds to a flow that is on, with a key the pinned Desktop release can't run."""
    if FILE in base and FILE not in head:
        return [f"{FILE} was removed: it says which keys a flow may use"]
    try:
        can = supported(base, head)
        pin = read_pin(head)
        flags = enabled.read(head)
    except (Invalid, enabled.Invalid, KeyError):
        return []  # pin_problems and enabled.problems say what is wrong
    moved = enabled.transitions(base, head)
    todo: dict[tuple[str, str], set[str]] = {}
    for (target, i), paths in _current(head).items():
        if moved.get(target, {}).get(i) is True:
            todo.setdefault((target, i), set()).update(paths)
    for path in head:
        m = FLOW_PATH.fullmatch(path)
        if m and path not in base:
            for i in keys_of(head, path, pin):
                if _on(flags, enabled.target_of((m[1],)), i):
                    todo.setdefault((enabled.target_of((m[1],)), i), set()).add(path)
    whose = ("the pinned Desktop key file does not list" if can.source == "desktop"
             else f"no enabled flow uses, and {FILE} pins no Desktop key file yet")
    out = []
    for (target, i), paths in sorted(todo.items()):
        for path in sorted(paths):
            found = keys_of(head, path, pin).get(i)
            if found is None:
                continue
            unnamed = sorted(c for c in found.coded if c not in can.named)
            if unnamed:
                out.append(f"{path}: {target} {i} runs tamma code whose keys no flow file shows ({', '.join(unnamed)}: "
                           f"coded_flows in {FILE}); it cannot be switched on until Desktop's key file names them under flows")
                continue
            keys = found.keys.union(*(can.named[c] for c in found.coded))
            missing = sorted(keys - can.keys)
            if missing:
                out.append(f"{path}: {target} {i} uses {', '.join(missing)}, which {whose}; it cannot be switched on")
    return out


def desktop_problems(tree: Tree, clone: Path) -> list[str]:
    """At Desktop's released commit (clone): its key file is the copy pinned here."""
    if FILE not in tree:
        return []  # problems() says it was removed
    try:
        d = read_pin(tree)["desktop"]
    except Invalid as e:
        return [str(e)]
    if d is None:
        return []
    f = clone / d["path"]
    try:
        inside = f.resolve().is_relative_to(clone.resolve())
    except OSError:
        inside = False
    if not inside:
        return [f"Desktop's key file at {d['path']} is outside its checkout"]
    if not f.is_file():
        return [f"Desktop has no key file at {d['path']}, which {FILE} pins"]
    if hashlib.sha256(f.read_bytes()).hexdigest() != d["sha256"]:
        return [f"Desktop's key file at {d['path']} is not the copy {FILE} pins"]
    return []


def coded_in_tamma(clone: Path) -> set[str] | None:
    """tamma's coded workflow ids: RootWorkflows and ChildWorkflows in BrainCellBridgeService.cs, each
    [Class.Constant] resolved from Class.cs. None when they cannot be read."""
    try:
        text = (clone / CODED_IN / "BrainCellBridgeService.cs").read_text("utf-8")
    except OSError:
        return None
    out = set()
    for name in ("RootWorkflows", "ChildWorkflows"):
        block = re.search(rf"\b{name}\s*=\s*new[^{{]*\{{(.*?)\}};", text, re.S)
        if not block:
            return None
        entries = re.findall(r"\[([^\]]*)\]\s*=", block[1])
        found = re.findall(r"\[(\w+)\.(\w+)\]\s*=", block[1])
        if len(entries) != len(found) or not found:
            return None  # an entry this cannot resolve: fail rather than leave one out
        for cls, const in found:
            try:
                src = (clone / CODED_IN / f"{cls}.cs").read_text("utf-8")
            except OSError:
                return None
            value = re.search(rf'\bconst\s+string\s+{const}\s*=\s*"([^"]+)"', src)
            if not value:
                return None
            out.add(value[1])
    return out or None


def coded_problems(tree: Tree, clone: Path) -> list[str]:
    """At tamma's released commit (clone): coded_flows names every coded workflow tamma has."""
    if FILE not in tree:
        return []  # problems() says it was removed
    found = coded_in_tamma(clone)
    if found is None:
        return [f"tamma's coded workflows (RootWorkflows, ChildWorkflows in {CODED_IN}BrainCellBridgeService.cs) "
                f"cannot be read, so {FILE} cannot be checked"]
    try:
        listed = set(read_pin(tree)["coded_flows"]["flows"])
    except Invalid as e:
        return [str(e)]
    missing = sorted(found - listed)
    return [f"{FILE}: coded_flows leaves out tamma's coded {', '.join(missing)}"] if missing else []

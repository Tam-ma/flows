"""The calls a flow makes the computer run, and whether the pinned Desktop release can run them.

A Brain cell or Lite's gateway sends each step's exact calls to Desktop, which runs them. A flow version's keys are
those calls, as <type>:<key>:

- a Brain bookkeeping stage's action_key, which tamma sends as a tracker_action (CatalogFlowPolicy.cs, engine 13 and
  before); a stage's `call` and a work stage's `after` (engine 14): <type>:<key>, and a verify_gate as one
  verify_gate:<check> for each of its checks; and the keys of each Brain sub-flow version it pins;
- what a Brain version needs beyond its keys, as needs:<name>: a gate's human_approval_action handoff.person_done,
  and data_calls for a call on an earlier stage's list (params.items);
- a Lite workflow's exact_calls: a git_action's action_key, a verify_gate's required_checks, an mcp_tool as
  mcp_tool:<server>.<tool>. A provider_turn is the model's turn, not a key.

A shared or local flow's actions are not counted here: Desktop's own check (tamma flow check) refuses one the app lacks.

When a flow is switched on (its enabled.json flag goes from false to true) or a flow that is on gets a new version,
each key of it has to be one the Desktop release can run; Desktop keeps its own refusal too. What it can run comes from
action-keys.json:

- `desktop`: the key file Desktop exports (tamma.brain-call-keys.v1, from 0.1.70 at
  crates/tammad/contracts/brain-call-keys.v1.json), pinned by repository, path, commit (the Desktop commit flows.json
  releases against) and sha256, with its copy here at action-keys.desktop.json. The product check compares the copy
  with Desktop's file at that commit. It lists the call types Desktop runs and the keys of git_action, verify_gate,
  tracker_action and mcp_tool (desktop_file).
- Until Desktop exports one (`desktop` is null), a key counts as runnable only if a flow that is on in the base already
  uses it: the newest version of a Brain or Desktop flow and the one deploy makes active, or a Lite workflow in its
  newest and active packs.

Each key is judged with the flow that sends it (a sub-flow's with the sub-flow): the call types Desktop's file gives
that flow in call_types_by_flow, or call_types for every other one. This names no flow itself.

A coded flow (`coded_flows`: tamma's RootWorkflows and ChildWorkflows) runs tamma code that sends keys its flow file
does not show. With no Desktop file pinned it cannot be switched on, nor can a flow that pins it as a sub-flow. With
one, Desktop's own file says what it runs for that flow, and its file's keys are checked like any other. The Brain
product check compares the list with tamma's at the released commit.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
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
DESKTOP_SCHEMA, DESKTOP_SOURCE = "tamma.brain-call-keys.v1", "tamma-desktop"
# Each keyed call type, and the list of Desktop's file its keys are checked against.
LISTS = {"git_action": "git_action_keys", "verify_gate": "verify_gate_checks", "tracker_action": "tracker_action_keys",
         "mcp_tool": "mcp_tools"}
# The lists of Desktop's file. Each may also come as <list>_by_flow: {flow id: [...]}, the list for the flows it names.
FILE_LISTS = ("call_types", "unsupported_call_types", *LISTS.values())
# What a flow can need beyond its keys, as needs:<name>: a gate's human_approval_action named here, and data_calls for a
# call on an earlier stage's list. They come with Desktop 0.1.71. No key file this reads lists them, so they are always
# refused; a later schema that does adds a field, which desktop_file refuses until it is taught it.
NEEDS_ACTIONS = ("handoff.person_done",)


class Invalid(Exception):
    pass


@dataclass
class Found:
    keys: set[tuple[str, str]]  # (the flow that sends it, the key): its files' and those of the sub-flows it pins
    coded: set[str]  # the coded flows it is or pins: they send keys no flow file shows

    def plain(self) -> set[str]:
        return {k for _, k in self.keys}


@dataclass
class DesktopKeys:
    """Desktop's key file (tamma.brain-call-keys.v1): each list, for every flow and for the flows a <list>_by_flow names."""
    source: str
    lists: dict[str, set[str]]  # list name: its entries; an mcp_tools pair as <server>.<tool>
    by_flow: dict[str, dict[str, set[str]]]  # list name: {flow id: its entries}

    def list(self, name: str, flow: str) -> set[str]:
        return self.by_flow.get(name, {}).get(flow, self.lists[name])

    def runs(self, flow: str, key: str) -> bool:
        """A bare `<type>` or `<type>:<key>` sent by `flow`, or needs:<name> (never: see NEEDS_ACTIONS)."""
        t, colon, k = key.partition(":")
        if t == "needs":
            return False
        if t in self.list("unsupported_call_types", flow) or t not in self.list("call_types", flow):
            return False
        return not colon or t not in LISTS or (bool(k) and k in self.list(LISTS[t], flow))


@dataclass
class Supported:
    source: str  # "desktop" or "enabled"
    keys: set[str]  # with no Desktop file: the keys flows that are on use
    coded: set[str]  # flow ids whose keys come from tamma code
    desktop: DesktopKeys | None = None

    def runs(self, flow: str, key: str) -> bool:
        t, colon, k = key.partition(":")
        if t == "needs" or (colon and t in LISTS and not k):
            return False  # NEEDS_ACTIONS: no key file this reads lists them; a keyed call with no key runs nowhere
        return self.desktop.runs(flow, key) if self.desktop else key in self.keys


def mcp_key(server, tool) -> str:
    """An mcp_tool pair as one key that keeps its parts: mcp_tool:["<server>","<tool>"]."""
    return "mcp_tool:" + json.dumps([server, tool], ensure_ascii=False)


def _key(call) -> list[str]:
    """One call's keys: its bare type, always, and `<type>:<key>` for each key of a keyed type (an empty key when it
    has none, or a malformed one, which nothing runs). Brain's (type, key) and Lite's (type, action_key) both."""
    if not isinstance(call, dict) or not isinstance(call.get("type"), str):
        return []
    t = call["type"]
    if t == "verify_gate":
        checks = call.get("checks", call.get("required_checks"))
        ok = isinstance(checks, list) and checks and all(isinstance(c, str) and c for c in checks)
        return [t] + ([f"verify_gate:{c}" for c in checks] if ok else ["verify_gate:"])
    if t == "mcp_tool":
        server, tool = call.get("server"), call.get("tool")
        return [t, mcp_key(server, tool) if isinstance(server, str) and server and isinstance(tool, str) and tool else "mcp_tool:"]
    key = call.get("key", call.get("action_key", call.get("action")))
    if isinstance(key, str) and key:
        return [t, f"{t}:{key}"]
    return [t, f"{t}:"] if t in LISTS else [t]


def _brain_stage(s: dict) -> list[str]:
    out = []
    if s.get("kind") == "bookkeeping" and isinstance(s.get("action_key"), str):
        out += _key({"type": "tracker_action", "key": s["action_key"]})
    if s.get("kind") == "gate" and s.get("human_approval_action") in NEEDS_ACTIONS:
        out.append(f"needs:{s['human_approval_action']}")
    after = s.get("after")
    for c in [s.get("call")] + (after if isinstance(after, list) else []):
        out += _key(c)
        if isinstance(c, dict) and isinstance(c.get("params"), dict) and "items" in c["params"]:
            out.append("needs:data_calls")  # a call on an earlier stage's list (engine 14)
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
    mine = version_keys(m[1], doc)
    if m[1] != "lite":  # the id its flag and path use; check.py refuses a file whose own id differs
        mine = {m[2]: set().union(*mine.values())}
    out = {i: Found({(i, k) for k in ks}, {m[2]} if m[1] == "brain" and m[2] in coded else set()) for i, ks in mine.items()}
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


def _entries(name: str, v, where: str) -> set[str]:
    """One list of Desktop's file: strings, or for mcp_tools {"server", "tool"} pairs, read as <server>.<tool>."""
    if name == "mcp_tools":
        if not (isinstance(v, list) and all(isinstance(m, dict) and set(m) == {"server", "tool"} and isinstance(m["server"], str)
                                            and isinstance(m["tool"], str) and m["server"] and m["tool"] for m in v)):
            raise Invalid(f"{COPY}: {where} is a list of {{\"server\": ..., \"tool\": ...}}, neither empty")
        return {mcp_key(m["server"], m["tool"])[len("mcp_tool:"):] for m in v}
    if not (isinstance(v, list) and all(isinstance(k, str) and k for k in v)):
        raise Invalid(f"{COPY}: {where} is a list of strings, none empty")
    return set(v)


def desktop_file(data: bytes) -> DesktopKeys:
    """Desktop's key file, read closed: its schema and source, each list of FILE_LISTS, and any <list>_by_flow. A field
    this doesn't know fails, so a new restriction is never passed over."""
    try:
        doc = json.loads(data)
    except ValueError as e:
        raise Invalid(f"{COPY}: not valid JSON ({e})")
    if not isinstance(doc, dict) or doc.get("schema") != DESKTOP_SCHEMA or doc.get("source") != DESKTOP_SOURCE:
        raise Invalid(f"{COPY}: an object with schema {DESKTOP_SCHEMA} and source {DESKTOP_SOURCE}")
    known = {"schema", "source", *FILE_LISTS, *(f"{n}_by_flow" for n in FILE_LISTS)}
    unknown = sorted(set(doc) - known)
    if unknown:
        raise Invalid(f"{COPY}: {', '.join(unknown)} is a field this check doesn't read; teach tools/action_keys.py it first")
    missing = [n for n in FILE_LISTS if n not in doc]
    if missing:
        raise Invalid(f"{COPY}: {', '.join(missing)} is missing")
    lists = {n: _entries(n, doc[n], n) for n in FILE_LISTS}
    by_flow = {}
    for n in FILE_LISTS:
        m = doc.get(f"{n}_by_flow", {})
        if not isinstance(m, dict):
            raise Invalid(f"{COPY}: {n}_by_flow is {{flow id: [...]}}")
        by_flow[n] = {f: _entries(n, v, f"{n}_by_flow.{f}") for f, v in m.items()}
    out = DesktopKeys(doc["source"], lists, by_flow)
    for flow in {None, *(f for m in by_flow.values() for f in m)}:
        both = out.list("call_types", flow) & out.list("unsupported_call_types", flow)
        if both:
            raise Invalid(f"{COPY}: {', '.join(sorted(both))} is both a call type and unsupported"
                          + (f" for {flow}" if flow else ""))
    return out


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
        return Supported("desktop", set(), coded, desktop_file(head[COPY]))
    if FILE in base:
        pin = read_pin(base)
    flags, keys = enabled.read(base), set()
    for (target, i), paths in _current(base).items():
        if _on(flags, target, i):
            for p in paths:
                found = keys_of(base, p, pin).get(i)
                keys |= found.plain() if found else set()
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
            missing = sorted({k for flow, k in found.keys if not can.runs(flow, k)})
            needs = [k for k in missing if k.startswith("needs:")]
            if needs:
                out.append(f"{path}: {target} {i} uses {', '.join(n[len('needs:'):] for n in needs)}, which needs a later "
                           f"Desktop key file that lists it; it cannot be switched on")
                missing = [k for k in missing if k not in needs]
            if found.coded and not can.desktop:
                out.append(f"{path}: {target} {i} runs tamma code whose keys no flow file shows ({', '.join(sorted(found.coded))}: "
                           f"coded_flows in {FILE}); it cannot be switched on until {FILE} pins Desktop's key file")
                continue
            # Desktop's file says what it runs for a coded flow only where its call_types_by_flow names the flow.
            unnamed = sorted(c for c in found.coded if can.desktop and c not in can.desktop.by_flow.get("call_types", {}))
            if unnamed:
                out.append(f"{path}: {target} {i} runs tamma code whose keys no flow file shows ({', '.join(unnamed)}: "
                           f"coded_flows in {FILE}), and Desktop's key file does not name it in call_types_by_flow; "
                           f"it cannot be switched on")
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

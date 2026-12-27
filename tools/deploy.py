#!/usr/bin/env python3
"""Deploy the flows on main to their R2 stores. Runs only in .github/workflows/deploy.yml.

  deploy.py --report FILE             deploy every target in flows.json
  deploy.py --report FILE --folder D  the same into local folders D/<bucket>, with no Cloudflare access

Each target goes to its staging channel, is read back and checked, then to
production. Definitions and prompts (tools/prompts.py) are written first and never overwritten or deleted; the
signed index goes last. Each index entry says whether a person may start the flow (enabled.json, tools/enabled.py).
docs/STORE.md is the contract. Output never holds a flow's content, only ids, versions and hashes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402
import enabled  # noqa: E402
import live_list  # noqa: E402
import subflows  # noqa: E402
import prompts  # noqa: E402
from layout import FLOW_PATH, ROOT, TARGETS, Tree, clean_env, commit_tree, git, load_layout, meets, requires, semver, sha256  # noqa: E402

CHANNELS = ("staging", "production")
STATE_KEY = f"{CHANNELS[-1]}/live-list/state.json"
STATE_SCHEMA = "tamma.flow-deploy-state.v1"
MAX_INDEX, MAX_VERSION = 1 << 20, 4 << 20  # docs/STORE.md; readers cap what they read
SIGN = str(Path(__file__).resolve().parent / "sign.mjs")


class Failed(Exception):
    pass


class Stopped(BaseException):
    """A stop signal (SIGTERM, SIGINT) interrupted the deploy."""


# --- stores -----------------------------------------------------------------

class FolderStore:
    """A store in a local folder: for tests, and for products building a reader."""

    def __init__(self, root: Path):
        self.root = root

    def get(self, key: str):
        """(bytes, tag), or None when there is no such object."""
        f = self.root / key
        if not f.is_file():
            return None
        data = f.read_bytes()
        return data, sha256(data)

    def create(self, key: str, data: bytes) -> bool:
        """False when the object exists already."""
        f = self.root / key
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            with f.open("xb") as out:
                out.write(data)
            return True
        except FileExistsError:
            return False

    def replace(self, key: str, data: bytes, tag: str) -> bool:
        """False when the object is no longer the one `tag` names."""
        now = self.get(key)
        if not now or now[1] != tag:
            return False
        (self.root / key).write_bytes(data)
        return True


class R2Store:
    """An R2 bucket through its S3 API, which has conditional writes. One boto3 client (tools/requirements-deploy.txt),
    which every call shares: it signs, retries and keeps connections, so that many calls go side by side (each())."""

    def __init__(self, bucket: str, account: str, env: dict[str, str], client=None, errors=None):
        self.bucket = bucket
        if errors is None:
            from botocore.exceptions import BotoCoreError, ClientError
            errors = (ClientError, BotoCoreError)
        self.errors = errors  # (an S3 error answer, not reaching S3)
        if client is None:
            import boto3  # only a deploy needs it; the tests and checks never load it
            from botocore.config import Config
            client = boto3.client(
                "s3", endpoint_url=f"https://{account}.r2.cloudflarestorage.com", region_name="auto",
                aws_access_key_id=env.get("AWS_ACCESS_KEY_ID"), aws_secret_access_key=env.get("AWS_SECRET_ACCESS_KEY"),
                config=Config(max_pool_connections=STORE_CALLS, retries={"mode": "standard", "max_attempts": 4},
                              connect_timeout=10, read_timeout=30, request_checksum_calculation="when_required",
                              response_checksum_validation="when_required"))
        self.s3 = client

    def _call(self, what: str, op: str, **args):
        """(the answer, None), or (None, the S3 error code). Not reaching the store at all is Failed."""
        answer, unreachable = self.errors
        try:
            return getattr(self.s3, op)(Bucket=self.bucket, **args), None
        except answer as e:
            return None, str(e.response.get("Error", {}).get("Code") or e.response.get("ResponseMetadata", {}).get("HTTPStatusCode"))
        except unreachable as e:  # its text names the endpoint and the error, never the keys
            raise Failed(f"{what} in {self.bucket}: {type(e).__name__}") from None

    def _fail(self, what: str, code: str):
        # S3's error code names the error, not the object's content.
        raise Failed(f"{what} in {self.bucket}: {code}")

    def ensure(self) -> None:
        _, code = self._call("cannot open the bucket", "head_bucket")
        if code in ("404", "NoSuchBucket", "NotFound"):
            _, code = self._call("cannot create the bucket", "create_bucket")
        if code:
            self._fail("cannot open the bucket", code)

    def get(self, key: str):
        got, code = self._call(f"cannot read {key}", "get_object", Key=key)
        if code in ("NoSuchKey", "NoSuchBucket", "404"):
            return None
        if code:
            self._fail(f"cannot read {key}", code)
        return got["Body"].read(), got["ETag"]

    def _put(self, key: str, data: bytes, **condition: str) -> bool:
        _, code = self._call(f"cannot write {key}", "put_object", Key=key, Body=data,
                             ContentType="text/markdown; charset=utf-8" if key.endswith(".md") else "application/json",
                             CacheControl=cache_control(key), **condition)
        if code in ("PreconditionFailed", "412"):
            return False
        if code:
            self._fail(f"cannot write {key}", code)
        return True

    def create(self, key: str, data: bytes) -> bool:
        return self._put(key, data, IfNoneMatch="*")

    def replace(self, key: str, data: bytes, tag: str) -> bool:
        return self._put(key, data, IfMatch=tag)


def r2_env() -> tuple[str, dict[str, str]]:
    """S3 credentials from the Cloudflare API token: its id, and the SHA-256 of its value (Cloudflare's documented rule)."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN", ""), os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token or not account:
        raise Failed("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are not set")
    token_id = None
    for path in ("user/tokens/verify", f"accounts/{account}/tokens/verify"):
        req = urllib.request.Request(f"https://api.cloudflare.com/client/v4/{path}", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                token_id = json.load(r)["result"]["id"]
                break
        except (urllib.error.URLError, KeyError, TypeError, ValueError):
            continue
    if not token_id:
        raise Failed("Cloudflare does not accept the API token")
    return account, {"AWS_ACCESS_KEY_ID": token_id, "AWS_SECRET_ACCESS_KEY": hashlib.sha256(token.encode()).hexdigest()}


# --- the index ----------------------------------------------------------------

def pinned_calls(tree: Tree, path: str, source: str, doc: dict, lock: dict) -> dict[str, str]:
    """The exact version of each flow this version starts, as subflows/lock.json pinned it when it was published.

    A product runs these and resolves no range itself; the version's own file keeps its ranges, byte for byte.
    """
    found = subflows.calls(source, doc)
    if not found:
        return {}
    flow, version = FLOW_PATH.fullmatch(path).group(2, 3)
    pins = lock.get(path)
    if not isinstance(pins, dict):
        raise Failed(f"{flow}@{version} calls flows that {subflows.LOCK} does not pin")
    called = {c.workflow_id for c in found}
    for extra in sorted(pins.keys() - called, key=str):
        raise Failed(f"{flow}@{version}: {subflows.LOCK} pins {extra}, which it does not call")
    for c in found:
        pin, rng = pins.get(c.workflow_id), subflows.range_of(source, c)
        if not (isinstance(pin, str) and rng and pin in subflows.candidates(tree, source, c.workflow_id, doc)[1] and rng.matches(pin)):
            raise Failed(f"{flow}@{version}: {subflows.LOCK} pins {c.workflow_id}@{pin}, which is not a version here that fits its call")
    return dict(sorted(pins.items()))


def build_flows(tree: Tree, sources, target: str | None = None) -> tuple[dict, dict[str, bytes], list[dict]]:
    """The index's `flows`, each object to store by its path, and the versions held back.

    With `target`, a flow's `active` is its newest version that target's pinned release can run: it has the
    Desktop features the version declares and meets its `requires` (tools/features.py), and so does every
    sub-flow version it pins in subflows/lock.json, and theirs. For the Desktop index that release is the floor,
    the oldest Desktop it serves. A newer one is stored and listed, but held back: products start runs only on a
    version at or below `active`, except a Desktop that picks by `min_desktop`, which each version of the Desktop
    index has, and a sub-flow run on the exact version pinned.
    A flow none of whose versions can be active yet is left out of the index; its versions are stored all the same.
    A caller declares at least what every version it pins needs (tools/subflows.py, floor_problems), so a caller
    that pins a held sub-flow is held by the same rule, and a product that cannot run the sub-flow skips it.
    For the Brain index a version also waits while a flow it starts, at any depth, is off in enabled.json (switched_off).
    """
    flows: dict = {}
    objects: dict[str, bytes] = {}
    held: list[dict] = []
    lock = subflows.read_lock(tree.get(subflows.LOCK))
    try:
        reg, needs = features.registry(tree), features.side_needs(tree)
    except ValueError as e:
        raise Failed(f"{features.REGISTRY} or {features.NEEDS} is not valid: {e}") from None
    own: dict[tuple[str, str], dict | None] = {}  # (flow, version): why it is held by itself, or None
    docs: dict[tuple[str, str], dict] = {}
    found = [m for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] in sources]
    for m in sorted(found, key=lambda m: (m[2], semver(m[3]))):
        source, flow, version = m.groups()
        data = tree[m[0]]
        path = f"flows/{flow}/{version}.json"
        if len(data) > MAX_VERSION:
            raise Failed(f"{flow}@{version} is over {MAX_VERSION} bytes")
        entry = flows.setdefault(flow, {"source": source, "active": None, "versions": {}})
        if entry["source"] != source:
            raise Failed(f"{flow} is in both {entry['source']} and {source}")
        doc = json.loads(data)
        entry["versions"][version] = {"path": path, "sha256": sha256(data), "size": len(data),
                                      "requires": requires(source, doc)}
        if calls := pinned_calls(tree, m[0], source, doc, lock):
            entry["versions"][version]["calls"] = calls
        needed = features.declared(source, flow, version, doc, needs)  # Desktop features; none for Lite
        if needed:
            entry["versions"][version]["features"] = needed
        oldest = features.min_desktop(source, flow, version, doc, reg, needs)  # shared and Local only
        if oldest:
            entry["versions"][version]["min_desktop"] = oldest
        own[flow, version] = (target and features.held(target, source, flow, version, doc, reg, needs)) or None
        objects[path], docs[flow, version] = data, doc
    if target == "desktop" and features.floor(reg):
        lacking = [f"{f}@{v}" for f, e in flows.items() for v, x in e["versions"].items() if not x.get("min_desktop")]
        if lacking:  # every version has it (docs/STORE.md); without it Desktop would take one it can't run
            raise Failed("no min_desktop for " + ", ".join(lacking))
    sub_flow_min_desktop(flows)
    blocked = held_sub_flows(flows, own)
    try:
        flags = enabled.read(tree).get("brain", {}) if target == "brain" else {}
    except enabled.Invalid as e:
        raise Failed(str(e)) from None
    off = switched_off(flows, {k for k, why in own.items() if why} | blocked.keys(), docs, flags)
    for flow, entry in flows.items():
        for version in sorted(entry["versions"], key=semver):  # the newest it can be: a rollback is a new version
            why = own[flow, version]
            if blocked.get((flow, version)):
                why = {**(why or {"waiting_for": [], "requires": {}}), "sub_flows": blocked[flow, version]}
            if off.get((flow, version)):
                why = {**(why or {"waiting_for": [], "requires": {}}), "switched_off": off[flow, version]}
            if why:
                held.append({"flow": flow, "version": version, **why})
            else:
                entry["active"] = version
    flows = {f: e for f, e in flows.items() if e["active"]}
    for flow, entry in flows.items():  # an active version pins only versions that are active too
        for version, v in entry["versions"].items():
            if (flow, version) not in blocked and not own[flow, version] and entry["source"] != "lite":
                for child, pin in v.get("calls", {}).items():
                    if pin not in flows.get(child, {}).get("versions", {}) or own.get((child, pin)) or (child, pin) in blocked:
                        raise Failed(f"{flow}@{version} is active and pins {child}@{pin}, which is not active")
    packs = {f: tree[f"{e['source']}/{f}/{e['active']}.json"] for f, e in flows.items()}
    try:
        flows = enabled.apply(tree, sources, flows, packs)
    except enabled.Invalid as e:
        raise Failed(str(e)) from None
    wrong = enabled.entry_problems(enabled.target_of(sources), flows, packs)
    if wrong:
        raise Failed("; ".join(wrong))
    return flows, objects, held


def sub_flow_min_desktop(flows: dict) -> None:
    """A caller's min_desktop is at least that of every version it pins, and theirs: a Desktop that picks by
    min_desktop must be able to run the whole run. Raised until nothing changes, so a cycle settles too."""
    grew = True
    while grew:
        grew = False
        for entry in flows.values():
            for v in entry["versions"].values():
                for child, pin in v.get("calls", {}).items():
                    need = flows.get(child, {}).get("versions", {}).get(pin, {}).get("min_desktop")
                    if need and "min_desktop" in v and semver(need) > semver(v["min_desktop"]):
                        v["min_desktop"] = need
                        grew = True


def held_sub_flows(flows: dict, own: dict) -> dict[tuple[str, str], list[str]]:
    """(flow, version): the pinned sub-flow versions that hold it back, because they are held themselves or one
    they pin is. A sub-flow runs on its exact pin and is never swapped for an older one, so the caller waits.
    Lite's calls are children inside the pack itself, so a pack never waits for another.

    Holds spread from each held version to every version that pins it, again and again until nothing changes, so
    a cycle is settled as a whole: no answer is taken from a version that is still being worked out."""
    pins = {(flow, version): v.get("calls", {}) for flow, entry in flows.items() if entry["source"] != "lite"
            for version, v in entry["versions"].items()}
    blocked = {key for key, why in own.items() if why}
    grew = True
    while grew:
        grew = False
        for key, calls in pins.items():
            if key not in blocked and any((child, pin) not in own or (child, pin) in blocked for child, pin in calls.items()):
                blocked.add(key)
                grew = True
    out = {}
    for key, calls in pins.items():
        waits = sorted(f"{child}@{pin}" for child, pin in calls.items() if (child, pin) not in own or (child, pin) in blocked)
        if waits:
            out[key] = waits
    return out


def switched_off(flows: dict, held: set, docs: dict, flags: dict[str, bool]) -> dict[tuple[str, str], list[str]]:
    """(flow, version): the flows it would start, at any depth, that enabled.json has off. tamma refuses every start of
    a version with one (BrainCellBridgeService.SwitchedOffBelowAsync at 4f6b6f9), so an older version stays active until
    they are on. `held` are the versions that wait for another reason.

    What counts is as there: a flow an end only offers may be off, and a flow is looked into at the version the cell
    starts: the lock's pin for one a `sub_flow` stage starts, and for any other the newest up to `active`, in range, of
    the caller's pool. A pin that waits holds its caller in either case, as in held_sub_flows.

    Two flows are left as they are: one that is off itself, as nobody can start it, and one with no version to go back
    to, as it would drop out of the index, and tamma refuses its starts anyway."""
    if all(flags.values()):
        return {}
    keys = [k for k in docs if flags.get(k[0], True)]
    calls = {k: subflows.calls("brain", docs[k]) for k in keys}
    exact = {k: subflows.run_pinned("brain", docs[k]) for k in keys}
    pools = {k: subflows.pools_of("brain", doc) for k, doc in docs.items()}
    found = {k: {c.workflow_id for c in calls[k] if not flags.get(c.workflow_id, True)} for k in keys}

    def kept(flow: str) -> bool:
        """Every version of it that could be active starts a flow that is off."""
        return all((flow, v) in held or found.get((flow, v)) for v in flows[flow]["versions"])

    def starts(key: tuple[str, str]):
        """The versions that stand for the flows a run of it starts."""
        pins = flows[key[0]]["versions"][key[1]].get("calls", {})
        for c in calls[key]:
            child = c.workflow_id
            if child in pins:
                yield child, pins[child]
            if child in exact[key] or child not in flows:
                continue
            able = [v for v in flows[child]["versions"]
                    if (child, v) not in held and (kept(child) or not found.get((child, v)))]
            top, rng = max(able, key=semver, default=None), subflows.range_of("brain", c)
            for pool in pools[key]:
                fit = [v for v in flows[child]["versions"] if top and semver(v) <= semver(top) and pool in pools[child, v]]
                if rng and (pick := rng.best(fit)):
                    yield child, pick

    grew = True
    while grew:  # sets only grow, so flows that list each other settle too
        more = {k: found[k].union(*(found.get(c, set()) for c in starts(k))) for k in keys}
        grew, found = more != found, more
    return {k: sorted(ids) for k, ids in found.items() if ids and (k in held or not kept(k[0]))}


def let_in_by_switches(base: Tree, head: Tree, sources) -> list[tuple[str, str]]:
    """(flow, version): each version that stops waiting for a switched-off flow (switched_off) because this change
    switches a flow on, and is or can become its flow's active one: none below the active version, and none of a flow
    the change itself switches on. A version that also waits for a Desktop feature counts: a release then activates it
    with no further change to the list."""
    if enabled.FILE not in base or not any(enabled.transitions(base, head).get("brain", {}).values()):
        return []

    def built(tree: Tree) -> tuple[dict, set[tuple[str, str]]]:
        flows, _, held = build_flows(tree, sources, "brain")
        return flows, {(h["flow"], h["version"]) for h in held if "switched_off" in h}

    flows, waiting = built(head)
    let_in = built({**head, enabled.FILE: base[enabled.FILE]})[1] - waiting
    before = enabled.read(base).get("brain", {})
    return sorted(((f, v) for f, v in let_in
                   if before.get(f, True) and (f not in flows or semver(v) >= semver(flows[f]["active"]))),
                  key=lambda k: (k[0], semver(k[1])))


def is_named_prompt(path: str) -> bool:
    """prompts/<role>/<action>.md, with or without a channel before it: the object Desktop's index names, which is
    written over when the prompt changes. prompts/<role>/<action>/<sha256>.md never changes."""
    parts = path.split("/")
    i = parts.index("prompts") if "prompts" in parts else -1
    return i >= 0 and len(parts) - i == 3 and parts[-1].endswith(".md")


def cache_control(key: str) -> str:
    """Only a flow version's file and a sha256-named prompt never change; the index and a named prompt are re-read
    (an ETag answers the asking again)."""
    parts = key.split("/")
    kind = parts[0] if parts[0] in ("flows", "prompts") else parts[1] if len(parts) > 1 else ""
    if kind in ("flows", "prompts") and not is_named_prompt(key):  # by where it sits, never by a role's name
        return "public, max-age=31536000, immutable"
    return "no-cache"


def target_prompts(target: str, tree: Tree) -> tuple[dict, dict[str, bytes]]:
    """The index's `prompts` and their objects for `target`, in its form (layout.TARGETS prompt_path). The sha256
    objects go to every store; a named target also gets prompts/<role>/<action>.md, its index's `path`, and lists the
    sha256 object in `versioned_path` (a reader that does not know the field leaves it alone)."""
    index, objects = build_prompts(tree)
    if TARGETS[target]["prompt_path"] != "named":
        return index, objects
    named, more = {}, {}
    for key, entry in index.items():
        path = f"prompts/{key}.md"
        named[key] = {**entry, "path": path, "versioned_path": entry["path"]}
        more[path] = objects[entry["path"]]
    return named, {**objects, **more}


# What each product's own reader refuses of an index, by its code at the release flows.json pins. Desktop:
# crates/tamma-workflows/src/flow_store.rs `entry` and `prompt_entry` at tamma-desktop 343b46f (v0.1.70): an entry
# it refuses is left out (a flow, or a prompt every flow naming it then waits for). Lite: tamma-brain
# crates/tamma-brain-core/src/flow_store.rs `prompt_entry_ok` (:127), one bad entry refusing the whole index (:349).
DESKTOP_READER = "Desktop 0.1.70"
VERSION_TEXT = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
PROMPT_NAME = re.compile(r"[a-z0-9_][a-z0-9_-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
# flow_tooling.rs is_flow_id: crates/tamma-workflows/flows/shared-flow.schema.json properties.id (pinned below)
DESKTOP_FLOW_ID = "^[a-z][a-z0-9-]*(\\.[a-z][a-z0-9-]*)+$"
DESKTOP_MAX_PROMPT = 256 * 1024  # flow_store.rs MAX_PROMPT_BYTES (pinned below)


def _desktop_flow_ok(flow: str, e) -> bool:
    if not re.search(DESKTOP_FLOW_ID, flow) or not isinstance(e, dict) or not isinstance(e.get("versions"), dict):
        return False
    for name, v in e["versions"].items():
        if (not VERSION_TEXT.fullmatch(name) or not isinstance(v, dict) or v.get("path") != f"flows/{flow}/{name}.json"
                or not isinstance(v.get("requires"), dict) or not isinstance(v.get("sha256"), str)
                or type(v.get("size")) is not int or v["size"] < 0):
            return False
    return isinstance(e.get("active"), str) and bool(VERSION_TEXT.fullmatch(e["active"])) and e["active"] in e["versions"]


def _desktop_prompt_ok(key: str, p) -> bool:
    role, _, action = key.partition("/")
    return (bool(PROMPT_NAME.fullmatch(role)) and bool(PROMPT_NAME.fullmatch(action)) and isinstance(p, dict)
            and p.get("path") == f"prompts/{role}/{action}.md" and isinstance(p.get("sha256"), str)
            and bool(SHA256.fullmatch(p["sha256"])) and type(p.get("size")) is int and 0 < p["size"] <= DESKTOP_MAX_PROMPT)


def store_problems(target: str, doc: dict) -> list[str]:
    """What the product reading `target`'s store would refuse of the index `doc` (its unsigned payload)."""
    if target == "desktop":
        return ([f"{DESKTOP_READER} refuses flow {f}" for f, e in sorted(doc.get("flows", {}).items()) if not _desktop_flow_ok(f, e)]
                + [f"{DESKTOP_READER} refuses prompt {k}" for k, p in sorted(doc.get("prompts", {}).items()) if not _desktop_prompt_ok(k, p)])
    if target == "lite":
        return [f"Lite refuses prompt {k}, and with it the whole index" for k, p in sorted(doc.get("prompts", {}).items())
                if not (isinstance(p, dict) and prompts.lite_entry_ok(k, p))]
    return []


def shape_problems(target: str, doc: dict) -> list[str]:
    """What is missing or of another kind in the index `doc` a deploy is about to publish, also in a flow that is off:
    a product may refuse the whole index for it, and none says so here. build_flows checks the switches and min_desktop."""
    def is_text(x) -> bool:
        return isinstance(x, str) and bool(x)

    def version_ok(flow: str, name: str, v) -> bool:
        return (bool(VERSION_TEXT.fullmatch(name)) and isinstance(v, dict) and v.get("path") == f"flows/{flow}/{name}.json"
                and isinstance(v.get("sha256"), str) and bool(SHA256.fullmatch(v["sha256"]))
                and type(v.get("size")) is int and 0 < v["size"] <= MAX_VERSION
                and all(isinstance(x, dict) and all(map(is_text, x.values())) for x in (v.get("requires"), v.get("calls", {}))))

    out = []
    for flow, e in sorted(doc["flows"].items()):
        if e.get("source") not in TARGETS[target]["sources"] or e.get("active") not in e["versions"]:
            out.append(f"flow {flow}: its source or active version")
        out += [f"{flow}@{name}" for name, v in e["versions"].items() if not version_ok(flow, name, v)]
    return out + [f"prompt {k}" for k, x in sorted(doc["prompts"].items())
                  if not (is_text(x.get("path")) and SHA256.fullmatch(str(x.get("sha256"))) and type(x.get("size")) is int and 0 < x["size"] <= MAX_VERSION)]


def built_index_problems(tree: Tree) -> list[str]:
    """What each product would refuse of the index `tree` would deploy to its store (store_problems), before any
    deploy: the check runs it on every change. A tree that cannot be built is left to the checks that say why."""
    out = []
    for target, t in TARGETS.items():
        try:
            flows, _, _ = build_flows(tree, t["sources"], target)
            index, _ = target_prompts(target, tree)
        except Failed:
            continue
        doc = {"target": target, "flows": flows, "prompts": index}
        out += [f"{target} store: {p}" for p in store_problems(target, doc) + shape_problems(target, doc)]
    return out


# The pinned Desktop's own reader, which store_problems follows: the sha256 of each function at tamma-desktop
# 343b46f (v0.1.70), crates/tamma-workflows/src/flow_store.rs. Checked by tools/check.py against the released Desktop
# commit (check_desktop), not --desktop, which in CI is a few files of Desktop's main: another text means the reader changed, and store_problems has to be read against it again. A
# Desktop whose store reader never reads `"prompts"` (0.1.69) reads no prompts. The flow-id pattern and the prompt size
# cap are pinned by their text.
DESKTOP_STORE_SOURCE = "crates/tamma-workflows/src/flow_store.rs"
DESKTOP_FLOW_SCHEMA = "crates/tamma-workflows/flows/shared-flow.schema.json"
DESKTOP_STORE_READER = {"entry": "2e6e1d0544f7d1a3", "prompt_entry": "f508bcba6d7e8249", "prompt_path": "1cd92d4e1616e4fe",
                        "is_valid_prompt_ident": "f922917edd526177", "version_path": "373ef65ca91f074b"}


def reader_pin_problems(clone: Path) -> list[str]:
    try:
        src = (clone / DESKTOP_STORE_SOURCE).read_text("utf-8")
    except OSError:
        return [f"Desktop clone: no {DESKTOP_STORE_SOURCE}"]
    if '"prompts"' not in src:
        return []
    again = "is not the one deploy.store_problems follows (tamma-desktop 343b46f): read the reader again and update both"
    out = []
    for name, want in DESKTOP_STORE_READER.items():
        # Any visibility before `fn` is part of the text, so making one public changes its hash.
        m = re.search(r"(?:^|\n)((?:pub(?:\([^)]*\))? )?fn %s\(.*?\n}\n)" % re.escape(name), src, re.S)
        got = m and hashlib.sha256(("\n" + m.group(1)).encode()).hexdigest()[:16]
        if got != want:
            out.append(f"{DESKTOP_STORE_SOURCE}: fn {name} in this Desktop clone {again}")
    if f"pub const MAX_PROMPT_BYTES: usize = {DESKTOP_MAX_PROMPT // 1024} * 1024;" not in src:
        out.append(f"{DESKTOP_STORE_SOURCE}: MAX_PROMPT_BYTES in this Desktop clone {again}")
    try:
        id_rule = json.loads((clone / DESKTOP_FLOW_SCHEMA).read_text("utf-8"))["properties"]["id"].get("pattern")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        id_rule = None
    if id_rule != DESKTOP_FLOW_ID:
        out.append(f"{DESKTOP_FLOW_SCHEMA}: the flow id pattern in this Desktop clone {again}")
    return out


def build_prompts(tree: Tree) -> tuple[dict, dict[str, bytes]]:
    """The index's `prompts` and their objects: every prompt goes to every store (docs/STORE.md, "Prompts")."""
    try:
        return prompts.build(tree)
    except prompts.Invalid as e:
        raise Failed(str(e)) from None


def node(*args: str, data: bytes) -> bytes:
    r = subprocess.run(["node", SIGN, *args], input=data, env=clean_env(), capture_output=True)
    if r.returncode:
        raise Failed(r.stderr.decode(errors="replace").strip())
    return r.stdout


SIGNED = {"index": "tamma.signed-flow-index.v1"}


def seal(doc: dict, kind: str = "index") -> bytes:
    """`kind` is the signed document's kind, signed under its own domain (tools/sign.mjs); today only index."""
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    signed = {"schema": SIGNED[kind],
              "payload": base64.urlsafe_b64encode(payload).rstrip(b"=").decode(),
              "signatures": json.loads(node("sign", kind, data=payload))}
    return json.dumps(signed, indent=2).encode() + b"\n"


def open_index(data: bytes, keys: Path, kind: str = "index") -> dict:
    return json.loads(node("verify", str(keys), kind, data=data))


def key_ids(data: bytes) -> list[str]:
    return sorted(s["key_id"] for s in json.loads(data)["signatures"])


def choose(flow: dict, product: dict[str, str], refused=frozenset(), has=frozenset(), desktop: str | None = None) -> str | None:
    """The version a product starts new runs on: the reference for docs/STORE.md, "Choosing a version".

    `product` is what it offers, e.g. {"engine": "3", "gateway": "0.2.0"}; `refused` holds versions it could not load;
    `has` the engine features it has (a version's `features` must all be among them). `desktop`: the version of a
    Desktop that picks by `min_desktop` instead of `active`; a version without min_desktop is bounded by `active`.
    """
    def allowed(v: str, d: dict) -> bool:
        if desktop and "min_desktop" in d:
            return semver(d["min_desktop"]) <= semver(desktop)
        return semver(v) <= semver(flow["active"])
    fits = [v for v, d in flow["versions"].items()
            if v not in refused and allowed(v, d)
            and meets(product, d["requires"]) and set(d.get("features", ())) <= set(has)]
    return max(fits, key=semver, default=None)


def sub_flow_version(flows: dict, flow: str, version: str, child: str, product: dict[str, str], refused=frozenset(),
                     has=frozenset()) -> str | None:
    """The version a sub-flow run of `child`, started by `flow`@`version`, runs on: the exact one the caller's
    `calls` pins, or None when the product cannot run that one. Never another version: the product refuses the run.
    The reference for docs/STORE.md, "Sub-flows"."""
    pin = flows.get(flow, {}).get("versions", {}).get(version, {}).get("calls", {}).get(child)
    entry = pin and flows.get(child, {}).get("versions", {}).get(pin)
    if not entry or pin in refused or not meets(product, entry["requires"]) or not set(entry.get("features", ())) <= set(has):
        return None
    return pin


# --- deploying ------------------------------------------------------------------

def label(path: str) -> str:
    if path.startswith("prompts/"):
        if is_named_prompt(path):
            _, role, name = path.split("/")
            return f"prompt {role}/{name.removesuffix('.md')}"
        _, role, action, name = path.split("/")
        return f"prompt {role}/{action}@{name.removesuffix('.md')[:12]}"
    _, flow, name = path.split("/")
    return f"{flow}@{name.removesuffix('.json')}"


# Each store call is a process and a round trip; one after another, a deploy of every version took 17 minutes.
STORE_CALLS = 16


def each(call, items: list, done=None) -> list:
    """call(item) for every item, side by side, in order. done(result) is called for each that worked before the
    first error is raised, after all have ended, so that nothing that happened goes unreported."""
    with ThreadPoolExecutor(STORE_CALLS) as pool:
        futures = [pool.submit(call, item) for item in items]
    results, error = [], None
    for f in futures:
        if f.exception() is None:
            results.append(f.result())
            if done:
                done(f.result())
        elif error is None:
            error = f.exception()
    if error:
        raise error
    return results


def deploy_channel(target: str, channel: str, flows: dict, objects: dict[str, bytes], store, seq: int, commit: str,
                   keys: Path, result: dict, prompt_index: dict | None = None, compared: bytes | None = None) -> None:
    """`objects` holds the flow versions' and the prompts' files by path; `prompt_index` is the index's `prompts`.
    `compared`: the live index this deploy was compared with (allow); any other one in its place stops it."""
    prompt_index = prompt_index or {}
    index_key = f"{channel}/index.json"
    before = store.get(index_key)
    if compared is not None and (not before or before[0] != compared):
        raise Failed("the live index changed since it was compared")
    # One schema for flows and prompts: a reader that knows no `prompts` ignores it (docs/STORE.md, "Prompts").
    new = {"schema": "tamma.flow-index.v1", "target": target, "channel": channel, "seq": seq, "commit": commit, "flows": flows,
           "prompts": prompt_index}
    refused = store_problems(target, new)
    if refused:  # before any write: what the product would leave out must never be published
        raise Failed("a product would refuse the index: " + "; ".join(refused))
    wrong = shape_problems(target, new)
    if wrong:
        raise Failed("the index has a part missing or of another kind: " + "; ".join(wrong))
    sealed = seal(new)
    if open_index(sealed, keys) != new:  # before any write: an index no reader trusts must never get out
        raise Failed("the signed index does not read back")
    if len(sealed) > MAX_INDEX:
        raise Failed(f"the index is over {MAX_INDEX} bytes")
    unchanged = False
    if before:
        old = open_index(before[0], keys)
        if (old["target"], old["channel"]) != (target, channel):
            raise Failed(f"the index in the store is for {old['target']}/{old['channel']}")
        for flow, entry in old["flows"].items():
            for version, was in entry["versions"].items():
                now = flows.get(flow, {}).get("versions", {}).get(version)
                if not now or now["sha256"] != was["sha256"] or "calls" in was and now.get("calls") != was["calls"]:
                    raise Failed(f"{flow}@{version} is in the store and changed or missing in {commit[:12]}")
        # An earlier prompt text may go from the index, never from the store: a run that recorded it reads it there.
        unchanged = old["flows"] == flows and old.get("prompts", {}) == prompt_index and key_ids(before[0]) == key_ids(sealed)
        if not unchanged and old["seq"] >= seq:
            raise Failed(f"the store is at number {old['seq']}, this commit is {seq}: an index only moves forward")

    def write(item: tuple[str, bytes]) -> str | None:
        path, data = item
        if store.create(f"{channel}/{path}", data):
            return label(path)
        there = store.get(f"{channel}/{path}")
        if there and there[0] == data:
            return None
        # A named prompt is written over, before the index that names its new bytes. An app still holding the older
        # index refuses those bytes (their sha256 is not the one it lists) and reads them again after its next index.
        if there and is_named_prompt(path):
            if store.replace(f"{channel}/{path}", data, there[1]) or (store.get(f"{channel}/{path}") or (None,))[0] == data:
                return label(path)  # a retried write that had gone through is done
            raise Failed(f"{label(path)} changed in the store while deploying")
        raise Failed(f"{label(path)} is in the store with other content")
    # Every object that never changes first, then the named prompts, then the index: a deploy that fails on the way
    # leaves no named prompt ahead of the index for longer than it takes to write the named ones.
    named = [item for item in objects.items() if is_named_prompt(item[0])]
    each(write, [item for item in objects.items() if not is_named_prompt(item[0])], lambda w: w and result["written"].append(w))
    each(write, named, lambda w: w and result["written"].append(w))
    if not unchanged:
        done = store.replace(index_key, sealed, before[1]) if before else store.create(index_key, sealed)
        if not done and (store.get(index_key) or (None,))[0] != sealed:  # a retried write that had gone through is done
            raise Failed("the index changed in the store while deploying")

    # Read everything back; what the report calls active is what the store says.
    after = store.get(index_key)
    if not after or after[0] != (before[0] if unchanged else sealed):
        raise Failed("the index read back is not the one deployed")
    live = open_index(after[0], keys)
    listed = [v for entry in live["flows"].values() for v in entry["versions"].values()] + list(live.get("prompts", {}).values())
    # Each object once, whether the index names it or it is held back.
    names = list(dict.fromkeys([f"{channel}/{v['path']}" for v in listed] + [f"{channel}/{path}" for path in objects]))
    read = dict(zip(names, each(store.get, names)))
    for v in listed:
        got = read[f"{channel}/{v['path']}"]
        if not got or sha256(got[0]) != v["sha256"] or len(got[0]) != v["size"]:
            raise Failed(f"{label(v['path'])} read back does not match the index")
    for path, data in objects.items():  # held-back versions too, which the index may not name
        got = read[f"{channel}/{path}"]
        if not got or got[0] != data:
            raise Failed(f"{label(path)} read back does not match what was written")
    result.update(status="unchanged" if unchanged else "deployed", seq=live["seq"], commit=live["commit"],
                  index_sha256=sha256(after[0]),
                  active={f: e["active"] for f, e in live["flows"].items()},
                  disabled=sorted([f for f, e in live["flows"].items() if e.get("enabled") is False]
                                  + [w for e in live["flows"].values() for w, x in (e.get("workflows") or {}).items() if x["enabled"] is False]))


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deploy_target(target: str, sources, tree: Tree, store, seq: int, commit: str, keys: Path, channels=CHANNELS,
                  stop: str | None = None, compared: bytes | None = None) -> list[dict]:
    """One result per channel. A channel is tried only after the one before it passed; with `stop`, none is."""
    results = []
    for channel in channels:
        r = {"target": target, "channel": channel, "status": "skipped", "at": now(), "reason": stop,
             "seq": None, "commit": None, "active": None, "held": [], "written": []}
        results.append(r)
        if stop:
            continue
        try:
            flows, objects, r["held"] = build_flows(tree, sources, target)
            if not objects:
                if store.get(f"{channel}/index.json"):
                    raise Failed("this target has published flows, but none are in this commit")
                stop = r["reason"] = "no flows for this target yet"
                continue
            prompt_index, prompt_objects = build_prompts(tree)
            lacking = prompts.missing(tree, flows, prompt_index)
            if lacking:
                raise Failed("an active flow names a prompt the index lacks: " + "; ".join(lacking))
            refused = prompts.cell_problems(tree, prompt_index, prompt_objects)
            if refused:
                raise Failed("a Full cell or the Lite gateway would refuse: " + "; ".join(refused))
            prompt_index, prompt_objects = target_prompts(target, tree)
            deploy_channel(target, channel, flows, {**objects, **prompt_objects}, store, seq, commit, keys, r, prompt_index,
                           compared if channel == CHANNELS[-1] else None)
        except Failed as e:
            r.update(status="failed", reason=str(e))
            stop = f"{channel} failed"
        except Exception as e:  # its text could hold content
            r.update(status="failed", reason=f"unexpected {type(e).__name__}")
            stop = f"{channel} failed"
        r["at"] = now()
    return results


# Run by rebuilt() with the tools of the commit whose lists it builds, never with these.
REBUILD = """
import json, sys
from pathlib import Path
root, commit = Path(sys.argv[1]).resolve(), sys.argv[2]
sys.path.insert(0, str(root / "tools"))
import deploy
from layout import commit_tree, git, load_layout
tree, seq = commit_tree(root, commit), int(git(root, "rev-list", "--count", "--first-parent", commit))
out = {}
for target, t in load_layout()["targets"].items():
    out[target] = {"schema": "tamma.flow-index.v1", "target": target, "channel": "production", "seq": seq, "commit": commit,
                   "flows": deploy.build_flows(tree, t["sources"], target)[0], "prompts": deploy.target_prompts(target, tree)[0]}
print(json.dumps(out))
"""


def rebuilt(commit: str) -> dict[str, dict]:
    """The production index of every target, built again from `commit`, which must be on main, with that commit's own
    tools. It runs in a checkout and a process of its own, without any key. Its output could hold content: never shown."""
    try:
        on_main = git(ROOT, "rev-list", "--first-parent", "HEAD").decode().split()
    except (SystemExit, OSError):
        raise Failed("cannot be built again from its commit") from None
    if commit not in on_main:
        raise Failed("comes from a commit that is not on main")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            git(ROOT, "clone", "-q", "--shared", "--no-checkout", str(ROOT), tmp)
            git(Path(tmp), "checkout", "-q", "--detach", commit)
            r = subprocess.run([sys.executable, "-I", "-c", REBUILD, tmp, commit], capture_output=True, cwd=tmp,
                               env={k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ})
        except (SystemExit, OSError):
            raise Failed("cannot be built again from its commit") from None
        try:
            if not r.returncode:
                return json.loads(r.stdout)
        except ValueError:
            pass
    raise Failed("cannot be built again from its commit")


def allow(stores: dict, layout: dict, tree: Tree, commit: str, keys: Path) -> tuple[dict[str, bytes], str | None]:
    """Compares what can be started now, read from every store's production index, with what this commit would let start
    (tools/live_list.py). Returns the bytes of the indexes it compared, and the commit whose record allows the difference,
    if it takes one. Raises Failed when one is not exactly what the commit it names builds, or when something new could
    be started. Runs before anything is written."""
    live, new, built = {}, {}, {}
    for target, t in layout["targets"].items():
        got = stores[target].get(f"{CHANNELS[-1]}/index.json")
        if not got:
            raise Failed(f"{live_list.REFUSED}: the live index of {target} cannot be read")
        try:
            index = open_index(got[0], keys)
            of = str(index.get("commit"))
            if of not in built:
                built[of] = rebuilt(of)
            if len(got[0]) > MAX_INDEX or built[of].get(target) != index:
                raise Failed("is not the one its commit builds")
        except Failed as e:
            raise Failed(f"{live_list.REFUSED}: the live index of {target} {e}") from None
        except (Exception, SystemExit) as e:
            raise Failed(f"{live_list.REFUSED}: the live index of {target} cannot be read ({type(e).__name__})") from None
        flows, _, _ = build_flows(tree, t["sources"], target)
        live[target], new[target] = (got[0], index), (flows, target_prompts(target, tree)[0])
    try:
        used = live_list.deploy_allowed(ROOT, commit, live, new, tree)
    except live_list.Refused as e:
        raise Failed(str(e)) from None
    return {target: data for target, (data, _) in live.items()}, used


def use_up(stores: dict, commit: str) -> None:
    """Marks the record for `commit` as used in every store, before anything else is written, and reads the marks back.
    Each is only ever created, so of two deploys one gets them. Whatever goes wrong after this, the record is spent."""
    key = f"{CHANNELS[-1]}/live-list/{commit}.json"
    mine = (json.dumps({"schema": "tamma.live-list-used.v1", "commit": commit, "deploy": secrets.token_hex(16)}) + "\n").encode()
    for store in stores.values():
        store.create(key, mine)  # False for one that is there; or for a retried write that had gone through
        if (store.get(key) or (None,))[0] != mine:
            raise Failed(f"{live_list.REFUSED}: the record for {commit[:12]} was used, or cannot be marked as used")


def still(stores: dict, compared: dict[str, bytes]) -> str | None:
    """Why production must not be written: a live index that is no longer the one compared. All are read again together,
    right before the first write; between that and each target's own write a small gap remains (docs/STORE.md)."""
    for target, data in compared.items():
        try:
            if (stores[target].get(f"{CHANNELS[-1]}/index.json") or (None,))[0] != data:
                return f"the live index of {target} changed since it was compared"
        except Exception as e:
            return f"the live index of {target} cannot be read again ({type(e).__name__})"
    return None


def left(store, before: bytes | None, commit: str, keys: Path) -> str:
    """What a target's production has after a deploy that failed: "new" (this commit's), "old" (as before) or "unknown"."""
    try:
        got = store.get(f"{CHANNELS[-1]}/index.json")
        if (got[0] if got else None) == before:
            return "old"
        return "new" if got and open_index(got[0], keys)["commit"] == commit else "unknown"
    except Exception:
        return "unknown"


def payload_seq(data: bytes | None) -> int | None:
    """The `seq` of a verified signed index, or None when there is none."""
    if not data:
        return None
    raw = json.loads(data)["payload"]
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))["seq"]


def open_products(stores: dict, targets) -> tuple[bool, set[str]]:
    """(any store holds deploy state, targets left `open` by an earlier deploy).
    Compatible with stores that have no state yet. An unreadable state raises Failed."""
    seen = False
    opened: set[str] = set()
    for target, store in stores.items():
        got = store.get(STATE_KEY)
        if not got:
            continue
        seen = True
        try:
            doc = json.loads(got[0])
            entries = doc["targets"]
            if (not isinstance(doc, dict) or doc.get("schema") != STATE_SCHEMA
                    or not isinstance(entries, dict) or not set(entries) <= set(targets)):
                raise ValueError
            for name, item in entries.items():
                if (not isinstance(item, dict) or item.get("target") != name
                        or item.get("status") not in ("waiting", "open", "done")
                        or not (item.get("seq") is None or type(item.get("seq")) is int)
                        or not (item.get("sha256") is None or isinstance(item.get("sha256"), str) and SHA256.fullmatch(item["sha256"]))):
                    raise ValueError
                if item["status"] == "open":
                    opened.add(name)
        except (ValueError, KeyError, TypeError):
            raise Failed(f"the deploy state of {target} cannot be read") from None
    return seen, opened


def write_state(stores: dict, state: dict) -> None:
    """Writes the deploy state (no secrets or content) beside the mark in every active store."""
    data = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode()
    for target, store in stores.items():
        before = store.get(STATE_KEY)
        ok = store.replace(STATE_KEY, data, before[1]) if before else store.create(STATE_KEY, data)
        if not ok and (store.get(STATE_KEY) or (None,))[0] != data:
            raise Failed(f"the deploy state in {target} changed while deploying")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--folder", type=Path)
    ap.add_argument("--keys", type=Path, default=ROOT / "keys.json")
    a = ap.parse_args(argv)
    layout = load_layout()
    commit = git(ROOT, "rev-parse", "HEAD").decode().strip()
    if git(ROOT, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise SystemExit("a full clone is needed: the index number counts the commits on main")
    seq = int(git(ROOT, "rev-list", "--count", "--first-parent", "HEAD"))
    tree = commit_tree(ROOT, "HEAD")

    results, stores, compared, read, was = [], {}, {}, {}, {}
    halt, stopped, current = None, None, None
    prev_signals = {}

    def on_stop(signum, _frame):
        raise Stopped(f"stopped by {signal.Signals(signum).name}")

    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGINT"):
            sig = getattr(signal, name, None)
            if sig is not None:
                prev_signals[sig] = signal.signal(sig, on_stop)

    try:
        access, problem = None, None
        if not a.folder:
            try:
                access = r2_env()
            except Failed as e:
                problem = str(e)
        # What can be started, before anything is written. Only a new folder with no state has no live index to compare with.
        if not problem:
            try:
                read = {target: FolderStore(a.folder / t["bucket"]) if a.folder else R2Store(t["bucket"], *access)
                        for target, t in layout["targets"].items()}
                has_state, opened = open_products(read, layout["targets"])
                was = {target: (s.get(f"{CHANNELS[-1]}/index.json") or (None,))[0] for target, s in read.items()}
                if not a.folder or any(was.values()) or has_state:
                    for target in sorted(opened):
                        if not was.get(target):
                            raise Failed(f"{live_list.REFUSED}: the live index of {target} cannot be read")
                    compared, used = allow(read, layout, tree, commit, a.keys)
                    was = dict(compared)
                    if used:
                        use_up(read, used)
            except (Exception, SystemExit) as e:  # its text could hold content
                why = str(e) if isinstance(e, Failed) else f"it cannot be compared ({type(e).__name__})"
                problem = why if why.startswith(live_list.REFUSED) else f"{live_list.REFUSED}: {why}"
        for target, t in layout["targets"].items():
            current = (target, CHANNELS[0])
            try:
                if problem:
                    raise Failed(problem)
                if a.folder:
                    store = FolderStore(a.folder / t["bucket"])
                else:
                    store = R2Store(t["bucket"], *access)
                    if any(p.startswith(tuple(s + "/" for s in t["sources"])) for p in tree):
                        store.ensure()
                stores[target] = store
                # Every staging store first, written and read back (deploy_channel), each index last.
                results += deploy_target(target, t["sources"], tree, store, seq, commit, a.keys, channels=CHANNELS[:1])
            except Exception as e:  # one target never hides or stops another
                reason = str(e) if isinstance(e, Failed) else f"unexpected {type(e).__name__}"
                results.append({"target": target, "channel": CHANNELS[0], "status": "failed", "at": now(), "reason": reason,
                                "seq": None, "commit": None, "active": None, "held": [], "written": []})
        current = None
        # Production only once every staging store took this commit: a deploy that stops halfway leaves production as it was.
        staged = {r["target"]: r for r in results}
        failed = sorted(target for target, r in staged.items() if r["status"] == "failed")
        halt = f"staging failed for {', '.join(failed)}" if failed else still(stores, compared)
        state_stores = {target: stores[target] for target in layout["targets"]
                        if target in stores and staged[target]["status"] != "skipped"}
        state = None
        if not halt and state_stores:
            state = {"schema": STATE_SCHEMA, "commit": commit, "seq": seq, "at": now(),
                     "targets": {target: {"target": target,
                                          "status": "done" if staged[target]["status"] == "skipped" else "waiting",
                                          "seq": payload_seq(was.get(target)),
                                          "sha256": sha256(was[target]) if was.get(target) else None}
                                 for target in layout["targets"]}}
            try:
                write_state(state_stores, state)
            except Exception as e:
                halt = str(e) if isinstance(e, Failed) else f"unexpected {type(e).__name__}"
        for target, t in layout["targets"].items():
            current = (target, CHANNELS[1])
            stop = halt or (staged[target]["reason"] if staged[target]["status"] == "skipped" else None)
            try:
                if not stop and state is not None:
                    state["targets"][target]["status"] = "open"
                    state["at"] = now()
                    write_state(state_stores, state)
                results += deploy_target(target, t["sources"], tree, stores.get(target), seq, commit, a.keys,
                                         channels=CHANNELS[1:], stop=stop, compared=compared.get(target))
                if not stop and state is not None and results[-1]["status"] in ("deployed", "unchanged"):
                    state["targets"][target].update(status="done", seq=results[-1]["seq"],
                                                    sha256=results[-1]["index_sha256"])
                    state["at"] = now()
                    write_state(state_stores, state)
            except Exception as e:
                reason = str(e) if isinstance(e, Failed) else f"unexpected {type(e).__name__}"
                if not any(r["target"] == target and r["channel"] == CHANNELS[1] for r in results):
                    results.append({"target": target, "channel": CHANNELS[1], "status": "failed", "at": now(), "reason": reason,
                                    "seq": None, "commit": None, "active": None, "held": [], "written": []})
                else:
                    halt = reason
            if results[-1]["status"] == "failed":  # nothing more goes out: the next deploy starts from what is live then
                halt = f"production failed for {target}"
        current = None
    except (Stopped, KeyboardInterrupt) as e:
        stopped = str(e) if isinstance(e, Stopped) else "stopped by SIGINT"
    except Exception as e:
        stopped = f"unexpected {type(e).__name__}"
    finally:
        for sig in prev_signals:  # one stop is enough: the report is finished
            signal.signal(sig, signal.SIG_IGN)
        try:
            if stopped:
                seen = {(r["target"], r["channel"]) for r in results}
                for target in layout["targets"]:
                    for channel in CHANNELS:
                        if (target, channel) not in seen:
                            status = "failed" if (target, channel) == current else "skipped"
                            results.append({"target": target, "channel": channel, "status": status, "at": now(),
                                            "reason": stopped, "seq": None, "commit": None, "active": None,
                                            "held": [], "written": []})
            order = list(layout["targets"])
            results.sort(key=lambda r: (order.index(r["target"]), CHANNELS.index(r["channel"])))
            run = os.environ.get("GITHUB_RUN_ID")
            report = {"schema": "tamma.flow-deploy-report.v1", "commit": commit, "seq": seq,
                      "run_id": int(run) if run else None, "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", 1)),
                      "ok": not stopped and not halt and all(r["status"] != "failed" for r in results), "targets": results}
            if not report["ok"] and read:
                same = {r["target"] for r in results if r["channel"] == CHANNELS[-1] and r["status"] == "unchanged"}
                # Written before the stores are read back too: that can take longer than a stop leaves.
                report["production"] = {target: "unchanged" if target in same else "unknown" for target in read}
                a.report.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
                report["production"] = {target: "unchanged" if target in same else left(s, was.get(target), commit, a.keys)
                                        for target, s in read.items()}
            a.report.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
            for r in results:
                print(f"{r['status']:9} {r['target']}/{r['channel']}" + (f": {r['reason']}" if r["reason"] else "")
                      + (f" wrote {', '.join(r['written'])}" if r["written"] else ""))
                if r["channel"] == CHANNELS[-1] and r.get("disabled"):
                    print(f"disabled  {r['target']}: {', '.join(r['disabled'])}")
                for h in r["held"] if r["channel"] == CHANNELS[-1] else []:
                    print(f"held back {r['target']} {h['flow']}@{h['version']}: waiting for "
                          + ", ".join(h["waiting_for"] + [f"{k} {v}" for k, v in h["requires"].items()]
                                      + [f"sub-flow {c}" for c in h.get("sub_flows", [])]
                                      + [f"{c} to be switched on" for c in h.get("switched_off", [])]))
            if "production" in report:
                print("Production now: " + ", ".join(f"{target} {state}" for target, state in report["production"].items()))
        finally:
            for sig, handler in prev_signals.items():
                signal.signal(sig, handler)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

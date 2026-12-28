#!/usr/bin/env python3
"""What a person can start, before and after a change: it may stay the same or lose whole flows, nothing else.

  live_list.py --base COMMIT --head COMMIT      a pull request (.github/workflows/live-list.yml)
  live_list.py ... --show                       also the difference and its fingerprint, for a record

A flow counts when it is on, or when one that counts can start it. All that the index says of it must be the same: which
version is active, every version up to it with its hash, what it needs and what it calls, and each prompt their stages
name. So nothing here works out which version a product picks. A version above the active one is not for new runs and
is only named; for Desktop, which can pick by `min_desktop`, every version counts. Whatever cannot be read or compared
is a no.

A prompt can also be used without any flow file here naming it: by a flow that is built into a product. This
repository can't tell which those are, so every prompt that is new, changed or gone is named, and nothing is refused for it.

The code that compares, builds the list and deploys it may not change either (guarded_files). A pull request is only
read, as git objects: this file, and all it imports, is the one on main.

One case can be let through with a record: an annotated tag live-list/<commit>, whose message is the JSON `record`
describes. It fits one commit, one difference and one live list. The deploy that uses it leaves a mark in every store
before anything else, so it is never good a second time.
docs/STORE.md, "What can be started".
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prompts  # noqa: E402
import routes  # noqa: E402
import subflows  # noqa: E402
from layout import FLOW_PATH, ROOT, Tree, commit_tree, load_layout, run_git, semver, sha256  # noqa: E402

REFUSED = "Nothing new can be switched on right now"
TAG = "live-list/"
SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
# Read by the deploy or by this check, and not a module of tools/.
GUARDED = {"flows.json", "keys.json", "engine-features.json"}
START = ("deploy", "live_list", "record_deploys", "public_address", "lite_live")  # what the two workflows run


def named(names: list[str]) -> str:
    """The names in one line. They come from the pull request, so every sign but these few is said as its number: none can
    start a line or be an order to the log."""
    return ", ".join(re.sub(r"[^A-Za-z0-9_./@ -]", lambda m: f"\\u{{{ord(m[0]):x}}}", n) for n in names)


class Refused(Exception):
    """`names`: what changed, for people. `lists` and `files`: the fingerprints of the two kinds of difference."""

    def __init__(self, names: list[str], lists: str | None = None, files: str | None = None):
        super().__init__(f"{REFUSED}: {named(names)}")
        self.names, self.lists, self.files = names, lists, files


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


# --- one list -------------------------------------------------------------------

def _lite_workflows(data: bytes) -> list[str] | None:
    """The workflow ids of a Lite pack, or None when it cannot be read cleanly."""
    try:
        doc = json.loads(data)
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    found = doc.get("workflows")
    items = list(found.values()) if isinstance(found, dict) else found
    if not isinstance(items, list):
        return None
    out = []
    for w in items:
        if not isinstance(w, dict) or not isinstance(w.get("workflow_id"), str) or not w["workflow_id"]:
            return None
        out.append(w["workflow_id"])
    return out


def is_on(target: str, flow: str, entry: dict, tree: Tree) -> bool:
    """On unless the list says a plain false: a reader takes a missing flag as on.
    Lite: a pack may be skipped only when every workflow of every version of it is named as off."""
    if target == "desktop":
        return True  # every flow and every version counts, whatever the switch says
    if target != "lite":
        return entry.get("enabled") is not False
    flags = entry.get("workflows")
    if not (isinstance(flags, dict) and flags and all(isinstance(w, dict) and w.get("enabled") is False for w in flags.values())):
        return True
    versions = entry.get("versions")
    if not isinstance(versions, dict) or not versions or not isinstance(entry.get("source"), str):
        return True
    for version, v in versions.items():
        if not isinstance(v, dict) or not isinstance(v.get("sha256"), str):
            return True
        data = tree.get(f"{entry['source']}/{flow}/{version}.json")
        if data is None or sha256(data) != v["sha256"]:
            return True
        wids = _lite_workflows(data)
        if wids is None or any(w not in flags for w in wids):
            return True
    return False


def children(tier: str, doc: dict) -> set[str]:
    """Every flow the version starts, offers at an end or sends a refusal to. A Lite pack holds its own."""
    if tier == "lite":
        return set()
    listed = (doc.get("requires") or {}).get("flows") or {}
    found = {c.workflow_id for c in subflows.calls(tier, doc)} | set(listed) | subflows.refusal_flows(doc)
    for spec in subflows.catalog_specs(doc) if tier == "brain" else []:
        found |= set(routes.offered_flows(spec))
    return {f for f in found if isinstance(f, str)}


def usable(target: str, entry: dict) -> dict:
    """The versions a product may start: up to the active one, which readers drop all others by; for Desktop all."""
    if target == "desktop":
        return entry["versions"]
    return {v: d for v, d in entry["versions"].items() if semver(v) <= semver(entry["active"])}


def startable(target: str, flows: dict, index_prompts: dict, tree: Tree) -> dict[str, dict]:
    """{flow: all that decides what a start of it runs}, for each flow that is on and each one those can start.

    `flows` and `index_prompts` are an index's; the text of a version is taken from `tree` and must be the one the
    index names. A flow that is started and not in the index is there as None."""
    out: dict[str, dict | None] = {}
    todo = sorted(f for f, e in flows.items() if is_on(target, f, e, tree))
    while todo:
        flow = todo.pop()
        if flow in out:
            continue
        entry = flows.get(flow)
        if entry is None:
            out[flow] = None
            continue
        entry = {**entry, "versions": usable(target, entry)}
        named: dict[str, object] = {}
        for version, v in entry["versions"].items():
            data = tree.get(f"{entry['source']}/{flow}/{version}.json")
            if data is None or sha256(data) != v["sha256"]:
                raise Refused([f"{flow}@{version}"])
            doc = json.loads(data)
            todo += sorted(children(entry["source"], doc) - out.keys())
            for ref in prompts.stage_prompts(entry["source"], doc):
                if ref is None:
                    raise Refused([f"{flow}@{version}"])
                for key in (f"{ref[0]}/{ref[1]}", f"{ref[0]}/_system"):
                    named[key] = index_prompts.get(key)
        out[flow] = {"entry": entry, "prompts": named}
    return out


def flags_off(target: str, before: dict, after: dict) -> dict:
    """`before` with each flag that `after` turns off turned off too: the one change an entry may have."""
    if target != "lite":
        return {**before, "enabled": False} if after.get("enabled") is False and "enabled" in before else before
    was, now = before.get("workflows"), after.get("workflows")
    if not isinstance(was, dict) or not isinstance(now, dict):
        return before
    off = {"enabled": False}
    return {**before, "workflows": {w: off if now.get(w) == off else flag for w, flag in was.items()}}


def differences(target: str, before: dict, after: dict) -> list[dict]:
    """What `after` can start and `before` could not, each as {target, name, before, after}. A flow that is gone is none:
    nothing in `after` starts it."""
    out = []
    for flow, now in sorted(after.items()):
        was = before.get(flow, "none")
        if now == was:
            continue
        if isinstance(was, dict) and isinstance(now, dict) and now["prompts"] == was["prompts"] \
                and now["entry"] == flags_off(target, was["entry"], now["entry"]):
            continue
        out.append({"target": target, "name": flow, "before": was, "after": now})
    return out


def waiting(target: str, can: dict, flows: dict) -> list[str]:
    """`<flow>@<version>` of each version in `flows` above the active one, of a flow that can be started."""
    return [f"{f}@{v}" for f, e in sorted(can.items()) if e and target != "desktop"
            for v in sorted(flows[f]["versions"].keys() - e["entry"]["versions"].keys(), key=semver)]


def names_of(found: list[dict]) -> list[str]:
    """`<flow>@<version>` for a version that is new, changed or gone, `prompt <role>/<action>` for a prompt, and else the
    flow's id. Ids only: never what is in them."""
    out: list[str] = []
    for d in found:
        was, now = d["before"], d["after"]
        if not isinstance(was, dict) or not isinstance(now, dict):
            out.append(d["name"])
            continue
        a, b = was["entry"]["versions"], now["entry"]["versions"]
        some = [f"{d['name']}@{v}" for v in sorted(a.keys() | b.keys(), key=semver) if a.get(v) != b.get(v)]
        some += [f"prompt {p}" for p in sorted(was["prompts"].keys() | now["prompts"].keys()) if was["prompts"].get(p) != now["prompts"].get(p)]
        out += some or [d["name"]]
    return list(dict.fromkeys(out))


def fingerprint(found: list) -> str | None:
    return sha256(canonical(found)) if found else None


# --- the code that decides --------------------------------------------------------

def imported(source: bytes) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            out.add(node.module.split(".")[0])
    return out


def guarded_files(tree: Tree) -> dict[str, str]:
    """{path: sha256} of all that builds, compares or deploys the list: the tools the two workflows run and every module
    of tools/ they import at any depth; all in tools/ that is no plain module, like a folder; the workflows."""
    seen: set[str] = set()
    todo = list(START)
    out: dict[str, str] = {}
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for path, data in tree.items():
            if path == f"tools/{name}.py":
                out[path] = sha256(data)
                todo += imported(data)
    for path, data in tree.items():
        if path in GUARDED or path.startswith(".github/") or path.startswith("tools") and not re.fullmatch(r"tools/\w+\.py", path):
            out[path] = sha256(data)
    return out


def file_differences(base: Tree, head: Tree) -> list[dict]:
    """A new file in tools/ is one as well: Python looks there first, so it can take the place of any library's module."""
    a, b = guarded_files(base), guarded_files(head)
    b |= {p: sha256(d) for p, d in head.items() if p.startswith("tools/") and p not in base}
    return [{"name": p, "before": a.get(p), "after": b.get(p)} for p in sorted(a.keys() | b.keys()) if a.get(p) != b.get(p)]


# --- a record for one case ----------------------------------------------------------

def record(root: Path, commit: str, targets) -> dict | None:
    """The record for `commit`, or None. {"commit", "lists", "files", "live", "by"}: the commit; the fingerprints of the
    two kinds of difference, null for none; for each of `targets` the number and sha256 of the live index it was given
    for; and where the yes was said. One that is not exactly this is a no."""
    if not SHA.fullmatch(commit):
        return None
    r = run_git(root, "cat-file", "tag", f"refs/tags/{TAG}{commit}", capture_output=True)
    if r.returncode:
        return None
    head, _, text = r.stdout.decode("utf-8", "replace").partition("\n\n")
    try:
        got = json.loads(text)
    except ValueError:
        return None
    ok = (isinstance(got, dict) and set(got) == {"commit", "lists", "files", "live", "by"}
          and f"object {commit}" in head.split("\n") and got["commit"] == commit
          and all(got[k] is None or isinstance(got[k], str) and HASH.fullmatch(got[k]) for k in ("lists", "files"))
          and isinstance(got["by"], str) and got["by"].strip() and isinstance(got["live"], dict)
          and set(got["live"]) == set(targets)
          and all(isinstance(v, dict) and set(v) == {"seq", "sha256"} and type(v["seq"]) is int
                  and isinstance(v["sha256"], str) and HASH.fullmatch(v["sha256"]) for v in got["live"].values()))
    return got if ok else None


# --- a pull request ---------------------------------------------------------------

def built(tree: Tree, layout: dict) -> dict[str, dict]:
    """{target: (what can be started, its versions above the active one)}, of the lists a deploy of `tree` would write."""
    import deploy  # it imports this module
    out = {}
    for target, t in layout["targets"].items():
        flows, _, _ = deploy.build_flows(tree, t["sources"], target)
        can = startable(target, flows, deploy.target_prompts(target, tree)[0], tree)
        out[target] = can, waiting(target, can, flows)
    return out


def merged(root: Path, base: str, head: str) -> str:
    """The tree of `head` merged into `base`, made without a checkout. A conflict is a no."""
    r = run_git(root, "merge-tree", "--write-tree", "--no-messages", base, head, capture_output=True)
    tree = r.stdout.decode().strip()
    if r.returncode or not SHA.fullmatch(tree):
        raise Refused(["it does not merge into main"])
    return tree


def pull_request(root: Path, base: str, head: str) -> dict:
    """{"lists": [...], "files": [...]}: the two kinds of difference; "waiting": the new versions above the active one. Raises Refused when it cannot be told."""
    before, after = commit_tree(root, base), commit_tree(root, merged(root, base, head))
    layout = load_layout(root)  # main's: a change of flows.json is a difference of its own
    a, b = built(before, layout), built(after, layout)
    return {"lists": [d for t in layout["targets"] for d in differences(t, a[t][0], b[t][0])],
            "files": file_differences(before, after),
            "waiting": [v for t in layout["targets"] for v in b[t][1] if v not in a[t][1]]}


def check(root: Path, base: str, head: str) -> dict:
    """What pull_request() finds, when nothing is in the way. Else Refused."""
    found = pull_request(root, base, head)
    lists, files = fingerprint(found["lists"]), fingerprint(found["files"])
    if lists or files:
        yes = record(root, head, load_layout(root)["targets"])
        if not yes or (yes["lists"], yes["files"]) != (lists, files):
            raise Refused(names_of(found["lists"]) + [d["name"] for d in found["files"]], lists, files)
    return found


def changed_prompts(root: Path, base: str, head: str) -> list[str]:
    """The files in prompts/ that are new, changed or gone, by their path without the ending. Git tells it, so it is also
    said when a list can't be built or another file can't be read."""
    r = run_git(root, "diff-tree", "-r", "-z", "--no-renames", "--name-only", base, merged(root, base, head), "--", "prompts/",
                capture_output=True, check=True)
    paths = r.stdout.decode("utf-8", "backslashreplace").split("\0")
    return sorted(p.removeprefix("prompts/").removesuffix(".md") for p in paths if p)


# --- a deploy -----------------------------------------------------------------------

def deploy_allowed(root: Path, commit: str, live: dict[str, tuple[bytes, dict]], new: dict[str, tuple[dict, dict]], tree: Tree) -> str | None:
    """Before a deploy writes anything. `live`: per target the bytes of the index in the store and what they say; `new`:
    per target the flows and prompts of the index to write. Raises Refused unless each may take the other's place.
    Returns the commit whose record allows it, for the deploy to use up; None when it needs none. Only the record of the
    deployed commit counts, or of the one it merges: not of any before."""
    if live.keys() != new.keys():
        raise Refused(sorted(live.keys() ^ new.keys()))
    found = []
    for target, (_, index) in live.items():
        flows, index_prompts = new[target]
        found += differences(target, startable(target, index["flows"], index.get("prompts", {}), tree),
                             startable(target, flows, index_prompts, tree))
    lists = fingerprint(found)
    if not lists:
        return None
    now = {t: {"seq": index["seq"], "sha256": sha256(data)} for t, (data, index) in live.items()}
    r = run_git(root, "rev-list", "--parents", "-n", "1", commit, capture_output=True)
    itself_and_parents = r.stdout.decode().split() if not r.returncode else []
    for c in itself_and_parents[:1] + (itself_and_parents[2:] if len(itself_and_parents) == 3 else []):
        yes = record(root, c, live)
        if yes and yes["lists"] == lists and yes["live"] == now:
            return c
    raise Refused(names_of(found), lists)


def say_prompts(root: Path, base: str, head: str) -> None:
    try:
        found = changed_prompts(root, base, head)
    except (Exception, SystemExit):
        print("Which prompts changed can't be told.")
        return
    if found:
        print(f"Prompts that are new, changed or gone, also for a flow that is built into a product: {named(found)}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", required=True)
    ap.add_argument("--repo", type=Path, default=ROOT)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args(argv)
    if not a.show:
        say_prompts(a.repo, a.base, a.head)
    try:
        found = pull_request(a.repo, a.base, a.head) if a.show else check(a.repo, a.base, a.head)
    except Refused as e:
        print(e)
        return 1
    except (Exception, SystemExit) as e:  # what it says could hold a flow's text
        print(f"{REFUSED}: it cannot be compared ({type(e).__name__})")
        return 1
    if a.show:
        print(json.dumps({"lists": fingerprint(found["lists"]), "files": fingerprint(found["files"]),
                          "names": names_of(found["lists"]) + [d["name"] for d in found["files"]]}, indent=2))
        return 0
    print("What can be started stays the same, or is less by whole flows." if not found["lists"] and not found["files"]
          else "There is a record for exactly this change.")
    if found["waiting"]:
        print(f"New, above the active version, and not for new runs: {named(found['waiting'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

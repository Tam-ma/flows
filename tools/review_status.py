"""review/status.yaml: the record of flow reviews. It says only which flow version was reviewed, its exact content, by
which model, and when; nothing else, no grades, findings, notes or links.

  review_status.py <tier>/<id> <version>    print the sha256 an entry for that version records

    schema: tamma.flow-reviews.v1
    reviews:
      - flow: brain/research
        version: 1.1.0
        reviewed: true
        reviewer: gpt-6.3-astra
        date: 2026-12-22
        sha256: 6d5f...

`reviews: []` when there are none. `flow` is <tier>/<id>: a Full, shared or Local flow id, or a Lite workflow id
(what enabled.json and a person start), and `version` its version: the file's for Full, shared and Local, the
playbook's own `version` inside a pack for Lite. `sha256` is of the content reviewed: the version file's bytes for
Full, shared and Local, as in the signed index. For Lite it is of the playbook alone, its object in the pack as JSON
with sorted keys and no spaces (playbook_sha256): a pack is published whole, and with the pack file's hash every
playbook in it would need a new review each time one changed. The pack's shared `orc` is not in it. The check
(tools/check.py) holds the file to:

1. The schema, exactly: each entry has those keys and nothing else; the flow and version are here; the date is a real
   date; one entry per flow, version and sha256. Entries from before `sha256` have none: they stay as history, and
   count for nothing in rule 2. An entry this change adds has one, and it is that of the content here: a version
   changed after its review, before it is published, needs a new one.
2. Nothing runs unreviewed: each version that a change makes active has an entry, reviewed true, with the sha256 of
   its content. Active is what deploy's index says (deploy.build_flows), of the flows that are on in enabled.json, so
   it does not matter what the change is: a flag turned on or removed, a new flow or a new version, a pin, a
   feature or an off flow that held a version back. The pinned Desktop's choice among shared and local versions counts
   (it can be newer than `active`), and so does the exact version an active one's sub_flow stage pins. An opened or new
   flow whose versions are all held needs its newest one reviewed. What was active on the base with the same
   content asks for nothing. A new version of an open flow that is still held is a note: the change that releases it
   fails without its entry.
3. Append-only: the base's entries are the first ones of the change, in order and unchanged. The switch from the
   old Lawh tracker (schema_version 2 with jobs) is the one exception; any other base it can't read fails.

That the reviewer is not the author's model is not checked: no file here says which model wrote a version.

A flow/* branch may not change the file (check.py's beyond_a_publish), so it can publish a version that is off or held,
and not one that would be active at once: that one goes through another branch, with its entry. Messages name the
file, an entry by its place and a field, never a value from it.
"""
from __future__ import annotations

import datetime
import json
import re
import sys

import deploy
import enabled
import features
import subflows
from layout import FLOW_PATH, ID, ROOT, VERSION, Tree, semver, sha256, work_tree

FILE = "review/status.yaml"
SCHEMA = "tamma.flow-reviews.v1"
KEYS = ("flow", "version", "reviewed", "reviewer", "date")
HASH = "sha256"  # every entry but those from before it
TIERS = ("brain", "lite", "shared", "local")
WANT = {
    "flow": "is <tier>/<id>, the tier one of " + ", ".join(TIERS),
    "version": "is major.minor.patch",
    "reviewed": "is true",
    "reviewer": "is a model id: letters, digits and . _ : -, at most 64",
    "date": "is a real date, YYYY-MM-DD",
    HASH: "is 64 lowercase hex digits",
}
VALID = {
    "flow": re.compile(rf"(?:{'|'.join(TIERS)})/[a-z0-9][a-z0-9._-]{{0,127}}"),
    "version": re.compile(VERSION),
    "reviewed": re.compile(r"true"),
    "reviewer": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}"),
    "date": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
    HASH: re.compile(r"[0-9a-f]{64}"),
}
ITEM = re.compile(r"  - ([a-z][a-z0-9]*): (.*)")
FIELD = re.compile(r"    ([a-z][a-z0-9]*): (.*)")


class Invalid(Exception):
    pass


def parse(data: bytes) -> list[dict[str, str]]:
    """The entries, each {key: the text of its value}. Invalid, naming a line by its number, when the file is not
    exactly this schema: no comments, no other keys, two-space indents."""
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        raise Invalid("is not UTF-8") from None
    if lines and lines[-1] == "":
        lines.pop()
    if lines[:1] != [f"schema: {SCHEMA}"]:
        raise Invalid(f"line 1 is schema: {SCHEMA}")
    if lines[1:] == ["reviews: []"]:
        return []
    if lines[1:2] != ["reviews:"] or len(lines) < 3:
        raise Invalid("line 2 is reviews: followed by the entries, or reviews: []")
    entries: list[dict[str, str]] = []
    for n, line in enumerate(lines[2:], start=3):
        m = ITEM.fullmatch(line)
        if m:
            entries.append({})
        else:
            m = FIELD.fullmatch(line)
            if not m or not entries:
                raise Invalid(f"line {n} is neither an entry (  - key: value) nor a field of one (    key: value)")
        key, value = m[1], m[2].strip()
        if key in entries[-1]:
            raise Invalid(f"line {n} repeats a key of its entry")
        entries[-1][key] = value
    return entries


def entry_problems(i: int, e: dict[str, str]) -> list[str]:
    at = f"{FILE}: entry {i + 1}"
    if set(e) - {HASH} != set(KEYS):
        return [f"{at}: has exactly the keys {', '.join((*KEYS, HASH))}"]
    out = [f"{at}: {k} {WANT[k]}" for k in (*KEYS, HASH) if k in e and not VALID[k].fullmatch(e[k])]
    if not out:
        try:
            datetime.date.fromisoformat(e["date"])
        except ValueError:
            out.append(f"{at}: date {WANT['date']}")
    return out


def playbooks(pack: bytes) -> list[dict]:
    """A Lite pack's playbooks, its workflows as a list or keyed by id."""
    try:
        found = json.loads(pack).get("workflows") or []
        found = list(found.values()) if isinstance(found, dict) else found
        return [w for w in found if isinstance(w, dict)] if isinstance(found, list) else []
    except (ValueError, AttributeError, TypeError):
        return []  # check.py says what is wrong with the pack


def lite_versions(tree: Tree) -> set[tuple[str, str]]:
    """(workflow id, its version) of every playbook in every Lite pack here."""
    out = set()
    for path in tree:
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] == "lite":
            out |= {(w.get("workflow_id"), w.get("version")) for w in playbooks(tree[path])}
    return out


def playbook_sha256(playbook: dict) -> str:
    """What an entry for a Lite workflow records: its playbook alone, whatever the pack around it and its layout."""
    return sha256(json.dumps(playbook, sort_keys=True, separators=(",", ":")).encode())


def hashes(tree: Tree, flow: str, version: str) -> set[str]:
    """The sha256 of the content here of a flow version. Empty when it is not here; a Lite workflow's version can have
    more than one, in different packs."""
    tier, fid = flow.split("/", 1)
    if tier == "lite":
        return {playbook_sha256(w) for path in tree if (m := FLOW_PATH.fullmatch(path)) and m[1] == "lite"
                for w in playbooks(tree[path]) if (w.get("workflow_id"), w.get("version")) == (fid, version)}
    path = f"{tier}/{fid}/{version}.json"
    return {sha256(tree[path])} if path in tree else set()


def ids(tree: Tree, target: str) -> set[str]:
    """Every flow id of a target, or every Lite workflow id in any pack, here."""
    if target == "lite":
        return {w for w, _ in lite_versions(tree) if isinstance(w, str)}
    return {m[2] for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] in enabled.TARGETS[target]}


Version = tuple[str, str, str]  # <tier>/<id>, version, sha256 of its content


def active(tree: Tree, target: str, flags: dict) -> dict[str, set[Version]]:
    """{flow or Lite workflow id: the versions of it that run} for each one that is on, by the index deploy would build.
    Raises what deploy.build_flows does for a tree it can't build."""
    flows = deploy.build_flows(tree, enabled.TARGETS[target], target)[0]
    out: dict[str, set[Version]] = {}
    if target == "lite":
        for pack, e in flows.items():
            for w in playbooks(tree[f"lite/{pack}/{e['active']}.json"]):
                fid, version = w.get("workflow_id"), w.get("version")
                if isinstance(fid, str) and isinstance(version, str) and flag(flags, target, fid):
                    out.setdefault(fid, set()).add((f"lite/{fid}", version, playbook_sha256(w)))
        return out

    todo = [(fid, e["active"]) for fid, e in flows.items()]
    reg = features.registry(tree)
    pin = reg["targets"].get("desktop") if target == "desktop" else None
    if pin:  # `active` is for the floor; the pinned Desktop picks by min_desktop
        has = features.supported(reg, target)
        picks = {fid: deploy.choose(e, {"engine": pin["engine"]}, has=has, desktop=pin["release"]) for fid, e in flows.items()}
        todo += [(fid, v) for fid, v in picks.items() if v]
    done = set()
    while todo:
        fid, version = todo.pop()
        if (fid, version) in done or fid not in flows or not flag(flags, target, fid):
            continue
        done.add((fid, version))
        source, v = flows[fid]["source"], flows[fid]["versions"][version]
        out.setdefault(fid, set()).add((f"{source}/{fid}", version, v["sha256"]))
        if v.get("calls"):  # a sub_flow stage runs its exact pin, which need not be the child's active version
            exact = subflows.run_pinned(source, json.loads(tree[f"{source}/{fid}/{version}.json"]))
            todo += [(child, at) for child, at in v["calls"].items() if child in exact]
    return out


def newest(tree: Tree, target: str, fid: str) -> set[Version]:
    """The newest version of a flow, or a Lite workflow as the newest pack that has it has it."""
    found = sorted((m for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] in enabled.TARGETS[target]
                    and (target == "lite" or m[2] == fid)), key=lambda m: semver(m[3]), reverse=True)
    for m in found:
        if target != "lite":
            return {(f"{m[1]}/{fid}", m[3], sha256(tree[m[0]]))}
        for w in playbooks(tree[m[0]]):
            if w.get("workflow_id") == fid and isinstance(w.get("version"), str):
                return {(f"lite/{fid}", w["version"], playbook_sha256(w))}
    return set()


def is_legacy(data: bytes) -> bool:
    """The old Lawh tracker this record replaced: schema_version 2 with its jobs."""
    lines = data.decode("utf-8", "replace").split("\n")
    return "schema_version: 2" in lines and "jobs:" in lines


def flag(doc: dict, target: str, fid: str) -> bool:
    return doc.get(target, {}).get(fid, True)


BRANCH = re.compile(rf"flow/(brain|lite)-({ID})-({VERSION})")


def adds_own_flag_off(branch: str, base: Tree, head: Tree) -> bool:
    """Whether enabled.json changes only by lines `false` for the new ids a flow/* branch publishes: the Brain flow
    it is named for, or the workflows of the Lite pack it is named for that no pack had before. Rule 2 needs a new
    flow off or reviewed, and a flow/* branch can change neither file otherwise."""
    m = BRANCH.fullmatch(branch)
    if not m:
        return False
    target, fid, version = m.groups()
    path = f"{target}/{fid}/{version}.json"
    if path not in head:
        return False
    own = {fid} if target == "brain" else {w.get("workflow_id") for w in playbooks(head[path])}
    own -= ids(base, target)
    try:
        before, now = enabled.read(base), enabled.read(head)
    except enabled.Invalid:
        return False
    added = {i: v for i, v in now.get(target, {}).items() if i not in before.get(target, {})}
    rest = {**now, target: {i: v for i, v in now.get(target, {}).items() if i not in added}}
    return bool(added) and all(i in own and v is False for i, v in added.items()) and \
        {t: d for t, d in rest.items() if d} == {t: d for t, d in before.items() if d}


def reviewed(entries: list[dict[str, str]]) -> set[Version]:
    """The content each entry says was reviewed. An entry without a sha256 says it of none (tools/flow_pages.py too)."""
    return {(e.get("flow"), e.get("version"), e[HASH]) for e in entries if e.get("reviewed") == "true" and HASH in e}


def review(base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(what fails the check, notes for the owner)."""
    if FILE not in head:
        return [f"{FILE}: is missing"], []
    try:
        entries = parse(head[FILE])
    except Invalid as e:
        return [f"{FILE}: {e}"], []
    out: list[str] = []
    seen: dict[tuple, int] = {}
    for i, e in enumerate(entries):
        wrong = entry_problems(i, e)
        out += wrong
        if wrong:
            continue
        if not hashes(head, e["flow"], e["version"]):
            out.append(f"{FILE}: entry {i + 1}: no flow version here has this flow and version")
        key = (e["flow"], e["version"], e.get(HASH))
        if key in seen and HASH in e:
            out.append(f"{FILE}: entry {i + 1}: the same flow, version and {HASH} as entry {seen[key] + 1}")
        seen.setdefault(key, i)

    # Append-only: the base's entries are the head's first ones, in order and unchanged.
    old = None
    if FILE in base:
        try:
            old = parse(base[FILE])
        except Invalid:
            if not is_legacy(base[FILE]):
                out.append(f"{FILE}: the base's file is neither this schema nor the old tracker, so what was added can't be told")
        for i, e in enumerate(old or []):
            if i >= len(entries) or entries[i] != e:
                out.append(f"{FILE}: entry {i + 1} of the base was changed, removed or moved; entries are only added at the end")
                break

    # What this change adds says exactly what was reviewed, and that is what is here.
    for i, e in list(enumerate(entries))[len(old or []):]:
        if entry_problems(i, e):
            continue
        here = hashes(head, e["flow"], e["version"])
        if HASH not in e:
            out.append(f"{FILE}: entry {i + 1}: a new entry has the {HASH} of the content reviewed")
        elif here and e[HASH] not in here:
            out.append(f"{FILE}: entry {i + 1}: its {HASH} is not that of this flow version's content here")

    done = reviewed(entries)
    try:
        before, now = enabled.read(base), enabled.read(head)
    except enabled.Invalid:
        return out, []  # enabled.problems says what is wrong with it
    notes: list[str] = []
    for target in enabled.TARGETS:
        try:
            ran, runs = active(base, target, before), active(head, target, now)
        except (deploy.Failed, ValueError, KeyError, AttributeError, TypeError):
            out.append(f"{FILE}: what this change makes active for {target} can't be told: the index can't be built")
            continue
        had = ids(base, target)
        for fid in sorted(ids(head, target)):
            if not flag(now, target, fid):
                continue
            opened = fid not in had or not flag(before, target, fid)
            last = newest(head, target, fid)
            need = runs.get(fid, set()) - ran.get(fid, set()) or (last if opened and fid not in runs else set())
            for flow, version, digest in sorted(need - done, key=lambda v: (semver(v[1]), v[2])):
                if not opened:
                    why = f"{target} {fid} now runs {version}"
                elif fid in had or fid in now.get(target, {}):
                    why = f"{enabled.FILE} opens {target} {fid}"
                else:
                    why = f"{target} {fid} is new and on"
                out.append(f"{FILE}: {why}, and there is no entry with reviewed true for {flow} {version} with {HASH} {digest}")
            for flow, version, digest in last - need - runs.get(fid, set()) - done:
                if digest not in hashes(base, flow, version):
                    notes.append(f"{FILE}: {target} {fid} {version} is held back; the change that makes it active fails "
                                 f"without an entry with its {HASH} {digest}")
    return out, notes


def problems(base: Tree, head: Tree) -> list[str]:
    return review(base, head)[0]


def notes(base: Tree, head: Tree) -> list[str]:
    return review(base, head)[1]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or not VALID["flow"].fullmatch(argv[0]):
        print("usage: review_status.py <tier>/<id> <version>", file=sys.stderr)
        return 2
    found = sorted(hashes(work_tree(ROOT), *argv))
    for digest in found:
        print(digest)
    if len(found) != 1:
        print(f"{' '.join(argv)}: " + ("no such flow version here" if not found else
                                       "its content differs between packs: an entry is for one of them"), file=sys.stderr)
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())

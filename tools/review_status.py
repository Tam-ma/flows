"""review/status.yaml: the record of flow reviews. It says only which flow version was reviewed, by which model, and
when; nothing else, no grades, findings, notes or links.

    schema: tamma.flow-reviews.v1
    reviews:
      - flow: brain/research
        version: 1.1.0
        reviewed: true
        reviewer: gpt-6.3-astra
        date: 2026-12-22

`reviews: []` when there are none. `flow` is <tier>/<id>: a Full, shared or Local flow id, or a Lite workflow id
(what enabled.json and a person start), and `version` its version: the file's for Full, shared and Local, the
playbook's own `version` inside a pack for Lite. The check (tools/check.py) holds the file to:

1. The schema, exactly: each entry has those five keys and nothing else; the flow and version are here; the date is
   a real date; one entry per flow and version.
2. The opening rule: a change that turns a Brain or Lite flag in enabled.json from false to on (true, or its line
   removed), or adds a flow id that is not false there, has an entry, reviewed true, for each version that becomes
   active: the newest Full version the pinned tamma can run, or the workflow's version in every Lite pack deploy
   makes active. When all are held, the newest version, which a later pin move activates. A flag that stays on is
   not touched; when its active version changes (a pin move, an engine-features edit) without an entry, the check
   gives a note.
3. Append-only: the base's entries are the first ones of the change, in order and unchanged. The switch from the
   old Lawh tracker (schema_version 2 with jobs) is the one exception; any other base it can't read fails.

A flow/* branch may not change the file (check.py's beyond_a_publish). Messages name the file, an entry by its
place and a field, never a value from it.
"""
from __future__ import annotations

import datetime
import json
import re

import enabled
import features
from layout import FLOW_PATH, ID, VERSION, Tree, semver

FILE = "review/status.yaml"
SCHEMA = "tamma.flow-reviews.v1"
KEYS = ("flow", "version", "reviewed", "reviewer", "date")
TIERS = ("brain", "lite", "shared", "local")
WANT = {
    "flow": "is <tier>/<id>, the tier one of " + ", ".join(TIERS),
    "version": "is major.minor.patch",
    "reviewed": "is true",
    "reviewer": "is a model id: letters, digits and . _ : -, at most 64",
    "date": "is a real date, YYYY-MM-DD",
}
VALID = {
    "flow": re.compile(rf"(?:{'|'.join(TIERS)})/[a-z0-9][a-z0-9._-]{{0,127}}"),
    "version": re.compile(VERSION),
    "reviewed": re.compile(r"true"),
    "reviewer": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}"),
    "date": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
}
ITEM = re.compile(r"  - ([a-z]+): (.*)")
FIELD = re.compile(r"    ([a-z]+): (.*)")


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
    if set(e) != set(KEYS):
        return [f"{at}: has exactly the keys {', '.join(KEYS)}"]
    out = [f"{at}: {k} {WANT[k]}" for k in KEYS if not VALID[k].fullmatch(e[k])]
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


def exists(tree: Tree, flow: str, version: str) -> bool:
    tier, fid = flow.split("/", 1)
    if tier == "lite":
        return (fid, version) in lite_versions(tree)
    return f"{tier}/{fid}/{version}.json" in tree


def ids(tree: Tree, target: str) -> set[str]:
    """Every Brain flow id, or every Lite workflow id in any pack, here."""
    if target == "lite":
        return {w for w, _ in lite_versions(tree) if isinstance(w, str)}
    return {m[2] for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] == "brain"}


def active(tree: Tree, target: str, fid: str) -> set[str]:
    """The versions of a Brain flow or Lite workflow that deploy makes active: the newest Full version the pinned
    tamma can run, or the workflow's version in each active pack that has it. Empty when none can be."""
    if target == "lite":
        return {w["version"] for path in enabled.active_packs(tree).values() for w in playbooks(tree[path])
                if w.get("workflow_id") == fid and isinstance(w.get("version"), str)}
    try:
        reg, needs = features.registry(tree), features.side_needs(tree)
    except ValueError:
        reg, needs = features.EMPTY, {}  # check.py says what is wrong with them
    for v in reversed(versions(tree, fid)):
        try:
            if features.held("brain", "brain", fid, v, json.loads(tree[f"brain/{fid}/{v}.json"]), reg, needs) is None:
                return {v}
        except (ValueError, AttributeError, TypeError):
            continue
    return set()


def versions(tree: Tree, fid: str) -> list[str]:
    return sorted((m[3] for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] == "brain" and m[2] == fid), key=semver)


def to_review(tree: Tree, target: str, fid: str) -> set[str]:
    """What opening a flow puts in front of people: its active versions, or when all are held, the newest, which
    a later pin move activates. For Lite that is the workflow's version in the newest pack that has it."""
    found = active(tree, target, fid)
    if found or target != "lite":
        return found or set(versions(tree, fid)[-1:])
    packs = sorted((m for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] == "lite"), key=lambda m: semver(m[3]))
    for m in reversed(packs):
        for w in playbooks(tree[m[0]]):
            if w.get("workflow_id") == fid and isinstance(w.get("version"), str):
                return {w["version"]}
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


def review(base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(what fails the check, notes for the owner)."""
    if FILE not in head:
        return [f"{FILE}: is missing"], []
    try:
        entries = parse(head[FILE])
    except Invalid as e:
        return [f"{FILE}: {e}"], []
    out: list[str] = []
    seen: dict[tuple[str, str], int] = {}
    for i, e in enumerate(entries):
        wrong = entry_problems(i, e)
        out += wrong
        if wrong:
            continue
        if not exists(head, e["flow"], e["version"]):
            out.append(f"{FILE}: entry {i + 1}: no flow version here has this flow and version")
        key = (e["flow"], e["version"])
        if key in seen:
            out.append(f"{FILE}: entry {i + 1}: the same flow and version as entry {seen[key] + 1}")
        seen.setdefault(key, i)

    # Append-only: the base's entries are the head's first ones, in order and unchanged.
    if FILE in base:
        try:
            old = parse(base[FILE])
        except Invalid:
            old = None
            if not is_legacy(base[FILE]):
                out.append(f"{FILE}: the base's file is neither this schema nor the old tracker, so what was added can't be told")
        for i, e in enumerate(old or []):
            if i >= len(entries) or entries[i] != e:
                out.append(f"{FILE}: entry {i + 1} of the base was changed, removed or moved; entries are only added at the end")
                break

    reviewed = {(e.get("flow"), e.get("version")) for e in entries if e.get("reviewed") == "true"}
    try:
        before, now = enabled.read(base), enabled.read(head)
    except enabled.Invalid:
        return out, []  # enabled.problems says what is wrong with it
    notes: list[str] = []
    for target in ("brain", "lite"):
        had = ids(base, target)
        for fid in sorted(ids(head, target)):
            if not flag(now, target, fid):
                continue
            if fid not in had or not flag(before, target, fid):
                why = f"{enabled.FILE} opens {target} {fid}" if fid in had or fid in now.get(target, {}) else f"{target} {fid} is new and on"
                for v in sorted(to_review(head, target, fid), key=semver):
                    if (f"{target}/{fid}", v) not in reviewed:
                        out.append(f"{FILE}: {why}, and there is no entry with reviewed true for {target}/{fid} {v}")
            else:  # on before and after: a pin move or an engine-features edit may change what runs
                for v in sorted(active(head, target, fid) - active(base, target, fid), key=semver):
                    if (f"{target}/{fid}", v) not in reviewed:
                        notes.append(f"{FILE}: {target} {fid} now runs {v}, and there is no entry with reviewed true for {target}/{fid} {v}")
    return out, notes


def problems(base: Tree, head: Tree) -> list[str]:
    return review(base, head)[0]


def notes(base: Tree, head: Tree) -> list[str]:
    return review(base, head)[1]

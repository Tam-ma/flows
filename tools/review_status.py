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
   removed) has an entry, reviewed true, for the version that becomes active: the newest Full version the pinned
   tamma can run, or the workflow's version in the Lite pack deploy makes active. Flags that stay on are not touched.
3. Append-only: a change adds entries and never changes or removes one the base has. The switch from the old Lawh
   tracker, which is not this schema, is the one exception.

A flow/* branch may not change the file (check.py's beyond_a_publish). Messages name the file, an entry by its
place and a field, never a value from it.
"""
from __future__ import annotations

import datetime
import json
import re

import enabled
import features
from layout import FLOW_PATH, VERSION, Tree, semver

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


def becomes_active(tree: Tree, target: str, fid: str) -> str | None:
    """The version of a Brain flow or Lite workflow that deploy makes active, or None when none can be."""
    if target == "lite":
        for path in enabled.active_packs(tree).values():
            for w in playbooks(tree[path]):
                if w.get("workflow_id") == fid and isinstance(w.get("version"), str):
                    return w["version"]
        return None
    try:
        reg, needs = features.registry(tree), features.side_needs(tree)
    except ValueError:
        reg, needs = features.EMPTY, {}  # check.py says what is wrong with them
    versions = sorted((m[3] for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] == "brain" and m[2] == fid), key=semver)
    for v in reversed(versions):
        try:
            doc = json.loads(tree[f"brain/{fid}/{v}.json"])
        except ValueError:
            continue
        if features.held("brain", "brain", fid, v, doc, reg, needs) is None:
            return v
    return None


def problems(base: Tree, head: Tree) -> list[str]:
    if FILE not in head:
        return [f"{FILE}: is missing"]
    try:
        entries = parse(head[FILE])
    except Invalid as e:
        return [f"{FILE}: {e}"]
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
    try:
        old = parse(base[FILE]) if FILE in base else []
    except Invalid:
        old = []  # the old tracker, or no record yet: nothing to append to
    now = [tuple(sorted(e.items())) for e in entries]
    for i, e in enumerate(old):
        if tuple(sorted(e.items())) not in now:
            out.append(f"{FILE}: entry {i + 1} of the base was changed or removed; entries are only added")
    reviewed = {(e.get("flow"), e.get("version")) for e in entries if e.get("reviewed") == "true"}
    for target, ids in sorted(enabled.transitions(base, head).items()):
        if target not in ("brain", "lite"):
            continue
        for fid, on in sorted(ids.items()):
            version = becomes_active(head, target, fid) if on else None
            if version and (f"{target}/{fid}", version) not in reviewed:
                out.append(f"{FILE}: {enabled.FILE} opens {target} {fid}, and there is no entry with reviewed true for "
                           f"{target}/{fid} {version}")
    return out

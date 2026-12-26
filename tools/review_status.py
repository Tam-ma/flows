"""review/status.yaml: the record of flow reviews. It says only which flow version was reviewed, its exact content, by
which model, and when; nothing else, no grades, findings, notes or links.

  review_status.py <tier>/<id> <version>    print the entry a review of that version adds, but for who

    schema: tamma.flow-reviews.v1
    reviews:
      - flow: brain/research
        version: 1.1.0
        reviewed: true
        reviewer: gpt-6.3-astra
        author: claude-opus-5-6
        date: 2026-12-22
        sha256: 6d5f...
        prompts: researcher/_system@5 researcher/investigate-code@2
      - flow: brain/research
        version: 1.1.0
        withdrawn: true
        date: 2026-12-24
        sha256: 6d5f...

`reviews: []` when there are none. `flow` is <tier>/<id>: a Full, shared or Local flow id, or a Lite workflow id
(what enabled.json and a person start), and `version` its version: the file's for Full, shared and Local, the
playbook's own `version` inside a pack for Lite. `sha256` is of the content reviewed: the version file's bytes for
Full, shared and Local, as in the signed index. For Lite it is of the playbook alone, its object in the pack as JSON
with sorted keys and no spaces (playbook_sha256): a pack is published whole, and with the pack file's hash every
playbook in it would need a new review each time one changed. The pack's shared `orc` is not in it.
`prompts` is each prompt the version's steps name, with its role's _system, at the version the review saw, or `none`.
`reviewer` and `author` are the models that reviewed and wrote the version. That is a record and no proof: the check
refuses an entry where they are the same, and cannot tell who really did either.

The second kind of entry withdraws a version, pulled for a problem. Of the entries for the same content the last one
counts, under whatever version number (standing): a withdrawal ends every review before it, and only a review after it
lets that content run again. The check
(tools/check.py) holds the file to:

1. The schema, exactly: each entry has the keys of one of the two kinds and nothing else; the flow and version are
   here; the date is a real date; no two reviews, or withdrawals, of the same content in a row. Entries from before
   `author`, `sha256` and `prompts` lack them: they stay as history, and count for nothing in rule 2. An entry this
   change adds is whole, its sha256 is that of the content here (a version changed after its review, before it is
   published, needs a new one), and its prompts are those the version names. A prompt that changed since is a note.
2. Nothing runs unreviewed: each version that a change makes active has an entry, reviewed true, with the sha256 of
   its content. Active is what deploy's index says (deploy.build_flows), of the flows that are on in enabled.json, so
   it does not matter what the change is: a flag turned on or removed, a new flow or a new version, a pin, a
   feature or an off flow that held a version back. Every version some Desktop from the floor up would pick counts
   (picks), so a shared or local version counts once it is published, and so does each version an active one starts
   (active). Not counted: a version a product falls back to because it can't load a newer one. An opened or new
   flow whose versions are all held needs its newest one reviewed. What was active on the base with the same
   content asks for nothing. A new version of an open flow that is still held is a note: the change that releases it
   fails without its entry.
   One thing passes without an entry, so that an urgent way back never waits for a review: content that was already
   live. It is the same version again (a flag, pin or feature pointed back), or a new version whose content is an
   earlier one's (unmarked: without the version numbers and tamma:rollbackOf). The check works out what was live by
   itself (already_live, history): that very content ran, by `active` above, at a commit main has been at and a
   deploy published (deploy_record; without a readable record, main's history alone decides). What a file
   says of itself, tamma:rollbackOf too, counts for nothing. A note says "same content as x.y.z".
   Two limits: content that is withdrawn never comes back this way, in no copy either; and a version with no whole
   review entry only when it was live immediately before the one that is live now, or was the last one live.
3. Append-only: the base's entries are the first ones of the change, in order and unchanged. The switch from the
   old Lawh tracker (schema_version 2 with jobs) is the one exception; any other base it can't read fails.

A flow/* branch may not change the file (check.py's beyond_a_publish), so it can publish a version that is off or held,
and not one that would be active at once: that one goes through another branch, with its entry. Messages name the
file, an entry by its place and a field, never a value from it.
"""
from __future__ import annotations

import datetime
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import bump
import deploy
import enabled
import features
import prompts
import subflows
from layout import FLOW_PATH, ID, ROOT, SOURCES, VERSION, Tree, clean_env, git, offered, semver, sha256, work_tree

FILE = "review/status.yaml"
SCHEMA = "tamma.flow-reviews.v1"
HASH = "sha256"
KEYS = ("flow", "version", "reviewed", "reviewer", "author", "date", HASH, "prompts")
WITHDRAWAL = ("flow", "version", "withdrawn", "date", HASH)
OLD = ("flow", "version", "reviewed", "reviewer", "date")  # an entry from before the rest: history only
TIERS = ("brain", "lite", "shared", "local")
PROMPT = r"[a-z_]+/[a-z0-9_-]+@[1-9][0-9]*"
WANT = {
    "flow": "is <tier>/<id>, the tier one of " + ", ".join(TIERS),
    "version": "is major.minor.patch",
    "reviewed": "is true",
    "reviewer": "is a model id: letters, digits and . _ : -, at most 64",
    "author": "is a model id: letters, digits and . _ : -, at most 64",
    "withdrawn": "is true",
    "date": "is a real date, YYYY-MM-DD",
    "prompts": "is <role>/<action>@<version>, one space between two, or none",
    HASH: "is 64 lowercase hex digits",
}
VALID = {
    "flow": re.compile(rf"(?:{'|'.join(TIERS)})/[a-z0-9][a-z0-9._-]{{0,127}}"),
    "version": re.compile(VERSION),
    "reviewed": re.compile(r"true"),
    "reviewer": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}"),
    "author": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}"),
    "withdrawn": re.compile(r"true"),
    "prompts": re.compile(rf"none|{PROMPT}(?: {PROMPT})*"),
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
    if set(e) not in (set(KEYS), set(WITHDRAWAL), set(OLD), {*OLD, HASH}):
        return [f"{at}: has exactly the keys {', '.join(KEYS)}, or to withdraw a version {', '.join(WITHDRAWAL)}"]
    out = [f"{at}: {k} {WANT[k]}" for k in WANT if k in e and not VALID[k].fullmatch(e[k])]
    if not out and "author" in e and e["author"].casefold() == e["reviewer"].casefold():
        out.append(f"{at}: the reviewer is the author; a version is reviewed by another model than the one that wrote it")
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


def prompts_of(tree: Tree, flow: str, version: str, digest: str) -> dict[str, int]:
    """{<role>/<action>: its version here} of each prompt a flow version's steps name, with its role's _system, which
    the engines send too."""
    tier, fid = flow.split("/", 1)
    try:
        if tier == "lite":
            doc = {"workflows": [w for p in tree if (m := FLOW_PATH.fullmatch(p)) and m[1] == "lite" for w in playbooks(tree[p])
                                 if w.get("workflow_id") == fid and playbook_sha256(w) == digest][:1]}
        else:
            doc = json.loads(tree[f"{flow}/{version}.json"])
        refs = [r for r in prompts.stage_prompts(tier, doc) if r]
    except (ValueError, AttributeError, TypeError, KeyError):
        return {}  # check.py says what is wrong with it
    out = {}
    for role, action in sorted({r for ref in refs for r in ((ref[0], prompts.SYSTEM), ref)}):
        try:
            out[f"{role}/{action}"] = prompts.parse(tree[prompts.prompt_file(role, action)])[0]["version"]
        except (KeyError, prompts.Invalid):
            out[f"{role}/{action}"] = 0  # prompts.problems says so
    return out


def prompt_versions(text: str) -> dict[str, int]:
    return {} if text == "none" else {name: int(v) for name, v in (p.split("@") for p in text.split(" "))}


Version = tuple[str, str, str]  # <tier>/<id>, version, sha256 of its content


def picks(target: str, entry: dict, reg: dict, could: bool) -> set[str]:
    """The versions of an index entry that a run starts on: `active`, and what the pinned Desktop picks by min_desktop.
    With `could`, also what any other Desktop from the floor up would pick (deploy.choose):

    - Desktop's own flows: at every release where the choice can change, a later one than the pin too, as publishing a
      version is all it needs to run there. Which engine such a release has is not known, so each one that is and each
      one that some version asks for are tried.
    - Brain: an older Desktop lacks features, so it is given an older version. The cells and Lite's gateway are one
      deployment each, at the pin, so no older engine is tried for them."""
    found, pin = {entry["active"]}, reg["targets"].get("desktop")
    if not pin or target == "lite":
        return found
    own = target == "desktop"
    engines = [pin["engine"]] if own else [reg["targets"].get("brain", {}).get("engine", "0")]
    releases = {pin["release"]}
    if could:
        low = semver(pin["floor"])
        releases |= {pin["floor"], *(r for f in reg["features"].values() if (r := features.since(f, target)))}
        if own:
            releases |= {v["min_desktop"] for v in entry["versions"].values() if "min_desktop" in v}
            needed = {n["engine"].removeprefix(">=") for v in entry["versions"].values() if "engine" in (n := v["requires"])}
            engines += [pin["floor_engine"], *(e for e in sorted(needed) if offered(e) > offered(pin["floor_engine"]))]
        releases = {r for r in releases if semver(r) >= low and (own or semver(r) <= semver(pin["release"]))}
    for r in releases:
        for engine in engines:
            found.add(deploy.choose(entry, {"engine": engine}, has=features.supported(reg, target, r), desktop=r if own else None))
    return found - {None}


def active(tree: Tree, target: str, flags: dict, could: bool = True) -> dict[str, set[Version]]:
    """{flow or Lite workflow id: the versions of it that run} for each one that is on, by the index deploy would build:
    its picks, and what each of those starts. A `sub_flow` stage starts its exact pin, which need not be the child's
    active version; a flow only in requires.flows starts at the newest version up to `active`, in range, of the
    caller's pool (as deploy.switched_off has it). A child that is off is left out: nothing starts it.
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

    reg = features.registry(tree)
    todo = [(fid, v) for fid, e in flows.items() for v in picks(target, e, reg, could)]

    def doc_of(fid: str, version: str) -> dict:
        return json.loads(tree[f"{flows[fid]['source']}/{fid}/{version}.json"])
    done = set()
    while todo:
        fid, version = todo.pop()
        if (fid, version) in done or fid not in flows or not flag(flags, target, fid):
            continue
        done.add((fid, version))
        source, v = flows[fid]["source"], flows[fid]["versions"][version]
        out.setdefault(fid, set()).add((f"{source}/{fid}", version, v["sha256"]))
        doc, pins = doc_of(fid, version), v.get("calls", {})
        exact = subflows.run_pinned(source, doc)
        todo += [(child, at) for child, at in pins.items() if child in exact]
        for c in subflows.calls(source, doc):
            rng = subflows.range_of(source, c)
            if c.workflow_id in exact or c.workflow_id not in flows or not rng or not flag(flags, target, c.workflow_id):
                continue
            child = flows[c.workflow_id]
            up_to = [(at, subflows.pools_of(child["source"], doc_of(c.workflow_id, at))) for at in child["versions"]
                     if semver(at) <= semver(child["active"])]
            for pool in subflows.pools_of(source, doc):
                if at := rng.best([at for at, pools in up_to if pool in pools]):
                    todo.append((c.workflow_id, at))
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


UNBUILDABLE = (deploy.Failed, ValueError, KeyError, AttributeError, TypeError)
Live = tuple[str, str, str]  # the version that was live, the commit of main where it was, what is not known of it


def unmarked(doc: dict) -> str:
    """A version's content without what every version has of its own: `version`, tamma:flowVersion and tamma:rollbackOf.
    bump.content also drops $schema; here it stays."""
    return json.dumps(doc.get("$schema")) + bump.content(doc)


def contents(tree: Tree, flow: str) -> dict[tuple[str, str], str]:
    """{(version, sha256): its unmarked content} of every version here of a flow."""
    tier, fid = flow.split("/", 1)
    out = {}
    for path, m in ((p, FLOW_PATH.fullmatch(p)) for p in tree):
        if not m or m[1] != tier or tier != "lite" and m[2] != fid:
            continue
        try:
            if tier != "lite":
                out[m[3], sha256(tree[path])] = unmarked(bump._load(tree[path]))
                continue
            for w in playbooks(tree[path]):
                if w.get("workflow_id") == fid and isinstance(w.get("version"), str):
                    out[w["version"], playbook_sha256(w)] = unmarked(w)
        except (ValueError, AttributeError, TypeError):
            continue  # check.py says what is wrong with it
    return out


def history(root: Path, rev: str) -> Iterator[tuple[str, Tree]]:
    """(commit, its files that decide what is active), newest first, for each commit `rev`'s branch has been at that
    changed one of them. First parents only: the states inside a merged branch were never main's."""
    paths = [*SOURCES, enabled.FILE, features.REGISTRY, features.NEEDS, subflows.LOCK]
    blobs: dict[str, bytes] = {}
    for commit in git(root, "log", "--first-parent", "--format=%H", rev, "--", *paths).decode().split():
        files = {}
        for line in git(root, "ls-tree", "-rz", commit, "--", *paths).decode("utf-8").split("\0"):
            meta, _, path = line.partition("\t")
            if path:
                files[path] = meta.split()[2]
        want = sorted(set(files.values()) - blobs.keys())
        if want:
            raw = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input="\n".join(want).encode() + b"\n",
                                 env=clean_env(), capture_output=True, check=True).stdout
            at = 0
            for blob in want:
                end = raw.index(b"\n", at)
                size = int(raw[at:end].split()[2])
                blobs[blob] = raw[end + 1:end + 1 + size]
                at = end + size + 2
        yield commit, {p: blobs[b] for p, b in files.items()}


Record = dict[tuple[str, str], "bool | None"]  # (target, commit): published; None: its deploy ran and left no result


def deploy_record(root: Path) -> Record | None:
    """What the Deploy workflow recorded on GitHub: a deployment for each target it deployed (tools/record_deploys.py),
    and GitHub's own for each run (its environment, flows-deploy). A commit with neither never had a deploy, such as
    one a rebase merge put on main. None when it can't be read: no gh, no access, no answer in 30 seconds."""
    try:
        r = subprocess.run(["gh", "api", "--paginate", "repos/{owner}/{repo}/deployments?per_page=100", "--jq",
                            '.[] | [.sha, .environment, (.payload | if type == "object" then .status else "" end) // ""] | @tsv'],
                           cwd=root, env=clean_env(), capture_output=True, timeout=30)
        rows = [line.split("\t") for line in r.stdout.decode("utf-8").splitlines()]
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    if r.returncode or not rows or any(len(row) != 3 for row in rows):
        return None
    out: Record = {(target, sha): None for sha, where, _ in rows if where == "flows-deploy" for target in enabled.TARGETS}
    for sha, where, status in rows:
        target, _, channel = where.partition("-")
        if target in enabled.TARGETS and channel == "production" and status in ("deployed", "unchanged"):
            out[target, sha] = True
        elif target in enabled.TARGETS and status == "failed" and not out.get((target, sha)):
            out[target, sha] = False
    return out


def is_short(root: Path) -> bool:
    """A shallow clone: history() ends early in it."""
    return git(root, "rev-parse", "--is-shallow-repository").strip() == b"true"


def already_live(base: Tree, head: Tree, wanted: Iterable[Version], past: Iterable[tuple[str, Tree]],
                 entries: list[dict[str, str]] = (), record: Callable[[], Record | None] = lambda: None) -> dict[Version, Live]:
    """For each wanted version of `head` whose content already ran and may come back without a review: which version it
    ran as, and where. `past` is main's own states, newest first (history).

    - Content that is withdrawn (`entries`), under whatever version, may not.
    - Content with a whole review entry may, whenever it ran.
    - Any other only from the last two different sets of versions the flow ran: what runs now, or ran last if it is off,
      and what ran immediately before that.

    With the deploy records (`record`, asked only when there is something to look for), a state counts only if a deploy
    published it. One whose deploy left no result counts, and so does every state when the records can't be read: that must
    not stop a way back. The note then says so.

    A state from before enabled.json or the pins is left out: every flow would read as on in it. So is one whose index
    can't be built; what ran there is not known, so nothing older counts as immediately before. What only another
    Desktop than the pinned one could pick (picks) was not live. A copy's children need no rule of their own: each
    version it starts runs too, so it is `wanted` itself unless it ran already."""
    done, pulled = standing(head, entries)
    waiting: dict[Version, set[Version]] = {}
    stands: dict[Version, bool] = {}  # its content has a whole review
    texts: dict[Version, str] = {}
    for v in wanted:
        here = {(v[0], *k): c for k, c in contents(base, v[0]).items()}  # nothing published goes away
        now = {(v[0], *k): c for k, c in contents(head, v[0]).items()}
        text = now.get(v)
        same = {k for k, c in here.items() if c == text}
        if text is not None and same and v not in pulled:
            waiting[v], stands[v] = same, bool(same & done.keys())
            texts.update(here)
    found: dict[Version, Live] = {}
    if not waiting:
        return found
    sets: dict[str, list[set[str]]] = {}  # flow: the different contents it ran, newest first
    unknown: set[str] = set()  # targets with a state that can't be read
    records = record()
    for commit, tree in past:
        ran: dict[str, dict[str, set[Version]] | None] = {}
        for v in list(waiting):
            tier, fid = v[0].split("/", 1)
            target = enabled.target_of((tier,))
            published = None if records is None else records.get((target, commit), False)
            if published is False:
                continue  # never published
            if target not in ran:
                try:
                    known = enabled.FILE in tree and features.REGISTRY in tree
                    ran[target] = active(tree, target, enabled.read(tree), could=False) if known else None
                except (*UNBUILDABLE, enabled.Invalid):
                    ran[target] = None
                if ran[target] is None:
                    unknown.add(target)
            live = (ran[target] or {}).get(fid, set())
            seen = sets.setdefault(v[0], [])
            if live and (now := {texts.get(x, "") for x in live}) != (seen[-1] if seen else None):
                seen.append(now)
            recent = len(seen) <= 2 and target not in unknown
            hit = waiting[v] & live
            if hit and (stands[v] or recent):
                found[v] = max((h[1] for h in hit), key=semver), commit, (
                    "" if published else "the deploy records can't be read" if records is None else "its deploy left no result on record")
            if v in found or not (stands[v] or recent):
                del waiting[v]
        if not waiting:
            break
    return found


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


def standing(tree: Tree, entries: Iterable[dict[str, str]]) -> tuple[dict[Version, dict[str, str]], set[Version]]:
    """(the content a review stands for, with its entry; the content that is withdrawn), read in order. An old entry,
    without every key, says neither. A withdrawal is of the content, so it ends the reviews of every version of the flow
    with it (unmarked), and each of those is withdrawn. A later review of any of them lifts that; it stands for the
    version it names."""
    done: dict[Version, dict[str, str]] = {}
    pulled: set[Version] = set()
    for e in entries:
        if set(e) in (set(KEYS), set(WITHDRAWAL)):
            v = (e["flow"], e["version"], e[HASH])
            same = copies(tree, v)
            if "withdrawn" in e:
                done = {k: d for k, d in done.items() if k not in same}
                pulled |= same
            else:
                done[v] = e
                pulled -= same
    return done, pulled


def copies(tree: Tree, v: Version) -> set[Version]:
    """It, and every version here of its flow with the same content but for the version markers."""
    here = {(v[0], *k): c for k, c in contents(tree, v[0]).items()}
    return {v} | {k for k, c in here.items() if c == here.get(v)}


def before_hashes(entries: list[dict[str, str]]) -> dict[tuple[str, str], str]:
    """{(flow, version): the date} of each review from before entries had a sha256."""
    return {(e.get("flow"), e.get("version")): e.get("date") for e in entries if e.get("reviewed") == "true" and HASH not in e}


def review(base: Tree, head: Tree, past: Iterable[tuple[str, Tree]] = (), short: bool = False,
           record: Callable[[], Record | None] = lambda: None) -> tuple[list[str], list[str]]:
    """(what fails the check, notes for the owner). `past`: main's states until now (history); without it, no version
    counts as one that was already live. `short`: they are not all there (is_short), which a failure then says.
    `record`: which of them a deploy published (deploy_record)."""
    if FILE not in head:
        return [f"{FILE}: is missing"], []
    try:
        entries = parse(head[FILE])
    except Invalid as e:
        return [f"{FILE}: {e}"], []
    out: list[str] = []
    seen: dict[tuple, tuple[int, set]] = {}  # the last entry of each version's content, and its keys
    for i, e in enumerate(entries):
        wrong = entry_problems(i, e)
        out += wrong
        if wrong:
            continue
        if not hashes(head, e["flow"], e["version"]):
            out.append(f"{FILE}: entry {i + 1}: no flow version here has this flow and version")
        key = (e["flow"], e["version"], e.get(HASH))
        if HASH in e and key in seen and seen[key][1] == set(e):
            out.append(f"{FILE}: entry {i + 1}: the same flow, version and {HASH} as entry {seen[key][0] + 1}")
        if set(e) in (set(KEYS), set(WITHDRAWAL)):  # one kind ends the other's, for every copy
            for k in copies(head, key):
                if k in seen and seen[k][1] != set(e):
                    del seen[k]
        seen[key] = i, set(e)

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
        lacks = [k for k in KEYS if k not in e]
        if "withdrawn" not in e and lacks:
            out.append(f"{FILE}: entry {i + 1}: a new entry also has {', '.join(lacks)}")
        elif here and e[HASH] not in here:
            out.append(f"{FILE}: entry {i + 1}: its {HASH} is not that of this flow version's content here")
        elif here and "prompts" in e:
            named, now_at = prompt_versions(e["prompts"]), prompts_of(head, e["flow"], e["version"], e[HASH])
            if named.keys() != now_at.keys() or any(v > now_at[p] for p, v in named.items()):
                out.append(f"{FILE}: entry {i + 1}: its prompts are not those this flow version names, at a version there has been")

    entries = [e for i, e in enumerate(entries) if not entry_problems(i, e)]  # what is wrong with the others is said
    done, pulled = standing(head, entries)
    try:
        before, now = enabled.read(base), enabled.read(head)
    except enabled.Invalid:
        return out, []  # enabled.problems says what is wrong with it
    running: set[Version] = set()
    asks: list[tuple[str, Version, bool]] = []  # why, the version, whether it is still held
    for target in enabled.TARGETS:
        try:
            ran, runs = active(base, target, before), active(head, target, now)
        except UNBUILDABLE:
            out.append(f"{FILE}: what this change makes active for {target} can't be told: the index can't be built")
            continue
        running |= set().union(*runs.values())
        had = ids(base, target)
        for fid in sorted(ids(head, target)):
            if not flag(now, target, fid):
                continue
            opened = fid not in had or not flag(before, target, fid)
            last = newest(head, target, fid)
            need = runs.get(fid, set()) - ran.get(fid, set()) or (last if opened and fid not in runs else set())
            for flow, version, digest in sorted(need - done.keys(), key=lambda v: (semver(v[1]), v[2])):
                if not opened:
                    why = f"{target} {fid} now runs {version}"
                elif fid in had or fid in now.get(target, {}):
                    why = f"{enabled.FILE} opens {target} {fid}"
                else:
                    why = f"{target} {fid} is new and on"
                asks.append((why, (flow, version, digest), False))
            asks += [(f"{target} {fid} {v[1]} is held back", v, True) for v in last - need - runs.get(fid, set()) - done.keys()
                     if v[2] not in hashes(base, *v[:2])]
    lived = already_live(base, head, [v for _, v, _ in asks], past, entries, record)
    notes = [f"{FILE}: {flow} {version} is withdrawn and still runs" for flow, version, digest in sorted(pulled & running)]
    for (flow, version, digest), e in done.items():
        now_at = prompts_of(head, flow, version, digest)
        for name, was in prompt_versions(e["prompts"]).items():
            if now_at.get(name, was) != was:
                notes.append(f"{FILE}: {flow} {version}: prompt {name} was version {was} at the review and is now {now_at[name]}")
    for why, v, held in asks:
        flow, version, digest = v
        if v in lived:
            notes.append(f"{FILE}: {why}: same content as {lived[v][0]}, which was live on main at {lived[v][1][:12]}, so it needs no entry"
                         + (f" ({lived[v][2]}, so this is by main's history alone)" if lived[v][2] else ""))
        elif held:
            notes.append(f"{FILE}: {why}; the change that makes it active fails without an entry with its {HASH} {digest}")
        else:
            out.append(f"{FILE}: {why}, and there is no entry with reviewed true for {flow} {version} with {HASH} {digest}"
                       + (" since it was withdrawn" if v in pulled else
                          "; the same content is here already, but this clone's git history is short, so whether it was live "
                          "can't be told: fetch the full history (git fetch --unshallow)"
                          if short and any(k[2] in hashes(base, *k[:2]) for k in copies(head, v)) else ""))
    return out, notes


def problems(base: Tree, head: Tree, past: Iterable[tuple[str, Tree]] = ()) -> list[str]:
    return review(base, head, past)[0]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or not VALID["flow"].fullmatch(argv[0]):
        print("usage: review_status.py <tier>/<id> <version>", file=sys.stderr)
        return 2
    tree = work_tree(ROOT)
    found = sorted(hashes(tree, *argv))
    for digest in found:
        saw = " ".join(f"{p}@{v}" for p, v in prompts_of(tree, *argv, digest).items()) or "none"
        print(f"  - flow: {argv[0]}\n    version: {argv[1]}\n    reviewed: true\n    reviewer: <the model that reviewed it>\n"
              f"    author: <the model that wrote it>\n    date: {datetime.date.today()}\n    {HASH}: {digest}\n    prompts: {saw}")
    if len(found) != 1:
        print(f"{' '.join(argv)}: " + ("no such flow version here" if not found else
                                       "its content differs between packs: an entry is for one of them"), file=sys.stderr)
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())

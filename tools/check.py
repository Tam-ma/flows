#!/usr/bin/env python3
"""The one check for a change to this repository. CI and the flow editor both run it.

  check.py [--base REV] [--tooling TIER=DIR]... [--json]
  check.py --structure-only [--base REV] [--branch NAME] [--desktop DIR] [--json]
  check.py --record --tooling brain=DIR

CI runs the product checks in the jobs that --jobs lists, one a tier, each with --only. Brain's
are parts side by side (--part: its tests, and shards of its versions, SHARDS), from runners one job
built first (--build-runners). A tier's checks run only when something they read changed
(changed_tiers); of the Brain versions, only those whose runs could differ (brain_versions). Once a
week CI runs everything with --all.

1. Structure: paths, identity, and that nothing published (= on the base, by
   default origin/main) changed or went away; each new Brain version has the
   bump tamma's version rule asks (tools/bump.py).
2. For each tier with a change, that product's own checks, at its released
   commit (flows.json) and at its main. --tooling names a local clone of the
   product, fetched; it is cloned to a temp folder, never modified. Brain's
   versions that need a newer engine than the released pin's are checked at
   Brain's next (flows.json) instead, when main does not contain it (next_newer).
3. Approvals (tools/approvals.py), when --desktop names a tamma-desktop clone (or
   --tooling names one for shared or local): every new flow version's approvals
   are for what its steps do. CI always runs it. The newest published version of
   each flow that breaks the rules is listed, and fails nothing.
4. enabled.json (tools/enabled.py): each flag is true or false, under brain,
   lite or desktop, for an id a person starts there (a Lite workflow id of the
   newest or the active pack). A flow/* branch can't change it, but for a
   false line for the new id it publishes. A change to it
   runs every product check.
5. The detail standard (tools/standard.py), with the approvals: understand before
   acting, verify after, a failure route, a stated result, and promises kept. The
   same: a new version fails, a published one is listed.
6. Step outputs (tools/step_outputs.py): each step of a new Brain or Lite version that reads an
   earlier step's output a real Desktop would not pass it is a note, and so is a new Brain version
   with no reading in review/step-reads.json; the newest published versions are counted. Brain's
   dry runs note the same for the order their steps really ran in. Notes fail nothing until Desktop
   forwards reads_stages: then step_outputs.READS_STAGES is set, and a new version's findings fail.
6. Shared sub-flows (tools/subflows.py): every call is pinned to a version
   here that fits, with the inputs its sub-flow declares; subflows/lock.json
   pins each caller exactly; a new Lite pack is assembled. Steps that copy a
   shared sub-flow instead of calling it are listed as warnings, and so is a
   new Brain version with more than 15 steps on one map (large_maps).
7. Routes (tools/routes.py): a new Brain version that uses Full's routing fields (engine 5) has to pass
   tamma's routing rules, and declare the engine they need. At the product check, tamma's catalog has
   to put those fields at the engine routes.py expects. An ask a new version for engine 22 or later
   marks for the Orchestrator needs a choice it can pick (routes.idle_marks).
8. Prompts (tools/prompts.py): names, front matter, variables, size, no secret or machine path, a
   _system.md for every role; every prompt a flow version's stage names exists, with its role's
   _system, and both method parts pass; one that a published version names cannot be removed or renamed. A change to
   prompts alone runs no product check: those read flow files and pins, never a prompt.
9. Calls (tools/call_engines.py): a new Brain version declares at least the engine of every call its steps make, by a
   copy of tamma's table; the product check compares the copy with tamma's catalogs.
10. Reply fields (tools/reply_fields.py): tamma's vendored list of what its server reads from each reply matches
   its pin, and each prompt it covers matches it (contracts/tamma/).
11. Client rules (tools/client_rules.py): on a gate that names a human_approval_action only a yes routes next, and a
   step's output fields are ones Desktop takes (names, caps, 64 KiB together). Every Brain version, published ones too. A new
    version's reviewer step also declares a review or a report (Desktop 0.1.75 reads which).
12. Time limits (person_timeout_problems): a new Brain version writes none on a person's question, neither in
   its spec nor in an activity. A limit on a machine's step stays allowed.

--record rewrites the expected results of the Brain flows (expected/brain/) from
runs at tamma's main, and at Brain's next for the versions checked there. Review
that difference like code.

--json prints a report on stdout. Its only_results_differ is true when nothing is
wrong except that expected results are missing or different: commit the new ones
if they are right, and the check passes. With --json, everything else goes to stderr. Exit 0 only
when every check that applies ran and passed. Python 3.10+, git, and the
product's toolchain (.NET 8 for brain, Rust for lite, shared and local). No Docker.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import action_keys  # noqa: E402
import approvals  # noqa: E402
import brain_tools  # noqa: E402
import bump  # noqa: E402
import call_engines  # noqa: E402
import client_rules  # noqa: E402
import step_outputs  # noqa: E402
import brain_scenarios  # noqa: E402
import cases  # noqa: E402
import standard  # noqa: E402
import deploy  # noqa: E402
import features  # noqa: E402
import steps  # noqa: E402
import procedure_steps  # noqa: E402
import known_findings  # noqa: E402
import stage_fields  # noqa: E402
import enabled  # noqa: E402
import subflows  # noqa: E402
import prompts  # noqa: E402
import reply_fields  # noqa: E402
import review_status  # noqa: E402
import routes  # noqa: E402
from layout import (  # noqa: E402
    FLOW_PATH, ID, ROOT, SOURCES, VERSION, Tree, clean_env, commit_tree, git, check_layout, identity, load_layout, meets, minimum, requires, semver, sha256, work_tree,
)


def wired(layout: dict) -> tuple[str, ...]:
    return tuple(s for s in SOURCES if layout["sources"][s]["tooling"])


# --- structure -------------------------------------------------------------

def no_duplicates(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError("duplicate key")
    return d


def parts(path: str):
    """(tier, id, (major, minor, patch)), or None for a path that is not a flow version."""
    m = FLOW_PATH.fullmatch(path)
    return m and (m[1], m[2], semver(m[3]))


def in_tier(path: str) -> bool:
    return path.split("/")[0] in SOURCES


# A Brain flow's title in the Full catalog is its definition's `name` (the cell's catalog takes the row's Name). The
# gateway leaves out of the catalog an entry whose title is blank, over 256 characters or holds a control character
# (Unicode Cc: line breaks and tabs too), so such a flow is refused here, before it is published.
MAX_TITLE = 256


def full_title_ok(title) -> bool:
    return (isinstance(title, str) and title.strip() != "" and len(title) <= MAX_TITLE
            and not any(unicodedata.category(c) == "Cc" for c in title))


def problems(base: Tree, head: Tree, tiers=("brain", "lite")) -> list[str]:
    out = []
    for path in sorted(p for p in base if parts(p)):
        if path not in head:
            out.append(f"{path} was published and must not be removed")
        elif head[path] != base[path]:
            out.append(f"{path} was published and must not change; add a new version")
    newest: dict = {}
    for tier, flow, version in filter(None, map(parts, base)):
        newest[tier, flow] = max(version, newest.get((tier, flow), version))
    shared = {p[1] for p in map(parts, head) if p and p[0] == "shared"}
    for path in sorted(p for p in head if in_tier(p) and p not in base):
        p = parts(path)
        if not p:
            out.append(f"{path}: only <id>/<major.minor.patch>.json files belong in a tier folder")
            continue
        tier, flow, version = p
        if tier not in tiers:
            out.append(f"{path}: {tier} has no product checks in flows.json yet, so it takes no flows")
            continue
        if re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", flow.split(".")[0]):
            out.append(f"{path}: Windows cannot store a folder named {flow}")
        if tier in ("shared", "local") and "." not in flow:
            out.append(f"{path}: Desktop only loads a flow whose id has a dot, like project.repos.discover")
        if tier != "shared" and flow in shared:
            out.append(f"{path}: {flow} is also a shared flow; a shared id is used nowhere else")
        if (tier, flow) in newest and version <= newest[tier, flow]:
            out.append(f"{path} is not newer than the published {'.'.join(map(str, newest[tier, flow]))}")
        if b"\r" in head[path]:
            out.append(f"{path}: line endings must be LF")
        try:
            doc = json.loads(head[path].decode("utf-8"), object_pairs_hook=no_duplicates)
        except ValueError as e:
            out.append(f"{path}: not valid JSON ({e})")
            continue
        if not isinstance(doc, dict):
            out.append(f"{path}: not a JSON object")
            continue
        says = identity(tier, doc)
        want = (flow, ".".join(map(str, version)))
        # The messages name no value from the file: a log is no place for a definition's content.
        if says != want:
            out.append(f"{path}: the id or version inside does not match the path")
        if tier == "brain" and not full_title_ok(doc.get("name")):
            out.append(f"{path}: name, its Full catalog title, is 1 to {MAX_TITLE} characters with no line break or other "
                       "control character")
        try:
            for need in requires(tier, doc).values():
                minimum(need)
        except (ValueError, TypeError, AttributeError):
            out.append(f"{path}: bad requires: each one is \">=N\"")
    return (out + features.problems(base, head, parts) + prompts.problems(base, head)
            + reply_fields.problems(head) + bump.problems(base, head) + action_keys.problems(base, head)
            + steps.problems(head) + brain_tools.problems(base, head) + stage_fields.problems(base, head)
            + procedure_steps.problems(base, head) + cases.problems(head) + client_rules.problems(head)
            + client_rules.undeclared(base, head))


def playbooks_before(base: Tree, path: str) -> tuple[str, dict[str, dict]]:
    """(the version, {workflow_id: playbook}) of the newest published version of the Lite pack `path` is a new version
    of; ("", {}) without one. A pack is one file, so a change to one playbook republishes every other: what an
    unchanged playbook breaks isn't new, and stays a note as it was."""
    mine = parts(path)
    older = [q for q in base if parts(q) and parts(q)[:2] == mine[:2]] if mine[0] == "lite" else []
    if not older:
        return "", {}
    last = max(older, key=lambda q: parts(q)[2])
    try:
        return FLOW_PATH.fullmatch(last)[3], {w["workflow_id"]: w for w in json.loads(base[last])["workflows"]}
    except (ValueError, AttributeError, TypeError, KeyError):
        return "", {}


def unchanged_playbooks(doc: dict, old: dict[str, dict]) -> list[dict]:
    return [w for w in doc.get("workflows") or [] if isinstance(w, dict) and w == old.get(str(w.get("workflow_id")))]


def without(doc: dict, playbooks: list[dict]) -> dict:
    """The pack with `playbooks` empty in their places, so that a finding names every other one as before."""
    return {**doc, "workflows": [{} if w in playbooks else w for w in doc.get("workflows") or []]}


def approval_problems(base: Tree, head: Tree, matrix: approvals.Matrix) -> tuple[list[str], list[str]]:
    """(failures of new versions, notes): the notes are warnings of new versions, and what the newest published
    version of each flow that has no new one breaks. Of the latter, each route-walker finding must be listed in
    known-findings.json, and each entry there must still be one (tools/known_findings.py)."""
    out, notes, newest = [], [], {}
    try:
        known = known_findings.read(head)
    except known_findings.Invalid as e:
        known = set()
        out.append(str(e))
    seen: set = set()  # the walker findings of the published versions checked
    checked: set = set()  # the published versions checked

    def registry(tree):
        try:
            return features.registry(tree)
        except ValueError:
            return features.EMPTY  # the structure check says so
    reg = registry(head)
    # A feature of CALL_FEATURES released in this change: a published version that declares it now runs its calls,
    # so what it breaks fails here, as for a new version.
    released = {f for f in features.CALL_FEATURES.values()
                if f in features.supported(reg, "brain") and f not in features.supported(registry(base), "brain")}
    for path in head:
        p = parts(path)
        if p and ((p[0], p[1]) not in newest or p[2] > parts(newest[p[0], p[1]])[2]):
            newest[p[0], p[1]] = path
    for path in sorted(p for p in head if parts(p) and (p not in base or p in newest.values())):
        if path in base and any(q not in base for q in head if parts(q) and parts(q)[:2] == parts(path)[:2]):
            continue  # a new version of it is checked instead
        try:
            doc = json.loads(head[path])
            facts = procedure_steps.of(head, *FLOW_PATH.fullmatch(path).group(2, 3))
            held = features.held_calls(doc, reg) if parts(path)[0] == "brain" else {}
            fail, warn = approvals.findings(parts(path)[0], doc, matrix, facts, held)
            subs = standard.sub_flow_changes(head, path, matrix) if parts(path)[0] == "brain" else None
            more, also = standard.findings(parts(path)[0], doc, matrix, facts, subs)
            fail, warn = fail + more, warn + also
        except ValueError:
            continue  # not JSON: problems() says so
        except (AttributeError, TypeError, KeyError):
            fail, warn = ["its shape is not one this check can read"], []
        if path in base:
            checked.add(path)
            # A version that declares a feature released in this change now runs its calls: what it breaks fails,
            # listed or not, as for a new version.
            now_runs = bool(released & set(features.declared("brain", "", "", doc, {})))
            for f in fail:
                k = known_findings.key(path, f)
                if k:
                    seen.add(k)
                if now_runs:
                    out.append(f"{path} (published): {f}")
                elif k and k not in known:
                    out.append(f"{path} (published): {f}: list it in {known_findings.FILE}, or fix it in a new version")
                else:
                    notes.append(f"{path} (published{', known' if k else ''}): {f}")
            notes += [f"{path} (published): warning: {w}" for w in warn]
        else:
            last, old = playbooks_before(base, path)
            new = fail
            if same := unchanged_playbooks(doc, old):
                rest = without(doc, same)
                new = approvals.findings("lite", rest, matrix, facts, {})[0] + standard.findings("lite", rest, matrix, facts, None)[0]
            out += [f"{path}: {f}" for f in new]
            notes += [f"{path} (as in {last}): {f}" for f in fail if f not in new]
            notes += [f"{path}: warning: {w}" for w in warn]
    for path, stage, rule in sorted(known - seen):
        if path not in base:
            out.append(f"{known_findings.FILE}: {path} is not published: a new version or flow is never listed")
        elif path not in checked:
            out.append(f"{known_findings.FILE}: {path} is no longer the version checked (a new one is): take out its entries")
        else:
            out.append(f"{known_findings.FILE}: {path} has no {rule} finding at {stage} any more: take it out")
    return out, notes


SKIPPED = ("skipped: the approval and route-walker rules (tools/approvals.py, tools/standard.py, "
           f"{known_findings.FILE}) need Desktop's action matrix: give --desktop a tamma-desktop clone")


def desktop_rules(base: Tree, head: Tree, desktop: str) -> tuple[list[str], list[str]]:
    """approval_problems with the matrix of the tamma-desktop clone `desktop`; without one, a note that says they
    did not run, so a run without it never reads as if they passed."""
    if not desktop:
        return [], [SKIPPED]
    return approval_problems(base, head, approvals.load_matrix(Path(desktop)))


def carried_reads(doc: dict, old: dict[str, dict], readings: dict) -> set[str]:
    """What step_outputs finds in the playbooks `old` and still in `doc`, at a step that did not change."""
    out = set()
    for w in doc["workflows"]:
        was = old.get(w["workflow_id"])
        if was:
            steps = {s["stage_id"]: s for s in was["stages"]}
            same = {s["stage_id"] for s in w["stages"] if s == steps.get(s["stage_id"])}
            out |= {f for f in step_outputs.findings("lite", {"workflows": [was]}, readings)
                    if any(f.startswith(f"{w['workflow_id']}: step {sid} (") for sid in same)}
    return out


def step_output_problems(base: Tree, head: Tree, readings: dict) -> tuple[list[str], list[str]]:
    """(failures, notes): each step of a new Brain or Lite version that reads an earlier output a real Desktop would
    not pass it, and how many of the newest published versions have one. They are notes until Desktop forwards
    `reads_stages` (step_outputs.fails_new_versions()); then a new version's are failures."""
    failed, notes, newest, published = [], [], {}, {"brain": 0, "lite": 0}
    for path in head:
        p = parts(path)
        if p and p[0] in published and ((p[0], p[1]) not in newest or p[2] > parts(newest[p[0], p[1]])[2]):
            newest[p[0], p[1]] = path
    for path in sorted(p for p in head if parts(p) and parts(p)[0] in published and (p not in base or p in newest.values())):
        tier, flow, version = FLOW_PATH.fullmatch(path).groups()
        try:
            found = step_outputs.findings(tier, json.loads(head[path]), readings, f"{flow}/{version}")
        except ValueError:
            continue  # not JSON: problems() says so
        except (AttributeError, TypeError, KeyError):
            found = []
        if path in base:
            published[tier] += len({f.split(": ")[0] for f in found} if tier == "lite" else found[:1])
            continue
        if tier == "brain" and f"brain/{flow}/{version}" not in readings:
            notes.append(f"{path}: no reading in review/step-reads.json; its steps are judged by their briefs' wording")
        last, had = "", set()
        if tier == "lite" and found:
            last, old = playbooks_before(base, path)
            had = carried_reads(json.loads(head[path]), old, readings)
        (failed if step_outputs.fails_new_versions() else notes).extend(f"{path}: {f}" for f in found if f not in had)
        notes += [f"{path} (as in {last}): {f}" for f in found if f in had]
    if any(published.values()):
        notes.append(f"{published['brain']} newest published Brain versions and {published['lite']} Lite playbooks have a step "
                     "that reads an earlier step's output a real Desktop does not pass it")
    return failed, notes


def route_problems(base: Tree, head: Tree) -> list[str]:
    """What tamma's routing checker refuses in each new Brain version that uses routes."""
    out = []
    for path in sorted(p for p in head if p not in base and parts(p) and parts(p)[0] == "brain"):
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # problems() says so
        if isinstance(doc, dict):
            out += [f"{path}: {f}" for f in routes.findings(doc)]
    return out


def large_maps(base: Tree, head: Tree) -> list[str]:
    """Each new Brain version with more steps on one map than a reader can follow. A guide, never a failure:
    a straight flow is not cut in two for the number."""
    out = []
    for path in sorted(p for p in head if p not in base and parts(p) and parts(p)[0] == "brain"):
        try:
            steps = _steps(json.loads(head[path]))
        except (ValueError, TypeError, AttributeError, RecursionError):
            continue  # not a definition: problems() says so
        if steps > LARGE_MAP:
            out.append(f"{path}: {steps} steps on one map. Consider splitting it into sub-flows by purpose; "
                       "a simple straight flow can stay whole")
    return out


def _steps(doc: dict) -> int:
    """The steps of the largest map in a definition: the stages of a catalogue spec, or a flowchart's activities
    without its start and end. What a sub-flow holds is on its own map."""
    maps = [spec["stages"] for spec in features.catalog_specs(doc) if isinstance(spec.get("stages"), list)]
    for o in features._walk(doc.get("root")):
        if o.get("type") == "Elsa.Flowchart" and isinstance(o.get("activities"), list):
            maps.append([a for a in o["activities"] if not (isinstance(a, dict) and a.get("type") in MAP_ENDS)])
    return max(map(len, maps), default=0)


WAIT_LIMITS = {"timeoutSeconds", "waitTimeoutSeconds", "defaultHumanWaitTimeoutSeconds"}


def person_timeout_problems(base: Tree, head: Tree) -> list[str]:
    """Each time limit that a new Brain version writes on a person's question. A Full run waits for its person."""
    out = []
    for path in sorted(p for p in head if p not in base and parts(p) and parts(p)[0] == "brain"):
        try:
            doc = json.loads(head[path])
        except ValueError:
            continue  # problems() says so
        out += [f"{path}: {where} has a time limit ({limit}). A person's question waits until it is answered: "
                'write "timeout": "none" in the spec, -1 in an activity' for where, limit in _person_timeouts(doc)]
    return out


def _limits(given) -> bool:
    try:
        return given is not None and float(given) >= 0
    except (TypeError, ValueError):
        return True  # a script: what it gives can't be told here


def _person_timeouts(doc) -> list[tuple[str, object]]:
    found, variables, waits = [], {}, []

    def spec(stages) -> None:
        for n, stage in enumerate(stages if isinstance(stages, list) else (), 1):
            if not isinstance(stage, dict):
                continue
            if stage.get("timeout", "none") != "none":
                found.append((f"stage {n}: timeout", stage["timeout"]))
            asks = stage.get("kind") == "gate" or stage.get("human_approval_action") or stage.get("human_approval_question")
            if asks and stage.get("timeout_seconds") is not None:
                found.append((f"stage {n}: timeout_seconds", stage["timeout_seconds"]))
            for held in ("routes", "choices"):
                ways = stage.get(held)
                for key, way in ways.items() if isinstance(ways, dict) else ():
                    for route in routes._within(way):
                        ask = route.get("ask")
                        if isinstance(ask, dict) and ask.get("timeout", "none") != "none":
                            found.append((f"stage {n}: {held}.{key}: an ask's timeout", ask["timeout"]))

    def walk(node) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for v in node.get("variables") if isinstance(node.get("variables"), list) else ():
                if isinstance(v, dict) and isinstance(v.get("id"), str):
                    variables[v["id"]] = v.get("value")
            waits.extend((f"{node.get('id')}: {key}", node[key]) for key in sorted(WAIT_LIMITS & node.keys()))
            for key, value in node.items():
                if key == "tamma:catalogSpec":
                    spec(value.get("stages") if isinstance(value, dict) else None)
                else:
                    walk(value)

    walk(doc)
    for where, value in waits:
        given = value.get("expression") if isinstance(value, dict) else value
        if isinstance(given, dict):
            given, kind = given.get("value"), given.get("type")
            if kind == "Variable" and isinstance(given, dict):  # its value here, and the one it is declared with
                limits = [given.get("value"), variables.get(given.get("id"))]
            else:
                limits = [given]
        else:
            limits = [given]
        found += [(where, limit) for limit in limits if _limits(limit)][:1]
    return found


def activation_problems(base: Tree, head: Tree, messages: str) -> list[str]:
    """A change to enabled.json that lets in a version of another flow names it, on a line of one of its commit
    messages: `Activates: brain/<flow>@<version>`. So nobody releases that version by switching on a flow it starts."""
    try:
        let_in = deploy.let_in_by_switches(base, head, load_layout()["targets"]["brain"]["sources"])
    except (deploy.Failed, enabled.Invalid) as e:
        return [f"{enabled.FILE}: what else this change activates can't be told: {e}"]
    named = {line.strip() for line in messages.splitlines()}
    return [f"{enabled.FILE}: this change also activates brain {flow} {version} (now, or at the Desktop release that "
            f"has its features). If that is meant, a commit message of the change has the line: Activates: brain/{flow}@{version}"
            for flow, version in let_in if f"Activates: brain/{flow}@{version}" not in named]


def beyond_a_publish(branch: str, base: Tree, head: Tree, modes: dict[str, str]) -> list[str]:
    """What a flow/* branch changes besides flow versions and their expected results. The flow editor merges
    those on its own, so everything else has to go through another branch and its review."""
    if not branch.startswith("flow/"):
        return []
    results = re.compile(rf"expected/brain/(pools|{ID}/(cases/)?{VERSION})\.json")
    changed = {p for p in base.keys() | head.keys() if base.get(p) != head.get(p)} | modes.keys()
    # The one other file: enabled.json, to add its own new flow ids as false (tools/review_status.py, rule 2).
    own_off = enabled.FILE in changed and review_status.adds_own_flag_off(branch, base, head)
    # And the bookkeeping the checks ask for in the same change: known-findings.json may lose the entries of versions
    # its new ones replace, and procedure-steps.json may gain entries for its own new versions, nothing else.
    # Both files are kept by Brain flow, so only a Brain version gives a say over them.
    added = {m.group(2, 3) for p in head.keys() - base.keys() if (m := FLOW_PATH.fullmatch(p)) and m.group(1) == "brain"}
    own_books = {known_findings.FILE: lambda: _only_drops_replaced(base, head, {f for f, _ in added}),
                 procedure_steps.FILE: lambda: _only_adds_own(base, head, added)}
    publish = (FLOW_PATH.fullmatch, results.fullmatch, subflows.SOURCE.fullmatch, subflows.LOCK.__eq__, features.NEEDS.__eq__)
    return [f"{p}: a flow/* branch changes only flow versions, their sub-flow sources and pins, their expected results "
            f"and own cases, and {features.NEEDS}, as plain files"
            for p in sorted(changed)
            if not (any(f(p) for f in publish) or (p == enabled.FILE and own_off) or (p in own_books and own_books[p]()))
            or modes.get(p, "100644") not in ("100644", "000000")]


def _books(tree: Tree, path: str) -> dict | None:
    """The `flows` of a bookkeeping file ({flow: {version: entry}}), or None when it is missing or not that shape."""
    try:
        doc = json.loads(tree[path])
    except (KeyError, ValueError, TypeError):
        return None
    flows = doc.get("flows") if isinstance(doc, dict) else None
    if not isinstance(flows, dict) or set(doc) != {"schema", "flows"} or not all(isinstance(v, dict) for v in flows.values()):
        return None
    return flows


def _only_drops_replaced(base: Tree, head: Tree, ids: set[str]) -> bool:
    """known-findings.json only loses whole version entries, each of a flow the branch adds a version of."""
    was, now = _books(base, known_findings.FILE), _books(head, known_findings.FILE)
    if was is None or now is None or json.loads(base[known_findings.FILE])["schema"] != json.loads(head[known_findings.FILE])["schema"]:
        return False
    if not now.keys() <= was.keys():
        return False
    for flow, versions in was.items():
        kept = now.get(flow, {})
        if any(v not in versions or versions[v] != e for v, e in kept.items()):
            return False
        if kept.keys() != versions.keys() and flow not in ids:
            return False
    return True


def _only_adds_own(base: Tree, head: Tree, added: set[tuple[str, str]]) -> bool:
    """procedure-steps.json only gains entries, each for a version the branch adds, and keeps no empty flow key."""
    was, now = _books(base, procedure_steps.FILE), _books(head, procedure_steps.FILE)
    if was is None or now is None or json.loads(base[procedure_steps.FILE])["schema"] != json.loads(head[procedure_steps.FILE])["schema"]:
        return False
    for flow in was.keys() | now.keys():
        old, new = was.get(flow, {}), now.get(flow, {})
        if flow in now and not new:
            return False
        for v in old.keys() | new.keys():
            if old.get(v) != new.get(v) and (v in old or (flow, v) not in added):
                return False
    return True


def changed_modes(root: Path, base: str) -> dict[str, str]:
    """The git mode now (000000: gone) of each tracked path that differs from `base`, links and submodules too."""
    raw = git(root, "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", base, "--").decode("utf-8").split("\0")
    return {path: meta.split()[1] for meta, path in zip(raw[::2], raw[1::2])}


# Desktop reads shared/ and local/ from one store, so one run of its check covers both.
DESKTOP = ("shared", "local")


# What the product checks are made of: the pins, the flags, and the code that runs them. A change to one runs them
# all. Other tooling, the tests, docs and review pages run no product check. tests/test_check.py keeps this list whole.
CHECKER = ("flows.json", features.REGISTRY, ".github/workflows/check.yml", "tools/check.py", "tools/brain_scenarios.py", "tools/cases.py",
           "tools/step_outputs.py", "tools/features.py", "tools/routes.py", "tools/enabled.py", enabled.FILE, "tools/layout.py",
           "tools/approvals.py", "tools/standard.py", "procedures.json", "tools/subflows.py", "tools/deploy.py", "tools/sign.mjs", "examples/keys.json",
           "review/step-reads.json", features.REQUIRED, "tools/review_status.py", "tools/prompts.py", "tools/reply_fields.py",
           "tools/bump.py", "tools/action_keys.py", action_keys.FILE, action_keys.COPY, "tools/steps.py",
           "tools/brain_tools.py", brain_tools.FILE, brain_tools.COPY, "tools/stage_fields.py", stage_fields.FILE, "tools/live_list.py",
           "tools/call_engines.py", call_engines.FILE, "tools/client_rules.py",
           "tools/procedure_steps.py", procedure_steps.FILE, "tools/walk.py",
           "tools/known_findings.py", known_findings.FILE)


def changed(base: Tree, head: Tree) -> set[str]:
    return {p for p in base.keys() | head.keys() if base.get(p) != head.get(p)}


def runs_everything(paths: set[str]) -> bool:
    return any(p in CHECKER or p.startswith("examples/flows/") for p in paths)


def changed_tiers(base: Tree, head: Tree, tiers=("brain", "lite")) -> list[str]:
    paths = changed(base, head)
    if runs_everything(paths):
        found = list(tiers)
    else:
        found = [t for t in tiers if any(p.startswith((t + "/", f"expected/{t}/")) for p in paths)]
        # A changed prompt that lists `required` runs Brain's check: its tests part asks whether that tamma reads the
        # key (prompts.reader_problems), as one older than #827 drops the whole prompt.
        if "brain" in tiers and "brain" not in found and any(prompts.PROMPT_PATH.fullmatch(p) and lists_required(head.get(p)) for p in paths):
            found.append("brain")
    return [t for t in found if not (t == "local" and "shared" in found)]


def lists_required(data: bytes | None) -> bool:
    """The file is a prompt whose front matter lists `required`."""
    try:
        return data is not None and data.startswith(b"---\n") and "required" in prompts.parse(data)[0]
    except prompts.Invalid:
        return False


def brain_versions(base: Tree, head: Tree) -> set[str] | None:
    """The Brain versions a change can make run differently, as id@version, or None for every one: the versions that
    changed, those whose expected results changed (all of a flow's for its cases.json, one for its own
    cases/<version>.json), and every version that starts one of their flows, and so on up."""
    paths = changed(base, head)
    if runs_everything(paths):
        return None
    versions: dict[str, set[str]] = {}
    for path in head:
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] == "brain":
            versions.setdefault(m[2], set()).add(m[3])
    chosen = set()
    for path in paths:
        m = FLOW_PATH.fullmatch(path)
        e = re.fullmatch(r"expected/brain/([^/]+)/([^/]+)\.json", path)
        own = re.fullmatch(r"expected/brain/([^/]+)/cases/([^/]+)\.json", path)
        if m and m[1] == "brain" and path in head:
            chosen.add((m[2], m[3]))
        elif own and own[2] in versions.get(own[1], ()):  # a version's own cases
            chosen.add((own[1], own[2]))
        elif own:  # of no version: the flow's run, so that the check says so
            chosen |= {(own[1], v) for v in versions.get(own[1], ())}
        elif e and e[2] == "cases":
            chosen |= {(e[1], v) for v in versions.get(e[1], ())}
        elif e and e[2] in versions.get(e[1], ()):
            chosen.add((e[1], e[2]))
    calls = {(flow, v): set((json.loads(head[f"brain/{flow}/{v}.json"]).get("requires") or {}).get("flows") or {})
             for flow, vs in versions.items() for v in vs}
    while True:
        flows = {flow for flow, _ in chosen}
        more = {fv for fv, callees in calls.items() if callees & flows} - chosen
        if not more:
            return {f"{flow}@{v}" for flow, v in chosen}
        chosen |= more


# --- product checks -----------------------------------------------------------

def run(cmd: list[str], cwd: Path, **env: str) -> None:
    print("+", " ".join(cmd), file=sys.stderr, flush=True)
    exe = shutil.which(cmd[0])
    if not exe:
        raise SystemExit(f"{cmd[0]} is not installed")
    subprocess.run([exe, *cmd[1:]], cwd=cwd, env=clean_env(**env), stdout=sys.stderr, check=True)


def place(tree: Tree, tier: str, target: Path) -> None:
    for path, data in tree.items():
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] == tier:
            f = target / m[2] / f"{m[3]}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)


class ResultsDiffer(subprocess.CalledProcessError):
    """Nothing is wrong except that expected results are missing or different."""


# tamma pins its .NET SDK in this folder's global.json. dotnet looks for that file only in the folder it runs in and
# the folders above, so every build and test runs from here; elsewhere the newest SDK on the machine would be used.
ELSA = "apps/tamma-elsa"


# CI keeps what it builds and runs here between runs (FLOWS_BRAIN_CACHE): the runner of each tamma commit, and the runs
# of each Brain version at each engine (brain_scenarios.run_version's memo).
CACHE = os.environ.get("FLOWS_BRAIN_CACHE", "")

# How the runner is built, but for the folder it goes to. The same bytes from the same code, wherever it is built:
# brain_scenarios.engine_id tells engines apart by them.
RUNNER_BUILD = ["dotnet", "build", "tools/Tamma.FlowRunner", "--nologo", "-v", "quiet", "-c", "Release",
                "-p:ContinuousIntegrationBuild=true", "-p:Deterministic=true", "-p:EnableSourceLink=false",
                "-p:IncludeSourceRevisionInInformationalVersion=false"]


def runner_name(commit: str) -> str:
    """The kept runner of a tamma commit: the commit and how it is built (RUNNER_BUILD), so that a change to the build
    never reuses a runner built the old way."""
    return f"{commit}-{hashlib.sha256(json.dumps(RUNNER_BUILD).encode()).hexdigest()[:12]}"


def build_runner(clone: Path) -> None:
    out = clone / "runner"
    kept = Path(CACHE) / "runners" / runner_name(git(clone, "rev-parse", "HEAD").decode().strip()) if CACHE else None
    if kept and (kept / "Tamma.FlowRunner.dll").is_file():
        print(f"brain: the runner built earlier at {kept.name[:12]}", file=sys.stderr)
        shutil.copytree(kept, out, dirs_exist_ok=True)
        kept.touch()
        return
    run([*RUNNER_BUILD, "-o", str(out)], clone / ELSA)
    if kept:
        shutil.copytree(out, kept, dirs_exist_ok=True)


# CI runs Brain's check in parts side by side (ci_jobs): "tests", the checks of each tamma commit as a whole, and
# "k/SHARDS", the dry runs and scenarios of the versions in shard k. Together they are the check without --part.
SHARDS = 6


def shard_of(version: str, shards: int = SHARDS) -> int:
    """The shard a Brain version (id@version) runs in, by its name alone: the same whatever else runs, so that the runs
    a shard keeps between CI runs are those it runs again."""
    return int.from_bytes(hashlib.sha256(version.encode()).digest()[:8], "big") % shards


def shard(part: str | None) -> tuple[int, int] | None:
    """(k, shards) of a part "k/shards"; None for "tests" or the whole check."""
    m = re.fullmatch(r"(\d+)/(\d+)", part or "")
    return (int(m[1]), int(m[2])) if m else None


def shard_versions(definitions: Path, versions: set[str] | None, k: tuple[int, int]) -> set[str]:
    """The versions shard k runs the scenarios of: of `versions`, or with None of every one placed in `definitions`, as
    brain_scenarios.check takes none named to mean."""
    every = versions if versions is not None else {f"{f.parent.name}@{f.stem}" for f in definitions.glob("*/*.json")}
    return {v for v in every if shard_of(v, k[1]) == k[0]}


def check_brain(clone: Path, base: Tree, head: Tree, released: bool, record: bool = False,
                versions: set[str] | None = None, part: str | None = None, elsewhere: set[str] = frozenset(),
                whole: bool = True) -> None:
    """`versions` are the ones to dry run and run the scenarios of (brain_versions()); None is all. `part` is the part
    of the check to run (see SHARDS); None is all of it. `elsewhere` are versions (id@version) another run checks, at
    Brain's next: their expected files belong to a version. With `whole` false, the files of no one version are left
    to another run, as a shard but the first leaves them (the run at next)."""
    k = shard(part)
    if not k:
        catalog = clone / "apps/tamma-elsa/flows/brain/catalog/activity-catalog.json"
        wrong = routes.catalog_problems(json.loads(catalog.read_text("utf-8"))) if catalog.exists() else []
        for w in wrong:
            print(f"brain: {w}", file=sys.stderr)
        if wrong:
            raise subprocess.CalledProcessError(1, "routes")
        reader = clone / prompts.PUBLISHED_PROMPT
        dropped = prompts.reader_problems(head, reader.read_text(encoding="utf-8") if reader.is_file() else None)
        for d in dropped:
            print(f"brain: {d}", file=sys.stderr)
        if dropped:
            raise subprocess.CalledProcessError(1, "prompts")
    definitions = clone / "apps/tamma-elsa/flows/brain/definitions"
    shutil.rmtree(definitions, ignore_errors=True)
    place(head, "brain", definitions)
    if not k:
        # The update switch only rewrites files generated from the flows; every rule still runs.
        run(["dotnet", "--version"], clone / ELSA)  # in the log: the SDK the pin chose
        run(["dotnet", "test", "tests/Tamma.Activities.Tests", "--nologo", "--filter",
             "FullyQualifiedName~Tamma.Activities.Tests.BrainCell.BrainFlows"], clone / ELSA,
            TAMMA_UPDATE_BRAIN_FLOWS="1", TAMMA_FLOW_DEFINITIONS=str(definitions))  # named, the folder has to have flows
    runner = clone / "apps/tamma-elsa/tools/Tamma.FlowRunner"
    if released and not runner.is_dir():
        print("brain: this release has no flow runner; dry runs at main only", file=sys.stderr)
        return
    if part == "tests":
        return

    def ours(name: str) -> bool:
        return k is None or shard_of(name, k[1]) == k[0]
    build_runner(clone)
    pairs = [(old, new) for old, new in to_run(base, head, "brain")
             if (versions is None or "@".join(FLOW_PATH.fullmatch(new).group(2, 3)) in versions)
             and ours("@".join(FLOW_PATH.fullmatch(new).group(2, 3)))]
    with ThreadPoolExecutor(brain_scenarios.WORKERS) as pool:  # each waits on a runner process
        failed = [f.exception() for f in [pool.submit(dry_run, clone, definitions, *pair) for pair in pairs]]
    if any(failed):
        raise next(e for e in failed if e)
    if not released:  # the expected results are those of main; another commit's engine may word things differently
        if k:
            check_brain_results(clone, definitions, record, shard_versions(definitions, versions, k),
                                whole=whole and k[0] == 0, elsewhere=elsewhere)
        else:
            check_brain_results(clone, definitions, record, versions, whole=whole, elsewhere=elsewhere)


def held_brain(tree: Tree) -> dict[str, list[str]]:
    """The Brain versions the brain target's pins keep inactive, as id@version: the features and requires each waits
    for. Read from the tree each time, so a pin or registry change that makes a version active ends its hold."""
    try:
        reg, needs = features.registry(tree), features.side_needs(tree)
    except ValueError:
        return {}  # the structure check says so
    out = {}
    for path in sorted(tree):
        m = FLOW_PATH.fullmatch(path)
        if not m or m[1] != "brain":
            continue
        try:
            doc = json.loads(tree[path])
            why = features.held("brain", "brain", m[2], m[3], doc, reg, needs if isinstance(needs, dict) else {})
        except (ValueError, AttributeError, TypeError):
            continue
        if why:
            out[f"{m[2]}@{m[3]}"] = why["waiting_for"] + [f"{k} {v}" for k, v in sorted(why["requires"].items())]
    return out


def check_brain_results(clone: Path, definitions: Path, record: bool, versions: set[str] | None, whole: bool = True,
                        elsewhere: set[str] = frozenset()) -> None:
    """With `whole` false, the files of no one version (pools.json, a file of no version) are left to another part.
    `elsewhere`: check_brain's."""
    memo = (Path(CACHE) / "runs", brain_scenarios.engine_id(clone / "runner")) if CACHE else None
    tree = work_tree(ROOT)
    disabled = {f for f, on in enabled.read(tree).get("brain", {}).items() if not on}
    coded = action_keys.coded_in_tamma(clone)  # the tamma the runner is built from: the two cannot disagree
    if coded is None:
        print(f"brain: tamma's coded workflows (RootWorkflows, ChildWorkflows in {action_keys.CODED_IN}"
              "BrainCellBridgeService.cs) cannot be read, so which versions run alone is unknown", file=sys.stderr)
        raise subprocess.CalledProcessError(1, "coded workflows")
    wrong, different, notes = brain_scenarios.check(["dotnet", str(clone / "runner/Tamma.FlowRunner.dll")], definitions,
                                                    ROOT / "expected/brain", ROOT / "actual/brain", record, versions,
                                                    readings=step_outputs.load_readings(), memo=memo,
                                                    calls=brain_scenarios.known_calls(load_layout(ROOT)),
                                                    held=disabled, excused=brain_scenarios.EXCUSED,
                                                    waiting=held_brain(tree), whole=whole, coded=coded,
                                                    elsewhere=elsewhere)
    for n in notes:
        print(f"note  step outputs: {n}", file=sys.stderr)
    for w in wrong + different:
        print(w, file=sys.stderr)
    if different:
        print("brain: not as expected. If the change is wanted, commit the new results: copy actual/brain/ "
              "(in CI, the artifact brain-results) over expected/brain/, or run check.py --record.", file=sys.stderr)
    if wrong:
        raise subprocess.CalledProcessError(1, "scenarios")
    if different:
        raise ResultsDiffer(1, "scenarios")


def to_run(base: Tree, head: Tree, tier: str) -> list[tuple[str | None, str]]:
    """(the version before it, version) for each new version; the newest of every flow when none is new."""
    flows: dict = {}
    for path in head:
        p = parts(path)
        if p and p[0] == tier:
            flows.setdefault(p[1], []).append((p[2], path))
    pairs = []
    for versions in flows.values():
        ordered = [path for _, path in sorted(versions)]
        pairs += zip([None, *ordered], ordered)
    new = sorted((pair for pair in pairs if pair[1] not in base), key=lambda pair: pair[1])
    return new or sorted((pair for pair in pairs if pair[1] in {max(v)[1] for v in flows.values()}), key=lambda pair: pair[1])


def last_event(lines: bytes, kind: str) -> dict:
    events = [json.loads(x) for x in lines.splitlines() if x.startswith(b"{")]
    return next((e for e in reversed(events) if e.get("type") == kind), {})


def dry_run_end(code: int, events: bytes) -> str | None:
    """How a good dry run ended, or None. Good is: finished as complete, not at an escalation, with no step
    the stubs could not answer. A sub-flow is `not_a_root` and runs inside the flows that start it. The
    status and the exit code have to agree."""
    finished = last_event(events, "run.finished")
    end = finished.get("status")
    if (end, code) == ("finished", 0) and finished.get("detail") == "complete" and not last_event(events, "stub.undeclared"):
        return end
    return end if (end, code) == ("not_a_root", 2) else None


def replay_differences(code: int, events: bytes) -> int | None:
    """How many steps differ, or None when the replay itself failed. The runner exits 1 for differences even
    when a run broke, so the run statuses decide. `client_stopped` is the new version asking for a reply the
    recording does not have, which is a difference like any other."""
    summary = last_event(events, "replay.summary")
    old, new = summary.get("run_status") or (None, None)
    if old != "finished" or new not in ("finished", "client_stopped") or code not in (0, 1, 4):
        return None
    return summary.get("differences")


# A run like this fans out whatever labels the flow sets, and for work that isn't code, which goes to another
# sub-flow than code does. With the plain run, every kind of sub-flow the product has gets started.
FAN_OUT = ("--label", "fanout:2", "--label", "docs")


def started(events: bytes) -> set[str]:
    lines = [json.loads(x) for x in events.splitlines() if x.startswith(b"{")]
    return {e["run_flow_id"] for e in lines if e.get("type") == "bridge.directive" and e.get("run_flow_id")}


def flow_list_problems(doc: dict, ran: set[str]) -> tuple[set[str], set[str]]:
    """(flows the dry runs started that requires.flows does not list, listed flows they never started). A flow an end
    only offers (next_flow) is listed and never started; it is excused unless a stage also starts it as a child. Every
    catalog spec counts: tamma:catalogSpec as an object or a JSON string, and one on an InitCatalogFlow activity."""
    listed = set((doc.get("requires") or {}).get("flows") or {})
    specs = features.catalog_specs(doc)
    offered = set().union(*(routes.offered_flows(s) for s in specs))
    children = {st["sub_flow"].get("workflow_id") for s in specs for st in s.get("stages") or []
                if isinstance(st, dict) and isinstance(st.get("sub_flow"), dict)}
    # The runner cannot dispute a refusal (its id is new in every run), so the flows of `refusalRoutes` never start either.
    excused = (offered | subflows.coded_refusal_flows(doc)) - children
    return ran - listed, listed - excused - ran


def dry_run(clone: Path, definitions: Path, old: str | None, new: str) -> None:
    def runner(what: str, *args: str) -> subprocess.CompletedProcess:
        cmd = ["dotnet", str(clone / "runner/Tamma.FlowRunner.dll"), *args]
        try:
            return subprocess.run(cmd, cwd=clone, env=clean_env(), capture_output=True, timeout=300)
        except subprocess.TimeoutExpired:
            print(f"{what}: no end after 300 s", file=sys.stderr)
            raise subprocess.CalledProcessError(1, args[0]) from None

    def failed(what: str, r: subprocess.CompletedProcess):
        finished, undeclared = (last_event(r.stdout, e) for e in ("run.finished", "stub.undeclared"))
        print(f"{what}: failed with exit {r.returncode}, {finished.get('status')} ({finished.get('detail')})"
              + (f", no stub for {undeclared.get('stage_id')}" if undeclared else ""), file=sys.stderr)
        print(r.stderr.decode(errors="replace")[-2000:], file=sys.stderr)
        raise subprocess.CalledProcessError(r.returncode or 1, what.split()[0])

    def file(path: str) -> str:
        return str(definitions / path.partition("/")[2])

    what = f"dry run {new}"
    r = runner(what, "dry-run", "--definition", file(new))
    end = dry_run_end(r.returncode, r.stdout)
    if not end:
        failed(what, r)
    print(f"{what}: {end} ({last_event(r.stdout, 'run.finished').get('detail')})", file=sys.stderr)
    if end == "finished":
        fanned = f"{what}, fanned out"
        f = runner(fanned, "dry-run", "--definition", file(new), *FAN_OUT)
        if dry_run_end(f.returncode, f.stdout) != "finished":
            failed(fanned, f)
        print(f"{fanned}: finished", file=sys.stderr)
        doc = json.loads(Path(file(new)).read_bytes())
        unlisted, unstarted = flow_list_problems(doc, (started(r.stdout) | started(f.stdout)) - {new.split("/")[1]})
        if unlisted or unstarted:  # a cell refuses the first kind; the second is untested, or should not be listed
            print(f"{what}: started but not in requires.flows: {sorted(unlisted)}; listed but never started: "
                  f"{sorted(unstarted)}", file=sys.stderr)
            raise subprocess.CalledProcessError(1, "dry-run")
    if not old or end == "not_a_root":
        return
    what = f"replay {old} against {new}"
    r = runner(what, "dry-run", "--definition", file(old))
    if (r.returncode, last_event(r.stdout, "run.finished").get("status")) != (0, "finished"):
        # No full recording to compare with. (One that ended at an escalation is full.) The new version may be the fix for exactly this, so it is not held back.
        print(f"{what}: not possible, {old} does not finish a dry run itself", file=sys.stderr)
        return
    recording = clone / f"recording-{new.replace('/', '-')}.jsonl"  # dry runs run side by side
    recording.write_bytes(r.stdout)
    r = runner(what, "replay", "--definition", file(old), "--recording", str(recording), "--against", file(new))
    differences = replay_differences(r.returncode, r.stdout)
    if differences is None:
        failed(what, r)
    # A new version may well behave differently, so differences are shown and do not fail the check.
    print(f"{what}: {differences} differences", file=sys.stderr)


EXAMPLE_KEY = "example-only:" + "A" * 42 + "E"  # signs nothing real


def check_lite(clone: Path, base: Tree, head: Tree, released: bool) -> None:
    if released:  # the Lite sub-flow rules allow only the spawn keys this engine takes
        wrong = subflows.lite_catalog_problems(json.loads((clone / "schemas/flows/v1/lite-catalog.json").read_text("utf-8")))
        for w in wrong:
            print(f"lite: {w}", file=sys.stderr)
        if wrong:
            raise subprocess.CalledProcessError(1, "lite catalog")
    folder, published = clone / "lite", any(p.startswith("lite/") for p in base)
    if published:
        place(base, "lite", folder)
        run(["git", "add", "-f", "-A", "--", "lite"], clone)  # -f: the product may ignore a name that is a valid id
    run(["git", "-c", "user.name=check", "-c", "user.email=check@example.invalid", "-c", "commit.gpgsign=false",
         "commit", "-q", "--allow-empty", "-m", "base"], clone)
    shutil.rmtree(folder, ignore_errors=True)
    place(head, "lite", folder)
    flows = ["cargo", "run", "-q", "--locked", "-p", "tamma-brain-flows", "--"]
    run([*flows, "validate", "--packs", "lite"], clone)
    run([*flows, "versions", "--packs", "lite", "--base", "HEAD", *([] if published else ["--first"])], clone)
    check_lite_store(flows, clone, head)


def check_lite_store(flows: list[str], clone: Path, head: Tree) -> None:
    """Build the store this change would deploy and read it with the gateway's own code."""
    keys, store = ROOT / "examples/keys.json", clone / "flow-store"
    before = os.environ.get("FLOWS_SIGNING_KEY")
    os.environ["FLOWS_SIGNING_KEY"] = EXAMPLE_KEY
    try:
        results = deploy.deploy_target("lite", ("lite",), head, deploy.FolderStore(store), 1, "0" * 40, keys)
    finally:
        del os.environ["FLOWS_SIGNING_KEY"]
        if before is not None:
            os.environ["FLOWS_SIGNING_KEY"] = before
    for r in results:
        if r["status"] != "deployed":
            print(f"lite: no {r['channel']} store to check: {r['reason']}", file=sys.stderr)
            raise subprocess.CalledProcessError(1, "store")
        out = subprocess.run([*flows, "store", str(store), "--channel", r["channel"], "--keys", str(keys)],
                             cwd=clone, env=clean_env(), stdout=subprocess.PIPE, check=True).stdout
        starts = json.loads(out)["packs"]
        print(f"lite {r['channel']} store: new runs start on {starts}", file=sys.stderr)
        # The gateway falls back to an older version it can run. Versions this one is too old for are not in `head`.
        if starts != r["active"]:
            print(f"lite: the newest versions are {r['active']}, but the gateway does not start them", file=sys.stderr)
            raise subprocess.CalledProcessError(1, "store")


def tamma(clone: Path) -> list[str]:
    return ["cargo", "run", "-q", "--locked", "-p", "tamma-cli", "--bin", "tamma", "--"]


def check_desktop(clone: Path, base: Tree, head: Tree, released: bool) -> None:
    """tamma flow check: the app's own rules on shared/ and local/, and its version rules against what is published.
    Its output names ids, versions, hashes, codes and pointers, never a value, so it can go in a log."""
    if released:  # deploy.store_problems follows this commit's store reader
        wrong = deploy.reader_pin_problems(clone)
        for w in wrong:
            print(f"FAIL  {w}", file=sys.stderr)
        if wrong:
            raise subprocess.CalledProcessError(1, "deploy.reader_pin_problems")
    work = clone / "flows-check"
    for side, tree in (("published", base), ("new", head)):
        for tier in DESKTOP:
            (work / side / tier).mkdir(parents=True)
            place(tree, tier, work / side / tier)
    against = [a for tier in DESKTOP for a in ("--against", str(work / "published" / tier))]
    desktop_check(clone, [str(work / "new" / t) for t in DESKTOP] + against, desktop_files(head))
    if not released:  # the samples a store reader is tested with have to be flows the app takes
        desktop_check(clone, [str(ROOT / "examples/flows" / t) for t in DESKTOP], desktop_files(work_tree(ROOT), "examples/flows/"),
                      desktop_offer(clone))


def desktop_files(tree: Tree, prefix: str = "") -> dict[tuple[str, str], dict]:
    """(id, version): its sha256 and requires, for each version in shared/ and local/ under prefix."""
    out = {}
    for path, data in tree.items():
        p = parts(path[len(prefix):]) if path.startswith(prefix) else None
        if p and p[0] in DESKTOP:
            out[p[1], ".".join(map(str, p[2]))] = {"sha256": sha256(data), "requires": requires(p[0], json.loads(data))}
    return out


def desktop_check(clone: Path, args: list[str], files: dict, offer: dict[str, str] | None = None) -> None:
    """Every file is checked as it is here, with no finding; with offer, a version for a newer engine has to be
    refused for that alone."""
    cmd = [*tamma(clone), "flow", "check", *args, "--json"]
    print("+", " ".join(cmd), file=sys.stderr, flush=True)
    r = subprocess.run(cmd, cwd=clone, env=clean_env(), stdout=subprocess.PIPE)
    try:
        report = json.loads(r.stdout) if r.returncode in (0, 1) else None
    except ValueError:
        report = None
    if not isinstance(report, dict):
        print(f"tamma flow check: exit {r.returncode}, no report", file=sys.stderr)
        raise subprocess.CalledProcessError(r.returncode or 1, "tamma flow check")
    too_new = {k for k, f in files.items() if offer is not None and not meets(offer, f["requires"])}
    findings = report.get("findings", [])
    refused = {(f.get("flow"), f.get("version")) for f in findings
               if f.get("code") == "engine_too_new" and (f.get("flow"), f.get("version")) in too_new
               and f.get("sha256") == files[f["flow"], f["version"]]["sha256"]}
    found = [f for f in findings if (f.get("flow"), f.get("version")) not in refused or f.get("code") != "engine_too_new"]
    if too_new - refused:
        print("tamma flow check: did not refuse these for their engine: " + ", ".join(sorted(f"{i}@{v}" for i, v in too_new - refused)),
              file=sys.stderr)
    for f in found:
        print("tamma flow check: " + " ".join(f"{k}={f[k]}" for k in ("code", "flow", "version", "file", "at", "needs") if f.get(k) is not None),
              file=sys.stderr)
    checked = {(c["id"], c["version"]): c["sha256"] for c in report.get("checked", [])}
    missed = sorted(f"{i}@{v}" for (i, v), f in files.items() if (i, v) not in too_new and checked.get((i, v)) != f["sha256"])
    if missed:
        print(f"tamma flow check: did not check these as they are here: {', '.join(missed)}", file=sys.stderr)
    if found or missed or too_new - refused or r.returncode != (1 if too_new else 0):
        raise subprocess.CalledProcessError(r.returncode or 1, "tamma flow check")


def desktop_offer(clone: Path) -> dict[str, str]:
    out = subprocess.run([*tamma(clone), "flow", "engine", "--json"], cwd=clone, env=clean_env(), stdout=subprocess.PIPE, check=True).stdout
    return {"engine": str(json.loads(out)["engineApiVersion"])}


MAP_ENDS = ("Elsa.Start", "Elsa.End", "Elsa.Finish")  # markers on a map, not steps
LARGE_MAP = 15  # steps; a guide for new flows (large_maps), not a limit
CHECKS = {"brain": check_brain, "lite": check_lite, "shared": check_desktop, "local": check_desktop}


def offer_of(tier: str, clone: Path) -> dict[str, str]:
    """What a product checkout offers to `requires`, from its exported catalog and release manifests."""
    if tier == "brain":
        doc = json.loads((clone / "apps/tamma-elsa/flows/brain/catalog/activity-catalog.json").read_text("utf-8"))
        return {"engine": str(doc["engine_version"])}
    if tier in DESKTOP:
        return desktop_offer(clone)
    doc = json.loads((clone / "schemas/flows/v1/lite-catalog.json").read_text("utf-8"))
    gateways = [p.stem for p in (clone / "deploy/lite/releases").glob("*.json")]
    return {"engine": str(doc["engine"]["current"]), "gateway": max(gateways, key=semver)}


def runnable(tree: Tree, tier: str, offer: dict[str, str]) -> Tree:
    """Without the versions this product never picks, because they need a newer one."""
    tiers = DESKTOP if tier in DESKTOP else (tier,)

    def fits(path: str) -> bool:
        p = parts(path)
        return not p or p[0] not in tiers or meets(offer, requires(p[0], json.loads(tree[path])))
    return {p: d for p, d in tree.items() if fits(p)}


CATALOGS = {"brain": "apps/tamma-elsa/flows/brain/catalog/activity-catalog.json", "lite": "schemas/flows/v1/lite-catalog.json"}
DESKTOP_FILES = {"Cargo.toml": "Cargo.toml", "shared_flows.rs": "crates/tamma-workflows/src/shared_flows.rs",
                 "shared-flow.schema.json": "crates/tamma-workflows/flows/shared-flow.schema.json"}


def engine_checks(tier: str, clone: Path, commit: str, base: Tree, head: Tree) -> None:
    """With the product's own catalog: each new version declares the engine of every field it uses, and, at the
    released commit (flows.json), the pins in engine-features.json are what it offers: a deploy has only the pins, and
    action-keys.json's Desktop key file and coded flows are the product's (tools/action_keys.py).
    A catalog, engine table or Desktop file that is not where it was fails: the check never quietly stops."""
    wrong = []
    if tier in CATALOGS:
        f = clone / CATALOGS[tier]
        try:
            catalog = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            catalog = None
        if catalog is None:
            wrong.append(f"{tier}: no catalog at {CATALOGS[tier]}: the engine each field needs cannot be read")
        elif features.catalog_table(tier, catalog) is None:
            wrong.append(f"{tier}: the catalog at {CATALOGS[tier]} has no engine table")
        else:
            new = {p: d for p, d in head.items() if p not in base and (parts(p) or ("",))[0] == tier}
            wrong += features.catalog_problems(tier, catalog, new)
    if not wrong and commit == load_layout()["sources"][tier]["tooling"]["released"]:
        if tier in DESKTOP:
            files = {n: (clone / p).read_text("utf-8") for n, p in DESKTOP_FILES.items() if (clone / p).is_file()}
            wrong += features.pin_problems(tier, features.registry(head), {}, files)
            wrong += action_keys.desktop_problems(head, clone)
            wrong += brain_tools.desktop_problems(head, clone)
        else:
            wrong += features.pin_problems(tier, features.registry(head), offer_of(tier, clone))
        if tier == "brain":
            wrong += action_keys.coded_problems(head, clone)
            wrong += stage_fields.tamma_problems(head, clone)
            wrong += features.table_call_problems(catalog, features.registry(head))
    elif not wrong and tier == "brain":
        wrong += stage_fields.later_problems(head, clone)
    for w in wrong:
        print(w, file=sys.stderr)
    if wrong:
        raise subprocess.CalledProcessError(1, "engine")


def outcome_code_check(source: Path, commits: list[tuple[str, str]], base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(failures, notes): each new Brain version declares the engine from which a coded flow honours a code it can end
    with (features.outcome_problems). Read from tamma's catalog at every commit this check knows, [(released, next or
    main, commit)], not only the one a run checks out: the pin's may lack the row of a newer engine. A note says when
    a code comes from a newer commit than the pin, and when a commit's table cannot be read; when none can, it fails."""
    tables, notes = [], []
    for name, commit in commits:
        try:
            catalog = json.loads(git(source, "show", f"{commit}:{CATALOGS['brain']}"))
        except (SystemExit, ValueError):
            catalog = None
        if features.catalog_table("brain", catalog) is None:
            notes.append(f"brain: tamma's {name} {commit[:12]} has no engine table that can be read: outcome codes are not checked by it")
        else:
            tables.append((name, commit, catalog))
    if not tables:
        return [f"brain: tamma's engine table can be read at none of {', '.join(n for n, _ in commits)}: outcome codes cannot be checked"], notes
    codes = features.outcome_codes(c for _, _, c in tables)
    if tables[0][0] == "released":
        name, commit, pinned = tables[0]
        for code, (_, since) in sorted(codes.items()):
            if code not in features.outcome_codes([pinned]):
                by, at = next((n, k) for n, k, c in tables if features.outcome_codes([c]).get(code, ("", 0))[1] == since)
                notes.append(f"brain: tamma's {name} {commit[:12]} has no row for {code} (engine {since}): "
                             f"it is checked by {by} {at[:12]}")
    new = {p: d for p, d in head.items() if p not in base and (parts(p) or ("",))[0] == "brain"}
    return features.outcome_problems(codes, new), notes


def runs(released: str, main: str, main_older: bool = False, next: str | None = None,
         next_newer: bool = False) -> list[tuple[str, str]]:
    """The checkouts to check at. main is always one: it is the run that compares the expected results. A main older
    than the released pin (main_older) can tell nothing the pin does not, so the pin is checked once, in main's place.
    Brain's `next` (flows.json) is one more, when it is newer than the commit main's run checks (next_newer): it checks
    the versions that need a newer engine than the pin's, and main's run leaves them to it."""
    out = [("main", released)] if released == main or main_older else [("released", released), ("main", main)]
    return out + [("next", next)] if next and next_newer else out


def main_older(clone: Path, main: str, released: str) -> bool:
    """Whether main is an ancestor of the released pin, and not the pin itself. A PR's main is the one the last run of
    main saw (CI's brain-main), which can be older than a pin moved since. False when there is no clone or it lacks
    either commit: main is then checked as before."""
    if main == released or not clone.is_dir():
        return False
    return subprocess.run(["git", "merge-base", "--is-ancestor", main, released], cwd=clone,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def next_newer(clone: Path, released: str, main: str, nxt: str | None) -> bool:
    """Whether Brain's `next` gets a run of its own: it is on tamma's main (the clone's origin/main), it comes after
    the released pin, and the main checked (`main`, or the pin when main is older) does not contain it. When the pin
    moves to next or past it, next changes nothing. A next the clone lacks or that is not on tamma's main, a pin the
    clone lacks, or a next that neither comes after the pin nor is behind it is an error: never a skip."""
    if not nxt or nxt == released:
        return False

    def has(commit: str) -> bool:
        return subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=clone, env=clean_env(),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

    def ancestor(a: str, b: str) -> bool:
        r = subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=clone, env=clean_env(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode not in (0, 1):  # git could not compare them: never read as "not an ancestor"
            raise SystemExit(f"brain: git cannot tell whether {a[:12]} comes before {b[:12]}: "
                             f"{r.stderr.decode(errors='replace').strip()}")
        return r.returncode == 0
    if not has(nxt):
        raise SystemExit(f"brain: the clone has no next commit {nxt[:12]} (flows.json): fetch tamma's main")
    if not has(released):
        raise SystemExit(f"brain: the clone has no released pin {released[:12]} (flows.json): fetch it")
    if not has("refs/remotes/origin/main") or not ancestor(nxt, "refs/remotes/origin/main"):
        raise SystemExit(f"brain: next {nxt[:12]} (flows.json) is not on tamma's main (the clone's origin/main): "
                         "next has to be a commit of main")
    if ancestor(nxt, released):
        return False
    if not ancestor(released, nxt):
        raise SystemExit(f"brain: next {nxt[:12]} (flows.json) does not come after the released pin {released[:12]}")
    return not ancestor(nxt, main)


def brain_offer(source: Path, commit: str) -> dict[str, str]:
    """What tamma offers at a commit (offer_of), read from its catalog there without a checkout."""
    try:
        doc = json.loads(git(source, "show", f"{commit}:{CATALOGS['brain']}"))
        return {"engine": str(doc["engine_version"])}
    except (ValueError, KeyError, TypeError):
        raise SystemExit(f"brain: tamma's catalog at {commit[:12]} ({CATALOGS['brain']}) has no engine_version: "
                         "the engine it offers cannot be read") from None


def above(tree: Tree, offer: dict[str, str]) -> set[str]:
    """The Brain versions (paths) that need more than `offer` (those runnable() leaves out), and every version that
    calls one of them by the version subflows/lock.json pins for it (or an exact one requires.flows names), and so on
    up: a caller runs where its sub-flow does. A file or engine range that cannot be read is left to the structure
    check, which fails it."""
    brain = {p for p in tree if (parts(p) or ("",))[0] == "brain"}
    out, docs = set(), {}
    for p in brain:
        try:
            docs[p] = json.loads(tree[p])
            if not meets(offer, requires("brain", docs[p])):
                out.add(p)
        except (ValueError, AttributeError, TypeError):
            continue
    try:
        lock = subflows.read_lock(tree.get(subflows.LOCK))
    except (ValueError, AttributeError, TypeError):
        lock = {}
    calls = {}
    for p, doc in docs.items():
        named = (doc.get("requires") or {}).get("flows") if isinstance(doc, dict) else None
        pins = {k: v for k, v in (named or {}).items() if isinstance(v, str)} if isinstance(named, dict) else {}
        pins.update({k: v for k, v in (lock.get(p) or {}).items() if isinstance(v, str)})
        calls[p] = {f"brain/{c}/{v}.json" for c, v in pins.items()}
    while more := {p for p, callees in calls.items() if p not in out and callees & out}:
        out |= more
    return out


def remote_main(repository: str) -> str:
    return git(ROOT, "ls-remote", "--exit-code", f"https://github.com/{repository}", "refs/heads/main").decode().split()[0]


def product_check(tier: str, source: Path, commit: str, released: bool, base: Tree, head: Tree, **options) -> dict:
    """The status of a product's checks, for the report."""
    with tempfile.TemporaryDirectory(prefix="flows-check-", ignore_cleanup_errors=True) as tmp:
        clone = Path(tmp).resolve() / "product"  # macOS temp folders are links, and .NET mixes up the two names
        leave_out = options.pop("leave_out", None) or set()
        if leave_out:  # Brain's versions above the pin, checked at next (next_newer)
            base, head = ({p: d for p, d in t.items() if p not in leave_out} for t in (base, head))
        try:
            run(["git", "clone", "-q", "--no-checkout", str(source.resolve()), str(clone)], ROOT)
            run(["git", "checkout", "-q", "--detach", commit], clone)
            if released:
                # It must still be able to pick an older version. main has to take every version.
                offer = offer_of(tier, clone)
                base, head = runnable(base, tier, offer), runnable(head, tier, offer)
            if not shard(options.get("part")):  # a shard of Brain's versions leaves these to its tests part
                engine_checks(tier, clone, commit, base, head)
            CHECKS[tier](clone, base, head, released, **options)
            return {"status": "passed", "only_results_differ": False}
        except subprocess.CalledProcessError as e:
            print(f"{tier}: failed with exit {e.returncode}", file=sys.stderr)
            return {"status": "failed", "only_results_differ": isinstance(e, ResultsDiffer)}


def ci_jobs(tiers: list[str], mains: dict[str, str], shards: int = SHARDS) -> list[dict]:
    """One CI job for each tier whose product checks apply: it builds the product once at each commit and runs all
    that tier's checks from that build. Brain's are parts (SHARDS): its tests, and its versions in shards, side by side
    from one build of the runner. Each names its product's main commit, so that a re-run checks the same one."""
    jobs: list[dict] = []
    for tier in tiers:
        parts = [{}] if tier != "brain" else [{"part": "tests"}, *({"part": f"{k}/{shards}", "shard": k} for k in range(shards))]
        jobs += [{"n": len(jobs) + i, "tier": tier, "main": mains[tier], **p} for i, p in enumerate(parts)]
    return jobs


def build_runners(source: Path, commits: list[str]) -> None:
    """Build the runner of each commit into the cache, for the parts of Brain's check to share (CI's first Brain job)."""
    if not CACHE:
        raise SystemExit("--build-runners keeps the runners in FLOWS_BRAIN_CACHE: set it")
    for commit in dict.fromkeys(commits):
        with tempfile.TemporaryDirectory(prefix="flows-check-", ignore_cleanup_errors=True) as tmp:
            clone = Path(tmp).resolve() / "product"
            run(["git", "clone", "-q", "--no-checkout", str(source.resolve()), str(clone)], ROOT)
            run(["git", "checkout", "-q", "--detach", commit], clone)
            if (clone / "apps/tamma-elsa/tools/Tamma.FlowRunner").is_dir():
                build_runner(clone)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--tooling", action="append", default=[], metavar="TIER=DIR")
    ap.add_argument("--branch", default="", help="the branch this is for; one named flow/* may only change flows")
    ap.add_argument("--structure-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--record", action="store_true", help="rewrite expected/brain/ from what the flows do at tamma's main")
    ap.add_argument("--only", choices=sorted(CHECKS), help="run one tier's product checks (for CI, which splits them)")
    ap.add_argument("--product", choices=("released", "main", "next"), help="with --only: check at this commit alone (for CI)")
    ap.add_argument("--main", default="", metavar="COMMIT", help="with --only: the product's main, instead of its clone's origin/main (for CI)")
    ap.add_argument("--all", action="store_true", help="check every tier and every Brain version, whatever changed (the weekly check)")
    ap.add_argument("--desktop", default="", metavar="DIR", help="a tamma-desktop clone: check approvals against its action matrix")
    ap.add_argument("--jobs", action="store_true", help="print the product checks that apply, as the jobs CI runs side by side")
    ap.add_argument("--part", default=None, help="with --only brain: run one part of its check, tests or K/N (for CI: ci_jobs)")
    ap.add_argument("--build-runners", action="store_true", help="with --only brain: only build its runners into the cache (for CI)")
    a = ap.parse_args(argv)
    tooling = dict(t.partition("=")[::2] for t in a.tooling)
    for one, other in (DESKTOP, DESKTOP[::-1]):  # one clone of tamma-desktop checks both
        if one in tooling:
            tooling.setdefault(other, tooling[one])
    if a.product and not (a.only and a.only in tooling):
        ap.error("--product needs --only TIER and its --tooling")
    if a.main and not a.only:
        ap.error("--main needs --only TIER")
    if (a.part is not None or a.build_runners) and a.only != "brain":
        ap.error("--part and --build-runners go with --only brain")
    if a.part is not None and a.part != "tests" and not ((k := shard(a.part)) and 0 <= k[0] < k[1]):
        ap.error("--part takes tests or K/N, with K below N")
    if a.record:
        if a.structure_only or a.only or list(tooling) != ["brain"]:
            ap.error("--record goes with --tooling brain=DIR alone")
        a.only, a.product = "brain", "main"
    if a.desktop and not (Path(a.desktop) / approvals.MATRIX).exists():
        ap.error(f"--desktop: no {approvals.MATRIX} in {a.desktop}")
    if not tooling.keys() <= CHECKS.keys():
        ap.error(f"--tooling takes {', '.join(CHECKS)}")

    layout = load_layout(ROOT)
    tiers = wired(layout)
    base, head = commit_tree(ROOT, a.base), work_tree(ROOT)
    applies = list(tiers) if a.all else changed_tiers(base, head, tiers)
    applies = [t for t in applies if not (t == "local" and "shared" in applies)]
    if a.only in DESKTOP and set(applies) & set(DESKTOP):  # one check covers both
        applies = [a.only if t in DESKTOP else t for t in applies]
    if a.only:
        if a.only not in applies and not a.record:
            ap.error(f"--only {a.only}: no check of it applies to this change")
        applies = [a.only]
    if a.jobs:
        # Listing only: CI's own structure job runs the checks of the files, review/status.yaml's among them.
        print(json.dumps(ci_jobs(applies, {t: remote_main(layout["sources"][t]["tooling"]["repository"]) for t in applies})))
        return 0
    if a.build_runners:
        if "brain" not in tooling:
            ap.error("--build-runners needs --tooling brain=DIR")
        source, tool = Path(tooling["brain"]), layout["sources"]["brain"]["tooling"]
        main_commit = a.main or git(source, "rev-parse", "refs/remotes/origin/main").decode().strip()
        checked = tool["released"] if main_older(source, main_commit, tool["released"]) else main_commit
        nxt = ([tool["next"]] if next_newer(source, tool["released"], checked, tool.get("next"))
               and above(head, brain_offer(source, tool["released"])) else [])
        build_runners(source, [tool["released"], main_commit, *nxt])
        return 0

    found = problems(base, head, tiers) + beyond_a_publish(a.branch, base, head, changed_modes(ROOT, a.base))
    found += enabled.problems(head) + action_keys.pin_problems(head)
    found += activation_problems(base, head, git(ROOT, "log", "--format=%B", f"{a.base}..HEAD").decode("utf-8", "replace"))
    failed, review_notes = review_status.review(base, head, review_status.history(ROOT, a.base),
                                                 review_status.is_short(ROOT), lambda: review_status.deploy_record(ROOT))
    found += failed
    for n in review_notes:
        print(f"note  {n}", file=sys.stderr)
    for target, ids in sorted(enabled.transitions(base, head).items()):
        for i, on in sorted(ids.items()):
            print(f"note  {enabled.FILE}: {'opens' if on else 'closes'} {target} {i}", file=sys.stderr)
    failed, notes = subflows.problems(base, head)
    found += failed
    for n in notes:
        print(f"note  {n}", file=sys.stderr)
    failed, notes = call_engines.problems(base, head)
    found += failed
    for n in notes:
        print(f"note  {n}", file=sys.stderr)
    copies = subflows.copies(head)
    for w in copies:  # only a warning: the sub-flow may not fit that flow yet
        print(f"warn  {w}", file=sys.stderr)
    if copies and os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=Steps that copy a shared sub-flow::{len(copies)} steps copy a shared sub-flow instead of calling it: "
              + "%0A".join(copies), file=sys.stderr)
    large = large_maps(base, head)
    for w in large:
        print(f"warn  {w}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Large map::{w}", file=sys.stderr)
    desktop = a.desktop or next((tooling[t] for t in DESKTOP if t in tooling and (Path(tooling[t]) / approvals.MATRIX).exists()), "")
    failed, notes = desktop_rules(base, head, desktop)
    found += failed
    # What each product's own reader would refuse of the index this change deploys (tools/deploy.py store_problems).
    # That those rules are still the pinned Desktop's is checked at the released commit (check_desktop): --desktop
    # here is a few files of Desktop's main.
    found += deploy.built_index_problems(head)
    for n in notes:
        print(f"note  {n}", file=sys.stderr)
    found += route_problems(base, head)
    found += person_timeout_problems(base, head)
    failed, step_notes = step_output_problems(base, head, step_outputs.load_readings())
    found += failed
    for n in step_notes:
        print(f"note  step outputs: {n}", file=sys.stderr)
    checks = []
    for tier in applies:
        tool = layout["sources"][tier]["tooling"]
        later: set[str] = set()  # Brain's versions above the pin, checked at next
        if tier in tooling:
            main_commit = a.main or git(Path(tooling[tier]), "rev-parse", "refs/remotes/origin/main").decode().strip()
            if tier == "brain" and not a.structure_only and not shard(a.part):  # a shard leaves this to the tests part
                commits = [("released", tool["released"]), ("next", tool.get("next")), ("main", main_commit)]
                failed, notes = outcome_code_check(Path(tooling[tier]), [(n, c) for n, c in commits if c], base, head)
                since, said = call_engines.tamma_problems(head, Path(tooling[tier]), main_commit)
                found += failed + since
                for n in notes + said:
                    print(f"note  {n}", file=sys.stderr)
            older = main_older(Path(tooling[tier]), main_commit, tool["released"])
            if older:
                print(f"{tier}: main {main_commit[:12]} is older than the released pin {tool['released'][:12]}: "
                      "its check is skipped, and the pin is checked in its place, every version and the expected results",
                      file=sys.stderr)
            newer = tier == "brain" and next_newer(Path(tooling[tier]), tool["released"],
                                                   tool["released"] if older else main_commit, tool.get("next"))
            if newer and not found:  # files already known to be wrong are the structure check's to report
                later = above(head, brain_offer(Path(tooling[tier]), tool["released"]))
            todo = runs(tool["released"], main_commit, older, tool.get("next"), newer)
        else:
            older = False
            todo = [("released", tool["released"])]
        chosen = None if a.all or a.record or tier != "brain" else brain_versions(base, head)
        later_names = {"@".join(FLOW_PATH.fullmatch(p).group(2, 3)) for p in later}
        at_next = later_names if chosen is None else chosen & later_names
        if not at_next:
            todo = [t for t in todo if t[0] != "next"]
        elif any(t[0] == "next" for t in todo):
            print(f"brain: {len(at_next)} versions need a newer engine than the released pin's: checked at next "
                  f"{tool['next'][:12]}, and left out of the other runs", file=sys.stderr)
        if a.product or a.record:
            want = {"main", "next"} if a.record else {a.product}
            todo = [t for t in todo if t[0] in want]
            if not todo:
                print(f"{tier}: " + ("next has no run: no version above the pin is to run, or main contains next"
                                     if a.product == "next" else
                                     "main is older than the released pin, which is checked in main's run" if older
                                     else "the released commit is main, which has its own run"), file=sys.stderr)
        for product, commit in todo:
            result = {"status": "not_run", "only_results_differ": False}
            if tier != "brain":
                options = {}
            elif product == "next":
                options = {"versions": at_next, "leave_out": set(), "elsewhere": set(), "whole": False}
            else:
                options = {"versions": chosen if chosen is None else chosen - later_names, "leave_out": later,
                           "elsewhere": later_names, "whole": True}
            # No point in running a product's checks on files already known to be wrong.
            if not a.structure_only and tier in tooling and not found:
                result = product_check(tier, Path(tooling[tier]), commit, product == "released", base, head,
                                       **({"record": a.record, "part": a.part, **options} if tier == "brain" else {}))
            checks.append({"source": tier, "repository": tool["repository"], "product": product,
                           "commit": commit, **result})
    ok = not found and (a.structure_only or all(c["status"] == "passed" for c in checks))
    only_results = not found and not ok and all(c["status"] == "passed" or c["only_results_differ"] for c in checks)

    flows = []
    for path in sorted(p for p in head if parts(p)):
        tier, flow, version = FLOW_PATH.fullmatch(path).groups()
        flows.append({"source": tier, "id": flow, "version": version, "path": path,
                      "state": "published" if path in base else "new", "sha256": sha256(head[path])})
    for p in found:
        print(f"FAIL  {p}", file=sys.stderr)
    for c in checks:
        print(f"{c['status']:8} {c['source']} checks of {c['repository']} {c['product']} {c['commit'][:12]}", file=sys.stderr)
    print(f"{'ok' if ok else 'FAILED'}: {len(flows)} flow versions, "
          f"{sum(f['state'] == 'new' for f in flows)} new", file=sys.stderr)
    if a.json:
        print(json.dumps({"report_version": 1, "ok": ok, "only_results_differ": only_results, "partial": bool(a.only or a.structure_only), "base": a.base, "flows": flows,
                          "problems": found, "step_output_notes": step_notes, "copies": copies, "large_maps": large, "product_checks": checks}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

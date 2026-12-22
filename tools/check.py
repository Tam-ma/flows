#!/usr/bin/env python3
"""The one check for a change to this repository. CI and the flow editor both run it.

  check.py [--base REV] [--tooling TIER=DIR]... [--json]
  check.py --structure-only [--base REV] [--branch NAME] [--desktop DIR] [--json]
  check.py --record --tooling brain=DIR

CI splits the checks into the jobs that --jobs lists, each with --only, --product and --part.

1. Structure: paths, identity, and that nothing published (= on the base, by
   default origin/main) changed or went away.
2. For each tier with a change, that product's own checks, at its released
   commit (flows.json) and at its main. --tooling names a local clone of the
   product, fetched; it is cloned to a temp folder, never modified.
3. Approvals (tools/approvals.py), when --desktop names a tamma-desktop clone (or
   --tooling names one for shared or local): every new flow version's approvals
   are for what its steps do. CI always runs it. The newest published version of
   each flow that breaks the rules is listed, and fails nothing.
4. held.json (tools/held.py): every held id is in its tier, has a reason, and a
   new or changed entry's until_version is above the active version. An entry
   that no longer holds anything is listed as stale, and fails nothing.
5. Step outputs (tools/step_outputs.py): each step of a new Brain or Lite version that reads an
   earlier step's output a real Desktop would not pass it is a note, and so is a new Brain version
   with no reading in review/step-reads.json; the newest published versions are counted. Brain's
   dry runs note the same for the order their steps really ran in. Notes fail nothing until Desktop
   forwards reads_stages: then step_outputs.READS_STAGES is set, and a new version's findings fail.
5. Verdicts (tools/verdicts.py): a review stage of a new Lite version whose rejection does not halt the run
   has a reviewer turn and requires only what its review document satisfies, or Desktop reports no verdict for it and every run
   waits for the person. The newest published versions that break this are a note.

--record rewrites the expected results of the Brain flows (expected/brain/) from
runs at tamma's main. Review that difference like code.

--json prints a report on stdout. Its only_results_differ is true when nothing is
wrong except that expected results are missing or different: commit the new ones
if they are right, and the check passes. With --json, everything else goes to stderr. Exit 0 only
when every check that applies ran and passed. Python 3.10+, git, and the
product's toolchain (.NET 8 for brain, Rust for lite, shared and local). No Docker.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import approvals  # noqa: E402
import step_outputs  # noqa: E402
import verdicts  # noqa: E402
import brain_scenarios  # noqa: E402
import deploy  # noqa: E402
import features  # noqa: E402
import held  # noqa: E402
from layout import (  # noqa: E402
    FLOW_PATH, ID, ROOT, SOURCES, VERSION, Tree, commit_tree, git, check_layout, identity, load_layout, meets, minimum, requires, semver, sha256, work_tree,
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
        try:
            for need in requires(tier, doc).values():
                minimum(need)
        except (ValueError, TypeError, AttributeError):
            out.append(f"{path}: bad requires: each one is \">=N\"")
    return out + features.problems(base, head, parts)


def approval_problems(base: Tree, head: Tree, matrix: approvals.Matrix) -> tuple[list[str], list[str]]:
    """(failures of new versions, notes): the notes are warnings of new versions, and what the newest published
    version of each flow that has no new one breaks."""
    out, notes, newest = [], [], {}
    for path in head:
        p = parts(path)
        if p and ((p[0], p[1]) not in newest or p[2] > parts(newest[p[0], p[1]])[2]):
            newest[p[0], p[1]] = path
    for path in sorted(p for p in head if parts(p) and (p not in base or p in newest.values())):
        if path in base and any(q not in base for q in head if parts(q) and parts(q)[:2] == parts(path)[:2]):
            continue  # a new version of it is checked instead
        try:
            fail, warn = approvals.findings(parts(path)[0], json.loads(head[path]), matrix)
        except ValueError:
            continue  # not JSON: problems() says so
        except (AttributeError, TypeError, KeyError):
            fail, warn = ["its shape is not one this check can read"], []
        if path in base:
            notes += [f"{path} (published): {f}" for f in fail]
        else:
            out += [f"{path}: {f}" for f in fail]
            notes += [f"{path}: warning: {w}" for w in warn]
    return out, notes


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
        (failed if step_outputs.fails_new_versions() else notes).extend(f"{path}: {f}" for f in found)
    if any(published.values()):
        notes.append(f"{published['brain']} newest published Brain versions and {published['lite']} Lite playbooks have a step "
                     "that reads an earlier step's output a real Desktop does not pass it")
    return failed, notes


def verdict_problems(base: Tree, head: Tree) -> tuple[list[str], list[str]]:
    """(failures of new Lite versions, notes on the newest published one): review stages that route on a verdict
    a real Desktop never reports for them."""
    failed, notes = [], []
    lite = [p for p in head if parts(p) and parts(p)[0] == "lite"]
    newest = {}
    for path in lite:
        flow = parts(path)[1]
        if flow not in newest or parts(path)[2] > parts(newest[flow])[2]:
            newest[flow] = path
    for path in sorted(p for p in lite if p not in base or p in newest.values()):
        if path in base and any(q not in base and parts(q)[1] == parts(path)[1] for q in lite):
            continue  # a new version of it is checked instead
        try:
            found = verdicts.findings(json.loads(head[path]))
        except ValueError:
            continue  # not JSON: problems() says so
        except (AttributeError, TypeError, KeyError):
            found = ["its shape is not one this check can read"]
        (notes if path in base else failed).extend(f"{path}{' (published)' if path in base else ''}: {f}" for f in found)
    return failed, notes


def beyond_a_publish(branch: str, base: Tree, head: Tree, modes: dict[str, str]) -> list[str]:
    """What a flow/* branch changes besides flow versions and their expected results. The flow editor merges
    those on its own, so everything else has to go through another branch and its review."""
    if not branch.startswith("flow/"):
        return []
    results = re.compile(rf"expected/brain/(pools|{ID}/{VERSION})\.json")
    changed = {p for p in base.keys() | head.keys() if base.get(p) != head.get(p)} | modes.keys()
    return [f"{p}: a flow/* branch changes only flow versions, their expected results and {features.NEEDS}, as plain files"
            for p in sorted(changed)
            if not (FLOW_PATH.fullmatch(p) or results.fullmatch(p) or p == features.NEEDS) or modes.get(p, "100644") not in ("100644", "000000")]


def changed_modes(root: Path, base: str) -> dict[str, str]:
    """The git mode now (000000: gone) of each tracked path that differs from `base`, links and submodules too."""
    raw = git(root, "diff", "--raw", "-z", "--no-renames", "--no-ext-diff", "--ignore-submodules=none", base, "--").decode("utf-8").split("\0")
    return {path: meta.split()[1] for meta, path in zip(raw[::2], raw[1::2])}


# Desktop reads shared/ and local/ from one store, so one run of its check covers both.
DESKTOP = ("shared", "local")


def changed_tiers(base: Tree, head: Tree, tiers=("brain", "lite")) -> list[str]:
    changed = {p for p in base.keys() | head.keys() if base.get(p) != head.get(p)}
    if any(p in ("flows.json", features.REGISTRY) or p.startswith(("tools/", ".github/", "examples/flows/")) for p in changed):
        found = list(tiers)
    else:
        found = [t for t in tiers if any(p.startswith((t + "/", f"expected/{t}/")) for p in changed)]
        if held.FILE in changed and "lite" in tiers and "lite" not in found:  # the Lite store check deploys the holds too
            found.append("lite")
    return [t for t in found if not (t == "local" and "shared" in found)]


# --- product checks -----------------------------------------------------------

def run(cmd: list[str], cwd: Path, **env: str) -> None:
    print("+", " ".join(cmd), file=sys.stderr, flush=True)
    exe = shutil.which(cmd[0])
    if not exe:
        raise SystemExit(f"{cmd[0]} is not installed")
    subprocess.run([exe, *cmd[1:]], cwd=cwd, env={**os.environ, **env}, stdout=sys.stderr, check=True)


def place(tree: Tree, tier: str, target: Path) -> None:
    for path, data in tree.items():
        m = FLOW_PATH.fullmatch(path)
        if m and m[1] == tier:
            f = target / m[2] / f"{m[3]}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)


class ResultsDiffer(subprocess.CalledProcessError):
    """Nothing is wrong except that expected results are missing or different."""


def build_runner(clone: Path) -> None:
    run(["dotnet", "build", "apps/tamma-elsa/tools/Tamma.FlowRunner", "--nologo", "-v", "quiet", "-c", "Release", "-o", str(clone / "runner")], clone)


def check_brain(clone: Path, base: Tree, head: Tree, released: bool, record: bool = False, part: str = "") -> None:
    definitions = clone / "apps/tamma-elsa/flows/brain/definitions"
    shutil.rmtree(definitions, ignore_errors=True)
    place(head, "brain", definitions)
    if part not in ("", "checks"):
        build_runner(clone)
        return check_brain_results(clone, definitions, record, part)
    # The update switch only rewrites files generated from the flows; every rule still runs.
    run(["dotnet", "test", "apps/tamma-elsa/tests/Tamma.Activities.Tests", "--nologo", "--filter",
         "FullyQualifiedName~Tamma.Activities.Tests.BrainCell.BrainFlows"], clone,
        TAMMA_UPDATE_BRAIN_FLOWS="1", TAMMA_FLOW_DEFINITIONS=str(definitions))  # named, the folder has to have flows
    runner = clone / "apps/tamma-elsa/tools/Tamma.FlowRunner"
    if released and not runner.is_dir():
        print("brain: this release has no flow runner; dry runs at main only", file=sys.stderr)
        return
    build_runner(clone)
    for old, new in to_run(base, head, "brain"):
        dry_run(clone, definitions, old, new)
    if not released:  # the expected results are those of main; another commit's engine may word things differently
        check_brain_results(clone, definitions, record, part)


def check_brain_results(clone: Path, definitions: Path, record: bool, part: str) -> None:
    wrong, different, notes = brain_scenarios.check(["dotnet", str(clone / "runner/Tamma.FlowRunner.dll")], definitions,
                                                    ROOT / "expected/brain", ROOT / "actual/brain", record, part,
                                                    step_outputs.load_readings())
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


def dry_run(clone: Path, definitions: Path, old: str | None, new: str) -> None:
    def runner(what: str, *args: str) -> subprocess.CompletedProcess:
        cmd = ["dotnet", str(clone / "runner/Tamma.FlowRunner.dll"), *args]
        try:
            return subprocess.run(cmd, cwd=clone, capture_output=True, timeout=300)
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
        listed = set((json.loads(Path(file(new)).read_bytes()).get("requires") or {}).get("flows") or {})
        ran = (started(r.stdout) | started(f.stdout)) - {new.split("/")[1]}
        if ran != listed:  # a cell refuses the first kind; the second is untested, or should not be listed
            print(f"{what}: started but not in requires.flows: {sorted(ran - listed)}; listed but never started: "
                  f"{sorted(listed - ran)}", file=sys.stderr)
            raise subprocess.CalledProcessError(1, "dry-run")
    if not old or end == "not_a_root":
        return
    what = f"replay {old} against {new}"
    r = runner(what, "dry-run", "--definition", file(old))
    if (r.returncode, last_event(r.stdout, "run.finished").get("status")) != (0, "finished"):
        # No full recording to compare with. (One that ended at an escalation is full.) The new version may be the fix for exactly this, so it is not held back.
        print(f"{what}: not possible, {old} does not finish a dry run itself", file=sys.stderr)
        return
    recording = clone / "recording.jsonl"
    recording.write_bytes(r.stdout)
    r = runner(what, "replay", "--definition", file(old), "--recording", str(recording), "--against", file(new))
    differences = replay_differences(r.returncode, r.stdout)
    if differences is None:
        failed(what, r)
    # A new version may well behave differently, so differences are shown and do not fail the check.
    print(f"{what}: {differences} differences", file=sys.stderr)


EXAMPLE_KEY = "example-only:" + "A" * 42 + "E"  # signs nothing real


def check_lite(clone: Path, base: Tree, head: Tree, released: bool) -> None:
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
                             cwd=clone, stdout=subprocess.PIPE, check=True).stdout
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
    r = subprocess.run(cmd, cwd=clone, stdout=subprocess.PIPE)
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
    out = subprocess.run([*tamma(clone), "flow", "engine", "--json"], cwd=clone, stdout=subprocess.PIPE, check=True).stdout
    return {"engine": str(json.loads(out)["engineApiVersion"])}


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
    released commit (flows.json), the pins in engine-features.json are what it offers: a deploy has only the pins.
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
        else:
            wrong += features.pin_problems(tier, features.registry(head), offer_of(tier, clone))
    for w in wrong:
        print(w, file=sys.stderr)
    if wrong:
        raise subprocess.CalledProcessError(1, "engine")


def runs(released: str, main: str) -> list[tuple[str, str]]:
    """The checkouts to check at. main is always one: it is the run that sees every version."""
    return ([("released", released)] if released != main else []) + [("main", main)]


def remote_main(repository: str) -> str:
    return git(ROOT, "ls-remote", "--exit-code", f"https://github.com/{repository}", "refs/heads/main").decode().split()[0]


def product_check(tier: str, source: Path, commit: str, released: bool, base: Tree, head: Tree, **options) -> dict:
    """The status of a product's checks, for the report."""
    with tempfile.TemporaryDirectory(prefix="flows-check-", ignore_cleanup_errors=True) as tmp:
        clone = Path(tmp).resolve() / "product"  # macOS temp folders are links, and .NET mixes up the two names
        try:
            run(["git", "clone", "-q", "--no-checkout", str(source.resolve()), str(clone)], ROOT)
            run(["git", "checkout", "-q", "--detach", commit], clone)
            if released:
                # It must still be able to pick an older version. main has to take every version.
                offer = offer_of(tier, clone)
                base, head = runnable(base, tier, offer), runnable(head, tier, offer)
            if options.get("part", "") in ("", "checks"):
                engine_checks(tier, clone, commit, base, head)
            CHECKS[tier](clone, base, head, released, **options)
            return {"status": "passed", "only_results_differ": False}
        except subprocess.CalledProcessError as e:
            print(f"{tier}: failed with exit {e.returncode}", file=sys.stderr)
            return {"status": "failed", "only_results_differ": isinstance(e, ResultsDiffer)}


def ci_jobs(tiers: list[str], head: Tree, mains: dict[str, str]) -> list[dict]:
    """The product checks that apply, split so that they can run side by side: the runs of each Brain version, and the
    rest. Each names its product's main commit, so that all of them, and a later re-run, check the same one."""
    jobs: list[dict] = []
    for tier in tiers:
        jobs.append({"tier": tier, "product": "released", "part": ""})
        jobs.append({"tier": tier, "product": "main", "part": "checks" if tier == "brain" else ""})
        if tier == "brain":
            found = sorted(p for p in map(parts, head) if p and p[0] == tier)
            jobs += [{"tier": tier, "product": "main", "part": f"{flow}@{'.'.join(map(str, v))}"} for _, flow, v in found]
    return [{"n": n, **job, "main": mains[job["tier"]]} for n, job in enumerate(jobs)]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--tooling", action="append", default=[], metavar="TIER=DIR")
    ap.add_argument("--branch", default="", help="the branch this is for; one named flow/* may only change flows")
    ap.add_argument("--structure-only", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--record", action="store_true", help="rewrite expected/brain/ from what the flows do at tamma's main")
    ap.add_argument("--only", choices=sorted(CHECKS), help="run one tier's product checks (for CI, which splits them)")
    ap.add_argument("--product", choices=("released", "main"), help="with --only: check at this commit alone (for CI)")
    ap.add_argument("--main", default="", metavar="COMMIT", help="with --only: the product's main, instead of its clone's origin/main (for CI)")
    ap.add_argument("--part", default="", help="with --only brain --product main: the runs of one version, as id@version, or \"checks\" for the rest (for CI)")
    ap.add_argument("--desktop", default="", metavar="DIR", help="a tamma-desktop clone: check approvals against its action matrix")
    ap.add_argument("--jobs", action="store_true", help="print the product checks that apply, as the jobs CI runs side by side")
    a = ap.parse_args(argv)
    tooling = dict(t.partition("=")[::2] for t in a.tooling)
    for one, other in (DESKTOP, DESKTOP[::-1]):  # one clone of tamma-desktop checks both
        if one in tooling:
            tooling.setdefault(other, tooling[one])
    if a.product and not (a.only and a.only in tooling):
        ap.error("--product needs --only TIER and its --tooling")
    if a.main and not a.only:
        ap.error("--main needs --only TIER")
    if a.part and (a.only, a.product) != ("brain", "main"):
        ap.error("--part needs --only brain --product main")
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
    applies = changed_tiers(base, head, tiers)
    if a.only in DESKTOP and set(applies) & set(DESKTOP):  # one check covers both
        applies = [a.only if t in DESKTOP else t for t in applies]
    if a.only:
        if a.only not in applies and not a.record:
            ap.error(f"--only {a.only}: no check of it applies to this change")
        applies = [a.only]
    if a.part not in ("", *(j["part"] for j in ci_jobs(["brain"], head, {"brain": ""}))):
        ap.error(f"--part {a.part}: no such version")
    if a.jobs:
        print(json.dumps(ci_jobs(applies, head, {t: remote_main(layout["sources"][t]["tooling"]["repository"]) for t in applies})))
        return 0

    found = problems(base, head, tiers) + beyond_a_publish(a.branch, base, head, changed_modes(ROOT, a.base))
    found += held.problems(head, base)
    for n in held.stale(head):
        print(f"note  {n}", file=sys.stderr)
    desktop = a.desktop or next((tooling[t] for t in DESKTOP if t in tooling and (Path(tooling[t]) / approvals.MATRIX).exists()), "")
    if desktop:
        failed, notes = approval_problems(base, head, approvals.load_matrix(Path(desktop)))
        found += failed
        for n in notes:
            print(f"note  {n}", file=sys.stderr)
    failed, notes = verdict_problems(base, head)
    found += failed
    for n in notes:
        print(f"note  verdicts: {n}", file=sys.stderr)
    failed, step_notes = step_output_problems(base, head, step_outputs.load_readings())
    found += failed
    for n in step_notes:
        print(f"note  step outputs: {n}", file=sys.stderr)
    checks = []
    for tier in applies:
        tool = layout["sources"][tier]["tooling"]
        if tier in tooling:
            main_commit = a.main or git(Path(tooling[tier]), "rev-parse", "refs/remotes/origin/main").decode().strip()
            todo = runs(tool["released"], main_commit)
        else:
            todo = [("released", tool["released"])]
        if a.product:
            todo = [t for t in todo if t[0] == a.product]
            if not todo:
                print(f"{tier}: the released commit is main, which has its own run", file=sys.stderr)
        for product, commit in todo:
            result = {"status": "not_run", "only_results_differ": False}
            # No point in running a product's checks on files already known to be wrong.
            if not a.structure_only and tier in tooling and not found:
                result = product_check(tier, Path(tooling[tier]), commit, product == "released", base, head,
                                       **({"record": a.record, "part": a.part} if tier == "brain" else {}))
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
                          "problems": found, "step_output_notes": step_notes, "product_checks": checks}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

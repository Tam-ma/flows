"""What is where in this repository: paths, identity and engine requirements of a flow version."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ("shared", "local", "brain", "lite")
# Spelled out again here, so one wrong line in flows.json cannot drop a store or make a private one public.
TARGETS = {
    # prompt_path: the `path` a prompt's index entry gives. "named": prompts/<role>/<action>.md, the one path Desktop
    # 0.1.70 takes (flow_store.rs prompt_entry), its object written over on each change; the sha256 object is kept and
    # listed in `versioned_path`. "content": prompts/<role>/<action>/<sha256>.md, the one Lite takes (tamma-brain
    # flow_store.rs prompt_entry_ok refuses the whole index otherwise).
    "desktop": {"sources": ["shared", "local"], "bucket": "tamma-flows-desktop", "public": "flows.tamma.dev",
                "prompt_path": "named"},
    "lite": {"sources": ["lite"], "bucket": "tamma-flows-lite", "prompt_path": "content"},
    "brain": {"sources": ["brain"], "bucket": "tamma-flows-brain", "prompt_path": "content"},
}
ID = r"[a-z0-9]+(?:[._-][a-z0-9]+)*"
NUM = r"(?:0|[1-9][0-9]*)"
VERSION = rf"{NUM}\.{NUM}\.{NUM}"
FLOW_PATH = re.compile(rf"({'|'.join(SOURCES)})/({ID})/({VERSION})\.json")
Tree = dict[str, bytes]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def semver(text: str) -> tuple[int, ...]:
    return tuple(map(int, text.split(".")))


def load_layout(root: Path = ROOT) -> dict:
    layout = json.loads((root / "flows.json").read_text("utf-8"))
    check_layout(layout)
    return layout


def check_layout(layout: dict) -> None:
    if layout["layout_version"] != 1 or any(layout["sources"][s]["path"] != s for s in SOURCES):
        raise SystemExit("flows.json: unknown layout")
    if layout["sources"]["shared"]["tooling"] != layout["sources"]["local"]["tooling"]:
        raise SystemExit("flows.json: shared and local are checked together, so their tooling is the same")
    for s in SOURCES:
        tool = layout["sources"][s]["tooling"]
        extra = set(tool) - {"repository", "released"} - ({"next"} if s == "brain" else set())
        if extra:
            raise SystemExit(f"flows.json: {s} tooling has {', '.join(sorted(extra))}; only Brain's may have next")
        if "next" in tool and not (isinstance(tool["next"], str) and re.fullmatch(r"[0-9a-f]{40}", tool["next"])):
            raise SystemExit("flows.json: brain's next is a full tamma commit, 40 lowercase hex digits")
    said = ("read_by_product", "note")  # not settings: what the flow editor tells a person after a publish
    if {t: {k: v for k, v in d.items() if k not in said} for t, d in layout["targets"].items()} != TARGETS:
        raise SystemExit("flows.json: targets must be the ones tools/layout.py lists")
    for t, d in layout["targets"].items():
        read, note = (d.get(k) for k in said)
        if not (read is True and "note" in d and note is None or read is False and isinstance(note, str) and note.strip()):
            raise SystemExit(f"flows.json: {t} needs read_by_product, and a note exactly when it is false")


def identity(source: str, doc: dict):
    if source == "brain":
        return doc.get("definitionId"), (doc.get("customProperties") or {}).get("tamma:flowVersion")
    if source == "lite":
        return doc.get("pack_id"), doc.get("version")
    return doc.get("id"), doc.get("version")


def requires(source: str, doc: dict) -> dict[str, str]:
    """`{"engine": ">=3"}`: the lowest product versions that can run it. Empty when the file declares none.

    A Lite pack needs the highest of what its playbooks need.
    """
    if source != "lite":
        engine = (doc.get("requires") or {}).get("engine")
        return {"engine": engine} if engine else {}
    flows = doc.get("workflows") or []
    best: dict[str, str] = {}
    for flow in flows.values() if isinstance(flows, dict) else flows:
        for what, need in (flow.get("requires") or {}).items():
            if what not in best or minimum(need) > minimum(best[what]):
                best[what] = need
    return best


def minimum(need: str) -> tuple[int, ...]:
    """Comparable with `offered`: numbers part by part, a missing part counting as 0."""
    m = re.fullmatch(r">=([0-9]+(?:\.[0-9]+)*)", need)
    if not m:
        raise ValueError(f"{need!r} is not >=N")
    return offered(m[1])


def offered(version: str) -> tuple[int, ...]:
    nums = list(semver(version))
    while nums and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


def meets(product: dict[str, str], needs: dict[str, str]) -> bool:
    return all(k in product and offered(product[k]) >= minimum(need) for k, need in needs.items())


# Inside a git hook, `git rebase --exec` and some harnesses, GIT_DIR, GIT_WORK_TREE, GIT_INDEX_FILE and the like
# are set, and git then ignores -C and the working folder: a test's `git init tmp` would write core.worktree into
# this repository's config, and its commits would land here. No command these tools run gets any GIT_* variable but
# these, which only say how to ask for a password.
GIT_KEEP = frozenset({"GIT_TERMINAL_PROMPT", "GIT_ASKPASS", "GIT_SSH_COMMAND"})


def clean_env(**more: str) -> dict[str, str]:
    """os.environ without the GIT_* variables that point git at some other repository, plus `more`."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in GIT_KEEP}, **more}


def run_git(root: Path | str, *args: str, **kw) -> subprocess.CompletedProcess:
    """git in `root`, and only there."""
    return subprocess.run(["git", "-C", str(root), *args], env=clean_env(), **kw)


def git(root: Path, *args: str) -> bytes:
    r = run_git(root, *args, capture_output=True)
    if r.returncode:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def _names(raw: bytes) -> list[str]:
    return [n for n in raw.decode("utf-8").split("\0") if n]


def commit_tree(root: Path, rev: str) -> Tree:
    return {p: git(root, "show", f"{rev}:{p}") for p in _names(git(root, "ls-tree", "-rz", "--name-only", rev))}


def work_tree(root: Path) -> Tree:
    tree = {}
    for p in _names(git(root, "ls-files", "-coz", "--exclude-standard")):
        f = root / p
        if f.is_symlink():
            raise SystemExit(f"{p}: symbolic links are not allowed here")
        if f.is_file():
            tree[p] = f.read_bytes()
    return tree

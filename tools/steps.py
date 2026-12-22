"""Steps shared by flow versions of different tiers: one source of their text, so two designs cannot drift apart.

A source is steps/<name>.json:
    {"about": "...", "targets": ["brain/<id>/<version>.json", "local/<id>/<version>.json", ...],
     "steps": {"<stage_id>": {"role": "...", "prompt": {"role": "...", "action": "..."}, "brief": "..."}}}

Each target that is in the tree has a stage for every step: in a Brain version, on its catalog specs (each of them, as
tamma's validator reads them); in a shared or local version, in its stages. That stage
- has the step's role;
- has a brief (Brain: plain, or the fill text) that starts with the step's brief: what follows is the tier's own text,
  such as the results it reports and where it routes;
- names the step's prompt. While that prompt cannot yet be sent as a step's method (tools/prompts.py: method_passes),
  the stage may name none, but never another.

A source's brief holds no { or }: Brain refuses a brace in a brief that is not a placeholder, and a placeholder is the
tier's own text. Findings name paths, stage ids and prompt names, never a brief.
"""
from __future__ import annotations

import json
import re

import features
import prompts

SOURCE = re.compile(r"steps/[a-z0-9][a-z0-9.-]*\.json")
TARGET = re.compile(r"(brain|shared|local)/[^/]+/\d+\.\d+\.\d+\.json")
STAGE_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")
NAME = re.compile(r"[a-z0-9_-]{1,64}")

Tree = dict  # path -> bytes


def sources(tree: Tree) -> list[str]:
    return sorted(p for p in tree if SOURCE.fullmatch(p))


def ready(tree: Tree, ref: dict) -> bool:
    """Whether a prompt and its role's _system can be sent as a step's method in this tree."""
    files = (prompts.prompt_file(ref["role"], prompts.SYSTEM), prompts.prompt_file(ref["role"], ref["action"]))
    return all(f in tree and prompts.method_passes(f, tree[f]) for f in files)


def stages_of(path: str, doc: dict) -> list[list[dict]]:
    """The stage lists of a target: one per Brain catalog spec, or the version's own."""
    if path.startswith("brain/"):
        lists = [spec.get("stages") for spec in features.catalog_specs(doc)]
    else:
        lists = [doc.get("stages")]
    return [[s for s in ss if isinstance(s, dict)] for ss in lists if isinstance(ss, list)]


def brief_text(stage: dict) -> str | None:
    b = stage.get("brief")
    if isinstance(b, dict):
        b = b.get("fill")
    return b if isinstance(b, str) else None


def source_problems(path: str, doc) -> list[str]:
    if not isinstance(doc, dict) or not isinstance(doc.get("targets"), list) or not isinstance(doc.get("steps"), dict):
        return [f"{path}: an object with targets (a list of flow version paths) and steps (stage id -> step)"]
    out = [f"{path}: target {n} is not brain|shared|local/<id>/<major.minor.patch>.json"
           for n, t in enumerate(doc["targets"], 1) if not (isinstance(t, str) and TARGET.fullmatch(t))]
    for n, (sid, step) in enumerate(doc["steps"].items(), 1):
        where = f"{path}: step {sid}" if isinstance(sid, str) and STAGE_ID.fullmatch(sid) else f"{path}: step {n}"
        if not isinstance(step, dict):
            out.append(f"{where}: is not an object")
            continue
        if not (isinstance(step.get("role"), str) and NAME.fullmatch(step["role"])):
            out.append(f"{where}: role is a name of a-z, 0-9, - and _")
        if not (isinstance(step.get("brief"), str) and step["brief"].strip()):
            out.append(f"{where}: brief is text")
        elif "{" in step["brief"] or "}" in step["brief"]:
            out.append(f"{where}: brief holds a brace: placeholders are the tier's own text")
        ref = step.get("prompt")
        if ref is not None and not (isinstance(ref, dict) and set(ref) == {"role", "action"}
                                    and all(isinstance(ref[k], str) and NAME.fullmatch(ref[k]) for k in ref)):
            out.append(f"{where}: prompt is (role, action), each a name of a-z, 0-9, - and _")
    return out


def problems(tree: Tree) -> list[str]:
    out = []
    for path in sources(tree):
        try:
            doc = json.loads(tree[path])
        except ValueError:
            out.append(f"{path}: not valid JSON")
            continue
        found = source_problems(path, doc)
        if found:
            out += found
            continue
        for target in doc["targets"]:
            if target not in tree:
                continue  # checked once it is here
            try:
                flow = json.loads(tree[target])
            except ValueError:
                continue  # check.py says what is wrong with the file
            if not isinstance(flow, dict):
                continue
            for stages in stages_of(target, flow):
                by_id = {s.get("stage_id"): s for s in stages}
                for sid, step in doc["steps"].items():
                    s = by_id.get(sid)
                    if s is None:
                        out.append(f"{target}: has no stage {sid}, which {path} shares")
                        continue
                    if s.get("role") != step["role"]:
                        out.append(f"{target}: stage {sid}: its role is not the one {path} gives")
                    text = brief_text(s)
                    if text is None or not text.startswith(step["brief"]):
                        out.append(f"{target}: stage {sid}: its brief does not start with the text of {path}")
                    ref = step.get("prompt")
                    if ref is None:
                        if "prompt" in s:
                            out.append(f"{target}: stage {sid}: names a prompt, and {path} gives none")
                    elif "prompt" in s:
                        if s["prompt"] != ref:
                            out.append(f"{target}: stage {sid}: names a prompt other than the one {path} gives")
                    elif ready(tree, ref):
                        out.append(f"{target}: stage {sid}: names no prompt; {path} gives {ref['role']}/{ref['action']}")
    return list(dict.fromkeys(out))

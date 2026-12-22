"""Steps shared by flow versions of different tiers: one source of their text, so two designs cannot drift apart.

A source is steps/<name>.json:
    {"about": "...", "targets": ["brain/<id>/<version>.json", "local/<id>/<version>.json", ...],
     "steps": {"<stage_id>": {"role": "...", "prompt": {"role": "...", "action": "..."}, "brief": "..."}}}

Every file under steps/ is a source and is named steps/<name>.json. A source lists two or more targets, each once, and
at least one step. A step id is a stage id, and a step names a prompt as prompts/ names them.

Each target that is in the tree has stages the check can read (a Brain version: on every catalog spec), and a stage, once,
for every step: in a Brain version, on its catalog specs (each of them, as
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

SOURCE = re.compile(r"steps/[a-z0-9][a-z0-9._-]*\.json")
TARGET = re.compile(r"(brain|shared|local)/[^/]+/\d+\.\d+\.\d+\.json")
NAME = re.compile(r"[a-z0-9_-]{1,64}")

Tree = dict  # path -> bytes


def sources(tree: Tree) -> list[str]:
    """Every file under steps/: each one is a source, and one not named steps/<name>.json fails."""
    return sorted(p for p in tree if p.startswith("steps/"))


def ready(tree: Tree, ref: dict) -> bool:
    """Whether a prompt and its role's _system can be sent as a step's method in this tree."""
    files = (prompts.prompt_file(ref["role"], prompts.SYSTEM), prompts.prompt_file(ref["role"], ref["action"]))
    return all(f in tree and prompts.method_passes(f, tree[f]) for f in files)


def stages_of(path: str, doc: dict) -> list[list[dict]] | None:
    """The stage lists of a target: one per Brain catalog spec, or the version's own. None when one cannot be read."""
    lists = [spec.get("stages") for spec in features.catalog_specs(doc)] if path.startswith("brain/") else [doc.get("stages")]
    if not lists or not all(isinstance(ss, list) for ss in lists):
        return None
    return [[s for s in ss if isinstance(s, dict)] for ss in lists]


def brief_text(stage: dict) -> str | None:
    b = stage.get("brief")
    if isinstance(b, dict):
        b = b.get("fill")
    return b if isinstance(b, str) else None


def prompt_ok(ref) -> bool:
    return (isinstance(ref, dict) and set(ref) == {"role", "action"} and isinstance(ref["role"], str)
            and isinstance(ref["action"], str) and re.fullmatch(prompts.ROLE, ref["role"]) is not None
            and re.fullmatch(prompts.ACTION, ref["action"]) is not None)


def source_problems(path: str, doc) -> list[str]:
    if not isinstance(doc, dict) or not isinstance(doc.get("targets"), list) or not isinstance(doc.get("steps"), dict):
        return [f"{path}: an object with targets (a list of flow version paths) and steps (stage id -> step)"]
    targets = doc["targets"]
    out = [f"{path}: target {n} is not brain|shared|local/<id>/<major.minor.patch>.json"
           for n, t in enumerate(targets, 1) if not (isinstance(t, str) and TARGET.fullmatch(t))]
    if len(targets) != len({json.dumps(t) for t in targets}):
        out.append(f"{path}: a target is listed more than once")
    if len(targets) < 2:
        out.append(f"{path}: lists at least two targets: a source is text that more than one flow version shares")
    if not doc["steps"]:
        out.append(f"{path}: shares no step")
    for n, (sid, step) in enumerate(doc["steps"].items(), 1):
        if not features.is_stage_id(sid):
            out.append(f"{path}: step {n}: its id is not a stage id")
            continue
        where = f"{path}: step {sid}"
        if not isinstance(step, dict):
            out.append(f"{where}: is not an object")
            continue
        if not (isinstance(step.get("role"), str) and NAME.fullmatch(step["role"])):
            out.append(f"{where}: role is a name of a-z, 0-9, - and _")
        if not (isinstance(step.get("brief"), str) and step["brief"].strip()):
            out.append(f"{where}: brief is text")
        elif "{" in step["brief"] or "}" in step["brief"]:
            out.append(f"{where}: brief holds a brace: placeholders are the tier's own text")
        if not prompt_ok(step.get("prompt")):
            out.append(f"{where}: prompt is (role, action), named as prompts/ names them")
    return out


def problems(tree: Tree) -> list[str]:
    out = []
    for path in sources(tree):
        if not SOURCE.fullmatch(path):
            out.append(f"{path}: only steps/<name>.json belongs in steps/ (a name of a-z, 0-9, ., _ and -)")
            continue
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
            lists = stages_of(target, flow) if isinstance(flow, dict) else None
            if lists is None:
                out.append(f"{target}: has no stages {path} can be checked against")
                continue
            for stages in lists:
                ids = [s.get("stage_id") for s in stages if features.is_stage_id(s.get("stage_id"))]
                out += [f"{target}: stage {sid} comes more than once" for sid in sorted({i for i in ids if ids.count(i) > 1})
                        if sid in doc["steps"]]
                by_id = {s["stage_id"]: s for s in stages if features.is_stage_id(s.get("stage_id"))}
                for sid, step in doc["steps"].items():
                    s = by_id.get(sid)
                    if s is None:
                        out.append(f"{target}: has no stage {sid}, which {path} shares")
                        continue
                    if ids.count(sid) > 1:
                        continue
                    if s.get("role") != step["role"]:
                        out.append(f"{target}: stage {sid}: its role is not the one {path} gives")
                    text = brief_text(s)
                    if text is None or not text.startswith(step["brief"]):
                        out.append(f"{target}: stage {sid}: its brief does not start with the text of {path}")
                    ref = step["prompt"]
                    if "prompt" in s:
                        if s["prompt"] != ref:
                            out.append(f"{target}: stage {sid}: names a prompt other than the one {path} gives")
                    elif ready(tree, ref):
                        out.append(f"{target}: stage {sid}: names no prompt; {path} gives {ref['role']}/{ref['action']}")
    return list(dict.fromkeys(out))

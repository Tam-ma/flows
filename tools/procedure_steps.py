"""The procedure facts of each Brain version, kept beside the flow and never in it.

A step behind an approval that runs the project's recorded procedure, and the separate later step that confirms its
live result, are told apart by two facts (tools/standard.py reads them):
  - `by_procedure` on the procedure step: the action it does by the recorded procedure;
  - `confirms` on the live check: the stage id of the procedure step whose live result it confirms.
They are no stage fields: tamma refuses a stage field it does not know (tools/stage_fields.py), so the published flow
keeps only what the engine knows, and procedure-steps.json keeps the facts:

  {"schema": "flows.procedure-steps.v1",
   "flows": {"<flow>": {"<version>": {"<stage id>": {"by_procedure": "<action>"} | {"confirms": "<stage id>"}}}}}

Each version named is a Brain version here, each stage one of its stages, and a confirms names a procedure step of
the same version. A published version's facts never change, as its file does not: a new version carries new facts.
The file is not deployed (only flow files are, tools/deploy.py). procedures.json, the actions done by a recorded
procedure at all, is a separate file.
"""
from __future__ import annotations

import json

from features import catalog_specs
from layout import Tree

FILE = "procedure-steps.json"
SCHEMA = "flows.procedure-steps.v1"
FACTS = ("by_procedure", "confirms")


class Invalid(Exception):
    pass


def read(tree: Tree) -> dict:
    """{flow: {version: {stage: {fact: value}}}}, its shape checked. A tree without the file has no facts."""
    if FILE not in tree:
        return {}
    try:
        doc = json.loads(tree[FILE])
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    if not (isinstance(doc, dict) and set(doc) == {"schema", "flows"} and doc["schema"] == SCHEMA):
        raise Invalid(f'{FILE}: {{"schema": "{SCHEMA}", "flows": {{...}}}}')
    flows = doc["flows"]
    if not (isinstance(flows, dict) and all(isinstance(v, dict) and all(isinstance(s, dict) for s in v.values())
                                            for v in flows.values())
            and all(isinstance(f, dict) for v in flows.values() for s in v.values() for f in s.values())):
        raise Invalid(f"{FILE}: flows maps a flow to its versions, each version its stages, each stage its facts")
    return flows


def of(tree: Tree, flow, version) -> dict:
    """The facts of one version, {stage: {fact: value}}; none when there are none or the file is not readable."""
    try:
        return read(tree).get(flow, {}).get(version, {})
    except Invalid:
        return {}


def _stages(tree: Tree, flow: str, version: str) -> set | None:
    raw = tree.get(f"brain/{flow}/{version}.json")
    if raw is None:
        return None
    try:
        doc = json.loads(raw)
    except ValueError:
        return set()
    return {s.get("stage_id") for spec in catalog_specs(doc) for s in spec.get("stages") or [] if isinstance(s, dict)}


def problems(base: Tree, head: Tree) -> list[str]:
    try:
        flows = read(head)
        before = read(base)
    except Invalid as e:
        return [str(e)]
    out = []
    for flow, versions in flows.items():
        for version, stages in versions.items():
            at = f"{FILE}: {flow} {version}"
            there = _stages(head, flow, version)
            if there is None:
                out.append(f"{at}: no such Brain version (brain/{flow}/{version}.json)")
                continue
            for sid, facts in stages.items():
                if sid not in there:
                    out.append(f"{at}: {sid} is no stage of that version")
                elif not facts or set(facts) - set(FACTS) or not all(isinstance(v, str) and v for v in facts.values()):
                    out.append(f"{at}: {sid}: by_procedure names an action, confirms a stage")
                elif len(facts) > 1:
                    out.append(f"{at}: {sid} is a procedure step or a live check, never both")
                elif "confirms" in facts and "by_procedure" not in stages.get(facts["confirms"], {}):
                    out.append(f"{at}: {sid} confirms {facts['confirms']}, which runs no procedure (by_procedure)")
    # A published version keeps its facts, as it keeps its file.
    published = {p for p in base if p.startswith("brain/") and p.endswith(".json")}
    for path in sorted(published):
        parts = path[len("brain/"):-len(".json")].split("/")
        if len(parts) != 2 or path not in head:
            continue
        flow, version = parts
        if before.get(flow, {}).get(version, {}) != flows.get(flow, {}).get(version, {}):
            out.append(f"{FILE}: {flow} {version} is published: its procedure facts must not change; add a new version")
    return out

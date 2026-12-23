"""The route-walker findings that published versions are known to have, by flow, version and stage.

The walker rules (tools/standard.py: stops, acceptance, nothing, question, orchestrator, unknown, merge, draft) came after many
versions were published. The newest published version of a flow is checked too: each walker finding it has must be
listed here, and each entry here must still be one of its findings. A new version or a new flow is never listed: its
findings fail. When a new version of a listed flow arrives, the old version is no longer the one checked, so its
entries go in the same change. The list only shrinks:

  {"schema": "flows.known-findings.v2",
   "flows": {"<flow>": {"<version>": {"<stage_id>": ["<rule>", ...]}}}}

A finding of a rule that could not read the spec's shape is named at the stage "spec".
"""
from __future__ import annotations

import json
import re

from layout import Tree

FILE = "known-findings.json"
SCHEMA = "flows.known-findings.v2"
RULES = frozenset({"stops", "acceptance", "nothing", "question", "orchestrator", "unknown", "merge", "draft"})
NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
VERSION = re.compile(r"\d+\.\d+\.\d+")

Key = tuple[str, str, str]  # (path, stage, rule)


class Invalid(Exception):
    pass


def read(tree: Tree) -> set[Key]:
    """{(brain/<flow>/<version>.json, stage, rule)}; none when the tree has no file."""
    if FILE not in tree:
        return set()
    try:
        doc = json.loads(tree[FILE])
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    shape = (f'{FILE}: {{"schema": "{SCHEMA}", "flows": {{"<flow>": {{"<version>": {{"<stage_id>": '
             f'[rules of {", ".join(sorted(RULES))}]}}}}}}}}')
    flows = doc.get("flows") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and set(doc) == {"schema", "flows"} and doc["schema"] == SCHEMA
            and isinstance(flows, dict)):
        raise Invalid(shape)
    out = set()
    for flow, versions in flows.items():
        if not (NAME.fullmatch(flow) and isinstance(versions, dict) and versions):
            raise Invalid(shape)
        for version, stages in versions.items():
            if not (VERSION.fullmatch(version) and isinstance(stages, dict) and stages):
                raise Invalid(shape)
            for stage, rules in stages.items():
                if not (isinstance(stage, str) and stage and isinstance(rules, list) and rules
                        and all(r in RULES for r in rules) and len(set(rules)) == len(rules)):
                    raise Invalid(shape)
                out |= {(f"brain/{flow}/{version}.json", stage, r) for r in rules}
    return out


def key(path: str, finding: str) -> Key | None:
    """(path, stage, rule) of a walker finding ("<rule>: <stage>: ..."); None for a finding of another rule."""
    rule, _, rest = finding.partition(": ")
    stage = rest.partition(": ")[0]
    return (path, stage, rule) if rule in RULES and stage else None

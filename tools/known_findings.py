"""The findings of the route-walker rules that some versions are known to have, kept as notes instead of failures.

The walker rules (tools/standard.py: stops, acceptance, nothing, question, orchestrator, unknown) came after many
versions were written. A published version's findings are notes anyway; a new version's are failures, unless
known-findings.json names the version and the rule. It lists the versions whose authors are writing fixed new
versions, so that neither main nor their open pull requests fail meanwhile:

  {"schema": "flows.known-findings.v1", "versions": {"brain/<flow>/<version>.json": ["<rule>", ...]}}

A rule listed for a version the check reads and finds nothing of is stale: take it out. A version that is not in the
tree (it is in an open pull request) is left as it is.
"""
from __future__ import annotations

import json

from layout import Tree

FILE = "known-findings.json"
SCHEMA = "flows.known-findings.v1"
RULES = frozenset({"stops", "acceptance", "nothing", "question", "orchestrator", "unknown"})


class Invalid(Exception):
    pass


def read(tree: Tree) -> dict[str, frozenset]:
    """{path: rules}; none when the tree has no file."""
    if FILE not in tree:
        return {}
    try:
        doc = json.loads(tree[FILE])
    except ValueError as e:
        raise Invalid(f"{FILE}: not valid JSON ({e})")
    v = doc.get("versions") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and set(doc) == {"schema", "versions"} and doc["schema"] == SCHEMA
            and isinstance(v, dict) and all(isinstance(k, str) and k.startswith("brain/") and k.endswith(".json")
                                            and isinstance(r, list) and r and all(x in RULES for x in r)
                                            for k, r in v.items())):
        raise Invalid(f'{FILE}: {{"schema": "{SCHEMA}", "versions": {{"brain/<flow>/<version>.json": '
                      f'[rules of {", ".join(sorted(RULES))}]}}}}')
    return {k: frozenset(r) for k, r in v.items()}


def rule(finding: str) -> str:
    return finding.split(":", 1)[0]

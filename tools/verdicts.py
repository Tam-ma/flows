"""Which Lite review stages can route on a verdict on a real Desktop.

A Lite review stage passes on an approving `review_approved`. A rejection takes `on_revise`, or fails the stage when it
has none. Without a verdict, a v2 run stops and waits for the person (tamma-brain engine.rs `classify`). Released
Desktop reports `review_approved` only for a review operation (tamma-desktop brain_exec.rs, `is_review_operation`):
a turn whose role is exactly `reviewer`, or a directive with `review_vote` or a review `output_schema`. Lite's engine
sends neither of those, so on Lite only a `reviewer` turn has a verdict.

The turn's role is its provider call's. With no `exact_calls`, Brain makes a turn in the stage's role (pack.rs
`default_exact_calls`); with an empty list, Desktop runs one in the directive's role (driver.rs `default_turn`), which is
the stage's. A reviewer turn reports one `review` document (`document_kind`), and Brain fails a receipt that lacks any
required document, so every document the stage requires has to be `review` or take `review` as an alias.

A review stage whose rejection halts the run, like a stage that asks the person to confirm the run's base branch, may be
a person's decision, and is not checked. Every other review stage routes on a verdict. Findings name playbook and stage
ids, roles and document kinds, never a brief.
"""
from __future__ import annotations

REVIEWER = "reviewer"
REPORTS = "review"  # the one document a reviewer turn reports


def routes_on_verdict(stage: dict) -> bool:
    return stage.get("kind") == "review" and stage.get("on_revise") != "halt"


def turn_roles(stage: dict) -> list:
    """The roles of the stage's AI turns, with the defaults Brain and Desktop fill in."""
    calls = stage.get("exact_calls")
    if not calls:  # omitted: Brain's default turn; empty: Desktop's. Both run in the stage's role.
        return [stage.get("role")]
    return [c.get("role") for c in calls if c.get("type") == "provider_turn"]


def stage_findings(stage: dict) -> list[str]:
    """What keeps a review stage that routes on a verdict from getting one on Desktop."""
    if not routes_on_verdict(stage):
        return []
    out = []
    roles = turn_roles(stage)
    if stage.get("role") != REVIEWER:
        out.append(f"its role is {stage.get('role')}, not reviewer")
    if not roles:
        out.append("it has no provider turn")
    elif any(r != REVIEWER for r in roles):
        out.append("its provider turn is not a reviewer turn")
    requires = stage.get("requires") or {}
    documents = requires.get("documents") or []
    aliases = requires.get("document_aliases") or {}
    if not documents:
        out.append("it does not require the review document a reviewer turn reports")
    for kind in documents:
        if kind != REPORTS and REPORTS not in (aliases.get(kind) or []):
            out.append(f"it requires {kind}, which a reviewer turn does not report")
    return out


def findings(doc: dict) -> list[str]:
    """Each review stage of a Lite pack that routes on a verdict a real Desktop never reports for it."""
    out = []
    for wf in doc.get("workflows", []):
        for stage in wf.get("stages", []):
            found = stage_findings(stage)
            if found:
                out.append(f"{wf.get('workflow_id')}: review stage {stage.get('stage_id')} routes on a verdict, but "
                           f"Desktop reports none for it, so every run waits for the person: {'; '.join(found)}")
    return out

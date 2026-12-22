"""Which Lite review stages can route on a verdict on a real Desktop.

A Lite review stage passes on an approving `review_approved` and takes `on_revise` on a rejection. Without one, a v2
run stops and waits for the person (tamma-brain's `classify`: `ReviewApprovalUnknown`). Released Desktop reports
`review_approved` only for a review operation (tamma-desktop crates/tammad/src/brain_exec.rs, `is_review_operation`):
a turn whose role is exactly `reviewer`, or a directive with `review_vote` or a review `output_schema`. Lite's engine
sends neither of those, so on Lite only a `reviewer` turn has a verdict. That turn reports a `review` document
(`document_kind`), so the stage has to require `review`, or it fails every receipt.

A review stage that sends a rejection back to rework (`on_revise` is a goto) is meant to route on a verdict. It needs:
- its role and its provider turn's role to be `reviewer`;
- to require the `review` document.
A review stage whose rejection halts or escalates, like a stage that asks the person to confirm the run's base
branch, may be a person's decision, and is not checked. Findings name playbook and stage ids, never a brief.
"""
from __future__ import annotations

REVIEWER = "reviewer"


def routes_on_verdict(stage: dict) -> bool:
    return stage.get("kind") == "review" and isinstance(stage.get("on_revise"), dict) and "goto" in stage["on_revise"]


def stage_findings(stage: dict) -> list[str]:
    """What keeps a review stage that routes on a verdict from getting one on Desktop."""
    if not routes_on_verdict(stage):
        return []
    out = []
    turns = [c for c in stage.get("exact_calls") or [] if c.get("type") == "provider_turn"]
    if stage.get("role") != REVIEWER:
        out.append(f"its role is {stage.get('role')}, not reviewer")
    if not turns:
        out.append("it has no provider turn")
    elif any(c.get("role") != REVIEWER for c in turns):
        out.append("its provider turn is not a reviewer turn")
    if "review" not in ((stage.get("requires") or {}).get("documents") or []):
        out.append("it does not require the review document a reviewer turn reports")
    return out


def findings(doc: dict) -> list[str]:
    """Each review stage of a Lite pack that routes on a verdict a real Desktop never reports for it."""
    out = []
    for wf in doc.get("workflows", []):
        for stage in wf.get("stages", []):
            found = stage_findings(stage)
            if found:
                out.append(f"{wf.get('workflow_id')}: review stage {stage.get('stage_id')} sends a rejection back to "
                           f"rework, but Desktop reports no verdict for it, so every run waits for the person: "
                           f"{'; '.join(found)}")
    return out

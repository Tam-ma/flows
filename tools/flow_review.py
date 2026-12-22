#!/usr/bin/env python3
"""Owner review of the flow catalog in Lawh, in plain words, with one decision on the hub.

Moved from Tam-ma/tamma-desktop (scripts/flow-review-publish).

Reads:
  - From a clone of Tam-ma/tamma-desktop (--desktop):
      * schemas/flow-catalog.v1.json (120 jobs across 6 areas, 15 canonical roles, unified terminal ends)
      * crates/tamma-decide/src/matrix/action-matrix-v2.toml (shipped action keys, levels and what each does)
      * Local definitions (17): crates/tamma-workflows/src/{engine.rs,local_catalog.rs,repo_hygiene.rs,
        git_commit_push.rs,status_answer.rs}. They are not in this repository yet.
  - From this repository at HEAD (or --flows-repo / --flows-ref), by `git show`:
      * Lite definitions (40): the newest lite/reference/<version>.json
      * Full definitions (120): brain/<id>/<newest version>.json
  - Dry runs, shown on the pages and labelled as dry runs (a stubbed client; nothing was executed):
      * Full: expected/brain/<id>/<the same version>.json, recordings of tamma's Tamma.FlowRunner with a
        stubbed client (`dry_run_elsa_runner`).
      * Lite: --lite-dry-runs <dir>/<workflow_id>.jsonl, the output of
        `tamma-brain-flows run dry-run --definition lite/reference/<newest>.json --workflow <id>`
        (`dry_run_lite_runner`).
  - Real runs: optional --captured-traces-dir (<dir>/{local,lite,full}/<definition_id>.json) from
    tamma-workflows, tamma-brain-flows, or Tamma.FlowRunner. None exist yet.
    NEVER manufactures synthetic/mocked receipts or executed_role values from static definitions.
    A dry run is not real evidence. Any tier entry without a real run counts as pending a real run (with a dry
    run, or with `trace_source: "pending_real_run"` and `trace: null`), which blocks `epic_exit_ready`.
  - review/being-redesigned.json: the flows being redesigned, each with a short note for the owner.
  - Optionally --since-ref: the commit of the last review, to mark the flows whose newest version changed.

Outputs:
  - Trace bundle (--capture-traces, by default review/out/trace-bundle.v1.json, not committed) covering all
    177 tier entries (17 Local + 40 Lite + 120 Full), counting real runs, dry runs and pending real runs
    apart.
  - Self-contained Lawh pages (no external assets, light and dark via data-lawh-mode and the lawh:theme
    message, readable on a phone). Each flow is a <section id="job-<job_id>"> whose visible part is in plain
    words; the technical facts and the dry runs are in its closed "Details". No text is cut short.
      * --split-by-area: the hub (index.html, every flow in one line linking to its area page, and the one
        decision "Use these flows as designed?") and 6 area pages with the flows in full and no decision.
      * otherwise: one page with the hub's list and decision and every flow in full.
  - Per-job status tracker sync (review/status.yaml) recomputing EVERY job's status
    strictly from verified Lawh decision records (`status == "answered"` and `answer.decides == True`) and
    real runs (never dry runs, never trusting previously persisted `done` rows).

The Lawh project (`tamma`), the hub slug (`flow-catalog-review`), the area slugs
(`flow-catalog-review-<area slug>`) and the hub decision key (`use-flows-as-designed`) must not change: the
answers given in Lawh are keyed by them. Answers to the older per-job decisions (`job-<job_id>`) still count.
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover
    try:
        import tomli as tomllib  # the same parser, installed separately on Python 3.10
    except ModuleNotFoundError:
        tomllib = None

# This repository. Brain, Lite and expected/brain/ are read from it by default.
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TRACE_BUNDLE = REPO_ROOT / "review" / "out" / "trace-bundle.v1.json"
DEFAULT_STATUS_FILE = REPO_ROOT / "review" / "status.yaml"

# Inside a clone of Tam-ma/tamma-desktop (--desktop).
DESKTOP_CATALOG = Path("schemas") / "flow-catalog.v1.json"
DESKTOP_ACTION_MATRIX = Path("crates") / "tamma-decide" / "src" / "matrix" / "action-matrix-v2.toml"
DESKTOP_WORKFLOWS_SRC = Path("crates") / "tamma-workflows" / "src"
DESKTOP_WORKFLOW_FILES = ("engine.rs", "local_catalog.rs", "repo_hygiene.rs", "git_commit_push.rs", "status_answer.rs")
# Everything the tool reads from the Desktop clone; CI checks out only these.
DESKTOP_FILES: tuple[Path, ...] = (
    DESKTOP_CATALOG,
    DESKTOP_ACTION_MATRIX,
    *(DESKTOP_WORKFLOWS_SRC / name for name in DESKTOP_WORKFLOW_FILES),
)

CANONICAL_ROLES: tuple[str, ...] = (
    "orchestrator",
    "product_owner",
    "developer",
    "devops",
    "sre",
    "tester",
    "architect",
    "reviewer",
    "pentester",
    "tech_writer",
    "ux_designer",
    "researcher",
    "dba",
    "scrum_master",
    "support",
)
CANONICAL_ROLE_SET = frozenset(CANONICAL_ROLES)

TERMINAL_ENDS: tuple[str, ...] = ("completed", "failed", "cancelled", "halted")
TERMINAL_END_SET = frozenset(TERMINAL_ENDS)

CAPTURED_TRACE_SOURCES: frozenset[str] = frozenset(
    {
        "captured_elsa_runner",
        "captured_lite_runner",
        "captured_local_runner",
    }
)
# Dry runs: a runner with a stubbed client. Shown on the pages, never evidence of a real run.
DRY_RUN_TRACE_SOURCES: frozenset[str] = frozenset({"dry_run_elsa_runner", "dry_run_lite_runner"})
PENDING_TRACE_SOURCE = "pending_real_run"
DRY_RUN_PENDING = "dry run only; real run pending"
DRY_RUN_LABEL = "Dry run (stubbed client, not a real run)"
LITE_DRY_RUN_SCHEMA = "tamma.flow-runner.v1"
# Version 3 labels the expected/brain/ recordings as dry runs; older bundles called them captured.
TRACE_BUNDLE_SCHEMA_VERSION = 3
NOT_SHOWN = "(not shown)"
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Values a trace may carry onto a page; anything else shows as NOT_SHOWN.
KNOWN_RECEIPT_VALUES: frozenset[str] = frozenset(
    {
        "succeeded", "failed", "needs_revision", "blocked", "denied", "skipped", "cancelled", "timed_out", "done",
        "clean", "gaps-found", "secret-staged", "secret-tracked", "staged", "committed", "pushed",
        "nothing-to-commit", "blocked-secret", "not-requested", "proposed", "applied", "nothing-to-propose",
        "proposal-changed",
    }
)
KNOWN_ANSWERS: frozenset[str] = frozenset(
    {
        "approve", "expired", "abort", "decline", "retry", "answer", "tech_debt", "tech_debt_fix_next",
        "known_issue", "known_issue_fix_next", "escalate", "proceed", "change", "more_info", "no_repro",
        "accept", "skip", "needs-human", "reject", "request_changes",
    }
)
KNOWN_LITE_OUTCOMES: frozenset[str] = frozenset({"pass", "fail", "retry", "revise", "blocked", "halt", "escalate", "skip"})
KNOWN_LITE_DECISIONS: frozenset[str] = frozenset(
    {"execute", "complete", "retry", "revise", "halt", "escalate", "await_human", "wait", "skip", "fail"}
)
KNOWN_RUN_OUTCOMES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled", "halted", "paused", "escalated", "blocked"})


def known(value: Any, allowed: frozenset[str]) -> str | None:
    """`value` if it is one of `allowed`, None if absent, NOT_SHOWN otherwise (it might be a path or free text)."""
    if value is None:
        return None
    return value if isinstance(value, str) and value in allowed else NOT_SHOWN
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

LEGACY_ROLE_MAP: dict[str, str] = {
    "orc": "orchestrator",
    "chat": "orchestrator",
    "implementer": "developer",
    "debugger": "developer",
    "repairer": "developer",
    "coder": "developer",
    "senior_developer": "developer",
    "planner": "architect",
    "analyst": "product_owner",
    "triager": "product_owner",
    "security": "pentester",
    "writer": "tech_writer",
    "tech-writer": "tech_writer",
    "ux-designer": "ux_designer",
    "lead": "product_owner",
}

AREA_META: dict[str, dict[str, str]] = {
    "understand_and_design": {
        "title": "Understand & Design",
        "slug": "understand-and-design",
        "description": "Triage, requirements, research, planning, specs, architecture, and UX design.",
    },
    "code_and_test": {
        "title": "Code & Test",
        "slug": "code-and-test",
        "description": "End-to-end delivery, TDD coding, testing suites, refactoring, and coverage gates.",
    },
    "debug_performance_and_databases": {
        "title": "Debug, Performance & Databases",
        "slug": "debug-performance-and-databases",
        "description": "Root-cause debugging, bisect, flake hunting, perf/load tests, and database operations.",
    },
    "review_ship_ops_security_and_support": {
        "title": "Review, Ship, Ops, Security & Support",
        "slug": "review-ship-ops-security-and-support",
        "description": "PR review, git hygiene, releases, incidents, rollbacks, security audits, and support.",
    },
    "devops_sre_and_infrastructure": {
        "title": "DevOps, SRE & Infrastructure",
        "slug": "devops-sre-and-infrastructure",
        "description": "Onboarding, CI/CD, containers, hosting, IaC, SLOs, resilience, and freezes.",
    },
    "docs_team_pm_scrum_and_status": {
        "title": "Docs, Team, PM, Scrum & Status",
        "slug": "docs-team-pm-scrum-and-status",
        "description": "Documentation, diagrams, Scrum ceremonies, project management, and live status answers.",
    },
}

AREA_ORDER: tuple[str, ...] = tuple(AREA_META.keys())

REACH_LABELS: dict[str, str] = {
    "O": "Orchestrator / chat",
    "M": "Manual API / UI",
    "S": "Schedule / webhook / parent",
    "D": "Desktop / Local",
    "A": "Admin Studio",
}

TOOL_TO_ACTION_MAP: dict[str, str] = {
    "read": "fs.read",
    "read_file": "fs.read",
    "grep": "fs.read",
    "glob": "fs.read",
    "search": "fs.read",
    "write": "fs.write",
    "edit": "fs.write",
    "fs_read": "fs.read",
    "fs_write": "fs.write",
    "fs_write_agent_instructions": "fs.write.agent_instructions",
    "fs_write_ci": "fs.write.ci",
    "fs_write_infra": "fs.write.infra",
    "git_read": "git.read",
    "git_commit": "git.commit",
    "git_push": "git.push",
    "git_branch": "git.branch.create",
    "forge_read": "forge.read",
    "tracker_read": "tracker.read",
    "design_read": "design.read",
    "browser_open_local": "browser.open.local",
    "device_simulator_input": "device.simulator.input",
    "shell_run": "shell.run",
    "test_run": "shell.run",
}


def esc(value: Any) -> str:
    """Escape text safely for both HTML text nodes and quoted attributes."""
    return html.escape("" if value is None else str(value), quote=True)


def normalize_role(role: str | None) -> tuple[str | None, str | None]:
    """Return (canonical_role, raw_legacy_alias_if_different)."""
    if not role:
        return None, None
    cleaned = role.strip()
    if cleaned in CANONICAL_ROLE_SET:
        return cleaned, None
    mapped = LEGACY_ROLE_MAP.get(cleaned)
    if mapped:
        return mapped, cleaned
    return cleaned, cleaned


TOML_MISSING = (
    "Reading the action matrix needs a TOML parser: Python 3.11+ (tomllib), "
    "or Python 3.10 with `pip install tomli`."
)


def load_catalog(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_action_matrix(path: Path) -> dict[str, dict[str, Any]]:
    if tomllib is None:
        raise SystemExit(TOML_MISSING)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    actions = [a for a in data.get("action", []) if "id" in a and "level" in a]
    matrix = {
        a["id"]: {
            "id": a["id"],
            "level": int(a["level"]),
            "scope": a.get("scope"),
            "about": a.get("about", ""),
        }
        for a in actions
    }
    # A plain alias (not "tool:" or "effect:", which name what a runtime reports) is the action it names.
    for a in actions:
        for alias in a.get("aliases") or []:
            if isinstance(alias, str) and ":" not in alias and alias not in matrix:
                matrix[alias] = matrix[a["id"]]
    return matrix


def resolve_action_entry(key: str, matrix: dict[str, dict[str, Any]]) -> dict[str, Any]:
    clean = key.strip()
    if clean.startswith("effect:"):
        clean = clean[len("effect:") :]
    if clean in matrix:
        entry = matrix[clean]
        return {"key": entry["id"], "level": entry["level"], "about": entry["about"], "in_matrix": True}
    mapped = TOOL_TO_ACTION_MAP.get(clean)
    if mapped and mapped in matrix:
        entry = matrix[mapped]
        return {"key": entry["id"], "level": entry["level"], "about": entry["about"], "in_matrix": True}
    dotted = clean.replace("_", ".")
    if dotted in matrix:
        entry = matrix[dotted]
        return {"key": entry["id"], "level": entry["level"], "about": entry["about"], "in_matrix": True}
    return {
        "key": clean,
        "level": 101,
        "about": "Gate action not yet listed as a dedicated row in action-matrix-v2.toml (policy.unknown = always ask at level 101).",
        "in_matrix": False,
    }


def _git_show(repo: Path, ref: str, rel_path: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "show", f"{ref}:{rel_path}"],
        text=True,
        stderr=subprocess.PIPE,
    )


def _git_rev_parse(repo: Path, ref: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", ref],
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


# ---------------------------------------------------------------------------
# Local (17) real Rust definition parser
# ---------------------------------------------------------------------------

def _parse_local_catalog_rs(path: Path) -> dict[str, dict[str, Any]]:
    src = path.read_text(encoding="utf-8")
    defs: dict[str, dict[str, Any]] = {}
    fn_blocks = re.split(r"(?m)^pub fn \w+\(\) -> WorkflowDefinition \{", src)[1:]
    for blk in fn_blocks:
        m_id = re.search(r'id:\s*"([^"]+)"\.into\(\)', blk)
        m_title = re.search(r'title:\s*"([^"]+)"\.into\(\)', blk)
        m_desc = re.search(r'description:\s*"([^"]+)"\.into\(\)', blk)
        if not m_id:
            continue
        def_id = m_id.group(1)
        stages = []
        for m in re.finditer(
            r'stage\(\s*"([^"]+)",\s*K::(\w+),\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*&\[([^\]]*)\]',
            blk,
            re.S,
        ):
            sid, doc_type, role, action, brief, _ = m.groups()
            canon, raw_alias = normalize_role(role)
            stages.append(
                {
                    "stage_id": sid,
                    "title": f"{sid} ({doc_type})",
                    "role": canon,
                    "raw_role": raw_alias,
                    "skill": None,
                    "kind": "lifecycle",
                    "is_ai_turn": True,
                    "action": action,
                    "allowed_tools": ["fs.read", "fs.write"] if canon in ("developer", "tester") else ["fs.read"],
                    "human_approval_action": None,
                    "human_approval_question": None,
                    "proof_kind": doc_type.lower(),
                    "brief": brief,
                }
            )
        defs[def_id] = {
            "definition_id": def_id,
            "title": m_title.group(1) if m_title else def_id,
            "description": m_desc.group(1) if m_desc else "",
            "source": "crates/tamma-workflows/src/local_catalog.rs",
            "stages": stages,
            "pools": ["desktop"],
        }
    return defs


def _parse_local_op_file(
    path: Path, def_id: str, default_role: str, extra_actions: list[str], desktop_dir: Path
) -> dict[str, Any]:
    src = path.read_text(encoding="utf-8")
    m_def = re.search(r"pub fn definition\(\) -> WorkflowDefinition \{(.*?)\n\}", src, re.S)
    blk = m_def.group(1) if m_def else src
    m_title = re.search(r'title:\s*"([^"]+)"\.into\(\)', blk)
    m_desc = re.search(r'description:\s*"([^"]+)"\.into\(\)', blk)
    stages = []
    for m in re.finditer(r'step\("([^"]+)",\s*LocalOp::(\w+)\)', blk):
        sid, op_name = m.groups()
        is_gate = "Approve" in op_name or sid == "approve"
        is_ai = def_id == "status-answer" and sid in ("classify", "gather", "reconcile", "answer", "fix-stale")
        stage_role = default_role
        if def_id == "status-answer" and sid in ("gather", "reconcile"):
            stage_role = "researcher"
        action_list = list(extra_actions)
        if sid == "commit":
            action_list = ["git.commit"]
        elif sid == "push":
            action_list = ["git.push"]
        elif sid == "hygiene-check":
            action_list = ["git.read", "fs.read"]
        elif sid == "apply":
            action_list = ["fs.write", "git.commit"]
        stages.append(
            {
                "stage_id": sid,
                "title": f"{sid} ({op_name})",
                "role": stage_role,
                "raw_role": None,
                "skill": None,
                "kind": "human_gate" if is_gate else ("work" if is_ai else "local_op"),
                "is_ai_turn": is_ai,
                "action": op_name,
                "allowed_tools": action_list,
                "human_approval_action": "git.push" if (is_gate and def_id == "git-commit-push") else ("fs.write" if is_gate else None),
                "human_approval_question": f"Approve {def_id} action?" if is_gate else None,
                "proof_kind": "claim_source_check" if def_id == "status-answer" else "local_op_receipt",
                "brief": f"LocalOp::{op_name} in {path.name}",
            }
        )
    rel = str(path.relative_to(desktop_dir)).replace("\\", "/")
    return {
        "definition_id": def_id,
        "title": m_title.group(1) if m_title else def_id,
        "description": m_desc.group(1) if m_desc else "",
        "source": rel,
        "stages": stages,
        "pools": ["desktop"],
    }


def _parse_engine_rs_catalog(path: Path) -> dict[str, dict[str, Any]]:
    src = path.read_text(encoding="utf-8")
    m_cat = re.search(r"pub fn catalog\(\) -> Vec<WorkflowDefinition> \{(.*?)^\}", src, re.S | re.M)
    if not m_cat:
        raise RuntimeError(f"Could not locate pub fn catalog() in {path}")
    blk = m_cat.group(1)

    named_lc: dict[str, dict[str, Any]] = {}
    for m in re.finditer(
        r'let\s+(?:mut\s+)?(\w+)\s*=\s*(?:settled\(\s*)?lc\(\s*"([^"]+)",\s*K::(\w+),\s*"([^"]+)",\s*"([^"]+)",\s*("[^"]*"|\w+),\s*&\[([^\]]*)\],\s*(\d+)',
        blk,
        re.S,
    ):
        var, sid, doc_type, role, action, brief_expr, _, _ = m.groups()
        canon, raw_alias = normalize_role(role)
        brief = brief_expr.strip('"') if brief_expr.startswith('"') else f"Constant {brief_expr}"
        named_lc[var] = {
            "stage_id": sid,
            "title": f"{sid} ({doc_type})",
            "role": canon,
            "raw_role": raw_alias,
            "skill": None,
            "kind": "lifecycle",
            "is_ai_turn": True,
            "action": action,
            "allowed_tools": ["fs.read"],
            "human_approval_action": None,
            "human_approval_question": None,
            "proof_kind": doc_type.lower(),
            "brief": brief,
        }

    delivery_stages = [
        {
            "stage_id": "push",
            "title": "push (Effect)",
            "role": "orchestrator",
            "raw_role": None,
            "skill": None,
            "kind": "effect",
            "is_ai_turn": False,
            "action": "effect:git.push",
            "allowed_tools": ["git.push"],
            "human_approval_action": "git.push",
            "human_approval_question": "Approve governed git.push?",
            "proof_kind": "effect_receipt",
            "brief": "Governed effect:git.push.",
        },
        {
            "stage_id": "pr",
            "title": "pr (Effect)",
            "role": "orchestrator",
            "raw_role": None,
            "skill": None,
            "kind": "effect",
            "is_ai_turn": False,
            "action": "effect:forge.pr.create",
            "allowed_tools": ["forge.pr.create"],
            "human_approval_action": "forge.pr.create",
            "human_approval_question": "Approve governed forge.pr.create?",
            "proof_kind": "effect_receipt",
            "brief": "Governed effect:forge.pr.create.",
        },
        {
            "stage_id": "merge",
            "title": "merge (Effect)",
            "role": "orchestrator",
            "raw_role": None,
            "skill": None,
            "kind": "effect",
            "is_ai_turn": False,
            "action": "effect:forge.pr.merge",
            "allowed_tools": ["forge.pr.merge"],
            "human_approval_action": "forge.pr.merge",
            "human_approval_question": "Approve governed forge.pr.merge?",
            "proof_kind": "effect_receipt",
            "brief": "Governed effect:forge.pr.merge.",
        },
    ]

    m_triage = re.search(
        r'id:\s*"adl\.triage"\.into\(\).*?title:\s*"([^"]+)"\.into\(\).*?description:\s*"([^"]+)"\.into\(\).*?lc\("([^"]+)",\s*K::(\w+),\s*"([^"]+)",\s*"([^"]+)",\s*"([^"]+)"',
        blk,
        re.S,
    )
    if not m_triage:
        raise RuntimeError("Could not parse adl.triage from engine.rs")
    tr_title, tr_desc, tr_sid, tr_doc, tr_role, tr_act, tr_brief = m_triage.groups()
    tr_canon, tr_raw = normalize_role(tr_role)

    return {
        "adl.issue-to-pr": {
            "definition_id": "adl.issue-to-pr",
            "title": "Fix and merge",
            "description": "Research -> ambiguity -> plan -> test spec -> isolated worktree TDD -> visual UI check -> diff review -> governed push / PR / merge.",
            "source": "crates/tamma-workflows/src/engine.rs",
            "pools": ["desktop"],
            "stages": [
                named_lc["research"],
                named_lc["ambiguity"],
                named_lc["plan"],
                named_lc["test_spec"],
                {
                    "stage_id": "implement",
                    "title": "implement (Worktree TDD)",
                    "role": "developer",
                    "raw_role": None,
                    "skill": None,
                    "kind": "implement",
                    "is_ai_turn": True,
                    "action": "implement-worktree-tdd",
                    "allowed_tools": ["fs.read", "fs.write", "shell.run"],
                    "human_approval_action": None,
                    "human_approval_question": None,
                    "proof_kind": "test_counts_and_red_hash",
                    "brief": "Isolated worktree TDD loop (red -> green -> local verify/debug).",
                },
                {
                    "stage_id": "visual_verify",
                    "title": "visual_verify (VisualVerify)",
                    "role": "tester",
                    "raw_role": None,
                    "skill": None,
                    "kind": "visual_verify",
                    "is_ai_turn": True,
                    "action": "visual-verify",
                    "allowed_tools": ["fs.read", "browser.open.local"],
                    "human_approval_action": None,
                    "human_approval_question": None,
                    "proof_kind": "visual_verify_receipt",
                    "brief": "Visual UI verification against plan and test spec.",
                },
                named_lc["diff_review"],
                *delivery_stages,
            ],
        },
        "adl.spec": {
            "definition_id": "adl.spec",
            "title": "Write the spec",
            "description": "Research -> reviewed epic -> reviewed stories with acceptance criteria -> write spec docs -> governed push / PR / merge.",
            "source": "crates/tamma-workflows/src/engine.rs",
            "pools": ["desktop"],
            "stages": [
                named_lc["research"],
                named_lc["epic"],
                named_lc["stories"],
                {
                    "stage_id": "docs",
                    "title": "docs (LocalOp::WriteDocs)",
                    "role": "orchestrator",
                    "raw_role": None,
                    "skill": None,
                    "kind": "local_op",
                    "is_ai_turn": False,
                    "action": "LocalOp::WriteDocs",
                    "allowed_tools": ["fs.write"],
                    "human_approval_action": None,
                    "human_approval_question": None,
                    "proof_kind": "local_op_receipt",
                    "brief": "Write accepted epic and story markdown files into the repository.",
                },
                *delivery_stages,
            ],
        },
        "adl.plan": {
            "definition_id": "adl.plan",
            "title": "Research and plan",
            "description": "Research -> ambiguity -> reviewed plan (read-only).",
            "source": "crates/tamma-workflows/src/engine.rs",
            "pools": ["desktop"],
            "stages": [named_lc["research"], named_lc["ambiguity"], named_lc["plan"]],
        },
        "adl.triage": {
            "definition_id": "adl.triage",
            "title": tr_title,
            "description": tr_desc,
            "source": "crates/tamma-workflows/src/engine.rs",
            "pools": ["desktop"],
            "stages": [
                {
                    "stage_id": tr_sid,
                    "title": f"{tr_sid} ({tr_doc})",
                    "role": tr_canon,
                    "raw_role": tr_raw,
                    "skill": None,
                    "kind": "lifecycle",
                    "is_ai_turn": True,
                    "action": tr_act,
                    "allowed_tools": ["fs.read", "tracker.read"],
                    "human_approval_action": None,
                    "human_approval_question": None,
                    "proof_kind": tr_doc.lower(),
                    "brief": tr_brief,
                }
            ],
        },
    }


def load_all_local_definitions(desktop_dir: Path) -> dict[str, dict[str, Any]]:
    """The 17 Local definitions, parsed from the Rust sources of a Tam-ma/tamma-desktop clone."""
    wf_src = desktop_dir / DESKTOP_WORKFLOWS_SRC
    defs: dict[str, dict[str, Any]] = {}
    defs.update(_parse_engine_rs_catalog(wf_src / "engine.rs"))
    defs.update(_parse_local_catalog_rs(wf_src / "local_catalog.rs"))
    defs["repo-hygiene"] = _parse_local_op_file(
        wf_src / "repo_hygiene.rs", "repo-hygiene", "orchestrator", ["git.read", "fs.read"], desktop_dir
    )
    defs["git-commit-push"] = _parse_local_op_file(
        wf_src / "git_commit_push.rs",
        "git-commit-push",
        "orchestrator",
        ["git.read", "git.commit", "git.push"],
        desktop_dir,
    )
    defs["status-answer"] = _parse_local_op_file(
        wf_src / "status_answer.rs",
        "status-answer",
        "orchestrator",
        ["fs.read", "git.read", "forge.read", "tracker.read"],
        desktop_dir,
    )
    return defs


# ---------------------------------------------------------------------------
# Action resolution & Real Captured Trace Loaders (ZERO synthetic receipts)
# ---------------------------------------------------------------------------

def _infer_bookkeeping_actions(stage: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> list[str]:
    text = f"{stage.get('stage_id', '')} {stage.get('brief', '')}".lower()
    inferred: list[str] = []
    if any(k in text for k in ("pull request", "_pr", "deliver_spec", "open_pr")):
        inferred.append("forge.pr.create")
    if any(k in text for k in ("review verdict", "inline comments", "rerequest", "reply")):
        inferred.append("forge.pr.review.comment")
    if any(k in text for k in ("post_scan", "comment on the pr", "findings on the pr")):
        inferred.append("forge.pr.comment")
    if any(k in text for k in ("collect_threads", "fetch all unresolved")):
        inferred.append("forge.read")
    if any(k in text for k in ("push_synced", "push")):
        inferred.append("git.push")
    if any(k in text for k in ("sync_base", "fetch latest")):
        inferred.append("git.fetch")
    if any(k in text for k in ("prune", "delete_scratch", "remove")):
        inferred.append("git.branch.delete.local")
    if any(k in text for k in ("create_scratch", "worktree")):
        inferred.append("git.branch.create")
    if any(k in text for k in ("create_children", "file_health_issues", "child issues", "tracker issues")):
        inferred.append("tracker.issue.create")
    if any(k in text for k in ("record_", "attach", "label", "sprint", "backlog", "update")):
        inferred.append("tracker.issue.update")
    if any(k in text for k in ("store_adr", "document", "audit summary", "report", "handover")):
        inferred.append("tracker.doc.draft")
    if any(k in text for k in ("notify", "announce", "status update", "message")):
        inferred.append("message.send.team")
    if any(k in text for k in ("deploy", "release")):
        inferred.append("deploy.production")
    valid = [k for k in inferred if k in matrix]
    if not valid:
        valid = ["data.read"]
    return valid


def _collect_stage_actions(stage: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    if stage.get("is_ai_turn"):
        mt = resolve_action_entry("model.turn", matrix)
        seen[mt["key"]] = {"key": mt["key"], "level": mt["level"], "in_matrix": mt["in_matrix"]}
    for tool in stage.get("allowed_tools") or []:
        entry = resolve_action_entry(tool, matrix)
        seen[entry["key"]] = {"key": entry["key"], "level": entry["level"], "in_matrix": entry["in_matrix"]}
    ha = stage.get("human_approval_action")
    if ha:
        entry = resolve_action_entry(ha, matrix)
        seen[entry["key"]] = {"key": entry["key"], "level": entry["level"], "in_matrix": entry["in_matrix"]}
    if not seen:
        for bk in _infer_bookkeeping_actions(stage, matrix):
            entry = resolve_action_entry(bk, matrix)
            seen[entry["key"]] = {"key": entry["key"], "level": entry["level"], "in_matrix": entry["in_matrix"]}
    return sorted(seen.values(), key=lambda x: (-x["level"], x["key"]))


def _load_external_captured_trace(
    captured_dir: Path | None, tier: str, definition_id: str
) -> tuple[str, dict[str, Any] | None, str | None]:
    """Load a genuine captured trace JSON from --captured-traces-dir if present."""
    if captured_dir is None:
        return PENDING_TRACE_SOURCE, None, None
    candidates = [
        captured_dir / tier / f"{definition_id}.json",
        captured_dir / tier / definition_id / "1.0.0.json",
    ]
    for path in candidates:
        if path.exists():
            doc = json.loads(path.read_text(encoding="utf-8"))
            source_map = {
                "local": "captured_local_runner",
                "lite": "captured_lite_runner",
                "full": "captured_elsa_runner",
            }
            trace_source = str(doc.get("trace_source") or source_map[tier])
            trace_obj = doc.get("trace") if isinstance(doc.get("trace"), dict) else doc
            trace_copy = dict(trace_obj)
            dry = trace_source in DRY_RUN_TRACE_SOURCES or trace_marked_dry(trace_copy)
            # Real only if the source is a real-run source, nothing marks it as a dry run, and it does not
            # say it was not captured.
            trace_copy["is_captured"] = (
                trace_source in CAPTURED_TRACE_SOURCES and not dry and trace_obj.get("is_captured", True) is True
            )
            if dry:
                trace_copy["dry_run"] = True
                trace_source = {"lite": "dry_run_lite_runner", "full": "dry_run_elsa_runner"}.get(tier, trace_source)
            return trace_source, trace_copy, str(path.name)
    return PENDING_TRACE_SOURCE, None, None


def trace_marked_dry(trace: Any) -> bool:
    """Whether anything in a trace says it is a dry run or came from a stubbed client."""
    if not isinstance(trace, dict):
        return False
    if trace.get("dry_run") is True or trace.get("mode") == "dry-run" or trace.get("client") == "stub":
        return True
    for r in trace.get("receipts") or []:
        if isinstance(r, dict) and (r.get("source") == "stub" or str(r.get("proof_kind") or "").startswith("dry_run")):
            return True
    return False


def entry_trace_kind(entry: dict[str, Any]) -> str:
    """"real", "dry" or "pending". Real needs a real-run source, is_captured true, and no dry-run marker."""
    source = entry.get("trace_source")
    trace = entry.get("trace")
    if not isinstance(trace, dict):
        return "pending"
    if source in DRY_RUN_TRACE_SOURCES or trace_marked_dry(trace):
        return "dry"
    if str(entry.get("trace_file") or "").startswith("expected/brain/"):
        return "dry"  # a recording with a stubbed client, whatever an older bundle called it
    if source in CAPTURED_TRACE_SOURCES and trace.get("is_captured") is True:
        return "real"
    return "pending"


def build_local_entry(
    job: dict[str, Any],
    local_def: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    captured_dir: Path | None = None,
) -> dict[str, Any]:
    stages_out = []
    human_gates = []
    declared_ai_roles: set[str] = set()

    for st in local_def["stages"]:
        actions = _collect_stage_actions(st, matrix)
        st_enriched = {**st, "action_keys": actions}
        stages_out.append(st_enriched)
        if st.get("is_ai_turn") and st.get("role"):
            declared_ai_roles.add(st["role"])
        if st.get("human_approval_action"):
            human_gates.append(
                {
                    "stage_id": st["stage_id"],
                    "action": st["human_approval_action"],
                    "question": st.get("human_approval_question") or f"Approve {st['human_approval_action']}?",
                }
            )

    trace_source, trace_obj, trace_file = _load_external_captured_trace(
        captured_dir, "local", local_def["definition_id"]
    )
    return {
        "tier": "local",
        "job_id": job["job_id"],
        "definition_id": local_def["definition_id"],
        "title": local_def["title"],
        "description": local_def["description"],
        "source": local_def["source"],
        "trace_source": trace_source,
        "trace_file": trace_file,
        "pools": local_def.get("pools", ["desktop"]),
        "limits": {},
        "gates": {},
        "human_gates": human_gates,
        "declared_ai_roles": sorted(declared_ai_roles),
        "stages": stages_out,
        "possible_ends": list(TERMINAL_ENDS) + (["paused"] if human_gates else []),
        "trace": trace_obj,
    }


def build_lite_entry(
    job: dict[str, Any],
    wf: dict[str, Any],
    flows_sha: str,
    matrix: dict[str, dict[str, Any]],
    captured_dir: Path | None = None,
    lite_dry_runs: Path | None = None,
    pack_path: str = "lite/reference/1.3.0.json",
) -> dict[str, Any]:
    """A Lite playbook. Its trace is a real run from captured_dir if there is one, else its dry run from
    <lite_dry_runs>/<workflow_id>.jsonl if there is one, else pending."""
    stages_out = []
    human_gates = []
    declared_ai_roles: set[str] = set()

    for st in wf.get("stages", []):
        canon, raw_alias = normalize_role(st.get("role"))
        exact_calls = st.get("exact_calls") or []
        has_turn = any(isinstance(c, dict) and c.get("type") == "provider_turn" for c in exact_calls)
        if has_turn and canon:
            declared_ai_roles.add(canon)
        allowed_tools: list[str] = []
        for c in exact_calls:
            if isinstance(c, dict):
                for t in c.get("allowed_tools") or []:
                    if t not in allowed_tools:
                        allowed_tools.append(t)
        if not allowed_tools:
            allowed_tools = ["fs.read"] if has_turn else ["tracker.read"]
        is_gate = st.get("kind") == "gate" or "approve" in st["stage_id"] or st["stage_id"] == "wait"
        # A stage's own approval action and question, if the playbook gives them; else the delivery stages' known
        # actions. A generic approval stage never borrows another action: it asks its own question, or its title.
        ha = st.get("human_approval_action") or None
        hq = st.get("human_approval_question") or None
        if ha is None and st["stage_id"] in ("push", "commit_push"):
            ha = "git.push"
        elif ha is None and st["stage_id"] in ("open_pr", "merge", "merge_local"):
            ha = "forge.pr.merge" if "merge" in st["stage_id"] else "forge.pr.create"
        if ha or is_gate:
            if not hq:
                title = (st.get("title") or "").strip().rstrip(".")
                if ha:
                    hq = f"Lite gate at stage {st['stage_id']} ({ha})"
                elif re.match(r"(?i)(approve|accept|confirm)\b", title):
                    hq = title + "?"
                else:
                    hq = "May it go on?"
            human_gates.append({"stage_id": st["stage_id"], "action": ha, "question": hq})
        st_obj = {
            "stage_id": st["stage_id"],
            "title": st.get("title") or st["stage_id"],
            "role": canon or "orchestrator",
            "raw_role": raw_alias,
            "skill": st.get("skill"),
            "kind": st.get("kind") or "work",
            "is_ai_turn": has_turn,
            "allowed_tools": allowed_tools,
            "human_approval_action": ha,
            "human_approval_question": hq if (ha or is_gate) else None,
            "proof_kind": "acceptance_checks" if st.get("acceptance_checks") else "receipt",
            "brief": (st.get("template") or "").strip().splitlines()[0] if st.get("template") else st.get("title", ""),
        }
        st_obj["action_keys"] = _collect_stage_actions(st_obj, matrix)
        stages_out.append(st_obj)

    trace_source, trace_obj, trace_file = _load_external_captured_trace(
        captured_dir, "lite", wf["workflow_id"]
    )
    if trace_source == PENDING_TRACE_SOURCE:
        dry = load_lite_dry_run(lite_dry_runs, wf["workflow_id"])
        if dry is not None:
            trace_source, trace_obj, trace_file = "dry_run_lite_runner", dry, f"{wf['workflow_id']}.jsonl"
    return {
        "tier": "lite",
        "job_id": job["job_id"],
        "definition_id": wf["workflow_id"],
        "title": wf.get("title") or wf["workflow_id"],
        "description": wf.get("changelog") or wf.get("title") or "",
        "source": f"flows@{flows_sha[:7]}:{pack_path}",
        "version": wf.get("version"),
        "trace_source": trace_source,
        "trace_file": trace_file,
        "pools": ["desktop"],
        "limits": wf.get("limits") or {},
        "gates": wf.get("gates") or {},
        "human_gates": human_gates,
        "declared_ai_roles": sorted(declared_ai_roles),
        "stages": stages_out,
        "possible_ends": list(TERMINAL_ENDS) + (["paused"] if human_gates else []),
        "trace": trace_obj,
    }


def _map_runner_terminal(last_line: str) -> str | None:
    """Map an explicit Tamma.FlowRunner terminal marker to a canonical terminal end.

    Returns `None` when `last_line` is missing, lacks an explicit terminal prefix, or
    carries an unrecognized token (e.g. `finished: incomplete`).
    """
    raw = last_line.strip()
    if not raw or raw.startswith("<-") or raw.startswith("->"):
        return None
    lower = raw.lower()
    prefix, sep, rest = lower.partition(":")
    if not sep or prefix.strip() not in ("finished", "ended", "terminal"):
        return None
    val = rest.strip()
    if not val or any(ch.isspace() for ch in val):
        return None
    head, sep, detail = val.partition(":")
    if sep and (not detail or head not in ("halt", "halted", "escalate", "escalated", "fail", "failed", "error", "abort", "aborted")):
        return None
    if head == "halt" and detail in ("cancel", "cancelled", "canceled"):
        return "cancelled"
    exact_map = {
        "complete": "completed",
        "completed": "completed",
        "cancel": "cancelled",
        "cancelled": "cancelled",
        "canceled": "cancelled",
        "halt": "halted",
        "halted": "halted",
        "escalate": "halted",
        "escalated": "halted",
        "abort": "halted",
        "aborted": "halted",
        "not_delivered": "halted",
        "fail": "failed",
        "failed": "failed",
        "error": "failed",
    }
    return exact_map.get(head)


def _allowed_tools_of(exact_calls: list[Any]) -> list[str]:
    tools: list[str] = []
    for c in exact_calls:
        if isinstance(c, dict):
            for t in c.get("allowed_tools") or []:
                if t not in tools:
                    tools.append(t)
    return tools


def _has_provider_turn(exact_calls: list[Any]) -> bool:
    return any(isinstance(c, dict) and c.get("type") == "provider_turn" for c in exact_calls)


def _recording_dry_run(
    job: dict[str, Any],
    expected_doc: dict[str, Any],
    flows_sha: str,
    version: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read the "v3, pass" run of an expected/brain/ recording: Tamma.FlowRunner with a stubbed client.

    Returns `(visits, trace)`: one visit per directive the run gave (its stage id, kind and body), and the
    dry-run trace. Receipts are read verbatim from the recording; a missing receipt or terminal marker stays
    missing, and `executed_role` is only what the stub's receipt holds.
    """
    fid = job["full_id"]
    runs = expected_doc.get("runs") or {}
    run_name = "v3, pass" if "v3, pass" in runs else ("v2, pass" if "v2, pass" in runs else next(iter(runs.keys())))
    run = runs[run_name]
    all_directives = expected_doc.get("directives") or {}
    all_receipts = expected_doc.get("receipts") or {}

    run_id = f"dry-run-brain-{fid}-{version}-{flows_sha[:7]}"

    def event(event_type: str, status: str, outcome: str, **extra: Any) -> dict[str, Any]:
        return {"definitionId": fid, "runId": run_id, "generation": 1, "eventType": event_type,
                "status": status, "outcome": outcome, "terminal": False, **extra}

    visits: list[dict[str, Any]] = []
    directives_out: list[dict[str, Any]] = []
    receipts_out: list[dict[str, Any]] = []
    answers_out: list[dict[str, Any]] = []
    recorded_roles: set[str] = set()
    events_out = [event("RUN.STARTED", "running", "started")]

    idx = 0
    while idx < len(run):
        line = run[idx]
        idx += 1
        if not isinstance(line, str) or line not in all_directives:
            continue
        d = all_directives[line]
        kind = d.get("kind")
        if kind == "complete":
            continue
        body = d.get("body") or {}
        sid = body.get("stage_id") or line
        canon, raw_alias = normalize_role(body.get("role"))
        exact_calls = body.get("exact_calls") or []
        is_ai_turn = _has_provider_turn(exact_calls)
        visits.append({"stage_id": sid, "kind": kind, "body": body, "role": canon, "raw_role": raw_alias, "is_ai_turn": is_ai_turn})
        seq = len(directives_out) + 1
        directives_out.append(
            {
                "seq": seq,
                "stage_id": sid,
                "kind": kind,
                "role": canon or "orchestrator",
                "raw_role": raw_alias,
                "skill": body.get("skill"),
                "is_ai_turn": is_ai_turn,
                "human_approval_action": body.get("action_key") if kind == "await_human" else None,
            }
        )
        events_out.append(event("STAGE.STARTED", "running", "started", stageId=sid, role=canon or "orchestrator"))

        # The answer to this directive: the next text line, past the bridge state objects, if it is `-> ...`.
        nxt = idx
        while nxt < len(run) and not isinstance(run[nxt], str):
            nxt += 1
        answer = run[nxt].strip() if nxt < len(run) else ""
        if not answer.startswith("->"):
            continue
        idx = nxt + 1
        key = answer[2:].strip()
        receipt = all_receipts.get(key)
        if isinstance(receipt, dict):
            exec_role = receipt.get("executed_role")
            if not (isinstance(exec_role, str) and exec_role in CANONICAL_ROLE_SET):
                exec_role = None if exec_role is None else NOT_SHOWN
            else:
                recorded_roles.add(exec_role)
            status = known(receipt.get("status"), KNOWN_RECEIPT_VALUES)
            outcome = known(receipt.get("outcome") or receipt.get("action_outcome"), KNOWN_RECEIPT_VALUES) or status
            receipts_out.append(
                {
                    "seq": seq,
                    "stage_id": sid,
                    "status": status,
                    "executed_role": exec_role,
                    "directive_role": canon or "orchestrator",
                    "raw_role": raw_alias,
                    "proof_kind": "dry_run_stub_receipt",
                    "outcome": outcome,
                }
            )
            events_out.append(event("STAGE.COMPLETED", "running", str(status or "unknown"), stageId=sid, role=canon or "orchestrator"))
        elif kind == "await_human" and key:
            # The runner answered the gate itself (e.g. `-> approve`): an answer, not a receipt; nobody executed anything.
            answers_out.append({"seq": seq, "stage_id": sid, "answer": known(key, KNOWN_ANSWERS), "answered_by": "runner"})
            events_out.append(event("STAGE.ANSWERED", "running", "answered", stageId=sid, role=canon or "orchestrator"))

    last_line = str(run[-1]) if run else ""
    terminal_end = _map_runner_terminal(last_line)
    if terminal_end is not None:
        end = event(f"RUN.{terminal_end.upper()}", terminal_end, terminal_end, reasonCode=terminal_end)
        end["terminal"] = True
        events_out.append(end)

    trace = {
        "is_captured": False,
        "dry_run": True,
        "client": "stub",
        "run_id": run_id,
        "run_scenario": run_name,
        "definition_id": fid,
        "flow_version": version,
        "generation": 1,
        "directives": directives_out,
        "receipts": receipts_out,
        "answers": answers_out,
        "executed_roles": sorted(recorded_roles),
        "events": events_out,
        "terminal_end": terminal_end,
        "recorded_variants_count": len(runs),
    }
    return visits, trace


def build_full_entry_from_expected(
    job: dict[str, Any],
    brain_doc: dict[str, Any],
    expected_doc: dict[str, Any],
    pools: list[str],
    flows_sha: str,
    matrix: dict[str, dict[str, Any]],
    version: str = "1.0.0",
) -> dict[str, Any]:
    """A Full flow without a catalogSpec: its stages and its dry run both come from its expected/brain/ recording.

    Never fabricates `receipt.executed_role`: it is read strictly from the recorded stub receipt (and stays
    `None` if the recording did not emit it).
    """
    visits, trace = _recording_dry_run(job, expected_doc, flows_sha, version)
    stages_out = []
    declared_ai_roles: set[str] = set()
    human_gates = []
    for v in visits:
        sid, kind, body, canon = v["stage_id"], v["kind"], v["body"], v["role"]
        if v["is_ai_turn"] and canon:
            declared_ai_roles.add(canon)
        allowed_tools = _allowed_tools_of(body.get("exact_calls") or [])
        if not allowed_tools:
            if sid == "commit":
                allowed_tools = ["git.commit"]
            elif sid == "push":
                allowed_tools = ["git.push"]
            elif sid == "open_pull_request":
                allowed_tools = ["forge.pr.create"]
            elif sid == "merge":
                allowed_tools = ["forge.pr.merge"]
            elif "label" in sid or "triage." in sid:
                allowed_tools = ["tracker.issue.label"]
            else:
                allowed_tools = ["fs.read"]

        ha = None
        hq = None
        if kind == "await_human":
            ha = "git.push" if job["full_id"] == "git-commit-push" else "doc.accept.requirements"
            hq = body.get("question") or body.get("prompt") or f"Human decision at stage {sid}"
            human_gates.append({"stage_id": sid, "action": ha, "question": hq})

        brief_lines = [ln.strip() for ln in (body.get("brief") or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
        brief = brief_lines[0] if brief_lines else f"{kind}: {sid}"

        st_obj = {
            "stage_id": sid,
            "title": f"{sid} ({kind})",
            "role": canon or "orchestrator",
            "raw_role": v["raw_role"],
            "skill": body.get("skill"),
            "kind": kind,
            "is_ai_turn": v["is_ai_turn"],
            "allowed_tools": allowed_tools,
            "human_approval_action": ha,
            "human_approval_question": hq,
            "proof_kind": "runner_receipt",
            "brief": brief,
        }
        st_obj["action_keys"] = _collect_stage_actions(st_obj, matrix)
        stages_out.append(st_obj)

    trace_file = f"expected/brain/{job['full_id']}/{version}.json"
    return {
        "tier": "full",
        "job_id": job["job_id"],
        "definition_id": job["full_id"],
        "title": brain_doc.get("name") or job["title"],
        "description": brain_doc.get("description") or job["title"],
        "source": f"flows@{flows_sha[:7]}:{trace_file}",
        "version": version,
        "trace_source": "dry_run_elsa_runner",
        "trace_file": trace_file,
        "pools": pools,
        "limits": {"recorded_scenarios": len(expected_doc.get("runs") or {})},
        "gates": {},
        "human_gates": human_gates,
        "declared_ai_roles": sorted(declared_ai_roles),
        "stages": stages_out,
        "possible_ends": list(TERMINAL_ENDS) + (["paused"] if human_gates else []),
        "trace": trace,
    }


def build_full_entry_from_catalog_spec(
    job: dict[str, Any],
    brain_doc: dict[str, Any],
    pools: list[str],
    flows_sha: str,
    matrix: dict[str, dict[str, Any]],
    captured_dir: Path | None = None,
    expected_doc: dict[str, Any] | None = None,
    version: str = "1.0.0",
) -> dict[str, Any]:
    """A Full flow with a catalogSpec: the stages come from the spec.

    Its trace is a real run from --captured-traces-dir if there is one, else the dry run in its
    expected/brain/ recording (`expected_doc`) if there is one, else pending.
    """
    cp = brain_doc.get("customProperties") or {}
    spec = cp["tamma:catalogSpec"]
    activities = [a.get("type", "") for a in (brain_doc.get("root") or {}).get("activities") or []]
    if not (
        "Tamma.BrainCell.InitCatalogFlow" in activities
        and "Tamma.BrainCell.PrepareCatalogStep" in activities
        and "Tamma.BrainCell.FinishCatalogFlow" in activities
    ):
        raise RuntimeError(f"Brain definition {job['full_id']} missing compiled Elsa catalog activities")

    stages_out = []
    human_gates = []
    declared_ai_roles: set[str] = set()

    for st in spec.get("stages", []):
        canon, raw_alias = normalize_role(st.get("role"))
        kind = st.get("kind") or "work"
        is_ai_turn = kind in ("work", "review", "research", "design")
        if is_ai_turn and canon:
            declared_ai_roles.add(canon)
        ha = st.get("human_approval_action")
        hq = st.get("human_approval_question")
        if ha:
            human_gates.append({"stage_id": st["stage_id"], "action": ha, "question": hq or f"Approve {ha}?"})
        st_obj = {
            "stage_id": st["stage_id"],
            "title": st.get("title") or st["stage_id"],
            "role": canon or "orchestrator",
            "raw_role": raw_alias,
            "skill": st.get("skill"),
            "kind": kind,
            "is_ai_turn": is_ai_turn,
            "allowed_tools": list(st.get("allowed_tools") or []),
            "human_approval_action": ha,
            "human_approval_question": hq,
            "proof_kind": st.get("proof_kind") or "document",
            "brief": st.get("brief") or st.get("title") or "",
        }
        st_obj["action_keys"] = _collect_stage_actions(st_obj, matrix)
        stages_out.append(st_obj)

    trace_source, trace_obj, trace_file = _load_external_captured_trace(
        captured_dir, "full", job["full_id"]
    )
    limits = {"max_steps": spec.get("max_steps"), "max_revise_rounds": spec.get("max_revise_rounds")}
    if trace_source == PENDING_TRACE_SOURCE and expected_doc is not None:
        _, trace_obj = _recording_dry_run(job, expected_doc, flows_sha, version)
        trace_source = "dry_run_elsa_runner"
        trace_file = f"expected/brain/{job['full_id']}/{version}.json"
        limits["recorded_scenarios"] = len(expected_doc.get("runs") or {})
    return {
        "tier": "full",
        "job_id": job["job_id"],
        "definition_id": job["full_id"],
        "title": brain_doc.get("name") or job["title"],
        "description": brain_doc.get("description") or job["title"],
        "source": f"flows@{flows_sha[:7]}:brain/{job['full_id']}/{version}.json",
        "version": version,
        "trace_source": trace_source,
        "trace_file": trace_file,
        "pools": pools,
        "limits": limits,
        "gates": {},
        "human_gates": human_gates,
        "declared_ai_roles": sorted(declared_ai_roles),
        "stages": stages_out,
        "possible_ends": list(TERMINAL_ENDS) + (["paused"] if human_gates else []),
        "trace": trace_obj,
    }


def pick_full_versions(paths: list[str]) -> dict[str, dict[str, Any]]:
    """The newest semver of each Brain flow in `paths` (repository paths), and whether it has a recording.

    `{flow_id: {"version": "1.1.0", "recording": True}}`; a recording is expected/brain/<id>/<that version>.json.
    """
    versions: dict[str, list[tuple[int, int, int]]] = {}
    recordings: set[tuple[str, str]] = set()
    for path in paths:
        parts = path.split("/")
        if len(parts) == 3 and parts[0] == "brain" and parts[2].endswith(".json"):
            m = SEMVER_RE.match(parts[2][: -len(".json")])
            if m:
                versions.setdefault(parts[1], []).append(tuple(int(x) for x in m.groups()))
        elif len(parts) == 4 and parts[:2] == ["expected", "brain"] and parts[3].endswith(".json"):
            recordings.add((parts[2], parts[3][: -len(".json")]))
    out: dict[str, dict[str, Any]] = {}
    for fid, vs in versions.items():
        newest = ".".join(str(x) for x in max(vs))
        out[fid] = {"version": newest, "recording": (fid, newest) in recordings}
    return out


def newest_lite_pack(paths: list[str]) -> str | None:
    """The newest lite/reference/<semver>.json among repository `paths`, or None."""
    best: tuple[tuple[int, int, int], str] | None = None
    for path in paths:
        parts = path.split("/")
        if len(parts) == 3 and parts[:2] == ["lite", "reference"] and parts[2].endswith(".json"):
            m = SEMVER_RE.match(parts[2][: -len(".json")])
            if m:
                key = tuple(int(x) for x in m.groups())
                if best is None or key > best[0]:
                    best = (key, path)  # type: ignore[assignment]
    return best[1] if best else None


def _git_ls_files(repo: Path, ref: str, *prefixes: str) -> list[str]:
    return subprocess.check_output(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", ref, "--", *prefixes],
        text=True,
        stderr=subprocess.PIPE,
    ).splitlines()


def lite_dry_run_trace(lines: list[dict[str, Any]], workflow_id: str) -> dict[str, Any]:
    """Turn the JSON lines of `tamma-brain-flows run dry-run ... --workflow <id>` into a dry-run trace.

    Refuses (ValueError) anything but one whole dry run of `workflow_id`: exactly one run.started with mode
    dry-run and a UUID run_id, and schema tamma.flow-runner.v1, that flow_id and that run_id on every line.
    Nobody executed anything in a dry run, so no receipt has an `executed_role`; a stage.finished without a
    receipt stays without one. Values outside the known sets show as "(not shown)".
    """
    where = f"lite {workflow_id}"
    if any(not isinstance(ln, dict) for ln in lines):
        raise ValueError(f"{where}: a line is not a JSON object")
    starts = [ln for ln in lines if ln.get("type") == "run.started"]
    if len(starts) != 1:
        raise ValueError(f"{where}: {len(starts)} run.started lines in its dry-run output, not 1")
    started = starts[0]
    if started.get("mode") != "dry-run":
        raise ValueError(f"{where}: not the output of a dry-run (run.started mode {started.get('mode')!r})")
    run_id = started.get("run_id")
    if not isinstance(run_id, str) or not UUID_RE.match(run_id):
        raise ValueError(f"{where}: run.started run_id is not a UUID")
    for n, ln in enumerate(lines, 1):
        if ln.get("schema") != LITE_DRY_RUN_SCHEMA:
            raise ValueError(f"{where}: line {n} has schema {ln.get('schema')!r}, not {LITE_DRY_RUN_SCHEMA}")
        if ln.get("flow_id") != workflow_id:
            raise ValueError(f"{where}: line {n} has flow_id {ln.get('flow_id')!r}")
        if ln.get("run_id") != run_id:
            raise ValueError(f"{where}: line {n} belongs to another run")
    finishes = [ln for ln in lines if ln.get("type") == "run.finished"]
    if len(finishes) > 1:
        raise ValueError(f"{where}: {len(finishes)} run.finished lines in its dry-run output")

    def event(event_type: str, status: str, outcome: str, **extra: Any) -> dict[str, Any]:
        return {"definitionId": workflow_id, "runId": run_id, "generation": 1, "eventType": event_type,
                "status": status, "outcome": outcome, "terminal": False, **extra}

    directives: list[dict[str, Any]] = []
    receipts: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    events = [event("RUN.STARTED", "running", "started")]
    open_visit: dict[str, Any] | None = None
    for ln in lines:
        kind = ln.get("type")
        if kind == "stage.started":
            inputs = ln.get("inputs") or {}
            canon, raw_alias = normalize_role(inputs.get("role"))
            if canon is not None and canon not in CANONICAL_ROLE_SET:
                canon, raw_alias = None, NOT_SHOWN
            seq = len(directives) + 1
            open_visit = {"seq": seq, "stage_id": ln.get("stage_id"), "visit": ln.get("visit")}
            directives.append(
                {
                    "seq": seq,
                    "stage_id": ln.get("stage_id"),
                    "kind": ln.get("kind"),
                    "role": canon or "orchestrator",
                    "raw_role": raw_alias,
                    "is_ai_turn": _has_provider_turn(inputs.get("exact_calls") or []),
                    "visit": ln.get("visit"),
                }
            )
            events.append(event("STAGE.STARTED", "running", "started", stageId=ln.get("stage_id"), role=canon or "orchestrator"))
        elif kind == "stage.finished":
            if open_visit is None or open_visit["stage_id"] != ln.get("stage_id") or open_visit["visit"] != ln.get("visit"):
                raise ValueError(f"{where}: stage.finished {ln.get('stage_id')!r} without its stage.started")
            seq = open_visit["seq"]
            open_visit = None
            outcome = known(ln.get("outcome"), KNOWN_LITE_OUTCOMES)
            results.append(
                {
                    "seq": seq,
                    "stage_id": ln.get("stage_id"),
                    "outcome": outcome,
                    "decision": known(ln.get("decision"), KNOWN_LITE_DECISIONS),
                    "source": "stub" if ln.get("source") == "stub" else known(ln.get("source"), frozenset()),
                }
            )
            receipt = ln.get("receipt")
            if isinstance(receipt, dict):
                receipts.append(
                    {
                        "seq": seq,
                        "stage_id": ln.get("stage_id"),
                        "status": known(receipt.get("status"), KNOWN_RECEIPT_VALUES),
                        "outcome": outcome,
                        "executed_role": None,
                        "directive_role": directives[-1]["role"],
                        "proof_kind": "dry_run_stub_receipt",
                    }
                )
            events.append(event("STAGE.COMPLETED", "running", str(outcome or "unknown"), stageId=ln.get("stage_id"), role=directives[-1]["role"]))

    terminal_end = None
    runner_outcome = None
    if finishes:
        runner_outcome = known(finishes[0].get("outcome"), KNOWN_RUN_OUTCOMES)
        terminal_end = {"succeeded": "completed", "failed": "failed"}.get(runner_outcome or "", "halted")
        end = event(f"RUN.{terminal_end.upper()}", terminal_end, terminal_end, reasonCode=str(runner_outcome))
        end["terminal"] = True
        events.append(end)
    steps = finishes[0].get("steps") if finishes else None
    return {
        "is_captured": False,
        "dry_run": True,
        "client": "stub",
        "run_id": run_id,
        "run_scenario": "dry run",
        "definition_id": workflow_id,
        "generation": 1,
        "directives": directives,
        "receipts": receipts,
        "stage_results": results,
        "executed_roles": [],
        "events": events,
        "terminal_end": terminal_end,
        "runner_outcome": runner_outcome,
        "steps": steps if isinstance(steps, int) and not isinstance(steps, bool) else None,
    }


def load_lite_dry_run(dry_runs_dir: Path | None, workflow_id: str) -> dict[str, Any] | None:
    """The dry run of a Lite playbook from <dry_runs_dir>/<workflow_id>.jsonl, or None if there is none."""
    if dry_runs_dir is None:
        return None
    path = dry_runs_dir / f"{workflow_id}.jsonl"
    if not path.is_file():
        return None
    lines = []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if raw.strip():
            try:
                lines.append(json.loads(raw))
            except json.JSONDecodeError:
                raise ValueError(f"lite {workflow_id}: line {n} of its dry run is not JSON") from None
    return lite_dry_run_trace(lines, workflow_id)


def capture_trace_bundle(
    catalog: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    flows_repo: Path,
    flows_ref: str,
    desktop_dir: Path,
    captured_dir: Path | None = None,
    lite_dry_runs: Path | None = None,
) -> dict[str, Any]:
    flows_sha = _git_rev_parse(flows_repo, flows_ref)
    local_defs = load_all_local_definitions(desktop_dir)
    lite_pack_path = newest_lite_pack(_git_ls_files(flows_repo, flows_ref, "lite/reference/"))
    if lite_pack_path is None:
        raise RuntimeError("No Lite pack lite/reference/<version>.json at " + flows_ref)
    lite_pack = json.loads(_git_show(flows_repo, flows_ref, lite_pack_path))
    lite_by_id = {w["workflow_id"]: w for w in lite_pack.get("workflows", [])}
    pools_doc = json.loads(_git_show(flows_repo, flows_ref, "expected/brain/pools.json"))
    full_versions = pick_full_versions(_git_ls_files(flows_repo, flows_ref, "brain/", "expected/brain/"))

    entries: dict[str, dict[str, Any]] = {}
    counts = {"local": 0, "lite": 0, "full": 0, "captured": 0, "dry_run": 0, "pending_real_run": 0}

    def count(entry: dict[str, Any]) -> None:
        kind = entry_trace_kind(entry)
        if kind == "real":
            counts["captured"] += 1
            return
        counts["pending_real_run"] += 1
        if kind == "dry":
            counts["dry_run"] += 1

    for job in catalog["jobs"]:
        tiers = job["implemented_tiers"]
        if "local" in tiers:
            lid = job["local_id"]
            if lid not in local_defs:
                raise RuntimeError(f"Local definition {lid!r} missing from the Desktop clone's crates/tamma-workflows")
            entry = build_local_entry(job, local_defs[lid], matrix, captured_dir=captured_dir)
            entries[f"local:{lid}"] = entry
            counts["local"] += 1
            count(entry)

        if "lite" in tiers:
            lit = job["lite_id"]
            if lit not in lite_by_id:
                raise RuntimeError(f"Lite playbook {lit!r} missing from {lite_pack_path}")
            entry = build_lite_entry(
                job, lite_by_id[lit], flows_sha, matrix, captured_dir=captured_dir, lite_dry_runs=lite_dry_runs,
                pack_path=lite_pack_path,
            )
            entries[f"lite:{lit}"] = entry
            counts["lite"] += 1
            count(entry)

        if "full" in tiers:
            fid = job["full_id"]
            if fid not in full_versions:
                raise RuntimeError(f"Brain flow {fid!r} has no brain/{fid}/<version>.json")
            version = full_versions[fid]["version"]
            brain_doc = json.loads(_git_show(flows_repo, flows_ref, f"brain/{fid}/{version}.json"))
            pools = (
                pools_doc.get(fid, {}).get(version)
                or (brain_doc.get("customProperties") or {}).get("tamma:pools")
                or [job["pool"].lower()]
            )
            exp_doc = None
            if full_versions[fid]["recording"]:
                exp_doc = json.loads(_git_show(flows_repo, flows_ref, f"expected/brain/{fid}/{version}.json"))
            if "tamma:catalogSpec" in (brain_doc.get("customProperties") or {}):
                entry = build_full_entry_from_catalog_spec(
                    job, brain_doc, pools, flows_sha, matrix, captured_dir=captured_dir, expected_doc=exp_doc, version=version
                )
            elif exp_doc is not None:
                entry = build_full_entry_from_expected(job, brain_doc, exp_doc, pools, flows_sha, matrix, version=version)
            else:
                raise RuntimeError(f"Brain flow {fid!r} {version} has neither a catalogSpec nor a recording in expected/brain/")
            entries[f"full:{fid}"] = entry
            counts["full"] += 1
            count(entry)

    return {
        "schema_version": TRACE_BUNDLE_SCHEMA_VERSION,
        "flows_commit": flows_sha,
        "flows_ref": flows_ref,
        "catalog_counts": {
            "jobs": len(catalog["jobs"]),
            "local": counts["local"],
            "lite": counts["lite"],
            "full": counts["full"],
            "total_tier_entries": counts["local"] + counts["lite"] + counts["full"],
            "captured_traces": counts["captured"],
            "dry_run_traces": counts["dry_run"],
            "pending_real_runs": counts["pending_real_run"],
        },
        "entries": entries,
    }


def check_trace_bundle(bundle: Any) -> None:
    """Refuse a bundle this version cannot read honestly: older ones call the dry-run recordings captured."""
    version = bundle.get("schema_version") if isinstance(bundle, dict) else None
    if version != TRACE_BUNDLE_SCHEMA_VERSION:
        raise ValueError(
            f"trace bundle schema_version {version!r} is not {TRACE_BUNDLE_SCHEMA_VERSION}: older bundles label "
            "dry runs as captured. Build a new one with --capture-traces."
        )


def validate_trace_entry(
    entry: dict[str, Any],
    *,
    expected_job_id: str | None = None,
    expected_tier: str | None = None,
    expected_definition_id: str | None = None,
) -> tuple[bool, bool, bool, list[str]]:
    """Strictly validate one tier entry's real trace evidence and its binding to the definition.

    Returns `(traces_captured, executed_roles_valid, terminal_ends_valid, errors)`. A dry run is never real
    evidence: all three are False, and the first error says so.
    """
    if entry_trace_kind(entry) == "dry":
        tag = f"{entry.get('tier')}:{entry.get('definition_id')}"
        return False, False, False, [f"{tag}: {DRY_RUN_PENDING}"] + dry_run_trace_problems(
            entry,
            expected_job_id=expected_job_id,
            expected_tier=expected_tier,
            expected_definition_id=expected_definition_id,
        )
    return _check_trace(
        entry,
        expected_job_id=expected_job_id,
        expected_tier=expected_tier,
        expected_definition_id=expected_definition_id,
    )


def dry_run_trace_problems(
    entry: dict[str, Any],
    *,
    expected_job_id: str | None = None,
    expected_tier: str | None = None,
    expected_definition_id: str | None = None,
) -> list[str]:
    """What is wrong with a dry-run trace: its binding to the entry's stages, its receipts, its terminal end.

    The checks of a real run, except that nobody executed anything, so receipts need no `executed_role`.
    An empty list means the dry run is well formed; it is still not a real run.
    """
    if entry_trace_kind(entry) != "dry":
        return [f"{entry.get('tier')}:{entry.get('definition_id')}: not a dry run"]
    probe = copy.deepcopy(entry)
    probe["trace_source"] = "dry_run_elsa_runner" if entry.get("tier") == "full" else "dry_run_lite_runner"
    if isinstance(probe.get("trace"), dict):
        probe["trace"]["is_captured"] = True
    *_, errors = _check_trace(
        probe,
        expected_job_id=expected_job_id,
        expected_tier=expected_tier,
        expected_definition_id=expected_definition_id,
        dry_run=True,
    )
    return errors


def bind_trace_visits(trace: dict[str, Any]) -> tuple[list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]], list[str]]:
    """Each directive with its own receipt and answer: `([(directive, receipt|None, answer|None)], problems)`.

    When every directive has a `seq`, receipts and answers bind by their `seq`, so a missing receipt leaves its
    own visit empty and never shifts the others. Without `seq` (older real-run traces) they bind by position,
    and the counts must match.
    """
    problems: list[str] = []
    directives = [d for d in trace.get("directives") or [] if isinstance(d, dict)]
    receipts = [r for r in trace.get("receipts") or [] if isinstance(r, dict)]
    answers = [a for a in trace.get("answers") or [] if isinstance(a, dict)]
    if len(directives) != len(trace.get("directives") or []) or len(receipts) != len(trace.get("receipts") or []):
        problems.append("non-object directive or receipt")
    seqs = [d.get("seq") for d in directives]
    if directives and all(isinstance(q, int) and not isinstance(q, bool) for q in seqs):
        if len(set(seqs)) != len(seqs):
            problems.append("two directives share a seq")

        def by_seq(items: list[dict[str, Any]], what: str) -> dict[int, dict[str, Any]]:
            out: dict[int, dict[str, Any]] = {}
            for item in items:
                q = item.get("seq")
                if q not in seqs:
                    problems.append(f"{what} for stage {item.get('stage_id')!r} names no directive (seq {q!r})")
                elif q in out:
                    problems.append(f"two {what}s for seq {q}")
                else:
                    out[q] = item
            return out

        r_by = by_seq(receipts, "receipt")
        a_by = by_seq(answers, "answer")
        return [(d, r_by.get(d["seq"]), a_by.get(d["seq"])) for d in directives], problems
    if len(receipts) != len(directives):
        problems.append(f"receipts count ({len(receipts)}) does not match directives ({len(directives)})")
    return [(d, receipts[i] if i < len(receipts) else None, None) for i, d in enumerate(directives)], problems


def _check_trace(
    entry: dict[str, Any],
    *,
    expected_job_id: str | None = None,
    expected_tier: str | None = None,
    expected_definition_id: str | None = None,
    dry_run: bool = False,
) -> tuple[bool, bool, bool, list[str]]:
    errors: list[str] = []
    entry_tier = entry.get("tier")
    entry_def = entry.get("definition_id")
    entry_job = entry.get("job_id")
    tag = f"{entry_tier}:{entry_def}"
    trace_source = entry.get("trace_source")
    trace = entry.get("trace")

    allowed_sources = DRY_RUN_TRACE_SOURCES if dry_run else CAPTURED_TRACE_SOURCES
    if trace_source not in allowed_sources or not isinstance(trace, dict) or trace.get("is_captured") is not True:
        errors.append(f"{tag}: pending real run trace (trace_source={trace_source!r})")
        return False, False, False, errors

    directives = trace.get("directives") or []
    receipts = trace.get("receipts") or []
    roles_valid = True
    term_valid = True
    identity_valid = True

    # Strict binding of evidence to its catalog entry & definition (blocks trace reuse across entries)
    if expected_job_id is not None and entry_job != expected_job_id:
        identity_valid = False
        errors.append(f"{tag}: entry job_id {entry_job!r} != expected {expected_job_id!r}")
    if expected_tier is not None and entry_tier != expected_tier:
        identity_valid = False
        errors.append(f"{tag}: entry tier {entry_tier!r} != expected {expected_tier!r}")
    if expected_definition_id is not None and entry_def != expected_definition_id:
        identity_valid = False
        errors.append(f"{tag}: entry definition_id {entry_def!r} != expected {expected_definition_id!r}")

    trace_def = trace.get("definition_id")
    if not isinstance(trace_def, str) or not trace_def or trace_def != entry_def:
        identity_valid = False
        errors.append(f"{tag}: trace definition_id {trace_def!r} does not match entry {entry_def!r}")
    if trace.get("tier") is not None and trace.get("tier") != entry_tier:
        identity_valid = False
        errors.append(f"{tag}: trace tier {trace.get('tier')!r} does not match entry {entry_tier!r}")
    if trace.get("job_id") is not None and trace.get("job_id") != entry_job:
        identity_valid = False
        errors.append(f"{tag}: trace job_id {trace.get('job_id')!r} does not match entry {entry_job!r}")
    run_id = trace.get("run_id")
    if not isinstance(run_id, str) or not run_id.strip():
        identity_valid = False
        errors.append(f"{tag}: missing trace run_id")

    declared_stage_ids = {
        st.get("stage_id")
        for st in (entry.get("stages") or [])
        if isinstance(st, dict) and isinstance(st.get("stage_id"), str) and st.get("stage_id")
    }
    if not declared_stage_ids:
        identity_valid = False
        errors.append(f"{tag}: entry has no declared stages to bind trace directives against")

    if not directives:
        roles_valid = False
        errors.append(f"{tag}: empty directives")
    visits, bind_problems = bind_trace_visits(trace)
    for problem in bind_problems:
        roles_valid = False
        errors.append(f"{tag}: {problem}")

    seen_exec_roles: set[str] = set()
    for d, r, answer in visits:
        d_sid = d.get("stage_id")
        if d_sid not in declared_stage_ids:
            identity_valid = False
            errors.append(f"{tag}: trace stage_id {d_sid!r} is not declared on {entry_def!r}")
        if r is None:
            if dry_run and answer is not None:
                continue  # a gate the runner answered: an answer, not a receipt
            roles_valid = False
            errors.append(f"{tag}/{d_sid}: no receipt")
            continue
        r_sid = r.get("stage_id")
        if not d_sid or d_sid != r_sid:
            identity_valid = False
            errors.append(f"{tag}: directive stage_id {d_sid!r} != receipt stage_id {r_sid!r}")
        if dry_run:
            er = r.get("executed_role")
            if er is not None and er not in CANONICAL_ROLE_SET:
                roles_valid = False
                errors.append(f"{tag}/{d_sid}: non-canonical executed_role {er!r} on a stub receipt")
            elif er:
                seen_exec_roles.add(er)
        elif d.get("is_ai_turn"):
            er = r.get("executed_role")
            if not er or er not in CANONICAL_ROLE_SET:
                roles_valid = False
                errors.append(f"{tag}/{d_sid}: missing or non-canonical executed_role {er!r}")
            else:
                seen_exec_roles.add(er)
        else:
            if r.get("executed_role") is not None:
                roles_valid = False
                errors.append(f"{tag}/{d_sid}: bookkeeping step must omit executed_role")

    declared_exec = trace.get("executed_roles")
    if not isinstance(declared_exec, list) or any(er not in CANONICAL_ROLE_SET for er in declared_exec):
        roles_valid = False
        errors.append(f"{tag}: non-canonical executed_roles list")
    elif sorted(seen_exec_roles) != sorted(set(declared_exec)):
        roles_valid = False
        errors.append(f"{tag}: executed_roles summary {declared_exec!r} contradicts receipts {sorted(seen_exec_roles)!r}")

    # Strict terminal validation:
    # (a) final event has terminal == True
    # (b) max 1 terminal event per generation
    # (c) summary terminal_end strictly matches final terminal event status AND outcome
    # (d) every event's definitionId matches entry definition_id
    term = trace.get("terminal_end")
    if term not in TERMINAL_END_SET:
        term_valid = False
        errors.append(f"{tag}: invalid summary terminal_end {term!r}")

    events = trace.get("events")
    if not isinstance(events, list) or not events:
        term_valid = False
        errors.append(f"{tag}: missing lifecycle events")
    else:
        final_ev = events[-1]
        if not isinstance(final_ev, dict) or final_ev.get("terminal") is not True:
            term_valid = False
            errors.append(f"{tag}: final event must have terminal=true")

        term_by_gen: dict[int, int] = {}
        for ev in events:
            if not isinstance(ev, dict):
                term_valid = False
                errors.append(f"{tag}: non-object event")
                continue
            ev_def = ev.get("definitionId")
            if ev_def != entry_def:
                identity_valid = False
                errors.append(f"{tag}: event definitionId {ev_def!r} != entry {entry_def!r}")
            ev_run_id = ev.get("runId")
            if not isinstance(ev_run_id, str) or ev_run_id != run_id:
                identity_valid = False
                errors.append(f"{tag}: event runId {ev_run_id!r} != trace run_id {run_id!r}")
            if ev.get("terminal") is True:
                gen = ev.get("generation")
                if not isinstance(gen, int) or isinstance(gen, bool) or gen < 1:
                    term_valid = False
                    errors.append(f"{tag}: terminal event has invalid generation {gen!r}")
                else:
                    term_by_gen[gen] = term_by_gen.get(gen, 0) + 1
                ev_status = ev.get("status")
                ev_outcome = ev.get("outcome")
                if ev_status not in TERMINAL_END_SET or ev_outcome not in TERMINAL_END_SET:
                    term_valid = False
                    errors.append(f"{tag}: terminal event has invalid status/outcome ({ev_status!r}/{ev_outcome!r})")
                if ev_status != ev_outcome:
                    term_valid = False
                    errors.append(f"{tag}: terminal event status {ev_status!r} != outcome {ev_outcome!r}")
                expected_type = f"RUN.{str(ev_status).upper()}"
                if ev.get("eventType") != expected_type:
                    term_valid = False
                    errors.append(f"{tag}: terminal eventType {ev.get('eventType')!r} != {expected_type!r}")

        if not term_by_gen:
            term_valid = False
            errors.append(f"{tag}: no terminal event recorded")
        for gen, count in term_by_gen.items():
            if count > 1:
                term_valid = False
                errors.append(f"{tag}: generation {gen} has {count} terminal events (max 1 allowed)")

        if isinstance(final_ev, dict) and final_ev.get("terminal") is True:
            if final_ev.get("status") != term or final_ev.get("outcome") != term:
                term_valid = False
                errors.append(
                    f"{tag}: summary terminal_end {term!r} contradicts final event ({final_ev.get('status')!r}/{final_ev.get('outcome')!r})"
                )

    return identity_valid, (identity_valid and roles_valid), (identity_valid and term_valid), errors


# ---------------------------------------------------------------------------
# Tier delta computation, Decisions & Self-contained Lawh HTML generator
# ---------------------------------------------------------------------------

def _tier_entries_for_job(job: dict[str, Any], bundle: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    entries = bundle["entries"]
    if "local" in job["implemented_tiers"] and job.get("local_id"):
        out.append(entries[f"local:{job['local_id']}"])
    if "lite" in job["implemented_tiers"] and job.get("lite_id"):
        out.append(entries[f"lite:{job['lite_id']}"])
    if "full" in job["implemented_tiers"] and job.get("full_id"):
        out.append(entries[f"full:{job['full_id']}"])
    return out


def _roles_for_entry(entry: dict[str, Any]) -> list[str]:
    if entry.get("declared_ai_roles"):
        return list(entry["declared_ai_roles"])
    return sorted({st["role"] for st in entry.get("stages") or [] if st.get("is_ai_turn") and st.get("role")})


def _compute_tier_additions(tier_entries: list[dict[str, Any]]) -> list[str]:
    if len(tier_entries) <= 1:
        return ["Full-only job: starts at Full tier (Elsa Brain Cell / SaaS Cell)."]
    notes = []
    for prev, curr in zip(tier_entries, tier_entries[1:]):
        prev_roles = set(_roles_for_entry(prev))
        curr_roles = set(_roles_for_entry(curr))
        added_roles = sorted(curr_roles - prev_roles)
        prev_skills = {s.get("skill") for s in prev["stages"] if s.get("skill")}
        curr_skills = {s.get("skill") for s in curr["stages"] if s.get("skill")}
        added_skills = sorted(curr_skills - prev_skills)
        prev_gates = {g["action"] for g in prev.get("human_gates") or [] if g.get("action")}
        curr_gates = {g["action"] for g in curr.get("human_gates") or [] if g.get("action")}
        added_gates = sorted(curr_gates - prev_gates)
        parts = [f"stages {len(prev['stages'])} -> {len(curr['stages'])}"]
        if added_roles:
            parts.append("adds roles: " + ", ".join(added_roles))
        if added_skills:
            parts.append("adds skills: " + ", ".join(added_skills))
        if added_gates:
            parts.append("adds gates: " + ", ".join(added_gates))
        if curr.get("trace_source") == "dry_run_elsa_runner" and isinstance(curr.get("trace"), dict):
            parts.append(f"{curr['trace'].get('recorded_variants_count', 1)} recorded dry-run scenarios (stubbed client)")
        notes.append(f"{prev['tier'].title()} -> {curr['tier'].title()}: " + "; ".join(parts))
    return notes


# ---------------------------------------------------------------------------
# Plain words for the owner
# ---------------------------------------------------------------------------
# The owner reads the pages to decide whether to use the flows. What each flow does, when it runs, its steps, what
# it asks first, what it never does by itself and how it can end are shown in plain words; keys, levels, roles,
# versions, pools, stage ids and the dry-run traces sit in a closed "Details" block per flow. Nothing is cut short:
# text is shortened by whole sentences only.

STAND_IN_LINE = "Checked with a stand-in for Desktop. Not yet run on the real app."
HUB_DECISION_KEY = "use-flows-as-designed"
HUB_DECISION_SECTION = "use-flows"
HUB_OPTION_USE_ALL = "use-all"
HUB_OPTION_CHANGE_SOME = "change-some"
HUB_SLUG = "flow-catalog-review"
DEFAULT_BEING_REDESIGNED = REPO_ROOT / "review" / "being-redesigned.json"
LAWH_DECISIONS_PER_PAGE = 50
LAWH_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")

REACH_PLAIN: dict[str, str] = {
    "O": "When you ask for it in chat.",
    "M": "When someone starts it by hand in the app.",
    "S": "It can also be started automatically (by another flow, an event or a schedule) where that is set up.",
    "D": "It can be started in the Desktop app, on your own computer.",
    "A": "It can be started from Admin Studio.",
}
END_PLAIN: dict[str, str] = {
    "completed": "Finished: the job is done.",
    "paused": "Waiting: it stops at a question until someone answers.",
    "cancelled": "Stopped: someone said no, or cancelled it.",
    "halted": "Needs a person: it stops and hands the job to someone.",
    "failed": "Failed: something went wrong; it stops and says so.",
}
END_ORDER: tuple[str, ...] = ("completed", "paused", "cancelled", "halted", "failed")
POOL_PLAIN: dict[str, str] = {"desktop": "on your computer", "saas": "in the cloud"}
TIER_TITLE: dict[str, str] = {"local": "Local", "lite": "Lite", "full": "Full"}
WORD_PLAIN: dict[str, str] = {
    "pr": "pull request", "prs": "pull requests", "ac": "acceptance criteria", "adr": "decision record",
    "ci": "CI", "db": "database", "ux": "UX", "ui": "UI", "api": "API", "iac": "infrastructure code",
    "slo": "SLO", "dns": "DNS", "tls": "TLS", "sha": "commit", "url": "address",
}
# A lower-case word.word or word_word token is a key, not a word: shown as words. File names keep their dot.
FILE_EXTS = frozenset(
    {"json", "md", "yaml", "yml", "toml", "rs", "py", "ts", "js", "mjs", "lock", "txt", "sh", "html", "css", "cs",
     "go", "java", "sql", "tf", "xml", "csv", "log", "env", "lst"}
)
KEY_TOKEN_RE = re.compile(r"(?<![\w/.-])[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(?![\w/-])")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
ARROW_RE = re.compile(r"\s*(?:→|->|⇄|<->)\s*")
# Internal ticket references such as "(D15-26)" or "(Lawh D-1 Option A)" mean nothing to the owner.
TICKET_REF_RE = re.compile(r"\s*\((?:[^()]*\bD\d+(?:-\d+)?\b[^()]*|[^()]*\bLawh\b[^()]*)\)")
# Sentences that say what a step does not do, only drafts, or what was not done: kept on the step's line.
NOTE_RE = re.compile(
    r"(?i)\b(?:runs? nothing|deletes? nothing|changes? nothing|sends? nothing|sends? no\b|writes? nothing|"
    r"nothing is|no scanners?\b|without (?:a |any )?scanners?|not (?:yet )?(?:run|tested|executed|signed|scanned|"
    r"applied|sent|pushed|merged|published|deployed|revoked)\b|unsigned|only (?:drafts?|lists?|plans?|proposes?|reads?)\b|"
    r"drafts? only|read-only|never\b|do not\b|does not\b|must not\b|is not\b|are not\b)"
)
MACHINE_QUESTION_RE = re.compile(r"(?i)^(?:lite gate at|approve governed|human decision at stage)")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])")


def _upper_first(text: str) -> str:
    return text[0].upper() + text[1:] if text else ""


def humanize_id(raw: str) -> str:
    words = [w for w in re.split(r"[._:\-\s]+", str(raw or "")) if w]
    words = [WORD_PLAIN.get(w.lower(), w) for w in words]
    text = " ".join(words)
    return _upper_first(text)


def _placeholder_words(match: re.Match[str]) -> str:
    parts = [p for p in re.split(r"[.\s]+", match.group(1)) if p]
    if not parts:
        return "it"
    if parts[0] == "issue":
        return "the issue"
    last = parts[-1]
    if last in ("title", "body", "id", "url", "number", "name", "text") and len(parts) > 1:
        last = parts[-2]
    if parts[0] == "prior":
        return "the earlier " + humanize_id(last).lower()
    return "the " + humanize_id(last).lower()


def _key_words(match: re.Match[str]) -> str:
    token = match.group(0)
    if token in ("e.g", "i.e"):
        return token
    if "." in token and token.rsplit(".", 1)[1] in FILE_EXTS:
        return token
    return " ".join(WORD_PLAIN.get(w, w) for w in re.split(r"[._]", token))


# "AC-1, AC-2, ..." in a source text is an "and so on", never a cut; "base...HEAD" is a git range and stays.
ELLIPSIS_RE = re.compile(r"\s*(?:(?<![\w.])\.{3}(?![\w.])|…)")


def fill_placeholders(text: Any) -> str:
    """Template placeholders such as {{issue.title}} in words ("the issue"), and an ellipsis as "and so on"."""
    s = PLACEHOLDER_RE.sub(_placeholder_words, "" if text is None else str(text))
    return ELLIPSIS_RE.sub(" and so on", s)


def plain_text(text: Any) -> str:
    """Text for the visible part of a page: no placeholders, code marks, keys or ticket references."""
    s = fill_placeholders(text)
    s = re.sub(r"\s*\(`[^`]*`\)", "", s)
    s = s.replace("`", "")
    s = TICKET_REF_RE.sub("", s)
    s = ARROW_RE.sub(" then ", s)
    s = KEY_TOKEN_RE.sub(_key_words, s)
    return re.sub(r"\s+", " ", s).strip()


def sentences(text: str) -> list[str]:
    return [t.strip() for t in SENTENCE_SPLIT_RE.split(text.strip()) if t.strip()]


def _end_sentence(text: str) -> str:
    text = text.rstrip()
    return text if not text or text[-1] in ".!?:" else text + "."


def _lower_first(text: str) -> str:
    """Lower-case the first letter, unless the text starts with an acronym ("CI", "DNS")."""
    if not text or (len(text) > 1 and text[0].isupper() and text[1].isupper()):
        return text
    return text[0].lower() + text[1:]


def _is_arrow_chain(desc: str) -> bool:
    """A description that is only a list of stage names joined by arrows ("mark → context → split")."""
    body = desc.split(":", 1)[1] if ":" in desc.split("→")[0].split("->")[0] else desc
    parts = [p for p in ARROW_RE.split(body) if p.strip()]
    if len(parts) < 3:
        return False
    return sum(1 for p in parts if len(p.split()) <= 4) >= len(parts) - 1


def _usable_description(desc: Any, job_title: str, *, allow_chain: bool = False) -> bool:
    d = str(desc or "").strip()
    if not d or d.lower() == job_title.lower():
        return False
    if d.lower().startswith(("tamma-brain", "add lite-")) or "::" in d:
        return False
    return allow_chain or not _is_arrow_chain(d)


def plain_summary(job: dict[str, Any], tier_entries: list[dict[str, Any]]) -> tuple[str, bool]:
    """What the flow does, in one to three whole sentences; True if only the job's title could be used."""
    by_tier = {t["tier"]: t for t in tier_entries}
    # A description that is a list of step names joined by arrows comes second: "then" joins them.
    for chains in (False, True):
        for tier in ("full", "local"):
            entry = by_tier.get(tier)
            if entry and _usable_description(entry.get("description"), job["title"], allow_chain=chains):
                text = plain_text(entry["description"])
                # "Solution design: NFRs, components, ..." under the heading "Solution design": drop the label.
                label, sep, rest = text.partition(": ")
                if sep and rest and "(" not in label and len(label.split()) <= 6:
                    text = _upper_first(rest)
                sents = sentences(text)
                # The first two sentences, and any later one that says what it does not do: whole sentences only.
                keep = [x for i, x in enumerate(sents) if i < 2 or NOTE_RE.search(x)]
                return " ".join(_end_sentence(_upper_first(x)) for x in keep), False
    return _end_sentence(job["title"]), True


def _brief_is_unusable(brief: str) -> bool:
    b = brief.strip()
    return (
        not b
        or b.startswith("#")
        or "::" in b
        or b.startswith("Constant ")
        or b.lower().startswith(("governed effect", "spawn_sub_workflows", "await_human:", "execute:"))
        or bool(re.search(r"\.rs\b", b))
        or len(b.split()) < 3
    )


PROMPT_SENTENCE_RE = re.compile(r"^Use the .*\bprompt\b")


def brief_sentences(brief: str) -> list[str]:
    """A brief's sentences in plain words, without the "Use the <role> <name> prompt ..." line that opens some."""
    if _brief_is_unusable(brief):
        return []
    return [x for x in sentences(plain_text(brief)) if not PROMPT_SENTENCE_RE.match(x)]


def _title_is_raw(title: str, stage_id: str) -> bool:
    t = (title or "").strip()
    if not t or t == stage_id:
        return True
    if re.fullmatch(r"[\w.:\-]+(?:\s*\([\w: ]+\))?", t):
        return bool(re.search(r"[._:]", t.split(" (")[0]) or "(" in t or t.islower())
    return False


def plain_about(action: str | None, matrix: dict[str, dict[str, Any]]) -> str:
    """What an action does, from the action matrix's own words, as a phrase without a final period."""
    if not action:
        return ""
    about = (matrix.get(action) or {}).get("about")
    if about:
        first = sentences(plain_text(about))[0]
        return first.rstrip(".")
    fallback = {
        "forge.pr.merge": "Merge a pull request",
        "doc.accept.requirements": "Accept the requirements",
    }
    return fallback.get(action) or humanize_id(action)


def plain_step_head(stage: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> str:
    """A step's short name: its title, or the first sentence of its brief, or what its action does."""
    title = stage.get("title") or ""
    if not _title_is_raw(title, stage.get("stage_id") or ""):
        return plain_text(title)
    sents = [x for x in brief_sentences(stage.get("brief") or "") if not x.startswith("Report ")]
    if sents:
        return sents[0].rstrip(".")
    action = stage.get("human_approval_action")
    if not action:
        keys = [ak["key"] for ak in stage.get("action_keys") or [] if ak.get("level", 0) >= 20]
        action = keys[0] if len(keys) == 1 else None
    return plain_about(action, matrix) if action else humanize_id(stage.get("stage_id") or "")


def plain_step(stage: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> str:
    """A step's plain line: its short name, plus every whole sentence of its brief that says what it does not do."""
    head = plain_step_head(stage, matrix)
    notes: list[str] = []
    for sent in brief_sentences(stage.get("brief") or ""):
        if NOTE_RE.search(sent) and sent.rstrip(".") != head and sent not in notes:
            notes.append(sent)
    return " ".join([_end_sentence(head), *(_end_sentence(n) for n in notes)]) if notes else head


def plain_question(gate: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> str:
    q = gate.get("question") or ""
    if q and not MACHINE_QUESTION_RE.search(q) and not re.search(r"\b[a-z_]+\.[a-z_.]+\?$", q):
        return plain_text(q)
    action = gate.get("action") or ""
    if not action:
        return plain_text(q) if q else "May it go on?"
    about = plain_about(action, matrix)
    if action.startswith("doc.accept.") or action.endswith((".accept", ".confirm", ".ack")) or ".approve" in action:
        return f"Do you {_lower_first(about)}?"
    return f"May it {_lower_first(about)}?"


APPROVAL_ONLY_KINDS = frozenset({"gate", "await_human", "wait"})


def _is_approval_only(stage: dict[str, Any]) -> bool:
    sid = stage.get("stage_id") or ""
    return stage.get("kind") in APPROVAL_ONLY_KINDS or sid in ("approve", "wait") or sid.startswith(("approve", "accept", "confirm"))


def plain_asks(entry: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> list[str]:
    """Every approval question of a tier, in step order, with the step it comes before."""
    stages = entry.get("stages") or []
    n = len(stages)
    index = {st.get("stage_id"): i for i, st in enumerate(stages)}
    out: list[str] = []
    for gate in sorted(entry.get("human_gates") or [], key=lambda g: index.get(g.get("stage_id"), n)):
        i = index.get(gate.get("stage_id"))
        if i is None:
            line = f"It asks: {plain_question(gate, matrix)}"
        else:
            target = i + 1 if _is_approval_only(stages[i]) and i + 1 < n else i
            last = ", the last step" if target == n - 1 else ""
            head = plain_step_head(stages[target], matrix)
            line = f"Before step {target + 1} of {n}{last} ({head}), it asks: {plain_question(gate, matrix)}"
        if line not in out:
            out.append(line)
    return out


TIER_ORDER: dict[str, int] = {"full": 0, "lite": 1, "local": 2}


def plain_job_asks(tier_entries: list[dict[str, Any]], matrix: dict[str, dict[str, Any]]) -> list[str]:
    """Every approval question of a job: Full's first, then Lite's and Local's, each in step order."""
    ordered = sorted(tier_entries, key=lambda t: TIER_ORDER.get(t["tier"], 3))
    out: list[str] = []
    for entry in ordered:
        prefix = f"{TIER_TITLE.get(entry['tier'], entry['tier'])}: " if len(tier_entries) > 1 else ""
        out.extend(prefix + line for line in plain_asks(entry, matrix))
    return out


def plain_never_alone(tier_entries: list[dict[str, Any]], matrix: dict[str, dict[str, Any]], *, mark_tiers: bool = True) -> list[str]:
    """The actions a flow only takes after someone approves, from its approval steps; marked with the versions
    that hold them back when not all do."""
    ordered = sorted(tier_entries, key=lambda t: TIER_ORDER.get(t["tier"], 3))
    held: dict[str, list[str]] = {}
    for entry in ordered:
        for gate in entry.get("human_gates") or []:
            text = plain_about(gate.get("action"), matrix)
            if text and entry["tier"] not in held.setdefault(text, []):
                held[text].append(entry["tier"])
    # A version with an approval that names no action may ask before anything, so it is never said not to ask.
    vague = {t["tier"] for t in tier_entries if any(not g.get("action") for g in t.get("human_gates") or [])}
    out = []
    for text, tiers in held.items():
        if mark_tiers and len(tier_entries) > 1 and len(set(tiers) | vague) < len(tier_entries):
            text += " (" + " and ".join(TIER_TITLE.get(t, t) for t in tiers) + " only)"
        out.append(text)
    return out


def plain_ends(tier_entries: list[dict[str, Any]]) -> list[str]:
    ends = {e for t in tier_entries for e in (t.get("possible_ends") or TERMINAL_ENDS)}
    return [END_PLAIN[e] for e in END_ORDER if e in ends]


def plain_when(job: dict[str, Any]) -> list[str]:
    return [REACH_PLAIN[r] for r in job.get("reach") or [] if r in REACH_PLAIN]


def _plain_where(entry: dict[str, Any]) -> str:
    places = [POOL_PLAIN[p] for p in entry.get("pools") or [] if p in POOL_PLAIN]
    return "runs " + " or ".join(dict.fromkeys(places)) if places else "runs on your computer"


def plain_tiers(tier_entries: list[dict[str, Any]], matrix: dict[str, dict[str, Any]]) -> list[str]:
    """How Local, Lite and Full differ, if the job has more than one."""
    if len(tier_entries) < 2:
        return []
    full = next((t for t in tier_entries if t["tier"] == "full"), None)
    lines: list[str] = []
    for t in tier_entries:
        name = TIER_TITLE.get(t["tier"], t["tier"].title())
        n = len(t["stages"])
        asks = len(t.get("human_gates") or [])
        ask_text = "it does not stop to ask you anything" if not asks else (
            "it asks you once" if asks == 1 else f"it asks you {asks} times"
        )
        if t is full:
            lines.append(f"{name}: {n} steps (the ones above), {_plain_where(t)}; {ask_text}.")
            continue
        steps = "; ".join(plain_step_head(st, matrix) for st in t["stages"])
        lines.append(f"{name}: {n} steps, {_plain_where(t)}; {ask_text}. Its steps: {steps}.")
        if full is not None:
            ids = {st["stage_id"] for st in t["stages"]}
            shared = [st for st in full["stages"] if st["stage_id"] in ids]
            # Only when Full builds on the same steps; flows written apart share few step names by chance.
            if ids and len(shared) * 2 >= len(ids):
                added = [plain_step_head(st, matrix) for st in full["stages"] if st["stage_id"] not in ids]
                if added:
                    lines.append(f"Full adds to {name}: " + "; ".join(added) + ".")
    # For each action held back for approval, exactly the tiers that ask before it, when not all of them do.
    by_tiers: dict[tuple[str, ...], list[str]] = {}
    held = {t["tier"]: plain_never_alone([t], matrix, mark_tiers=False) for t in tier_entries}
    for action in plain_never_alone(tier_entries, matrix, mark_tiers=False):
        askers = tuple(t["tier"] for t in sorted(tier_entries, key=lambda e: -TIER_ORDER.get(e["tier"], 3)) if action in held[t["tier"]])
        vague = {t["tier"] for t in tier_entries if any(not g.get("action") for g in t.get("human_gates") or [])}
        if len(set(askers) | vague) < len(tier_entries):
            by_tiers.setdefault(askers, []).append(action)
    for askers, actions in by_tiers.items():
        names = " and ".join(TIER_TITLE.get(t, t.title()) for t in askers)
        verb = "asks you before it does these" if len(askers) == 1 else "ask you before they do these"
        lines.append(f"Only {names} {verb}: " + "; ".join(_lower_first(a) for a in actions) + ".")
    return lines


def plain_tested(tier_entries: list[dict[str, Any]]) -> str:
    parts = []
    for t in tier_entries:
        kind = entry_trace_kind(t)
        what = {"real": "run for real", "dry": "dry run only"}.get(kind, "not run yet")
        parts.append(f"{TIER_TITLE.get(t['tier'], t['tier'].title())}: {what}")
    real = any(entry_trace_kind(t) == "real" for t in tier_entries)
    return "Tried so far: " + "; ".join(parts) + ("." if real else ". No real run yet.")


def change_label(changes: list[dict[str, Any]] | None, reason: str | None = None) -> str:
    if not changes:
        return ""
    parts = []
    for ch in changes:
        tier = TIER_TITLE.get(ch["tier"], ch["tier"].title())
        parts.append(f"{tier} new at {ch['to']}" if not ch.get("from") else f"{tier} {ch['from']} → {ch['to']}")
    text = "Changed since last review: " + ", ".join(parts) + "."
    if reason:
        text += " " + _end_sentence(plain_text(reason))
    return text


# ---------------------------------------------------------------------------
# Versions since an earlier review (--since-ref)
# ---------------------------------------------------------------------------

def flow_versions_at(repo: Path, ref: str) -> dict[str, dict[str, str]]:
    """{"full": {flow_id: newest version}, "lite": {workflow_id: version in the newest pack}} at `ref`."""
    full = {fid: v["version"] for fid, v in pick_full_versions(_git_ls_files(repo, ref, "brain/")).items()}
    lite: dict[str, str] = {}
    pack = newest_lite_pack(_git_ls_files(repo, ref, "lite/reference/"))
    if pack:
        for wf in json.loads(_git_show(repo, ref, pack)).get("workflows", []):
            if isinstance(wf, dict) and wf.get("workflow_id"):
                lite[wf["workflow_id"]] = str(wf.get("version") or "")
    return {"full": full, "lite": lite}


def changes_since(repo: Path, since_ref: str, flows_ref: str, bundle: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Per job, each Full or Lite flow whose newest version at `flows_ref` differs from the one at `since_ref`."""
    try:
        old = flow_versions_at(repo, since_ref)
    except subprocess.CalledProcessError:
        raise ValueError(f"--since-ref {since_ref!r} is not a commit of {repo.name}") from None
    new = flow_versions_at(repo, flows_ref)
    out: dict[str, list[dict[str, Any]]] = {}
    for entry in (bundle.get("entries") or {}).values():
        tier = entry.get("tier")
        if tier not in ("full", "lite"):
            continue
        def_id = entry.get("definition_id")
        now, then = new[tier].get(def_id), old[tier].get(def_id)
        if now and now != then:
            out.setdefault(entry["job_id"], []).append({"tier": tier, "from": then, "to": now})
    for changes in out.values():
        changes.sort(key=lambda c: 0 if c["tier"] == "full" else 1)
    return out


# ---------------------------------------------------------------------------
# The one Lawh decision, on the hub; and the flows being redesigned (review/being-redesigned.json)
# ---------------------------------------------------------------------------

def build_hub_decision(job_count: int) -> dict[str, Any]:
    return {
        "key": HUB_DECISION_KEY,
        "section": HUB_DECISION_SECTION,
        "question": "Use these flows as designed?",
        "context": (
            f"The {job_count} flows are listed on this page by area. Each one links to its page, which says what it "
            "does, when it runs, its steps, what it asks you first and how it can end. To change some of them, "
            "comment on those flows and choose the second option."
        ),
        "options": [
            {
                "id": HUB_OPTION_USE_ALL,
                "label": "Yes, use them all",
                "detail": "Use every flow as it is described. Each still needs a real run before it counts as done.",
            },
            {
                "id": HUB_OPTION_CHANGE_SOME,
                "label": "Change some of them (comment on those flows)",
                "detail": "Say what to change in a comment on each flow you want changed.",
            },
        ],
    }


def load_being_redesigned(path: Path | None, jobs: list[dict[str, Any]] | None) -> dict[str, str]:
    """{job_id: a short note for the owner} from `path` (none if the file is absent), checked against `jobs`."""
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise ValueError(f"{path.name} is not JSON: {err}") from None
    if not isinstance(data, dict) or not data:
        raise ValueError(f"{path.name} must hold a JSON object of job id to a short note")
    known_ids = None if jobs is None else {j["job_id"] for j in jobs}
    for jid, note in data.items():
        if not isinstance(note, str) or not note.strip():
            raise ValueError(f"{path.name}: the note for {jid} is missing")
        if known_ids is not None and jid not in known_ids:
            raise ValueError(f"{path.name}: {jid} is not a flow in the catalog")
    return {jid: note.strip() for jid, note in data.items()}


def redesign_label(note: str | None) -> str:
    if not note:
        return ""
    text = _end_sentence(plain_text(note))
    return text if text.lower().startswith("being redesigned") else "Being redesigned: " + text


def _level_badge_class(level: int) -> str:
    if level >= 101:
        return "lvl-ask"
    if level >= 80:
        return "lvl-high"
    if level >= 50:
        return "lvl-mid"
    return "lvl-low"


def _render_tier_column(entry: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> str:
    tier = entry["tier"]
    def_id = entry["definition_id"]
    pools = ", ".join(entry.get("pools") or [])
    trace_source = entry.get("trace_source") or PENDING_TRACE_SOURCE
    trace = entry.get("trace")

    tier_actions: dict[str, dict[str, Any]] = {}
    for st in entry["stages"]:
        for ak in st.get("action_keys") or []:
            prev = tier_actions.get(ak["key"])
            if prev is None or ak["level"] > prev["level"]:
                about = (matrix.get(ak["key"]) or {}).get(
                    "about",
                    "Gate action not yet listed as a dedicated row in action-matrix-v2.toml (policy.unknown = always ask at level 101).",
                )
                tier_actions[ak["key"]] = {**ak, "about": about}
    sorted_actions = sorted(tier_actions.values(), key=lambda x: (-x["level"], x["key"]))

    stage_rows = []
    for st in entry["stages"]:
        role_html = f'<span class="pill role">{esc(st["role"])}</span>'
        if st.get("skill"):
            role_html += f' <span class="pill skill">+{esc(st["skill"])}</span>'
        if st.get("raw_role"):
            role_html += f' <span class="muted small">(alias: {esc(st["raw_role"])})</span>'
        turn_tag = "AI turn" if st.get("is_ai_turn") else "bookkeeping/op"
        gate_html = ""
        if st.get("human_approval_action"):
            gate_html = (
                f'<div class="gate-inline">Gate: <code>{esc(st["human_approval_action"])}</code>'
                f' — {esc(fill_placeholders(st.get("human_approval_question") or ""))}</div>'
            )
        stage_rows.append(
            "<tr>"
            f"<td><code>{esc(st['stage_id'])}</code></td>"
            f'<td>{role_html}<div class="muted small">{esc(turn_tag)} · {esc(st.get("proof_kind") or "receipt")}</div></td>'
            f"<td>{esc(fill_placeholders(st.get('brief') or st.get('title') or ''))}{gate_html}</td>"
            "</tr>"
        )

    action_pills = "".join(
        f'<span class="pill {_level_badge_class(int(a["level"]))}" title="{esc(a.get("about") or "")}">'
        f'{esc(a["key"])} <strong>({esc(a["level"])}{"*" if not a.get("in_matrix", True) else ""})</strong></span>'
        for a in sorted_actions
    )

    gates_html = (
        "".join(
            f'<li><code>{esc(g["stage_id"])}</code>: <code>{esc(g.get("action") or "no action of its own")}</code> — '
            f'{esc(fill_placeholders(g["question"]))}</li>'
            for g in (entry.get("human_gates") or [])
        )
        or '<li class="muted">None (each action follows the automation setting)</li>'
    )

    kind = entry_trace_kind(entry)
    is_dry = kind == "dry"
    if kind in ("real", "dry"):
        visits, _ = bind_trace_visits(trace)
        declared = {st.get("stage_id") for st in entry["stages"]}
        trace_rows = []
        for d, r, answer in visits:
            sid = d.get("stage_id")
            d_kind = d.get("kind")
            if is_dry:
                # Only what is known to be safe reaches the page: declared stage ids, plain kinds, known values.
                sid = sid if sid in declared else NOT_SHOWN
                d_kind = d_kind if isinstance(d_kind, str) and re.fullmatch(r"[a-z_]{1,32}", d_kind) else NOT_SHOWN
            er = r.get("executed_role") if r else None
            if er:
                shown = er if (not is_dry or er in CANONICAL_ROLE_SET) else NOT_SHOWN
                er_label = esc(shown) + (" (stub receipt)" if is_dry else "")
            elif is_dry:
                er_label = "none (dry run: nothing executed)"
            elif d.get("is_ai_turn"):
                er_label = f"not recorded (directive: {esc(d.get('role'))})"
            else:
                er_label = "null (bookkeeping)"
            if r:
                status, outcome = r.get("status"), r.get("outcome")
                if is_dry:
                    status, outcome = known(status, KNOWN_RECEIPT_VALUES | {NOT_SHOWN}), known(outcome, KNOWN_RECEIPT_VALUES | KNOWN_LITE_OUTCOMES | {NOT_SHOWN})
                got = f"{esc(status)} / {esc(outcome)}"
            else:
                got = "no receipt"
            row = (
                "<tr>"
                f"<td><code>{esc(sid)}</code></td>"
                f"<td>{esc(d_kind)}</td>"
                f"<td><code>{er_label}</code></td>"
                f"<td>{got}</td>"
            )
            if is_dry:
                said = f"{esc(known(answer.get('answer'), KNOWN_ANSWERS))} (by the runner)" if answer else "—"
                row += f"<td>{said}</td>"
            trace_rows.append(row + "</tr>")
        run_id = trace.get("run_id")
        if is_dry and not (isinstance(run_id, str) and (UUID_RE.match(run_id) or re.fullmatch(r"dry-run-brain-[a-z0-9.-]{1,120}", run_id))):
            run_id = NOT_SHOWN
        trace_source = (
            trace_source if trace_source in DRY_RUN_TRACE_SOURCES | CAPTURED_TRACE_SOURCES else NOT_SHOWN
        )
        where = f"From: <code>{esc(entry.get('trace_file'))}</code> · " if entry.get("trace_file") else ""
        if is_dry:
            if trace_source == "dry_run_elsa_runner":
                n_variants = trace.get("recorded_variants_count")
                n_variants = n_variants if isinstance(n_variants, int) and not isinstance(n_variants, bool) else NOT_SHOWN
                variants_note = f"{n_variants} recorded scenario(s), stubbed client"
            else:
                variants_note = "tamma-brain-flows run dry-run"
            trace_html = (
                '<details class="trace-box trace-dry">'
                f"<summary>{esc(DRY_RUN_LABEL)} · <code>{esc(trace_source)}</code> · {esc(variants_note)} · "
                f'terminal: <code>{esc(known(trace.get("terminal_end"), TERMINAL_END_SET))}</code></summary>'
                '<div class="muted small trace-meta">'
                + esc(
                    "What the runner does, step by step, with a stubbed client: no model, tool or person acted, "
                    "every receipt comes from the stub, and the runner answered any gate. "
                    "It is no evidence for sign-off; that needs a real run, still pending. "
                )
                + 
                f"{where}Run ID: <code>{esc(run_id)}</code> · "
                f'Scenario: <code>{esc(known(trace.get("run_scenario"), frozenset({"v3, pass", "v2, pass", "dry run"})) or "dry run")}</code></div>'
                '<div class="table-wrap"><table class="trace-table">'
                "<thead><tr><th>Stage</th><th>Directive</th><th>receipt.executed_role</th><th>Stub receipt</th><th>Answer</th></tr></thead>"
                f'<tbody>{"".join(trace_rows)}</tbody></table></div>'
                "</details>"
            )
        else:
            trace_html = (
                '<details class="trace-box trace-real">'
                f'<summary>Real run · <code>{esc(trace_source)}</code> · '
                f'terminal: <code>{esc(trace.get("terminal_end"))}</code></summary>'
                f'<div class="muted small trace-meta">Source: <code>{esc(entry.get("source"))}</code> · '
                f'Run ID: <code>{esc(trace.get("run_id"))}</code> · '
                f'executed_roles: <code>{esc(", ".join(trace.get("executed_roles") or []) or "none on receipts")}</code></div>'
                '<div class="table-wrap"><table class="trace-table">'
                "<thead><tr><th>Stage</th><th>Directive</th><th>receipt.executed_role</th><th>Receipt</th></tr></thead>"
                f'<tbody>{"".join(trace_rows)}</tbody></table></div>'
                "</details>"
            )
    else:
        trace_html = (
            '<div class="trace-pending">'
            f'<strong>Trace status:</strong> <span class="pill lvl-mid">{esc(PENDING_TRACE_SOURCE)}</span> — '
            "No dry run and no real run yet; no synthetic receipt is made up. A real run is required before sign-off. "
            f'<span class="muted small">Definition source: <code>{esc(entry.get("source"))}</code></span>'
            "</div>"
        )

    ends_str = ", ".join(entry.get("possible_ends") or list(TERMINAL_ENDS))
    version_html = f'<span class="muted small">version {esc(entry["version"])}</span>' if entry.get("version") else ""
    return (
        f'<div class="tier-col tier-{esc(tier)}">'
        '<div class="tier-head">'
        f'<span class="tier-badge tier-badge-{esc(tier)}">{esc(tier.upper())}</span>'
        f'<code class="def-id">{esc(def_id)}</code>'
        f"{version_html}"
        f'<span class="muted small">pool: {esc(pools or "desktop")}</span>'
        "</div>"
        f'<p class="tier-desc">{esc(fill_placeholders(entry.get("description") or entry.get("title") or ""))}</p>'
        f'<div class="meta-line"><strong>Stages ({len(entry["stages"])}):</strong> · <strong>Ends:</strong> {esc(ends_str)}</div>'
        '<div class="table-wrap"><table class="stage-table"><thead><tr><th>Stage</th><th>Role (+ skill)</th><th>Purpose &amp; Gate</th></tr></thead>'
        f'<tbody>{"".join(stage_rows)}</tbody></table></div>'
        f'<div class="sub-block"><strong>Human approval gates:</strong><ul class="gate-list">{gates_html}</ul></div>'
        f'<div class="sub-block"><strong>Action keys &amp; shipped levels:</strong><div class="pill-row">{action_pills}</div></div>'
        f"{trace_html}"
        "</div>"
    )


def _render_job_section(
    job: dict[str, Any],
    bundle: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    *,
    changes: list[dict[str, Any]] | None = None,
    change_reason: str | None = None,
    redesign_note: str | None = None,
) -> str:
    jid = job["job_id"]
    area = job["area"]
    tier_entries = _tier_entries_for_job(job, bundle)
    tier_count = len(tier_entries)
    tier_list = ",".join(t["tier"] for t in tier_entries)
    all_roles = sorted({r for t in tier_entries for r in _roles_for_entry(t)})
    has_gate = any(bool(t.get("human_gates")) for t in tier_entries)
    has_captured = any(entry_trace_kind(t) == "real" for t in tier_entries)
    has_dry = any(entry_trace_kind(t) == "dry" for t in tier_entries)
    main_entry = next((t for t in tier_entries if t["tier"] == "full"), tier_entries[-1] if tier_entries else None)

    summary, _ = plain_summary(job, tier_entries)
    steps = [plain_step(st, matrix) for st in (main_entry or {}).get("stages") or []]
    asks = plain_job_asks(tier_entries, matrix)
    never = plain_never_alone(tier_entries, matrix)
    ends = plain_ends(tier_entries)
    when = plain_when(job)
    tiers = plain_tiers(tier_entries, matrix)
    search_blob = " ".join([jid, job["title"], summary, *steps]).lower()

    def ul(items: list[str], cls: str = "") -> str:
        attr = f' class="{cls}"' if cls else ""
        return f"<ul{attr}>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>"

    blocks = [f'<p class="what">{esc(summary)}</p>']
    label = change_label(changes, change_reason)
    if label:
        blocks.insert(0, f'<p class="changed">{esc(label)}</p>')
    redesign = redesign_label(redesign_note)
    if redesign:
        blocks.insert(0, f'<p class="redesign">{esc(redesign)}</p>')
    blocks.append(f'<h4 id="when-{esc(jid)}">When it runs</h4>' + (ul(when) if when else "<p>Only when another flow starts it.</p>"))
    blocks.append(
        f'<h4 id="steps-{esc(jid)}">Steps</h4><ol class="steps">' + "".join(f"<li>{esc(s)}</li>" for s in steps) + "</ol>"
    )
    blocks.append(
        f'<h4 id="asks-{esc(jid)}">What it asks you first</h4>'
        + (
            ul(asks)
            if asks
            else "<p>It has no approval step of its own. Whether it asks before an action depends on your automation setting.</p>"
        )
    )
    blocks.append(
        f'<h4 id="never-{esc(jid)}">What it never does by itself</h4>'
        + (
            "<p>Only after someone approves:</p>" + ul(never)
            if never
            else "<p>Nothing is held back for approval in this flow beyond your automation setting.</p>"
        )
    )
    blocks.append(f'<h4 id="ends-{esc(jid)}">How it can end</h4>' + ul(ends))
    if tiers:
        names = " and ".join(TIER_TITLE.get(t["tier"], t["tier"]) for t in tier_entries)
        blocks.append(f'<h4 id="tiers-{esc(jid)}">How {esc(names)} differ</h4>' + ul(tiers))
    blocks.append(f'<p class="tested">{esc(plain_tested(tier_entries))}</p>')

    reach_text = "/".join(str(r) for r in job.get("reach") or [])
    additions = _compute_tier_additions(tier_entries)
    cols_html = "".join(_render_tier_column(t, matrix) for t in tier_entries)
    details = (
        '<details class="tech"><summary>Details</summary>'
        '<div class="tech-body">'
        f'<p class="small">Job id: <code>{esc(jid)}</code> · Area: <code>{esc(area)}</code> · Pool: <code>{esc(job["pool"])}</code> · '
        f'Reach codes: <code>{esc(reach_text)}</code> · Roles: <code>{esc(", ".join(all_roles) or "none")}</code></p>'
        '<div class="tier-delta"><strong>Tier placement and additions:</strong>'
        f'<ul>{"".join(f"<li>{esc(n)}</li>" for n in additions)}</ul></div>'
        f'<div class="tier-grid cols-{tier_count}">{cols_html}</div>'
        "</div></details>"
    )

    return (
        f'<section id="job-{esc(jid)}" class="job-card" '
        f'data-job="{esc(jid)}" data-area="{esc(area)}" '
        f'data-tier-count="{esc(tier_count)}" data-tiers="{esc(tier_list)}" '
        f'data-gated="{"true" if has_gate else "false"}" '
        f'data-captured="{"true" if has_captured else "false"}" '
        f'data-dry-run="{"true" if has_dry else "false"}" '
        f'data-changed="{"true" if changes else "false"}" '
        f'data-redesign="{"true" if redesign else "false"}" '
        f'data-search="{esc(search_blob)}">'
        f'<h3 id="heading-job-{esc(jid)}">{esc(job["title"])}</h3>'
        f'{"".join(blocks)}'
        f"{details}"
        "</section>"
    )


CSS = """
:root {
  color-scheme: dark light;
  --bg: #f7f8fb;
  --surface: #ffffff;
  --surface-2: #f1f4f9;
  --border: #d8dee9;
  --text: #111827;
  --muted: #4b5563;
  --accent: #1d4ed8;
  --local: #059669;
  --lite: #2563eb;
  --full: #7c3aed;
  --ask: #dc2626;
  --high: #c2410c;
  --mid: #a16207;
  --low: #15803d;
  --changed-bg: #fff7e6;
  --changed: #8a4b00;
}
html[data-lawh-mode="light"] { color-scheme: light; }
html[data-lawh-mode="dark"] {
  color-scheme: dark;
  --bg: #0f1117;
  --surface: #171a23;
  --surface-2: #1e2230;
  --border: #2c3244;
  --text: #e8ecf4;
  --muted: #a3adbd;
  --accent: #8ab4ff;
  --local: #34d399;
  --lite: #60a5fa;
  --full: #c084fc;
  --ask: #f87171;
  --high: #fb923c;
  --mid: #facc15;
  --low: #4ade80;
  --changed-bg: #2a2214;
  --changed: #f5c26b;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.55;
  overflow-wrap: anywhere;
}
a { color: var(--accent); }
header.page-head { padding: 20px 20px 14px; border-bottom: 1px solid var(--border); background: var(--surface); }
header.page-head h1 { margin: 0 0 6px; font-size: 1.45rem; }
header.page-head p { margin: 0 0 8px; }
.stand-in { font-weight: 600; }
.muted { color: var(--muted); }
.small { font-size: 0.8rem; }
main { padding: 16px 20px 60px; max-width: 980px; margin: 0 auto; }
h2.area-title { margin: 28px 0 8px; padding-bottom: 6px; border-bottom: 2px solid var(--border); font-size: 1.2rem; }
.decision-box, .area-list, section.job-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.decision-box { border-left: 4px solid var(--accent); }
.job-list { margin: 0; padding-left: 20px; }
.job-list li { margin: 6px 0; }
section.job-card h3 { margin: 0 0 6px; font-size: 1.1rem; }
section.job-card h4 { margin: 14px 0 4px; font-size: 0.95rem; }
section.job-card ul, section.job-card ol { margin: 0; padding-left: 22px; }
section.job-card li { margin: 2px 0; }
.what { margin: 0 0 4px; }
.changed {
  display: inline-block;
  margin: 2px 0 8px;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--changed-bg);
  color: var(--changed);
  font-size: 0.85rem;
  font-weight: 600;
}
.tested { margin: 12px 0 0; color: var(--muted); font-size: 0.88rem; }
.redesign {
  display: inline-block;
  margin: 2px 0 8px;
  padding: 3px 8px;
  border-radius: 6px;
  border-left: 3px solid var(--accent);
  background: var(--surface-2);
  font-size: 0.85rem;
  font-weight: 600;
}
.toolbar {
  position: sticky; top: 0; z-index: 20;
  display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
  padding: 10px 20px; background: var(--surface); border-bottom: 1px solid var(--border);
}
.toolbar input {
  flex: 1 1 220px; min-width: 0;
  background: var(--surface-2); color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px; font-size: 0.95rem;
}
.toolbar .count-pill { font-size: 0.84rem; color: var(--muted); }
details.tech { margin-top: 14px; border-top: 1px dashed var(--border); padding-top: 8px; }
details.tech > summary { cursor: pointer; color: var(--muted); font-weight: 600; }
.tech-body { margin-top: 8px; font-size: 0.85rem; }
.tier-delta {
  margin: 10px 0 12px; padding: 8px 12px; background: var(--surface-2);
  border-left: 3px solid var(--accent); border-radius: 6px; font-size: 0.84rem;
}
.tier-delta ul { margin: 4px 0 0; padding-left: 18px; }
.tier-grid { display: grid; gap: 12px; align-items: start; grid-template-columns: minmax(0, 1fr); }
.tier-grid.cols-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.tier-grid.cols-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
@media (max-width: 1100px) { .tier-grid.cols-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { .tier-grid.cols-2, .tier-grid.cols-3 { grid-template-columns: minmax(0, 1fr); } }
.tier-col {
  align-self: start;
  border: 1px solid var(--border); border-radius: 8px; padding: 10px; background: var(--surface-2);
  min-width: 0;
}
.tier-col > * + * { margin-top: 8px; }
.tier-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.tier-desc { margin: 0; font-size: 0.85rem; color: var(--muted); }
.meta-line { font-size: 0.82rem; color: var(--muted); }
.tier-badge { display: inline-block; font-size: 0.72rem; font-weight: 700; padding: 2px 7px; border-radius: 999px; border: 1px solid; }
.tier-badge-local { color: var(--local); }
.tier-badge-lite { color: var(--lite); }
.tier-badge-full { color: var(--full); }
.pill { display: inline-block; font-size: 0.75rem; padding: 2px 7px; border-radius: 6px; background: var(--surface); border: 1px solid var(--border); }
.pill.role { border-color: var(--accent); color: var(--accent); font-weight: 600; }
.pill.skill { border-color: var(--full); color: var(--full); }
.pill.lvl-ask { border-color: var(--ask); color: var(--ask); }
.pill.lvl-high { border-color: var(--high); color: var(--high); }
.pill.lvl-mid { border-color: var(--mid); color: var(--mid); }
.pill.lvl-low { border-color: var(--low); color: var(--low); }
.pill-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 4px; }
.table-wrap { overflow-x: auto; max-width: 100%; }
table { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
th, td { border: 1px solid var(--border); padding: 5px 7px; text-align: left; vertical-align: top; }
th { background: var(--surface); font-weight: 600; }
.sub-block { font-size: 0.82rem; }
.gate-list { margin: 4px 0 0; padding-left: 18px; }
.gate-inline { margin-top: 4px; font-size: 0.77rem; color: var(--high); }
details.trace-box { border: 1px solid var(--local); border-radius: 6px; padding: 6px 8px; background: var(--surface); font-size: 0.8rem; }
details.trace-box summary { cursor: pointer; font-weight: 600; }
details.trace-box.trace-dry { border-style: dashed; border-color: var(--mid); }
.trace-pending { border: 1px dashed var(--mid); border-radius: 6px; padding: 7px 9px; background: var(--surface); font-size: 0.8rem; }
.trace-meta { margin: 6px 0; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 0.85em; }
.hidden { display: none !important; }
@media (max-width: 600px) {
  header.page-head { padding: 14px 12px 10px; }
  header.page-head h1 { font-size: 1.2rem; }
  main { padding: 12px 10px 48px; }
  .toolbar { padding: 8px 10px; }
  .decision-box, .area-list, section.job-card { padding: 12px; }
  section.job-card ul, section.job-card ol, .job-list { padding-left: 18px; }
}
"""

THEME_JS = """
(function() {
  var root = document.documentElement;
  try {
    if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) root.setAttribute('data-lawh-mode', 'dark');
  } catch (e) {}
  window.addEventListener('message', function(ev) {
    var d = ev && ev.data;
    if (d && d.type === 'lawh:theme' && (d.mode === 'dark' || d.mode === 'light')) root.setAttribute('data-lawh-mode', d.mode);
  });
})();
"""

JS = """
(function() {
  var q = document.getElementById('f-search');
  if (!q) return;
  var countEl = document.getElementById('f-count');
  var cards = Array.prototype.slice.call(document.querySelectorAll('section.job-card'));
  function apply() {
    var sv = (q.value || '').trim().toLowerCase();
    var visible = 0;
    cards.forEach(function(c) {
      var ok = !sv || (c.getAttribute('data-search') || '').indexOf(sv) !== -1;
      c.classList.toggle('hidden', !ok);
      if (ok) visible++;
    });
    if (countEl) countEl.textContent = 'Showing ' + visible + ' of ' + cards.length + ' flows';
  }
  q.addEventListener('input', apply);
  apply();
})();
"""


def _run_counts(jobs: list[dict[str, Any]], bundle: dict[str, Any]) -> tuple[int, int, int]:
    real = dry = pending = 0
    for j in jobs:
        for te in _tier_entries_for_job(j, bundle):
            kind = entry_trace_kind(te)
            if kind == "real":
                real += 1
            else:
                pending += 1
                if kind == "dry":
                    dry += 1
    return real, dry, pending


def _page(title: str, head_html: str, body_html: str, *, toolbar: bool = False) -> str:
    bar = (
        '<div class="toolbar">'
        '<input id="f-search" type="search" placeholder="Find a flow by name or words" aria-label="Find a flow">'
        '<span id="f-count" class="count-pill"></span>'
        "</div>\n"
        if toolbar
        else ""
    )
    return (
        "<!doctype html>\n"
        '<html lang="en" data-lawh-mode="light">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="dark light">\n'
        f"<title>{esc(title)}</title>\n"
        f"<style>{CSS}</style>\n"
        f"<script>{THEME_JS}</script>\n"
        "</head>\n"
        "<body>\n"
        '<header class="page-head">\n'
        f'<h1 id="top">{esc(title)}</h1>\n'
        f'<p class="stand-in" id="stand-in">{esc(STAND_IN_LINE)}</p>\n'
        f"{head_html}"
        "</header>\n"
        f"{bar}"
        "<main>\n"
        f"{body_html}\n"
        "</main>\n"
        f"<script>{JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def _runs_line(jobs: list[dict[str, Any]], bundle: dict[str, Any]) -> str:
    real, dry, _ = _run_counts(jobs, bundle)
    return (
        f'<p class="runs"><strong>{real}</strong> real runs and <strong>{dry}</strong> dry runs so far. '
        "A dry run plays a flow's steps with a stand-in, so nothing really happens; it never counts as a real run.</p>\n"
    )


def _hub_list(
    jobs: list[dict[str, Any]],
    bundle: dict[str, Any],
    *,
    link_for: Any,
    changes: dict[str, list[dict[str, Any]]],
    change_reasons: dict[str, str],
    redesign: dict[str, str],
) -> str:
    blocks = []
    for area in [a for a in AREA_ORDER if any(j["area"] == a for j in jobs)]:
        meta = AREA_META[area]
        area_jobs = [j for j in jobs if j["area"] == area]
        items = []
        for job in area_jobs:
            summary, _ = plain_summary(job, _tier_entries_for_job(job, bundle))
            first = sentences(summary)[0] if summary else ""
            label = change_label(changes.get(job["job_id"]), change_reasons.get(job["job_id"]))
            mark = f' <span class="changed">{esc(label)}</span>' if label else ""
            again = redesign_label(redesign.get(job["job_id"]))
            if again:
                mark += f' <span class="redesign">{esc(again)}</span>'
            items.append(
                f'<li id="hub-job-{esc(job["job_id"])}"><a href="{esc(link_for(job))}">{esc(job["title"])}</a>: {esc(first)}{mark}</li>'
            )
        blocks.append(
            f'<section class="area-list" id="list-{esc(meta["slug"])}">'
            f'<h2 id="hub-area-{esc(meta["slug"])}">{esc(meta["title"])} ({len(area_jobs)} flows)</h2>'
            f'<p class="muted">{esc(meta["description"])}</p>'
            f'<ul class="job-list">{"".join(items)}</ul>'
            "</section>"
        )
    return "".join(blocks)


def _decision_box(job_count: int) -> str:
    return (
        f'<section id="{HUB_DECISION_SECTION}" class="decision-box">'
        '<h2 id="your-decision">Your decision</h2>'
        "<p><strong>Use these flows as designed?</strong> Read the flows below, or open any of them. "
        "If they are fine, choose “Yes, use them all”. To change some, comment on those flows and choose "
        "“Change some of them”.</p>"
        f'<p class="muted small">{job_count} flows in all.</p>'
        "</section>"
    )


def render_hub(
    jobs: list[dict[str, Any]],
    bundle: dict[str, Any],
    *,
    title: str,
    lawh_base_url: str,
    changes: dict[str, list[dict[str, Any]]] | None = None,
    change_reasons: dict[str, str] | None = None,
    redesign: dict[str, str] | None = None,
) -> str:
    """The owner's starting page: every flow by area, one plain line each, linking to its area page."""
    changes = changes or {}
    n_changed = sum(1 for j in jobs if changes.get(j["job_id"]))
    head = (
        "<p>This is the starting page for reviewing Tamma's flows. A flow is a job Tamma can do for you, step by step. "
        "Each line below is one flow; open it to see what it does, when it runs, its steps, what it asks you first, "
        "what it never does by itself and how it can end.</p>\n"
        + _runs_line(jobs, bundle)
        + (f"<p><strong>{n_changed}</strong> flows changed since the last review; they are marked below.</p>\n" if changes else "")
    )
    body = _decision_box(len(jobs)) + _hub_list(
        jobs,
        bundle,
        link_for=lambda j: f"{lawh_base_url}/{HUB_SLUG}-{AREA_META[j['area']]['slug']}#job-{j['job_id']}",
        changes=changes,
        change_reasons=change_reasons or {},
        redesign=redesign or {},
    )
    return _page(title, head, body)


def render_html(
    jobs: list[dict[str, Any]],
    bundle: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    *,
    title: str,
    subtitle: str,
    hub_url: str | None = None,
    with_hub: bool = False,
    changes: dict[str, list[dict[str, Any]]] | None = None,
    change_reasons: dict[str, str] | None = None,
    redesign: dict[str, str] | None = None,
) -> str:
    """A page with every flow of `jobs` in full. `with_hub` adds the hub's decision and list at the top."""
    changes = changes or {}
    change_reasons = change_reasons or {}
    redesign = redesign or {}
    head = f"<p>{esc(subtitle)}</p>\n" + _runs_line(jobs, bundle)
    if hub_url:
        head += f'<p><a href="{esc(hub_url)}">Back to the list of all flows</a></p>\n'
    body_blocks = []
    if with_hub:
        body_blocks.append(_decision_box(len(jobs)))
        body_blocks.append(
            _hub_list(jobs, bundle, link_for=lambda j: f"#job-{j['job_id']}", changes=changes, change_reasons=change_reasons,
                      redesign=redesign)
        )
    for area in [a for a in AREA_ORDER if any(j["area"] == a for j in jobs)]:
        area_jobs = [j for j in jobs if j["area"] == area]
        meta = AREA_META[area]
        body_blocks.append(
            f'<h2 id="area-{esc(meta["slug"])}" class="area-title" data-area="{esc(area)}">'
            f'{esc(meta["title"])} ({len(area_jobs)} flows)</h2>'
            f'<p class="muted">{esc(meta["description"])}</p>'
        )
        for job in area_jobs:
            jid = job["job_id"]
            body_blocks.append(
                _render_job_section(
                    job,
                    bundle,
                    matrix,
                    changes=changes.get(jid),
                    change_reason=change_reasons.get(jid),
                    redesign_note=redesign.get(jid),
                )
            )
    return _page(title, head, "".join(body_blocks), toolbar=True)


def _check_decision_sections(page: str, decisions: list[dict[str, Any]], where: str) -> None:
    if len(decisions) > LAWH_DECISIONS_PER_PAGE:
        raise ValueError(f"{where} would carry {len(decisions)} decisions; Lawh allows {LAWH_DECISIONS_PER_PAGE} a page")
    for dec in decisions:
        if f'id="{dec["section"]}"' not in page:
            raise ValueError(f"{where}: decision {dec['key']} bookmarks {dec['section']}, which is not on the page")


def generate_review_package(
    out_dir: Path,
    catalog: dict[str, Any],
    bundle: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    *,
    area_filter: str | None = None,
    split_by_area: bool = False,
    lawh_base_url: str = "https://lawh.hamzalabs.dev/p/tamma",
    changes: dict[str, list[dict[str, Any]]] | None = None,
    change_reasons: dict[str, str] | None = None,
    redesign: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Write the pages and their decisions.json files.

    There is exactly one decision, the hub's; area pages carry none.
    - split_by_area: index.html is the hub (every flow, one line each, the decision) and areas/<slug>/ hold
      the flows in full.
    - area_filter: one area page.
    - otherwise: one page with the hub's list and decision and every flow in full.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    changes = changes or {}
    change_reasons = change_reasons or {}
    jobs = catalog["jobs"]
    if area_filter:
        jobs = [j for j in jobs if j["area"] == area_filter]
        if not jobs:
            raise ValueError(f"Unknown area: {area_filter}")
    hub_url = f"{lawh_base_url}/{HUB_SLUG}"
    common = {"changes": changes, "change_reasons": change_reasons, "redesign": redesign or {}}

    def area_page(area: str, area_jobs: list[dict[str, Any]]) -> tuple[str, str, list[dict[str, Any]]]:
        meta = AREA_META[area]
        title = f"{meta['title']}: {len(area_jobs)} flows"
        decs: list[dict[str, Any]] = []
        page = render_html(
            area_jobs,
            bundle,
            matrix,
            title=title,
            subtitle=f"{meta['description']} Each flow below says what it does, when it runs, its steps, what it asks "
            "you first, what it never does by itself and how it can end. Open “Details” for the technical facts.",
            hub_url=hub_url,
            **common,
        )
        _check_decision_sections(page, decs, meta["slug"])
        return title, page, decs

    area_outputs: list[dict[str, Any]] = []
    if area_filter:
        title, index_html, decisions = area_page(area_filter, jobs)
    elif split_by_area:
        for area in AREA_ORDER:
            meta = AREA_META[area]
            area_jobs = [j for j in jobs if j["area"] == area]
            area_dir = out_dir / "areas" / meta["slug"]
            area_dir.mkdir(parents=True, exist_ok=True)
            a_title, a_html, a_decs = area_page(area, area_jobs)
            (area_dir / "index.html").write_text(a_html, encoding="utf-8")
            (area_dir / "decisions.json").write_text(json.dumps(a_decs, indent=2) + "\n", encoding="utf-8")
            area_outputs.append(
                {
                    "area": area,
                    "slug": f"{HUB_SLUG}-{meta['slug']}",
                    "title": a_title,
                    "dir": str(area_dir),
                    "sections_count": len(area_jobs),
                    "decisions_count": len(a_decs),
                }
            )
        title = f"Tamma's flows: {len(jobs)} to review"
        index_html = render_hub(jobs, bundle, title=title, lawh_base_url=lawh_base_url, **common)
        decisions = [build_hub_decision(len(jobs))]
        _check_decision_sections(index_html, decisions, "hub")
    else:
        title = f"Tamma's flows: {len(jobs)} to review"
        decisions = [build_hub_decision(len(jobs))]
        index_html = render_html(
            jobs,
            bundle,
            matrix,
            title=title,
            subtitle="Every flow, by area. Each says what it does, when it runs, its steps, what it asks you first, "
            "what it never does by itself and how it can end. Open “Details” for the technical facts.",
            with_hub=True,
            **common,
        )
        _check_decision_sections(index_html, decisions, "page")
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    (out_dir / "decisions.json").write_text(json.dumps(decisions, indent=2) + "\n", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "title": title,
        "sections_count": len(re.findall(r'<section id="job-', index_html)),
        "jobs_count": len(jobs),
        "decisions_count": len(decisions),
        "changed_count": sum(1 for j in jobs if changes.get(j["job_id"])),
        "areas": area_outputs,
    }


# ---------------------------------------------------------------------------
# review-status.yaml (strict recomputation — NEVER trusts persisted `done` rows)
# ---------------------------------------------------------------------------

def _yaml_scalar(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    s = str(val)
    if re.fullmatch(r"[A-Za-z0-9._:/-]+", s) and s not in ("true", "false", "null", "yes", "no"):
        return s
    return json.dumps(s)


def dump_review_status_yaml(state: dict[str, Any]) -> str:
    lines = [
        "# Per-job Lawh review status of the flow catalog (tamma-desktop epic D15, story D15-25).",
        "# Written by tools/flow_review.py (--init-status, --sync-status); do not edit by hand.",
        "# Per-job Done: approving any single job whose every tier has a real run flips its status to `done` immediately.",
        "# Epic D15 Exit: `epic_exit_ready` flips to `true` only when all 120 jobs are genuinely approved in Lawh",
        "# (`status == answered` and `answer.decides == true`) AND every tier has a real run (a dry run does not count) with",
        "# valid canonical executed_role and consistent terminal end states across all tiers.",
        f"schema_version: {_yaml_scalar(state['schema_version'])}",
        f"epic: {_yaml_scalar(state['epic'])}",
        f"story: {_yaml_scalar(state['story'])}",
        f"lawh_project: {_yaml_scalar(state['lawh_project'])}",
        f"lawh_slug: {_yaml_scalar(state['lawh_slug'])}",
        f"total_jobs: {_yaml_scalar(state['total_jobs'])}",
        f"approved_count: {_yaml_scalar(state['approved_count'])}",
        f"pending_count: {_yaml_scalar(state['pending_count'])}",
        f"changes_requested_count: {_yaml_scalar(state['changes_requested_count'])}",
        f"epic_exit_ready: {_yaml_scalar(state['epic_exit_ready'])}",
        "jobs:",
    ]
    for jid, row in state["jobs"].items():
        tiers_str = "[" + ", ".join(row["tiers"]) + "]"
        lines.append(f"  {jid}:")
        lines.append(f"    area: {_yaml_scalar(row['area'])}")
        lines.append(f"    title: {_yaml_scalar(row['title'])}")
        lines.append(f"    tiers: {tiers_str}")
        lines.append(f"    decision_key: {_yaml_scalar(row['decision_key'])}")
        lines.append(f"    lawh_status: {_yaml_scalar(row['lawh_status'])}")
        lines.append(f"    decision: {_yaml_scalar(row['decision'])}")
        lines.append(f"    status: {_yaml_scalar(row['status'])}")
        lines.append(f"    approved_at: {_yaml_scalar(row['approved_at'])}")
        lines.append(f"    traces_captured: {_yaml_scalar(row['traces_captured'])}")
        lines.append(f"    executed_roles_valid: {_yaml_scalar(row['executed_roles_valid'])}")
        lines.append(f"    terminal_ends_valid: {_yaml_scalar(row['terminal_ends_valid'])}")
        lines.append(f"    notes: {_yaml_scalar(row['notes'])}")
    return "\n".join(lines) + "\n"


def _parse_yaml_scalar(raw: str) -> Any:
    s = raw.strip()
    if s == "null" or s == "~":
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [x.strip().strip('"').strip("'") for x in inner.split(",")]
    if s.startswith('"') and s.endswith('"'):
        return json.loads(s)
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def load_review_status_yaml(path: Path) -> dict[str, Any]:
    state: dict[str, Any] = {"jobs": {}}
    in_jobs = False
    cur_job: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            key, _, val = line.partition(":")
            key = key.strip()
            if key == "jobs":
                in_jobs = True
                cur_job = None
            else:
                in_jobs = False
                state[key] = _parse_yaml_scalar(val)
        elif in_jobs and indent == 2:
            cur_job = line.strip().rstrip(":")
            state["jobs"][cur_job] = {}
        elif in_jobs and indent == 4 and cur_job is not None:
            k, _, v = line.strip().partition(":")
            state["jobs"][cur_job][k.strip()] = _parse_yaml_scalar(v)
    return state


def init_review_status(catalog: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    entries = bundle.get("entries") or {}
    # Count run_id usage across the entire bundle to reject trace reuse across distinct tier entries
    run_id_owners: dict[str, set[str]] = {}
    for ekey, entry in entries.items():
        if isinstance(entry, dict) and isinstance(entry.get("trace"), dict):
            rid = entry["trace"].get("run_id")
            if isinstance(rid, str) and rid.strip():
                run_id_owners.setdefault(rid.strip(), set()).add(ekey)
    reused_run_ids = {rid for rid, owners in run_id_owners.items() if len(owners) > 1}

    jobs_map: dict[str, dict[str, Any]] = {}
    for job in catalog["jobs"]:
        jid = job["job_id"]
        expected_pairs: list[tuple[str, str]] = []
        if "local" in job["implemented_tiers"] and job.get("local_id"):
            expected_pairs.append(("local", job["local_id"]))
        if "lite" in job["implemented_tiers"] and job.get("lite_id"):
            expected_pairs.append(("lite", job["lite_id"]))
        if "full" in job["implemented_tiers"] and job.get("full_id"):
            expected_pairs.append(("full", job["full_id"]))

        captured_ok = bool(expected_pairs)
        roles_ok = bool(expected_pairs)
        terms_ok = bool(expected_pairs)
        for tier, def_id in expected_pairs:
            te = entries.get(f"{tier}:{def_id}")
            if not isinstance(te, dict):
                captured_ok = roles_ok = terms_ok = False
                continue
            tc, rv, tv, _ = validate_trace_entry(
                te,
                expected_job_id=jid,
                expected_tier=tier,
                expected_definition_id=def_id,
            )
            rid = (te.get("trace") or {}).get("run_id") if isinstance(te.get("trace"), dict) else None
            if isinstance(rid, str) and rid.strip() in reused_run_ids:
                tc = rv = tv = False
            captured_ok = captured_ok and tc
            roles_ok = roles_ok and rv
            terms_ok = terms_ok and tv
        jobs_map[jid] = {
            "area": job["area"],
            "title": job["title"],
            "tiers": list(job["implemented_tiers"]),
            "decision_key": f"job-{jid}",
            "lawh_status": "open",
            "decision": None,
            "status": "pending",
            "approved_at": None,
            "traces_captured": captured_ok,
            "executed_roles_valid": roles_ok,
            "terminal_ends_valid": terms_ok,
            "notes": None,
        }
    return {
        "schema_version": 2,
        "epic": "D15",
        "story": "D15-25",
        "lawh_project": "tamma",
        "lawh_slug": "flow-catalog-review",
        "total_jobs": len(jobs_map),
        "approved_count": 0,
        "pending_count": len(jobs_map),
        "changes_requested_count": 0,
        "epic_exit_ready": False,
        "jobs": jobs_map,
    }


def _extract_verified_lawh_answer(item: dict[str, Any]) -> tuple[str, str | None, str | None, str | None]:
    """Strictly extract a trusted Lawh decision answer.

    Per Lawh trust rules:
      - `status` MUST be `"answered"` (never `open`, `stale`, or `withdrawn`).
      - `answer` MUST be a dict with `decides is True` and a non-empty `optionId`.
    """
    lawh_status = str(item.get("status") or "open").lower()
    if lawh_status != "answered":
        return lawh_status, None, None, None

    ans = item.get("answer")
    if not isinstance(ans, dict) or ans.get("decides") is not True:
        return lawh_status, None, None, None

    choice = ans.get("optionId")
    if not isinstance(choice, str) or not choice.strip():
        return lawh_status, None, None, None

    note = ans.get("notes") if ans.get("notes") is not None else ans.get("note")
    if isinstance(note, str) and not note.strip():
        note = None
    answered_at = ans.get("answeredAt") or ans.get("at") or item.get("updatedAt")
    ts_iso: str | None = None
    if isinstance(answered_at, (int, float)):
        sec = answered_at / 1000.0 if answered_at > 1e11 else float(answered_at)
        ts_iso = datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif isinstance(answered_at, str) and answered_at.strip():
        ts_iso = answered_at.strip()
    else:
        ts_iso = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return lawh_status, choice.strip(), ts_iso, str(note) if note else None


def _answer_time(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _answered_after(ts: str | None, than: str | None) -> bool:
    """Whether an answer given at `ts` is newer than one given at `than`. Unknown times are never newer."""
    mine, other = _answer_time(ts), _answer_time(than)
    return mine is not None and other is not None and mine > other


def sync_review_status(
    catalog: dict[str, Any],
    bundle: dict[str, Any],
    decisions_payloads: list[Any],
) -> dict[str, Any]:
    """Recompute EVERY job's review status & epic_exit_ready strictly from verified Lawh records + real traces.

    Never trusts previously persisted `status: done` rows from an older review-status.yaml file.
    """
    state = init_review_status(catalog, bundle)

    items: list[dict[str, Any]] = []
    for payload in decisions_payloads:
        if isinstance(payload, dict) and isinstance(payload.get("items"), list):
            items.extend(payload["items"])
        elif isinstance(payload, list):
            items.extend(payload)

    by_key = {row["decision_key"]: jid for jid, row in state["jobs"].items()}
    # A flow's own record counts only once it is answered with a verified choice; an open or unverified record
    # neither blocks the hub's answer nor decides anything.
    own: dict[str, tuple[str, str | None]] = {}
    hub_choice: tuple[str | None, str | None] = (None, None)
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        if key == HUB_DECISION_KEY:
            _, choice, ts_iso, _ = _extract_verified_lawh_answer(item)
            hub_choice = (choice, ts_iso)
            continue
        jid = by_key.get(key)
        if not jid:
            continue
        row = state["jobs"][jid]
        lawh_status, choice, ts_iso, note = _extract_verified_lawh_answer(item)
        row["lawh_status"] = lawh_status
        # The note itself stays in Lawh: it is free text, and this file is committed.
        row["notes"] = "see the note in Lawh" if note else None
        if lawh_status == "answered" and choice:
            own[jid] = (choice, ts_iso)

    # The owner's rule for the hub's "Use these flows as designed?":
    # - "Yes, use them all" approves every flow without an answered decision of its own; a flow's own answered
    #   decision stands, whenever it was given.
    # - "Change some" leaves every flow pending, except a flow whose own answered decision is newer than the hub's
    #   answer; an older one was given before the owner chose to change some, so it no longer counts.
    # - No hub answer: each flow's own answered decision counts.
    # Either way a flow is done only after a real run.
    choice, hub_ts = hub_choice
    for jid, row in state["jobs"].items():
        mine = own.get(jid)
        if mine and choice == HUB_OPTION_CHANGE_SOME and not _answered_after(mine[1], hub_ts):
            mine = None
        if mine:
            decision, ts_iso = mine
        elif choice == HUB_OPTION_USE_ALL:
            decision, ts_iso = HUB_OPTION_USE_ALL, hub_ts
            row["lawh_status"] = "answered"
        elif choice == HUB_OPTION_CHANGE_SOME:
            decision, ts_iso = HUB_OPTION_CHANGE_SOME, hub_ts
            row["lawh_status"] = "answered"
        else:
            decision, ts_iso = None, None
        row["decision"] = decision
        row["approved_at"] = None
        if decision in ("approve", "approve-move-tier", HUB_OPTION_USE_ALL):
            if row["traces_captured"] and row["executed_roles_valid"] and row["terminal_ends_valid"]:
                row["status"] = "done"
                row["approved_at"] = ts_iso
            else:
                row["status"] = "blocked_invalid_evidence"
        elif decision == "request-changes":
            row["status"] = "changes_requested"
        else:
            row["status"] = "pending"

    done_ct = sum(
        1
        for r in state["jobs"].values()
        if r["status"] == "done"
        and r["lawh_status"] == "answered"
        and r["decision"] in ("approve", "approve-move-tier", HUB_OPTION_USE_ALL)
        and r["traces_captured"]
        and r["executed_roles_valid"]
        and r["terminal_ends_valid"]
    )
    chg_ct = sum(1 for r in state["jobs"].values() if r["status"] == "changes_requested")
    pend_ct = len(state["jobs"]) - done_ct - chg_ct

    state["total_jobs"] = len(state["jobs"])
    state["approved_count"] = done_ct
    state["pending_count"] = pend_ct
    state["changes_requested_count"] = chg_ct
    state["epic_exit_ready"] = bool(len(state["jobs"]) == 120 and done_ct == 120)
    return state


# ---------------------------------------------------------------------------
# Lawh publisher
# ---------------------------------------------------------------------------

def default_lawh_cli() -> Path:
    env_cli = os.environ.get("LAWH_CLI")
    if env_cli:
        return Path(env_cli)
    return Path.home() / ".agents" / "skills" / "lawh" / "scripts" / "lawh.mjs"


def publish_to_lawh(
    folder: Path,
    *,
    project: str,
    slug: str,
    title: str,
    summary: str,
    decisions_path: Path | None,
    status: str = "in_review",
    lawh_cli: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cli = lawh_cli or default_lawh_cli()
    env = dict(os.environ)
    env.setdefault("LAWH_AGENT", "antigravity")
    cmd = [
        "node",
        str(cli),
        "publish",
        str(folder),
        "--project",
        project,
        "--slug",
        slug,
        "--title",
        title,
        "--summary",
        summary,
        "--status",
        status,
        "--json",
    ]
    if decisions_path is not None:
        cmd.extend(["--decisions", str(decisions_path)])
    return subprocess.run(cmd, env=env, text=True, capture_output=True)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Owner review of the flow catalog in Lawh: trace bundle, review pages and review/status.yaml."
    )
    parser.add_argument("--desktop", type=Path, required=True, help="Clone of Tam-ma/tamma-desktop (catalog, action matrix, Local definitions)")
    parser.add_argument("--catalog", type=Path, default=None, help=f"flow-catalog.v1.json (default: <desktop>/{DESKTOP_CATALOG.as_posix()})")
    parser.add_argument("--action-matrix", type=Path, default=None, help=f"action-matrix-v2.toml (default: <desktop>/{DESKTOP_ACTION_MATRIX.as_posix()})")
    parser.add_argument("--trace-bundle", type=Path, default=None, help="Read this trace bundle instead of building one from the flows")
    parser.add_argument("--flows-repo", type=Path, default=REPO_ROOT, help="Tam-ma/flows git repository (default: this repository)")
    parser.add_argument("--flows-ref", default="HEAD", help="Git ref inside --flows-repo (default: HEAD)")
    parser.add_argument("--captured-traces-dir", type=Path, default=None, help="Optional directory of real runs (<tier>/<definition_id>.json); none exist yet")
    parser.add_argument(
        "--lite-dry-runs",
        type=Path,
        default=None,
        metavar="DIR",
        help="Directory of Lite dry runs, <workflow_id>.jsonl, each the output of "
        "`tamma-brain-flows run dry-run --definition lite/reference/<newest>.json --workflow <id>`. "
        "Shown as dry runs (stubbed client), never as real runs",
    )
    parser.add_argument(
        "--capture-traces",
        type=Path,
        nargs="?",
        const=DEFAULT_TRACE_BUNDLE,
        default=None,
        help=f"Write the trace bundle to this JSON path (default: {DEFAULT_TRACE_BUNDLE.relative_to(REPO_ROOT).as_posix()})",
    )
    parser.add_argument("--out", type=Path, default=None, help="Output directory for self-contained Lawh HTML + decisions.json")
    parser.add_argument("--area", default=None, help="Optional single area to render")
    parser.add_argument(
        "--being-redesigned",
        type=Path,
        default=DEFAULT_BEING_REDESIGNED,
        metavar="FILE",
        help="JSON object {job_id: short note}: the flows being redesigned, labelled on their page and the hub "
        f"(default: {DEFAULT_BEING_REDESIGNED.relative_to(REPO_ROOT).as_posix()})",
    )
    parser.add_argument(
        "--since-ref",
        default=None,
        metavar="REF",
        help="Mark each flow whose newest Full or Lite version differs from the one at this git ref of --flows-repo "
        "(the last review)",
    )
    parser.add_argument(
        "--change-reasons",
        type=Path,
        default=None,
        metavar="FILE",
        help="JSON object {job_id: one-line reason}, shown beside a flow's --since-ref mark",
    )
    parser.add_argument("--split-by-area", action="store_true", help="Also emit 6 area sub-bundles (<=50 decisions each)")
    parser.add_argument("--init-status", action="store_true", help="Initialize review-status.yaml with all 120 jobs")
    parser.add_argument("--sync-status", action="append", type=Path, default=[], help="Lawh decisions JSON file(s) to sync")
    parser.add_argument("--status-file", type=Path, default=DEFAULT_STATUS_FILE, help=f"Path to the status file (default: {DEFAULT_STATUS_FILE.relative_to(REPO_ROOT).as_posix()})")
    parser.add_argument("--publish", action="store_true", help="Publish the single page (every flow and the hub decision) to Lawh")
    parser.add_argument("--publish-by-area", action="store_true", help="Publish the 6 area pages and the hub page to Lawh")
    parser.add_argument("--project", default="tamma", help="Lawh project slug (default: tamma)")
    parser.add_argument("--slug", default="flow-catalog-review", help="Lawh page slug (default: flow-catalog-review)")
    parser.add_argument("--lawh-cli", type=Path, default=None, help="Path to lawh.mjs CLI")
    args = parser.parse_args(argv)

    if args.capture_traces is not None and args.trace_bundle is not None:
        parser.error("--capture-traces builds a bundle; --trace-bundle reads one. Give one of them.")
    builds_bundle = args.trace_bundle is None
    if builds_bundle or args.catalog is None or args.action_matrix is None:
        needed = [rel for rel in DESKTOP_FILES if builds_bundle or rel in (DESKTOP_CATALOG, DESKTOP_ACTION_MATRIX)]
        missing = [rel.as_posix() for rel in needed if not (args.desktop / rel).is_file()]
        if args.catalog is not None:
            missing = [m for m in missing if m != DESKTOP_CATALOG.as_posix()]
        if args.action_matrix is not None:
            missing = [m for m in missing if m != DESKTOP_ACTION_MATRIX.as_posix()]
        if missing:
            raise SystemExit(
                f"--desktop {args.desktop} is not a clone of Tam-ma/tamma-desktop with the files this tool reads; "
                "missing: " + ", ".join(missing)
            )

    catalog = load_catalog(args.catalog or args.desktop / DESKTOP_CATALOG)
    matrix = load_action_matrix(args.action_matrix or args.desktop / DESKTOP_ACTION_MATRIX)

    if builds_bundle:
        bundle = capture_trace_bundle(
            catalog,
            matrix,
            args.flows_repo,
            args.flows_ref,
            args.desktop,
            captured_dir=args.captured_traces_dir,
            lite_dry_runs=args.lite_dry_runs,
        )
        if args.capture_traces is not None:
            args.capture_traces.parent.mkdir(parents=True, exist_ok=True)
            args.capture_traces.write_text(json.dumps(bundle, separators=(",", ":")) + "\n", encoding="utf-8")
            print(json.dumps({"captured": str(args.capture_traces), "counts": bundle["catalog_counts"]}))
    else:
        bundle = json.loads(args.trace_bundle.read_text(encoding="utf-8"))
        try:
            check_trace_bundle(bundle)
        except ValueError as err:
            raise SystemExit(str(err)) from None

    if args.init_status:
        state = init_review_status(catalog, bundle)
        args.status_file.parent.mkdir(parents=True, exist_ok=True)
        args.status_file.write_text(dump_review_status_yaml(state), encoding="utf-8")
        print(json.dumps({"initialized": str(args.status_file), "total_jobs": state["total_jobs"]}))

    if args.sync_status:
        payloads = [json.loads(p.read_text(encoding="utf-8")) for p in args.sync_status]
        state = sync_review_status(catalog, bundle, payloads)
        args.status_file.parent.mkdir(parents=True, exist_ok=True)
        args.status_file.write_text(dump_review_status_yaml(state), encoding="utf-8")
        print(
            json.dumps(
                {
                    "synced": str(args.status_file),
                    "approved_count": state["approved_count"],
                    "pending_count": state["pending_count"],
                    "changes_requested_count": state["changes_requested_count"],
                    "epic_exit_ready": state["epic_exit_ready"],
                }
            )
        )

    if args.out is not None:
        split = args.split_by_area or args.publish_by_area
        try:
            redesign = load_being_redesigned(args.being_redesigned, catalog["jobs"])
            changes = changes_since(args.flows_repo, args.since_ref, args.flows_ref, bundle) if args.since_ref else {}
            change_reasons: dict[str, str] = {}
            if args.change_reasons is not None:
                raw = json.loads(args.change_reasons.read_text(encoding="utf-8"))
                if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
                    raise ValueError("--change-reasons must hold a JSON object of job_id to a one-line reason")
                change_reasons = raw
            summary = generate_review_package(
                args.out,
                catalog,
                bundle,
                matrix,
                area_filter=args.area,
                split_by_area=split,
                lawh_base_url=f"https://lawh.hamzalabs.dev/p/{args.project}",
                changes=changes,
                change_reasons=change_reasons,
                redesign=redesign,
            )
        except (ValueError, json.JSONDecodeError) as err:
            raise SystemExit(str(err)) from None
        print(json.dumps(summary))

        if args.publish:
            res = publish_to_lawh(
                args.out,
                project=args.project,
                slug=args.slug,
                title=summary["title"],
                summary="Every flow in plain words, with one decision: use them as designed? Dry runs only; real runs pending.",
                decisions_path=args.out / "decisions.json",
                lawh_cli=args.lawh_cli,
            )
            if res.returncode != 0:
                sys.stderr.write(res.stdout)
                sys.stderr.write(res.stderr)
                return res.returncode
            print(res.stdout.strip())

        if args.publish_by_area:
            published = []
            for area_info in summary["areas"]:
                adir = Path(area_info["dir"])
                res = publish_to_lawh(
                    adir,
                    project=args.project,
                    slug=area_info["slug"],
                    title=area_info["title"],
                    summary=f"{area_info['sections_count']} flows in plain words; dry runs only, real runs pending.",
                    decisions_path=adir / "decisions.json",
                    lawh_cli=args.lawh_cli,
                )
                if res.returncode != 0:
                    sys.stderr.write(res.stdout)
                    sys.stderr.write(res.stderr)
                    return res.returncode
                published.append({"slug": area_info["slug"], "output": json.loads(res.stdout)})
            hub_dir = args.out / "_hub_upload"
            hub_dir.mkdir(parents=True, exist_ok=True)
            (hub_dir / "index.html").write_text((args.out / "index.html").read_text(encoding="utf-8"), encoding="utf-8")
            (hub_dir / "decisions.json").write_text((args.out / "decisions.json").read_text(encoding="utf-8"), encoding="utf-8")
            hub_res = publish_to_lawh(
                hub_dir,
                project=args.project,
                slug=args.slug,
                title=summary["title"],
                summary="The starting page: every flow in one plain line, linking to its area page, and one decision.",
                decisions_path=hub_dir / "decisions.json",
                lawh_cli=args.lawh_cli,
            )
            if hub_res.returncode != 0:
                sys.stderr.write(hub_res.stdout)
                sys.stderr.write(hub_res.stderr)
                return hub_res.returncode
            published.append({"slug": args.slug, "output": json.loads(hub_res.stdout)})
            print(json.dumps({"published_pages": published}, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

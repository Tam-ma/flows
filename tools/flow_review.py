#!/usr/bin/env python3
"""Owner review of the flow catalog in Lawh: one page section and one decision per job.

Moved from Tam-ma/tamma-desktop (scripts/flow-review-publish, epic D15, story D15-25).

Reads:
  - From a clone of Tam-ma/tamma-desktop (--desktop):
      * schemas/flow-catalog.v1.json (120 jobs across 6 areas, 15 canonical roles, unified terminal ends)
      * crates/tamma-decide/src/matrix/action-matrix-v2.toml (shipped action keys & levels)
      * Local definitions (17): crates/tamma-workflows/src/{engine.rs,local_catalog.rs,repo_hygiene.rs,
        git_commit_push.rs,status_answer.rs}. They are not in this repository yet.
  - From this repository at HEAD (or --flows-repo / --flows-ref), by `git show`:
      * Lite definitions (40): lite/reference/1.3.0.json
      * Full definitions (120): brain/<id>/<newest version>.json
  - Dry runs, shown on the pages and labelled as dry runs (a stubbed client; nothing was executed):
      * Full: expected/brain/<id>/<the same version>.json, recordings of tamma's Tamma.FlowRunner with a
        stubbed client (`dry_run_elsa_runner`).
      * Lite: --lite-dry-runs <dir>/<workflow_id>.jsonl, the output of
        `tamma-brain-flows run dry-run --definition lite/reference/1.3.0.json --workflow <id>`
        (`dry_run_lite_runner`).
  - Real runs: optional --captured-traces-dir (<dir>/{local,lite,full}/<definition_id>.json) from
    tamma-workflows, tamma-brain-flows, or Tamma.FlowRunner. None exist yet.
    NEVER manufactures synthetic/mocked receipts or executed_role values from static definitions.
    A dry run is not real evidence. Any tier entry without a real run counts as pending a real run (with a dry
    run, or with `trace_source: "pending_real_run"` and `trace: null`).

Outputs:
  - Trace bundle (--capture-traces, by default review/out/trace-bundle.v1.json, not committed) covering all
    177 tier entries (17 Local + 40 Lite + 120 Full), counting real runs, dry runs and pending real runs
    apart.
  - Self-contained Lawh review bundle (index.html with strictly 120 <section id="job-<job_id>"> sections,
    dark/light data-lawh-mode support, zero external CDNs, full HTML escaping; decisions.json with strictly
    120 1-per-job decisions).
  - Optional 6-area split bundle (16+14+14+27+26+23 = 120 decisions, each <= 50 for Lawh's per-page limit)
    plus master hub page linking all 6 area pages.

The Lawh project (`tamma`), the hub slug (`flow-catalog-review`), the area slugs
(`flow-catalog-review-<area slug>`) and the decision keys (`job-<job_id>`) must not change: the answers
already given in Lawh are keyed by them.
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

from layout import clean_env  # tools/, beside this file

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
        env=clean_env(),
    )


def _git_rev_parse(repo: Path, ref: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", ref],
        text=True,
        stderr=subprocess.PIPE,
        env=clean_env(),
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
        ha = None
        if st["stage_id"] in ("push", "commit_push"):
            ha = "git.push"
        elif st["stage_id"] in ("open_pr", "merge", "merge_local"):
            ha = "forge.pr.merge" if "merge" in st["stage_id"] else "forge.pr.create"
        elif is_gate:
            ha = "doc.accept.plan"
        if ha:
            human_gates.append(
                {
                    "stage_id": st["stage_id"],
                    "action": ha,
                    "question": f"Lite gate at stage {st['stage_id']} ({ha})",
                }
            )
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
            "human_approval_question": f"Lite gate at {st['stage_id']}" if ha else None,
            "proof_kind": "acceptance_checks" if st.get("acceptance_checks") else "receipt",
            "brief": (st.get("template") or "").strip().splitlines()[0][:240] if st.get("template") else st.get("title", ""),
        }
        st_obj.update({k: st[k] for k in _PATH_KEYS if k in st})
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
        "source": f"flows@{flows_sha[:7]}:lite/reference/1.3.0.json",
        "trace_source": trace_source,
        "trace_file": trace_file,
        "pools": ["desktop"],
        "limits": wf.get("limits") or {},
        "gates": wf.get("gates") or {},
        "has_paths": True,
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
        brief = brief_lines[0][:240] if brief_lines else f"{kind}: {sid}"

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
        st_obj.update({k: st[k] for k in _PATH_KEYS if k in st})
        if "on_revise_stage" in st:
            st_obj["max_revise_rounds"] = spec.get("max_revise_rounds")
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
        "loops": spec.get("loops") or {},
        "has_paths": True,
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


def _git_ls_files(repo: Path, ref: str, *prefixes: str) -> list[str]:
    return subprocess.check_output(
        ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", ref, "--", *prefixes],
        text=True,
        stderr=subprocess.PIPE,
        env=clean_env(),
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
    lite_pack = json.loads(_git_show(flows_repo, flows_ref, "lite/reference/1.3.0.json"))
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
                raise RuntimeError(f"Lite playbook {lit!r} missing from lite/reference/1.3.0.json")
            entry = build_lite_entry(
                job, lite_by_id[lit], flows_sha, matrix, captured_dir=captured_dir, lite_dry_runs=lite_dry_runs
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
        prev_gates = {g["action"] for g in prev.get("human_gates") or []}
        curr_gates = {g["action"] for g in curr.get("human_gates") or []}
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


def build_decisions_for_jobs(jobs: list[dict[str, Any]], bundle: dict[str, Any]) -> list[dict[str, Any]]:
    decisions: list[dict[str, Any]] = []
    for job in jobs:
        jid = job["job_id"]
        tier_entries = _tier_entries_for_job(job, bundle)
        tier_names = " / ".join(t["tier"].title() for t in tier_entries)
        all_roles = sorted({r for t in tier_entries for r in _roles_for_entry(t)})
        real_ct = sum(1 for t in tier_entries if entry_trace_kind(t) == "real")
        dry_ct = sum(1 for t in tier_entries if entry_trace_kind(t) == "dry")
        max_lvl = 0
        for t in tier_entries:
            for st in t["stages"]:
                for ak in st.get("action_keys") or []:
                    if ak["level"] > max_lvl:
                        max_lvl = ak["level"]
        reach_str = "/".join(job.get("reach") or [])
        context = (
            f"{job['title']} · Area: {AREA_META[job['area']]['title']} · "
            f"Tiers: {tier_names} · Pool: {job['pool']} · Reach: {reach_str} · "
            f"AI roles: {', '.join(all_roles) if all_roles else 'bookkeeping-only'} · "
            f"Real runs: {real_ct}/{len(tier_entries)} · Dry runs: {dry_ct}/{len(tier_entries)} · Max action level: {max_lvl}"
        )
        decisions.append(
            {
                "key": f"job-{jid}",
                "section": f"job-{jid}",
                "question": f"{jid}: approve this flow across its tiers?",
                "context": context[:3900],
                "options": [
                    {
                        "id": "approve",
                        "label": "Approve as designed (all tiers)",
                        "detail": f"Signs off {jid} ({tier_names}) including stages, roles, actions, dry runs, and real-run status.",
                    },
                    {
                        "id": "approve-move-tier",
                        "label": "Approve with tier adjustment (specify in notes)",
                        "detail": f"Approves {jid} with a requested tier-split placement change noted in comments.",
                    },
                    {
                        "id": "request-changes",
                        "label": "Request changes (specify in notes)",
                        "detail": f"Holds sign-off on {jid} until requested stage, role, gate, or action updates land.",
                    },
                ],
            }
        )
    return decisions


def _level_badge_class(level: int) -> str:
    if level >= 101:
        return "lvl-ask"
    if level >= 80:
        return "lvl-high"
    if level >= 50:
        return "lvl-mid"
    return "lvl-low"


_PATH_WORDS = {"complete": "the run completes", "escalate": "escalates", "halt": "halts", "retry": "retries",
               "ask": "asks the person"}
# A Lite run that escalates waits for the person; a Full run ends.
_LITE_WORDS = {**_PATH_WORDS, "escalate": "pauses for the person"}
_LITE_KEYS = (("on_pass", "pass"), ("on_fail", "fail"), ("on_revise", "revise"), ("on_denied", "denied"),
              ("on_depth_limit", "depth limit"), ("on_exhausted", "retries used up"))
_PATH_KEYS = ("routes", "choices", "result", "only_on_fail", "finally", "on_revise_stage",
              "max_retries", *(k for k, _ in _LITE_KEYS))


def next_stage(stages: list[dict], i: int) -> tuple[str | None, str | None]:
    """(the stage that follows stage i when it goes on, what the run does when none follows and it is not just done).

    As tamma's NextNormal, NextFinally and NextInUndo: undo (`only_on_fail`) stages are no part of the way on,
    and one that is done goes to the undo stage that directly follows, or the run ends escalated.
    """
    later = [s for s in stages[i + 1:]]
    if stages[i].get("only_on_fail"):
        after = next((s for s in later if not s.get("finally")), None)
        return (after["stage_id"], None) if after and after.get("only_on_fail") else (None, "ends escalated")
    after = (next((s for s in later if not s.get("only_on_fail") and not s.get("finally")), None)
             or next((s for s in later if s.get("finally")), None))
    return (after["stage_id"] if after else None), None


def _path(route: Any, next_id: str | None, loops: dict, end: str | None = None, words: dict = _PATH_WORDS) -> str:
    """One route of a flow file in words. A route this does not know is shown as written."""
    if route == "next":
        return f"next ({next_id})" if next_id else end or "the run completes"
    if isinstance(route, str):
        return words.get(route, route)
    if not isinstance(route, dict):
        return json.dumps(route)
    if "goto" in route:
        reset = route.get("reset")
        note = f" (starts the count of {', '.join(map(str, reset))} again)" if isinstance(reset, list) and reset else ""
        loop = route.get("loop")
        if not loop:
            return str(route["goto"]) + note
        most = (loops.get(loop) or {}).get("max")
        if not most:
            return f"back to {route['goto']} ({loop}){note}"
        then = (_path(route["else"], next_id, loops, end, words) if "else" in route
                else "the step's failed path, or escalates")
        return f"back to {route['goto']}, at most {most} times ({loop}){note}; then {then}"
    if "end" in route:
        return f"ends {route['end']}"
    ask = route.get("ask")
    if isinstance(ask, dict):
        who = "asks, the Orchestrator may answer" if ask.get("answers") == "orchestrator" else "asks the person"
        choices = " \u00b7 ".join(f"{k}: {_path(v, next_id, loops, end, words)}" for k, v in (ask.get("choices") or {}).items())
        return f"{who} [{choices or 'retry \u00b7 abort'}]"
    return json.dumps(route)


def _ways(stage: dict) -> list[tuple[str, Any]]:
    """(answer, route) of a stage, the ways on it takes without a word in the file too."""
    if any(k in stage for k, _ in _LITE_KEYS):
        # The engine leaves a retry only for a goto, or (protocol 2) a delivery whose refusal goes somewhere:
        # otherwise the stage retries until it passes, whatever max_retries and on_exhausted say.
        leaves = isinstance(stage.get("on_exhausted"), dict) or (
            stage.get("kind") == "deliver" and stage.get("on_exhausted") == "escalate"
            and stage.get("on_denied", "escalate") != "escalate")
        return [(label, stage[k]) for k, label in _LITE_KEYS if k in stage and (k != "on_exhausted" or leaves)]
    routes = stage.get("routes") or {}
    if stage.get("kind") == "gate":
        labels = stage.get("choices") or {}
        if labels:
            ways = [(labels[c], routes.get(c, "next")) for c in labels]
        else:
            labels = {"approve": "approve"}
            ways = [("approve", routes.get("approve", "next")), ("decline", routes.get("denied", {"end": "declined"}))]
            labels["denied"] = "decline"
        return ways + [(k, v) for k, v in routes.items() if k not in labels]
    ways = [] if stage.get("result") or "pass" in routes or "completed" in routes else [("done", "next")]
    ways += list(routes.items())
    if stage.get("on_revise_stage") and "revise" not in routes:
        ways.append(("revise", {"goto": stage["on_revise_stage"], "rounds": stage.get("max_revise_rounds")}))
    return ways


def stage_paths(stage: dict, next_id: str | None, loops: dict, end: str | None = None) -> list[str]:
    """Where a stage goes, one line for each answer, choice or end of it."""
    lite = any(k in stage for k, _ in _LITE_KEYS)
    words = _LITE_WORDS if lite else _PATH_WORDS
    out = []
    for label, route in _ways(stage):
        if stage.get("only_on_fail") and route != "next":
            out.append(f"{label}: ends escalated")
            continue
        if isinstance(route, dict) and "rounds" in route:
            most = route["rounds"]
            out.append(f"{label}: back to {route['goto']}" + (f", at most {most} times; then the step fails" if most else ""))
            continue
        line = f"{label}: {_path(route, next_id, loops, end, words)}"
        if lite and label == "fail" and route == "retry":
            leaves = any(w == "retries used up" for w, _ in _ways(stage))
            line = f"fail: retries (at most {stage.get('max_retries')} times)" if leaves else "fail: retries until it passes"
        out.append(line)
    return out


_BOX_W, _LANE_W, _LINE_H, _GAP = 300, 14, 15, 28


_CHAR_W, _NOTE_CHARS, _LABEL_CHARS = 6.7, 42, 62


def _nested(route: Any, via: str, loops: dict) -> list[tuple[str, str]]:
    """(how one gets there, target) for each jump inside an ask's choices or after a loop's limit."""
    out = []
    if isinstance(route, dict) and isinstance(route.get("ask"), dict):
        for choice, then in (route["ask"].get("choices") or {}).items():
            if isinstance(then, dict) and "goto" in then:
                out.append((f"{via}, {choice}", str(then["goto"])))
                out += _nested(then.get("else"), f"{via}, {choice} at its limit", loops) if "else" in then else []
            else:
                out += _nested(then, f"{via}, {choice}", loops)
    elif isinstance(route, dict) and "goto" in route:
        out.append((via, str(route["goto"])))
        out += _nested(route.get("else"), via, loops) if "else" in route else []
    return out


# A note of a drawn flow (review/drawn) that starts with one of these is for the owner: the diagram and the page show it.
# The other notes are for who checks the drawing against the engine.
TOLD = ("Bug:", "In the app:", "Known problem, being fixed:", "Note:")


def _may(may: list | None, ask: dict) -> str:
    """Who besides you may answer an ask, or ""."""
    if may is None and ask.get("answers") == "orchestrator":
        return "the Orchestrator may answer"
    return f"the Orchestrator may pick {', '.join(may)}" if may else ""


def _branch(depth: int, answer: str, route: Any, ctx: tuple, may: list | None = None) -> list[tuple[int, str, str, str]]:
    """The tree of one answer inside a box, as rows (depth, kind, answer, where it goes).

    Kinds: "ask" is a question, its choices one deeper; "note" says who else may answer it; "again", "back",
    "ahead", "on" and "end" are where an answer leads.
    """
    sid, next_id, loops, end, words, ids = ctx

    def to(target: str) -> tuple[str, str]:
        if target == sid:
            return "again", "this step again"
        if target not in ids:
            return "ahead", target
        return ("back" if ids.index(target) < ids.index(sid) else "ahead"), f"{ids.index(target) + 1}. {target}"

    if route == "next":
        return [(depth, "on", answer, to(next_id)[1]) if next_id else (depth, "end", answer, end or "the run completes")]
    if route == "retry":
        return [(depth, "again", answer, "this step again")]
    if isinstance(route, dict) and isinstance(route.get("ask"), dict):
        ask = route["ask"]
        rows = [(depth, "ask", answer, "asks you")]
        if _may(may, ask):
            rows.append((depth + 1, "note", "", _may(may, ask)))
        for choice, then in (ask.get("choices") or {"retry": "retry", "abort": "abort"}).items():
            rows += _branch(depth + 1, str(choice), then, ctx)
        return rows
    if isinstance(route, dict) and "goto" in route:
        kind, where = to(str(route["goto"]))
        most = route.get("rounds") or (loops.get(route.get("loop")) or {}).get("max")
        rows = [(depth, kind, answer, where + (f", max {most}" if most else ""))]
        if "else" in route:
            rows += _branch(depth + 1, "then" if most else "at its limit", route["else"], ctx, may)
        return rows
    if route == "halt":
        return [(depth, "end", answer, "stops, hands you the run")]
    return [(depth, "end", answer, _path(route, next_id, loops, end, words))]


def _diagram_stage(stage: dict, next_id: str | None, loops: dict, end: str | None, ids: list[str]
                   ) -> tuple[list[tuple[str, str]], list[tuple[int, str, str, str]], list[str]]:
    """(arrows as (label, target stage id), the tree inside the box, lines of text inside the box). "" is the
    end of the flow.

    The paths are those of `stage_paths` (`_ways`). Every answer that does not simply go on is in the tree,
    with every choice of every question it leads to. Jumps to another step are arrows too, but not those from
    inside an ask to a report step: most steps offer one, and drawn they would hide the flow.
    """
    arrows, tree, notes = [], [], []
    sid = stage.get("stage_id")
    may = stage.get("orchestrator_may") or {}
    words = _LITE_WORDS if any(k in stage for k, _ in _LITE_KEYS) else _PATH_WORDS
    ctx = (sid, next_id, loops, end, words, ids)
    if stage.get("only_on_fail"):
        notes.append("undo step: only after a failure")

    def extra(route: Any, via: str) -> None:
        for how, target in _nested(route, via, loops):
            if target != sid and not target.startswith("report"):
                arrows.append((how, target))

    for label, route in _ways(stage):
        label = str(label)
        if stage.get("only_on_fail") and route != "next":
            tree += [(0, "end", label, "ends escalated")]
        elif route == "next" and (next_id or not end):
            arrows.append((label, next_id or ""))
        elif route == "complete":
            arrows.append((label, ""))
        elif isinstance(route, dict) and "goto" in route:
            most = route.get("rounds") or (loops.get(route.get("loop")) or {}).get("max")
            arrows.append((label + (f" (max {most})" if most else ""), str(route["goto"])))
            then = route.get("else")
            if then is not None:
                after = f"{label} after {most}" if most else f"{label} at its limit"
                tree += _branch(0, after, then, ctx, may.get(label))
                extra(then, after)
        else:
            tree += _branch(0, label, route, ctx, may.get(label))
            if isinstance(route, dict) and "ask" in route:
                extra(route, label)
    notes += [str(n) for n in stage.get("notes") or () if str(n).startswith(TOLD)]
    return arrows, tree, notes


def _wrapped(line: str, chars: int = _NOTE_CHARS) -> list[str]:
    """A line of a box, broken at spaces to fit it."""
    out = [""]
    for word in line.split(" "):
        if out[-1] and len(out[-1]) + 1 + len(word) > chars:
            out.append("  " + word)
        else:
            out[-1] = f"{out[-1]} {word}" if out[-1] else word
    return out


# A row of a box's tree: the colour and the mark of where an answer leads.
_LEADS = {"again": ("back", "\u21bb"), "back": ("back", "\u2191"), "ahead": ("ahead", "\u2193"),
          "on": ("onward", "\u2193"), "end": ("bad", "\u25a0"), "ask": ("review", "?")}
_ROW_H, _INDENT = 19, 18


def _tree_rows(tree: list[tuple[int, str, str, str]]) -> list[tuple[int, str, str, str]]:
    """The tree fitted to the box's width. Where an answer's words leave no room for where it leads, that goes
    on the row under it (kind "under:"); what is still too long goes on further rows (kind "more:")."""
    out = []
    for depth, kind, answer, where in tree:
        left = 12 + _INDENT * depth
        if kind == "note":
            out += [(depth, kind, "", part.strip()) for part in _wrapped(where, int((_BOX_W - left - 8) / _CHAR_W))]
            continue
        beside = left + (round(_CHAR_W * len(answer)) + 6 if answer else 0)
        room = int((_BOX_W - beside - 22) / _CHAR_W) - 2  # the mark and its space
        if len(where) > max(room, 0) and room < 16:
            out += [(depth, kind, part.strip(), "") for part in _wrapped(answer, int((_BOX_W - left - 8) / _CHAR_W))]
            room = int((_BOX_W - left - 30) / _CHAR_W) - 2
            first, *rest = _wrapped(where, room)
            out.append((depth, "under:" + kind, "", first))
        else:
            first, *rest = _wrapped(where, room)
            out.append((depth, kind, answer, first))
        out += [(depth, "more:" + kind, answer, part.strip()) for part in rest]
    return out


def _jump_label(answers: list[str], target: str) -> str:
    """The answers that take a jump, and its target, which is never cut off."""
    said, tail = " \u00b7 ".join(answers), f" \u2192 {target}"
    room = max(_LABEL_CHARS - len(tail), 12)
    return (said if len(said) <= room else said[: room - 1] + "\u2026") + tail


def _lanes(spans: list[tuple[int, int]]) -> list[int]:
    """A lane for each span of rows, so that no two in one lane overlap. Short spans lie nearest."""
    lane = [0] * len(spans)
    used: list[list[tuple[int, int]]] = []
    for k in sorted(range(len(spans)), key=lambda k: (spans[k][1] - spans[k][0], spans[k])):
        low, high = spans[k]
        n = next((n for n, held in enumerate(used) if all(high < a or low > b for a, b in held)), len(used))
        if n == len(used):
            used.append([])
        used[n].append((low, high))
        lane[k] = n
    return lane


# The look of a box, by the kind of step: its colour and a 24x24 stroke icon. The colours are the page's
# variables where it has them, so light and dark both work.
_CARDS = {
    "work": ("var(--work,#64748b)", "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2"),
    "shared": ("var(--shared,#2563eb)", "M13 10V3L4 14h7v7l9-11h-7z"),
    "review": ("var(--review,#7c3aed)", "M15 12a3 3 0 11-6 0 3 3 0 016 0zM2.5 12C4 7.9 7.7 5 12 5s8 2.9 9.5 7c-1.5 4.1-5.2 7-9.5 7s-8-2.9-9.5-7z"),
    "gate": ("var(--gate,#b45309)", "M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z"),
}
_ONWARD, _AHEAD, _BACK, _RED = "var(--onward,#0891b2)", "var(--ahead,#059669)", "var(--back,#d97706)", "var(--bad,#dc2626)"


def _card_kind(stage: dict) -> str:
    if stage.get("sub_flow"):
        return "shared"
    return {"gate": "gate", "review_vote": "review", "wait": "review"}.get(stage.get("kind"), "work")


def _tree_svg(rows: list[tuple[int, str, str, str]], x: float, top: float, text) -> list[str]:
    """A box's tree: a line down from each question to each of its answers, and a chip for where it leads."""
    out, above, labelled = [], {}, False
    for n, (depth, kind, answer, where) in enumerate(rows):
        y = top + _ROW_H * n + 9
        left = x + 12 + _INDENT * depth
        more, under = kind.startswith("more:"), kind.startswith("under:")
        kind = kind.removeprefix("more:").removeprefix("under:")
        first = not (more or under or labelled)
        labelled = bool(answer) and not where
        if depth and first and kind != "note":
            stem = left - _INDENT + 7
            start = above.get(depth, y - 9)
            out.append(f'<path d="M{stem} {start} V{y} H{left - 3}" style="fill:none;stroke:currentColor" '
                       f'stroke-opacity="0.4" stroke-width="1.2"/>')
            above[depth] = y
        for deeper in [d for d in above if d > depth]:
            del above[deeper]
        if kind == "note":
            out.append(text(left, y + 4, where, cls=' opacity="0.7"'))
            continue
        if not more and answer:
            out.append(text(left, y + 4, answer, cls=' font-weight="700"'))
        if not where:
            continue
        if under:
            at = left + 8
        else:
            at = left + (round(_CHAR_W * len(answer)) + 6 if answer else 0)
        colour_name, mark = _LEADS[kind]
        colour = {"back": _BACK, "ahead": _AHEAD, "onward": _ONWARD, "bad": _RED, "review": _CARDS["review"][0]}[colour_name]
        shown = where if more else f"{mark} {where}"
        wide = round(_CHAR_W * len(shown)) + 14
        if under or more:  # one long word, such as a step's name: keep it in the box
            at = min(at, x + _BOX_W - wide - 4)
        out.append(f'<rect class="chip" x="{at}" y="{y - 8}" width="{wide}" height="16" rx="{4 if kind == "ask" else 8}" '
                   f'style="fill:{colour};stroke:{colour}" fill-opacity="0.16" stroke-opacity="0.8"/>')
        out.append(text(at + 7, y + 4, shown))
    return out


def flow_svg(stages: list[dict], loops: dict) -> str:
    """Every stage of a flow, top to bottom: onward down the middle, a jump ahead on the right, a way back on
    the left (`_diagram_stage` says which paths are arrows). Colours come from the page (currentColor)."""
    if not stages:
        return ""
    ids = [s["stage_id"] for s in stages]
    row = {sid: i for i, sid in enumerate(ids)}
    row[""] = len(ids)
    notes, trees, down, jumps = [], [], [], {}
    for i, st in enumerate(stages):
        next_id, end = next_stage(stages, i)
        arrows, tree, inside = _diagram_stage(st, next_id, loops, end, ids)
        notes.append(inside)
        trees.append(_tree_rows(tree))
        down.append([])
        arrows = list(dict.fromkeys(arrows))
        for label, target in arrows:
            if target not in row:
                inside.append(f"{label}: {target}")
            elif row[target] == i + 1:
                down[i].append(label)
            else:
                jumps.setdefault((i, row[target]), []).append(label)
    entered = {k[1] for k in jumps} | {i + 1 for i, d in enumerate(down) if d}
    for i in range(1, len(stages)):
        if i not in entered and not stages[i].get("only_on_fail"):
            notes[i].insert(0, "reached from the asks that name it")
    notes = [[part for line_ in inside for part in _wrapped(line_)] for inside in notes]
    said = {k: _jump_label(list(dict.fromkeys(v)), ids[k[1]] if k[1] < len(ids) else "end") for k, v in jumps.items()}
    right = [k for k in jumps if k[1] > k[0]]
    left = [k for k in jumps if k[1] <= k[0]]
    right_lane = _lanes([k for k in right])
    left_lane = _lanes([(b, a) for a, b in left])
    ports: dict[tuple[int, str], list] = {}
    for side, keys in (("right", right), ("left", left)):
        for k in keys:
            ports.setdefault((k[0], side), []).append(("out", k))
            ports.setdefault((k[1], side), []).append(("in", k))
    heights = []
    for i in range(len(stages) + 1):
        body = 46 + _LINE_H * len(notes[i]) + _ROW_H * len(trees[i]) + (4 if trees[i] else 0) if i < len(stages) else 28
        heights.append(max(body, _LINE_H * max(len(ports.get((i, s), [])) for s in ("left", "right")) + 14))
    tops, y = [], 8
    for h in heights:
        tops.append(y)
        y += h + _GAP
    # Each side is as wide as its longest label, so no lane runs through one. A label beside the middle
    # arrow starts at the middle of the box.
    left_w = max([_CHAR_W * len(said[k]) + 14 for k in left], default=0)
    right_w = max([0.0] + [_CHAR_W * len(said[k]) + 14 for k in right]
                  + [_CHAR_W * len(" \u00b7 ".join(d)) + 16 - _BOX_W / 2 for d in down if d])
    left_w, right_w = round(left_w), round(right_w)
    x = 12 + _LANE_W * (max(left_lane, default=-1) + 1) + left_w
    width = x + _BOX_W + right_w + _LANE_W * (max(right_lane, default=-1) + 1) + 12
    at = {}
    for (i, side), here in ports.items():
        for n, (end, k) in enumerate(here):
            at[(end, k)] = tops[i] + 14 + _LINE_H * n

    def text(tx: float, ty: float, value: str, anchor: str = "start", cls: str = "", limit: int = 120,
             colour: str = "") -> str:
        shown = value if len(value) <= limit else value[: limit - 1] + "\u2026"
        paint = f' style="fill:{colour}"' if colour else ' fill="currentColor"'
        return (f'<text x="{tx}" y="{ty}" text-anchor="{anchor}"{paint}{cls}>'
                f"<title>{esc(value)}</title>{esc(shown)}</text>")

    def line(points: list[tuple[float, float]], colour: str, dashed: bool = False) -> str:
        """Straight runs with rounded corners, and the arrowhead at the last point."""
        d = f"M{points[0][0]} {points[0][1]}"
        for before, corner, after in zip(points, points[1:], points[2:]):
            def near(other: tuple[float, float]) -> str:
                dx, dy = other[0] - corner[0], other[1] - corner[1]
                far = abs(dx) + abs(dy)
                part = min(8, far / 2) / far if far else 0
                return f"{round(corner[0] + dx * part, 1)} {round(corner[1] + dy * part, 1)}"
            d += f" L{near(before)} Q{corner[0]} {corner[1]} {near(after)}"
        (px, py), (ex, ey) = points[-2], points[-1]
        d += f" L{ex} {ey}"
        if px == ex:
            head = f"M{ex - 5} {ey - 8} L{ex} {ey} L{ex + 5} {ey - 8} Z"
        else:
            back = -8 if ex > px else 8
            head = f"M{ex + back} {ey - 5} L{ex} {ey} L{ex + back} {ey + 5} Z"
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        return (f'<path d="{d}" style="fill:none;stroke:{colour}" stroke-width="2"{dash}/>'
                f'<path class="head" d="{head}" style="fill:{colour}"/>')

    def pill(tx: float, ty: float, value: str, colour: str, anchor: str = "start") -> str:
        """A line's label, on a tinted pill."""
        wide = round(_CHAR_W * len(value) + 10)
        left = tx - 5 if anchor == "start" else tx - wide + 5
        return (f'<rect class="pill" x="{left}" y="{ty - 11}" width="{wide}" height="15" rx="7.5" '
                f'style="fill:var(--card,#fff);stroke:{colour}" stroke-opacity="0.55"/>' + text(tx, ty, value, anchor))

    out, over = [], []
    for i, st in enumerate(stages):
        top, h = tops[i], heights[i]
        kind = _card_kind(st)
        colour, icon = _CARDS[kind]
        gate = kind == "gate"
        border = ' stroke-width="2.5"' if gate else ' stroke-width="1.4"'
        if st.get("only_on_fail"):
            border += ' stroke-dasharray="6 4"'
        rx = 18 if gate else 10
        out.append(f'<rect x="{x}" y="{top}" width="{_BOX_W}" height="{h}" rx="{rx}" '
                   f'style="fill:var(--card,#fff);stroke:{colour}"{border}/>')
        out.append(f'<rect class="tint" x="{x}" y="{top}" width="{_BOX_W}" height="{h}" rx="{rx}" '
                   f'style="fill:{colour}" fill-opacity="0.09"/>')
        out.append(f'<circle cx="{x + 20}" cy="{top + 19}" r="11" style="fill:{colour}" fill-opacity="0.18"/>'
                   f'<path transform="translate({x + 12.5} {top + 11.5}) scale(0.625)" d="{icon}" stroke-width="2" '
                   f'stroke-linecap="round" stroke-linejoin="round" style="fill:none;stroke:{colour}"/>')
        out.append(text(x + 38, top + 16, f"{i + 1}. {st['stage_id']}",
                        cls=' font-weight="700" font-size="12.5" font-family="system-ui, sans-serif"'))
        who = (str(st.get("role") or "") if not gate else "approval: you (known problem, see below)"
               if st.get("orchestrator_can_today") else "approval: always you, today")
        out.append(text(x + 38, top + 30, who, cls=' opacity="0.7"'))
        warned = False
        for n, note in enumerate(notes[i]):
            warned = note.startswith(("Bug:", "Known problem")) or (warned and note.startswith("  "))
            out.append(text(x + 12, top + 38 + _LINE_H * (n + 1), note, colour=_RED if warned else ""))
        out += _tree_svg(trees[i], x, top + 44 + _LINE_H * len(notes[i]), text)
        mid = x + _BOX_W / 2
        if down[i]:
            over.append(line([(mid, top + h), (mid, tops[i + 1])], _ONWARD))
            over.append(pill(mid + 10, top + h + _GAP / 2 + 4, " \u00b7 ".join(down[i]), _ONWARD))
    end = len(stages)
    if down[-1] or any(k[1] == end for k in jumps):  # only a flow that some path leaves this way
        out.append(f'<rect x="{x + _BOX_W / 2 - 50}" y="{tops[end]}" width="100" height="{heights[end]}" rx="14" '
                   f'style="fill:{_RED};stroke:{_RED}" fill-opacity="0.12" stroke-width="1.6"/>')
        out.append(text(x + _BOX_W / 2, tops[end] + 18, "end", "middle", cls=' font-weight="700"'))
    for keys, lanes, sign, edge, anchor, side_w, colour in (
            (right, right_lane, 1, x + _BOX_W, "start", right_w, _AHEAD),
            (left, left_lane, -1, x, "end", left_w, _BACK)):
        for k, lane in zip(keys, lanes):
            lx = edge + sign * (side_w + _LANE_W * lane)
            y1, y2 = at[("out", k)], at[("in", k)]
            into = edge - sign * (_BOX_W / 2 - 50) if k[1] == end else edge
            out.append(line([(edge, y1), (lx, y1), (lx, y2), (into, y2)], colour, dashed=sign < 0))
            over.append(pill(edge + sign * 10, y1 - 4, said[k], colour, anchor))
    if not (down[-1] or any(k[1] == end for k in jumps)):
        y = tops[end] - _GAP + 8  # no end box: leave no room for it
    return (f'<svg class="flow-diagram" viewBox="0 0 {width} {y}" width="{width}" height="{y}" role="img" '
            'aria-label="The steps of this flow and where each one goes" font-family="ui-monospace, monospace" font-size="11">'
            + "".join(out + over) + "</svg>")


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
    loops = entry.get("loops") or {}
    # A recording of a flow in engine code has the stages it visited, not the flow's routes.
    has_paths = bool(entry.get("has_paths"))
    for i, st in enumerate(entry["stages"]):
        next_id, end = next_stage(entry["stages"], i)
        paths_html = (
            "<br>".join(esc(line) for line in stage_paths(st, next_id, loops, end))
            if has_paths else '<span class="muted small">set in engine code</span>'
        )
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
                f' — {esc(st.get("human_approval_question") or "")}</div>'
            )
        stage_rows.append(
            "<tr>"
            f"<td><code>{esc(st['stage_id'])}</code></td>"
            f'<td>{role_html}<div class="muted small">{esc(turn_tag)} · {esc(st.get("proof_kind") or "receipt")}</div></td>'
            f"<td>{esc(st.get('brief') or st.get('title') or '')}{gate_html}</td>"
            f"<td>{paths_html}</td>"
            "</tr>"
        )

    action_pills = "".join(
        f'<span class="pill {_level_badge_class(int(a["level"]))}" title="{esc(a.get("about") or "")}">'
        f'{esc(a["key"])} <strong>({esc(a["level"])}{"*" if not a.get("in_matrix", True) else ""})</strong></span>'
        for a in sorted_actions
    )

    gates_html = (
        "".join(
            f'<li><code>{esc(g["stage_id"])}</code>: <code>{esc(g["action"])}</code> — {esc(g["question"])}</li>'
            for g in (entry.get("human_gates") or [])
        )
        or '<li class="muted">None (governed by action-matrix dial only)</li>'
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
            "No dry run and no real run yet; no synthetic receipt is made up. A real run is required before Epic D15 exit sign-off. "
            f'<span class="muted small">Definition source: <code>{esc(entry.get("source"))}</code></span>'
            "</div>"
        )

    ends_str = ", ".join(entry.get("possible_ends") or list(TERMINAL_ENDS))
    return (
        f'<div class="tier-col tier-{esc(tier)}">'
        '<div class="tier-head">'
        f'<span class="tier-badge tier-badge-{esc(tier)}">{esc(tier.upper())}</span>'
        f'<code class="def-id">{esc(def_id)}</code>'
        f'<span class="muted small">pool: {esc(pools or "desktop")}</span>'
        "</div>"
        f'<p class="tier-desc">{esc(entry.get("description") or entry.get("title") or "")}</p>'
        f'<div class="meta-line"><strong>Stages ({len(entry["stages"])}):</strong> · <strong>Ends:</strong> {esc(ends_str)}</div>'
        '<div class="table-wrap"><table class="stage-table"><thead><tr><th>Stage</th><th>Role (+ skill)</th><th>Purpose &amp; Gate</th><th>Where it goes</th></tr></thead>'
        f'<tbody>{"".join(stage_rows)}</tbody></table></div>'
        f'<div class="sub-block"><strong>Human approval gates:</strong><ul class="gate-list">{gates_html}</ul></div>'
        f'<div class="sub-block"><strong>Action keys &amp; shipped levels:</strong><div class="pill-row">{action_pills}</div></div>'
        f"{trace_html}"
        "</div>"
    )


def _render_diagrams(entries: list[dict[str, Any]]) -> str:
    """The diagram of each tier that has its routes, across the whole page: a tier's column is too narrow."""
    return "".join(
        f'<details class="trace-box" open><summary>Diagram of all steps \u00b7 {esc(e["tier"].upper())} '
        f'<code>{esc(e["definition_id"])}</code></summary><div style="overflow:auto">'
        f'{flow_svg(e["stages"], e.get("loops") or {})}</div></details>'
        for e in entries if e.get("has_paths")
    )


def _render_job_section(job: dict[str, Any], bundle: dict[str, Any], matrix: dict[str, dict[str, Any]]) -> str:
    jid = job["job_id"]
    area = job["area"]
    tier_entries = _tier_entries_for_job(job, bundle)
    tier_count = len(tier_entries)
    tier_list = ",".join(t["tier"] for t in tier_entries)
    all_roles = sorted({r for t in tier_entries for r in _roles_for_entry(t)})
    all_actions = sorted(
        {ak["key"] for t in tier_entries for st in t["stages"] for ak in (st.get("action_keys") or [])}
    )
    has_gate = any(bool(t.get("human_gates")) for t in tier_entries)
    has_captured = any(entry_trace_kind(t) == "real" for t in tier_entries)
    has_dry = any(entry_trace_kind(t) == "dry" for t in tier_entries)
    search_blob = " ".join(
        [
            jid,
            job["title"],
            area,
            job["pool"],
            " ".join(all_roles),
            " ".join(all_actions),
            " ".join(t["definition_id"] for t in tier_entries),
            " ".join(st["stage_id"] for t in tier_entries for st in t["stages"]),
        ]
    ).lower()

    tier_badges = "".join(
        f'<span class="tier-badge tier-badge-{esc(t["tier"])}">{esc(t["tier"].title())}</span>'
        for t in tier_entries
    )
    reach_list = job.get("reach") or []
    reach_badges = "".join(
        f'<span class="pill reach" title="{esc(REACH_LABELS.get(r, r))}">{esc(r)}</span>'
        for r in reach_list
    )
    reach_text = "/".join(str(r) for r in reach_list)
    additions = _compute_tier_additions(tier_entries)
    additions_html = "".join(f"<li>{esc(n)}</li>" for n in additions)
    cols_html = "".join(_render_tier_column(t, matrix) for t in tier_entries)
    grid_cls = f"tier-grid cols-{tier_count}"

    return (
        f'<section id="job-{esc(jid)}" class="job-card" '
        f'data-job="{esc(jid)}" data-area="{esc(area)}" '
        f'data-tier-count="{esc(tier_count)}" data-tiers="{esc(tier_list)}" '
        f'data-pool="{esc(job["pool"].lower())}" '
        f'data-roles="{esc(",".join(all_roles))}" '
        f'data-gated="{"true" if has_gate else "false"}" '
        f'data-captured="{"true" if has_captured else "false"}" '
        f'data-dry-run="{"true" if has_dry else "false"}" '
        f'data-search="{esc(search_blob)}">'
        '<div class="job-header">'
        f'<div><h3 id="heading-job-{esc(jid)}"><code>{esc(jid)}</code> — {esc(job["title"])}</h3>'
        '<div class="job-meta">'
        f"{tier_badges}"
        f'<span class="pill pool">Pool: {esc(job["pool"])}</span>'
        f'<span class="pill">Reach: {esc(reach_text)}</span>'
        f'<span class="pill">Decision: <code>job-{esc(jid)}</code></span>'
        "</div></div>"
        f'<div class="reach-group">{reach_badges}</div>'
        "</div>"
        '<div class="tier-delta"><strong>Tier placement &amp; additions (<code>tier-split</code>):</strong>'
        f"<ul>{additions_html}</ul></div>"
        f'<div class="{esc(grid_cls)}">{cols_html}</div>'
        f"{_render_diagrams(tier_entries)}"
        "</section>"
    )


CSS = """
:root {
  color-scheme: dark light;
  --bg: #0f1117;
  --surface: #171a23;
  --surface-2: #1e2230;
  --border: #2c3244;
  --text: #e8ecf4;
  --muted: #98a2b3;
  --accent: #6ea8fe;
  --local: #34d399;
  --lite: #60a5fa;
  --full: #c084fc;
  --ask: #f87171;
  --high: #fb923c;
  --mid: #facc15;
  --low: #4ade80;
}
html[data-lawh-mode="light"] {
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
  --high: #ea580c;
  --mid: #ca8a04;
  --low: #16a34a;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
}
header.page-head {
  padding: 24px 28px 18px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
}
header.page-head h1 { margin: 0 0 6px; font-size: 1.55rem; }
header.page-head p { margin: 0 0 12px; color: var(--muted); }
.stats-bar { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 10px; }
.stat {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 0.86rem;
}
.area-links {
  margin: 16px 28px 0;
  padding: 14px 16px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
}
.area-links h2 { margin: 0 0 8px; font-size: 1rem; }
.area-link-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px; }
.area-link-card {
  display: block;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-2);
  color: var(--text);
  text-decoration: none;
}
.area-link-card:hover { border-color: var(--accent); }
.toolbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  padding: 12px 28px;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}
.toolbar input, .toolbar select {
  background: var(--surface-2);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 7px 10px;
  font-size: 0.88rem;
}
.toolbar input { flex: 1 1 240px; }
.toolbar .count-pill { margin-left: auto; font-size: 0.84rem; color: var(--muted); }
main { padding: 18px 28px 60px; max-width: 1680px; margin: 0 auto; }
h2.area-title {
  margin: 28px 0 12px;
  padding-bottom: 6px;
  border-bottom: 2px solid var(--border);
  font-size: 1.2rem;
}
section.job-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  margin-bottom: 18px;
}
.job-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
.job-header h3 { margin: 0 0 8px; font-size: 1.05rem; }
.job-meta { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.tier-delta {
  margin: 10px 0 12px;
  padding: 8px 12px;
  background: var(--surface-2);
  border-left: 3px solid var(--accent);
  border-radius: 6px;
  font-size: 0.86rem;
}
.tier-delta ul { margin: 4px 0 0; padding-left: 18px; }
.tier-grid { display: grid; gap: 12px; }
.tier-grid.cols-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.tier-grid.cols-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.tier-grid.cols-1 { grid-template-columns: minmax(0, 1fr); }
@media (max-width: 1120px) {
  .tier-grid.cols-3, .tier-grid.cols-2 { grid-template-columns: minmax(0, 1fr); }
}
.tier-col {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--surface-2);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.tier-head { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.tier-desc { margin: 0; font-size: 0.85rem; color: var(--muted); }
.meta-line { font-size: 0.82rem; color: var(--muted); }
.tier-badge {
  display: inline-block;
  font-size: 0.72rem;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 999px;
  letter-spacing: 0.03em;
}
.tier-badge-local { background: color-mix(in srgb, var(--local) 20%, transparent); color: var(--local); border: 1px solid var(--local); }
.tier-badge-lite { background: color-mix(in srgb, var(--lite) 20%, transparent); color: var(--lite); border: 1px solid var(--lite); }
.tier-badge-full { background: color-mix(in srgb, var(--full) 20%, transparent); color: var(--full); border: 1px solid var(--full); }
.pill {
  display: inline-block;
  font-size: 0.75rem;
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--surface);
  border: 1px solid var(--border);
}
.pill.role { border-color: var(--accent); color: var(--accent); font-weight: 600; }
.pill.skill { border-color: var(--full); color: var(--full); }
.pill.lvl-ask { border-color: var(--ask); color: var(--ask); }
.pill.lvl-high { border-color: var(--high); color: var(--high); }
.pill.lvl-mid { border-color: var(--mid); color: var(--mid); }
.pill.lvl-low { border-color: var(--low); color: var(--low); }
.pill-row { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 4px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
th, td { border: 1px solid var(--border); padding: 5px 7px; text-align: left; vertical-align: top; }
th { background: var(--surface); font-weight: 600; }
.sub-block { font-size: 0.82rem; }
.gate-list { margin: 4px 0 0; padding-left: 18px; }
.gate-inline { margin-top: 4px; font-size: 0.77rem; color: var(--high); }
details.trace-box {
  margin-top: 4px;
  border: 1px solid var(--local);
  border-radius: 6px;
  padding: 6px 8px;
  background: var(--surface);
  font-size: 0.8rem;
}
details.trace-box summary { cursor: pointer; font-weight: 600; }
details.trace-box.trace-dry { border-style: dashed; border-color: var(--mid); }
.trace-pending {
  margin-top: 4px;
  border: 1px dashed var(--mid);
  border-radius: 6px;
  padding: 7px 9px;
  background: var(--surface);
  font-size: 0.8rem;
}
.trace-meta { margin: 6px 0; }
.muted { color: var(--muted); }
.small { font-size: 0.76rem; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 0.85em; }
.hidden { display: none !important; }
"""

JS = """
(function() {
  window.addEventListener('message', function(ev) {
    if (ev && ev.data && ev.data.type === 'lawh:theme' && (ev.data.mode === 'dark' || ev.data.mode === 'light')) {
      document.documentElement.setAttribute('data-lawh-mode', ev.data.mode);
    }
  });
  var q = document.getElementById('f-search');
  var area = document.getElementById('f-area');
  var tiers = document.getElementById('f-tiers');
  var pool = document.getElementById('f-pool');
  var role = document.getElementById('f-role');
  var gated = document.getElementById('f-gated');
  var countEl = document.getElementById('f-count');
  var cards = Array.prototype.slice.call(document.querySelectorAll('section.job-card'));
  var areaHeadings = Array.prototype.slice.call(document.querySelectorAll('h2.area-title'));

  function apply() {
    var sv = (q && q.value || '').trim().toLowerCase();
    var av = area ? area.value : '';
    var tv = tiers ? tiers.value : '';
    var pv = pool ? pool.value : '';
    var rv = role ? role.value : '';
    var gv = gated ? gated.checked : false;
    var visible = 0;
    var visibleAreas = {};
    cards.forEach(function(c) {
      var ok = true;
      if (sv && (c.getAttribute('data-search') || '').indexOf(sv) === -1) ok = false;
      if (av && c.getAttribute('data-area') !== av) ok = false;
      if (tv && c.getAttribute('data-tier-count') !== tv) ok = false;
      if (pv && c.getAttribute('data-pool') !== pv) ok = false;
      if (rv && (',' + (c.getAttribute('data-roles') || '') + ',').indexOf(',' + rv + ',') === -1) ok = false;
      if (gv && c.getAttribute('data-gated') !== 'true') ok = false;
      c.classList.toggle('hidden', !ok);
      if (ok) {
        visible++;
        visibleAreas[c.getAttribute('data-area')] = true;
      }
    });
    areaHeadings.forEach(function(h) {
      var a = h.getAttribute('data-area');
      h.classList.toggle('hidden', !visibleAreas[a]);
    });
    if (countEl) countEl.textContent = 'Showing ' + visible + ' of ' + cards.length + ' jobs';
  }
  [q, area, tiers, pool, role, gated].forEach(function(el) {
    if (!el) return;
    el.addEventListener('input', apply);
    el.addEventListener('change', apply);
  });
  apply();
})();
"""


def render_html(
    jobs: list[dict[str, Any]],
    bundle: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    *,
    title: str,
    subtitle: str,
    area_links: list[dict[str, Any]] | None = None,
) -> str:
    areas_present = [a for a in AREA_ORDER if any(j["area"] == a for j in jobs)]
    local_ct = sum(1 for j in jobs if "local" in j["implemented_tiers"])
    lite_ct = sum(1 for j in jobs if "lite" in j["implemented_tiers"])
    full_ct = sum(1 for j in jobs if "full" in j["implemented_tiers"])
    tier_ct = local_ct + lite_ct + full_ct
    captured_ct = 0
    dry_ct = 0
    pending_ct = 0
    for j in jobs:
        for te in _tier_entries_for_job(j, bundle):
            kind = entry_trace_kind(te)
            if kind == "real":
                captured_ct += 1
            else:
                pending_ct += 1
                if kind == "dry":
                    dry_ct += 1

    area_options = ['<option value="">All areas</option>'] + [
        f'<option value="{esc(a)}">{esc(AREA_META[a]["title"])}</option>'
        for a in areas_present
    ]
    role_options = ['<option value="">All canonical roles</option>'] + [
        f'<option value="{esc(r)}">{esc(r)}</option>' for r in CANONICAL_ROLES
    ]

    area_links_html = ""
    if area_links:
        cards_html = "".join(
            f'<a class="area-link-card" href="{esc(lk["url"])}">'
            f'<strong>{esc(lk["title"])}</strong>'
            f'<div class="muted small">{esc(lk["count"])} jobs · {esc(lk["count"])} decisions · slug: <code>{esc(lk["slug"])}</code></div>'
            "</a>"
            for lk in area_links
        )
        area_links_html = (
            '<div class="area-links">'
            '<h2 id="area-review-pages">Lawh Decision Pages by Area (120 Decisions Total · 1 per Job)</h2>'
            '<p class="muted small">Lawh allows at most 50 decisions per page; all 120 job sections are shown side-by-side below, and the 120 Approve / Request-changes decisions are split cleanly by area (16 + 14 + 14 + 27 + 26 + 23 = 120, never split per tier).</p>'
            f'<div class="area-link-grid">{cards_html}</div>'
            "</div>"
        )

    body_blocks = []
    for area in areas_present:
        area_jobs = [j for j in jobs if j["area"] == area]
        meta = AREA_META[area]
        body_blocks.append(
            f'<h2 id="area-{esc(meta["slug"])}" class="area-title" data-area="{esc(area)}">'
            f'{esc(meta["title"])} ({len(area_jobs)} jobs) — '
            f'<span class="muted small">{esc(meta["description"])}</span></h2>'
        )
        for job in area_jobs:
            body_blocks.append(_render_job_section(job, bundle, matrix))

    return (
        "<!doctype html>\n"
        '<html lang="en" data-lawh-mode="dark">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{esc(title)}</title>\n"
        f"<style>{CSS}</style>\n"
        "</head>\n"
        "<body>\n"
        '<header class="page-head">\n'
        f'<h1 id="top">{esc(title)}</h1>\n'
        f"<p>{esc(subtitle)}</p>\n"
        '<div class="stats-bar">'
        f'<span class="stat"><strong>{len(jobs)}</strong> jobs (1 section per job)</span>'
        f'<span class="stat"><strong>{tier_ct}</strong> tier definitions ({local_ct} Local · {lite_ct} Lite · {full_ct} Full)</span>'
        f'<span class="stat"><strong>{captured_ct}</strong> real runs · <strong>{dry_ct}</strong> dry runs (stubbed client) · '
        f'<strong>{pending_ct}</strong> still need a real run</span>'
        f'<span class="stat"><strong>{len(CANONICAL_ROLES)}</strong> canonical roles</span>'
        f'<span class="stat"><code>flows@{esc(str(bundle.get("flows_commit", ""))[:7])}</code></span>'
        '<span class="stat"><code>*</code> = gate action defaults to 101 (always ask)</span>'
        "</div>\n"
        "</header>\n"
        f"{area_links_html}\n"
        '<div class="toolbar">'
        '<input id="f-search" type="search" placeholder="Filter by job_id, title, stage, role, or action key...">'
        f'<select id="f-area" aria-label="Filter by area">{"".join(area_options)}</select>'
        '<select id="f-tiers" aria-label="Filter by tier count">'
        '<option value="">All tier counts</option>'
        '<option value="3">3 tiers (Local + Lite + Full)</option>'
        '<option value="2">2 tiers (Lite + Full)</option>'
        '<option value="1">1 tier (Full only)</option>'
        "</select>"
        '<select id="f-pool" aria-label="Filter by pool">'
        '<option value="">All pools</option>'
        '<option value="desktop">Desktop</option>'
        '<option value="saas">Saas</option>'
        '<option value="both">Both</option>'
        "</select>"
        f'<select id="f-role" aria-label="Filter by role">{"".join(role_options)}</select>'
        '<label class="small"><input id="f-gated" type="checkbox"> Human-gated only</label>'
        '<span id="f-count" class="count-pill"></span>'
        "</div>\n"
        "<main>\n"
        f'{"".join(body_blocks)}\n'
        "</main>\n"
        f"<script>{JS}</script>\n"
        "</body>\n"
        "</html>\n"
    )


def generate_review_package(
    out_dir: Path,
    catalog: dict[str, Any],
    bundle: dict[str, Any],
    matrix: dict[str, dict[str, Any]],
    *,
    area_filter: str | None = None,
    split_by_area: bool = False,
    lawh_base_url: str = "https://lawh.hamzalabs.dev/p/tamma",
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs = catalog["jobs"]
    if area_filter:
        jobs = [j for j in jobs if j["area"] == area_filter]
        if not jobs:
            raise ValueError(f"Unknown area: {area_filter}")

    area_links = None
    area_outputs: list[dict[str, Any]] = []
    if split_by_area and not area_filter:
        area_links = []
        for area in AREA_ORDER:
            meta = AREA_META[area]
            area_jobs = [j for j in jobs if j["area"] == area]
            slug = f"flow-catalog-review-{meta['slug']}"
            area_dir = out_dir / "areas" / meta["slug"]
            area_dir.mkdir(parents=True, exist_ok=True)
            area_html = render_html(
                area_jobs,
                bundle,
                matrix,
                title=f"Epic D15 Wave 7: {meta['title']} ({len(area_jobs)} Jobs)",
                subtitle=f"Area review slice of Epic D15 Flow Catalog ({meta['description']}) — 1 section and 1 Approve / Request changes decision per job.",
            )
            area_decisions = build_decisions_for_jobs(area_jobs, bundle)
            (area_dir / "index.html").write_text(area_html, encoding="utf-8")
            (area_dir / "decisions.json").write_text(json.dumps(area_decisions, indent=2) + "\n", encoding="utf-8")
            area_links.append(
                {
                    "area": area,
                    "title": meta["title"],
                    "slug": slug,
                    "url": f"{lawh_base_url}/{slug}",
                    "count": len(area_jobs),
                }
            )
            area_outputs.append(
                {
                    "area": area,
                    "slug": slug,
                    "title": f"Epic D15 Wave 7: {meta['title']} ({len(area_jobs)} Jobs)",
                    "dir": str(area_dir),
                    "decisions_count": len(area_decisions),
                }
            )

    page_title = (
        f"Epic D15 Wave 7: {AREA_META[area_filter]['title']} ({len(jobs)} Jobs)"
        if area_filter
        else f"Epic D15 Wave 7: Flow Catalog Review ({len(jobs)} Jobs)"
    )
    page_subtitle = (
        "Owner one-by-one review across Local, Lite, and Full tiers: side-by-side stages, canonical roles & skills, "
        "triggers/pools, human approval gates, action-matrix-v2 shipped levels, ending outcomes, and a dry run (stubbed client) of every "
        "Lite and Full flow that has one. Dry runs are labelled as such; real runs are pending."
    )
    index_html = render_html(jobs, bundle, matrix, title=page_title, subtitle=page_subtitle, area_links=area_links)
    decisions = build_decisions_for_jobs(jobs, bundle)
    (out_dir / "index.html").write_text(index_html, encoding="utf-8")
    (out_dir / "decisions.json").write_text(json.dumps(decisions, indent=2) + "\n", encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "sections_count": len(jobs),
        "decisions_count": len(decisions),
        "areas": area_outputs,
    }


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
    env = clean_env()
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
        description="Owner review of the flow catalog in Lawh: trace bundle and review pages."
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
        "`tamma-brain-flows run dry-run --definition lite/reference/1.3.0.json --workflow <id>`. "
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
    parser.add_argument("--split-by-area", action="store_true", help="Also emit 6 area sub-bundles (<=50 decisions each)")
    parser.add_argument("--publish", action="store_true", help="Publish single 120-decision page to Lawh")
    parser.add_argument("--publish-by-area", action="store_true", help="Publish 6 area pages (120 decisions total) + master hub page to Lawh")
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

    if args.out is not None:
        split = args.split_by_area or args.publish_by_area
        summary = generate_review_package(
            args.out,
            catalog,
            bundle,
            matrix,
            area_filter=args.area,
            split_by_area=split,
            lawh_base_url=f"https://lawh.hamzalabs.dev/p/{args.project}",
        )
        print(json.dumps(summary))

        if args.publish:
            res = publish_to_lawh(
                args.out,
                project=args.project,
                slug=args.slug,
                title="Epic D15 Wave 7: Flow Catalog Review (120 Jobs)",
                summary="Owner one-by-one review across 120 jobs (17 Local, 40 Lite, 120 Full = 177 tier definitions; dry runs with a stubbed client, real runs pending).",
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
                    summary=f"Epic D15 Wave 7 area review slice ({area_info['decisions_count']} jobs, 1 decision per job; dry runs with a stubbed client, real runs pending).",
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
            hub_res = publish_to_lawh(
                hub_dir,
                project=args.project,
                slug=args.slug,
                title="Epic D15 Wave 7: Flow Catalog Review (120 Jobs)",
                summary=(
                    f"Complete 120-job side-by-side review hub (17 Local / 40 Lite / 120 Full; {bundle['catalog_counts'].get('dry_run_traces', 0)} "
                    "dry runs with a stubbed client, labelled as dry runs; real runs pending) linking all 6 area decision pages."
                ),
                decisions_path=None,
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

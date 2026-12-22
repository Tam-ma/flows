"""Tests of tools/flow_review.py, the owner review of the flow catalog in Lawh.

Most tests need a clone of Tam-ma/tamma-desktop for the catalog, the action matrix and the Local
definitions: set TAMMA_DESKTOP_DIR to it. Without it they skip, except in CI (CI is set), where a missing
clone fails them; a CI job that does not check Desktop out sets SKIP_DESKTOP_TESTS to the reason instead.
The trace bundle is built from the catalog and this repository's HEAD, never read from a committed file.

The flows are private: a failing assertion names ids, never prints a definition or a page.

Verifies:
  1. Zero synthetic receipts/traces: every tier entry carries a real run (none exist yet), a dry run labelled as
     one (`dry_run_elsa_runner` from the expected/brain/ recordings, `dry_run_lite_runner` from
     --lite-dry-runs), or `trace_source: "pending_real_run"` with `trace: None`. A dry run is never a real run.
  2. The Local 17-flow Rust parser matches the catalog 1-to-1.
  3. Strictly 120 flow sections and exactly one decision, on the hub ("Use these flows as designed?"), none on
     the area pages; self-contained dark/light HTML, zero external CDNs, zero secrets or personal machine paths.
  4. Full HTML escaping (no raw `<script>` or attribute-breakout XSS).
  5. Area-split Lawh bundles: 6 area pages holding the 120 flows and a hub listing all 120 with links, with
     the slugs Lawh already has.
  9. Plain words outside each flow's "Details": no placeholders, no cut text, no keys or build jargon, the
     stand-in line on every page, approval questions in step order, versions changed since a git ref.
  6. Strict `--sync-status` recomputation that never trusts persisted `done` rows.
  7. Complete terminal validation.
  8. review/status.yaml never claims more than the evidence shows.
"""
from __future__ import annotations

import copy
import functools
import html
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "tools" / "flow_review.py"
REVIEW_STATUS_PATH = REPO_ROOT / "review" / "status.yaml"

LAWH_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
SECRET_OR_PATH_RE = re.compile(
    "("
    + "/Users/[a-zA-Z0-9._-]+/"
    + "|/home/[a-zA-Z0-9._-]+/"
    + r"|C:\\Users\\[a-zA-Z0-9._-]+\\"
    + "|"
    + "sk" + "-ant-"
    + "|"
    + "sk" + "-proj-"
    + "|"
    + "ghp" + "_[A-Za-z0-9]{20,}"
    + "|"
    + "lin" + "_api_"
    + ")"
)
AREA_SLUGS = {
    "understand_and_design": "flow-catalog-review-understand-and-design",
    "code_and_test": "flow-catalog-review-code-and-test",
    "debug_performance_and_databases": "flow-catalog-review-debug-performance-and-databases",
    "review_ship_ops_security_and_support": "flow-catalog-review-review-ship-ops-security-and-support",
    "devops_sre_and_infrastructure": "flow-catalog-review-devops-sre-and-infrastructure",
    "docs_team_pm_scrum_and_status": "flow-catalog-review-docs-team-pm-scrum-and-status",
}


def _load_module():
    spec = importlib.util.spec_from_file_location("flow_review", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FRP = _load_module()


def desktop_dir() -> Path:
    """The Tam-ma/tamma-desktop clone from TAMMA_DESKTOP_DIR; skips or fails as the module docstring says."""
    raw = os.environ.get("TAMMA_DESKTOP_DIR", "").strip()
    if not raw:
        reason = os.environ.get("SKIP_DESKTOP_TESTS", "").strip()
        if reason:
            raise unittest.SkipTest(reason)
        if os.environ.get("CI"):
            raise AssertionError("TAMMA_DESKTOP_DIR is not set: CI must check out Tam-ma/tamma-desktop for these tests")
        raise unittest.SkipTest("TAMMA_DESKTOP_DIR is not set to a clone of Tam-ma/tamma-desktop")
    path = Path(raw)
    missing = [rel.as_posix() for rel in FRP.DESKTOP_FILES if not (path / rel).is_file()]
    if missing:
        raise AssertionError(f"TAMMA_DESKTOP_DIR lacks: {', '.join(missing)}")
    if FRP.tomllib is None:
        raise unittest.SkipTest(FRP.TOML_MISSING)
    return path


@functools.lru_cache(maxsize=None)
def _shared() -> dict:
    desktop = desktop_dir()
    catalog = FRP.load_catalog(desktop / FRP.DESKTOP_CATALOG)
    matrix = FRP.load_action_matrix(desktop / FRP.DESKTOP_ACTION_MATRIX)
    bundle = FRP.capture_trace_bundle(catalog, matrix, REPO_ROOT, "HEAD", desktop)
    return {
        "desktop": desktop,
        "catalog": catalog,
        "matrix": matrix,
        "bundle": bundle,
        "captured_fixture": _make_captured_bundle_fixture(bundle),
    }


def run_tool(*args: str) -> subprocess.CompletedProcess:
    """Run the tool; on failure show only its last error line, which names no flow content."""
    proc = subprocess.run([sys.executable, str(SCRIPT_PATH), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        last = (proc.stderr.strip().splitlines() or ["(no output)"])[-1]
        raise AssertionError(f"flow_review.py exited {proc.returncode}: {last[:300]}")
    return proc


def _without_details(page: str) -> str:
    """The page without its <details> blocks (nested ones included): what shows before anyone opens them."""
    out, depth, start = [], 0, 0
    for m in re.finditer(r"<details\b[^>]*>|</details>", page):
        if m.group(0).startswith("<details"):
            if depth == 0:
                out.append(page[start : m.start()])
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                start = m.end()
    if depth == 0:
        out.append(page[start:])
    return "".join(out)


def visible_text(page: str) -> str:
    """The words a reader sees without opening any "Details": no tags, attributes, scripts or styles."""
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page)
    text = _without_details(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text))


def all_text(page: str) -> str:
    """Every word of the page, the "Details" included."""
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text))


# Words that belong in "Details" only: build jargon, and keys written as word.word or word_word.
JARGON = ("action-matrix", "runner_receipt", "acceptance_checks", "Epic D15", "Wave 7", "Reach:", "AI turn",
          "bookkeeping", "tier-split", "stubbed client", "receipt.executed_role", "pending_real_run", "trace_source")
FILE_EXTS = {"json", "md", "yaml", "yml", "toml", "rs", "py", "ts", "js", "mjs", "lock", "txt", "sh", "html", "css",
             "cs", "go", "java", "sql", "tf", "xml", "csv", "log", "env", "lst"}
KEY_RE = re.compile(r"(?<![\w/.-])[a-z][a-z0-9]*(?:[._][a-z0-9]+)+(?![\w/-])")


def visible_problems(page: str) -> list[str]:
    """What the owner must not see: placeholders, cut text, jargon and keys outside "Details"."""
    problems = []
    text = visible_text(page)
    everything = all_text(page)
    if "{{" in text:
        problems.append("a template placeholder")
    if re.search(r"…|(?<![\w.])\.{3}(?![\w.])", everything):
        problems.append("an ellipsis")
    for word in JARGON:
        if word in text:
            problems.append(f"jargon: {word}")
    for key in KEY_RE.findall(text):
        if key not in ("e.g", "i.e") and not ("." in key and key.rsplit(".", 1)[1] in FILE_EXTS):
            problems.append(f"a key: {key}")
    if FRP.STAND_IN_LINE not in text:
        problems.append("no stand-in line")
    return problems


def _make_captured_bundle_fixture(base_bundle: dict) -> dict:
    """Create an in-memory test fixture where all 177 tier entries carry valid captured traces."""
    fixture = copy.deepcopy(base_bundle)
    source_by_tier = {
        "local": "captured_local_runner",
        "lite": "captured_lite_runner",
        "full": "captured_elsa_runner",
    }
    for key, entry in fixture["entries"].items():
        tier = entry["tier"]
        def_id = entry["definition_id"]
        run_id = f"fixture-captured-{tier}-{def_id}"
        directives = []
        receipts = []
        exec_roles = set()
        events = [
            {
                "definitionId": def_id,
                "runId": run_id,
                "generation": 1,
                "eventType": "RUN.STARTED",
                "status": "running",
                "outcome": "started",
                "terminal": False,
            }
        ]
        for st in entry["stages"]:
            is_ai = bool(st.get("is_ai_turn"))
            role = st["role"]
            exec_role = role if is_ai else None
            if exec_role:
                exec_roles.add(exec_role)
            directives.append(
                {
                    "stage_id": st["stage_id"],
                    "kind": st.get("kind") or "work",
                    "role": role,
                    "skill": st.get("skill"),
                    "is_ai_turn": is_ai,
                    "human_approval_action": st.get("human_approval_action"),
                }
            )
            receipts.append(
                {
                    "stage_id": st["stage_id"],
                    "status": "succeeded",
                    "executed_role": exec_role,
                    "directive_role": role,
                    "proof_kind": st.get("proof_kind") or "receipt",
                    "outcome": "succeeded",
                }
            )
            events.append(
                {
                    "definitionId": def_id,
                    "runId": run_id,
                    "generation": 1,
                    "eventType": "STAGE.STARTED",
                    "stageId": st["stage_id"],
                    "role": role,
                    "status": "running",
                    "outcome": "started",
                    "terminal": False,
                }
            )
            events.append(
                {
                    "definitionId": def_id,
                    "runId": run_id,
                    "generation": 1,
                    "eventType": "STAGE.COMPLETED",
                    "stageId": st["stage_id"],
                    "role": role,
                    "status": "running",
                    "outcome": "succeeded",
                    "terminal": False,
                }
            )
        events.append(
            {
                "definitionId": def_id,
                "runId": run_id,
                "generation": 1,
                "eventType": "RUN.COMPLETED",
                "status": "completed",
                "outcome": "completed",
                "terminal": True,
                "reasonCode": "completed",
            }
        )
        entry["trace_source"] = source_by_tier[tier]
        entry["trace_file"] = f"{def_id}.json"  # as --captured-traces-dir would load it; not a recording
        entry["trace"] = {
            "is_captured": True,
            "run_id": run_id,
            "run_scenario": "v3, pass",
            "definition_id": def_id,
            "generation": 1,
            "directives": directives,
            "receipts": receipts,
            "executed_roles": sorted(exec_roles),
            "events": events,
            "terminal_end": "completed",
            "captured_variants_count": 1,
        }
    fixture["catalog_counts"]["captured_traces"] = 177
    fixture["catalog_counts"]["pending_real_runs"] = 0
    return fixture


def _verified_lawh_approval(job_id: str, option_id: str = "approve", answered_at: int = 1797900000000) -> dict:
    return {
        "key": f"job-{job_id}",
        "status": "answered",
        "answer": {
            "optionId": option_id,
            "decides": True,
            "answeredAt": answered_at,
            "notes": "",
        },
    }


class WithoutDesktop(unittest.TestCase):
    """What runs everywhere, Windows included: no Desktop clone, no flows."""

    def test_runner_terminal_markers(self) -> None:
        self.assertIsNone(FRP._map_runner_terminal("finished: incomplete"))
        self.assertIsNone(FRP._map_runner_terminal("finished: complete with errors"))
        self.assertIsNone(FRP._map_runner_terminal("-> r1"))
        self.assertEqual(FRP._map_runner_terminal("finished: complete"), "completed")
        self.assertEqual(FRP._map_runner_terminal("finished: escalate:blocked"), "halted")
        self.assertEqual(FRP._map_runner_terminal("finished: halt:cancelled"), "cancelled")
        self.assertEqual(FRP._map_runner_terminal("finished: not_delivered"), "halted")

    def test_decision_keys_and_slugs_stay_as_lawh_has_them(self) -> None:
        jobs = [
            {"job_id": "triage", "title": "T", "area": "understand_and_design", "implemented_tiers": ["full"],
             "full_id": "desktop-triage", "pool": "Both", "reach": ["O"]},
        ]
        bundle = {"entries": {"full:desktop-triage": {"tier": "full", "stages": [], "trace_source": "pending_real_run"}}}
        dec = FRP.build_hub_decision(120)
        self.assertEqual((dec["key"], dec["section"]), ("use-flows-as-designed", "use-flows"))
        self.assertEqual(dec["question"], "Use these flows as designed?")
        self.assertEqual(
            [(o["id"], o["label"]) for o in dec["options"]],
            [("use-all", "Yes, use them all"), ("change-some", "Change some of them (comment on those flows)")],
        )
        self.assertEqual(FRP.HUB_SLUG, "flow-catalog-review")
        self.assertEqual({a: f"flow-catalog-review-{m['slug']}" for a, m in FRP.AREA_META.items()}, AREA_SLUGS)
        self.assertEqual(tuple(FRP.AREA_META), FRP.AREA_ORDER)
        state = FRP.init_review_status({"jobs": jobs}, bundle)
        self.assertEqual((state["lawh_project"], state["lawh_slug"]), ("tamma", "flow-catalog-review"))
        self.assertEqual(state["jobs"]["triage"]["decision_key"], "job-triage")

    def test_status_yaml_round_trip(self) -> None:
        jobs = [{"job_id": "a-b", "title": 'Says "hi": yes', "area": "code_and_test", "implemented_tiers": ["lite", "full"],
                 "lite_id": "x", "full_id": "y"}]
        state = FRP.sync_review_status({"jobs": jobs}, {"entries": {}}, [[_verified_lawh_approval("a-b", "request-changes")]])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "status.yaml"
            path.write_text(FRP.dump_review_status_yaml(state), encoding="utf-8")
            back = FRP.load_review_status_yaml(path)
        self.assertEqual(back["jobs"], state["jobs"])
        self.assertEqual(back["changes_requested_count"], 1)

    def test_a_lawh_note_is_not_copied_into_the_status_file(self) -> None:
        jobs = [{"job_id": "a-b", "title": "T", "area": "code_and_test", "implemented_tiers": ["full"], "full_id": "y"}]
        item = _verified_lawh_approval("a-b", "request-changes")
        item["answer"]["notes"] = "see /Users/someone/secret-flow.json"
        state = FRP.sync_review_status({"jobs": jobs}, {"entries": {}}, [[item]])
        self.assertEqual(state["jobs"]["a-b"]["notes"], "see the note in Lawh")
        self.assertNotIn("secret-flow", FRP.dump_review_status_yaml(state))

    def test_a_trace_that_says_it_was_not_captured_stays_so(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "lite").mkdir()
            for captured, want in ((False, False), (True, True), (None, True)):
                trace = {"run_id": "r1", "events": []}
                if captured is not None:
                    trace["is_captured"] = captured
                (Path(tmp) / "lite" / "x.json").write_text(json.dumps({"trace_source": "captured_lite_runner", "trace": trace}), encoding="utf-8")
                source, got, _ = FRP._load_external_captured_trace(Path(tmp), "lite", "x")
                self.assertEqual(got["is_captured"], want, captured)

    def test_only_verified_lawh_answers_count(self) -> None:
        ok = _verified_lawh_approval("x")
        self.assertEqual(FRP._extract_verified_lawh_answer(ok)[:3], ("answered", "approve", "2026-12-22T00:40:00Z"))
        for item in (
            {**ok, "status": "open"},
            {**ok, "status": "stale"},
            {**ok, "answer": {**ok["answer"], "decides": False}},
            {**ok, "answer": {**ok["answer"], "optionId": " "}},
        ):
            self.assertIsNone(FRP._extract_verified_lawh_answer(item)[1])

    def test_status_file_lists_every_job_once(self) -> None:
        state = FRP.load_review_status_yaml(REVIEW_STATUS_PATH)
        self.assertEqual((state["lawh_project"], state["lawh_slug"]), ("tamma", "flow-catalog-review"))
        self.assertEqual(state["total_jobs"], len(state["jobs"]))
        for jid, row in state["jobs"].items():
            self.assertEqual(row["decision_key"], f"job-{jid}")

    def test_missing_desktop_clone_is_one_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--desktop", tmp, "--out", str(Path(tmp) / "out")],
                capture_output=True, text=True,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("is not a clone of Tam-ma/tamma-desktop", proc.stderr)
        self.assertIn("schemas/flow-catalog.v1.json", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_ci_checks_out_exactly_the_desktop_files_the_tool_reads(self) -> None:
        workflow = (REPO_ROOT / ".github" / "actions" / "tests" / "action.yml").read_text(encoding="utf-8")
        block = workflow.split("repository: Tam-ma/tamma-desktop", 1)[1].split("sparse-checkout: |", 1)[1]
        listed = []
        for line in block.splitlines()[1:]:
            if not line.strip().startswith("/"):
                break
            listed.append(line.strip().lstrip("/"))
        self.assertEqual(sorted(listed), sorted(rel.as_posix() for rel in FRP.DESKTOP_FILES))

    def test_a_plain_matrix_alias_resolves_to_its_action(self) -> None:
        if FRP.tomllib is None:
            self.skipTest("needs Python 3.11+")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.toml"
            path.write_text('[[action]]\nid = "git.release.publish"\nlevel = 90\nabout = "Publish a release."\n'
                            'aliases = ["release.publish", "effect:git.release.create", "tool:release_publish"]\n')
            matrix = FRP.load_action_matrix(path)
        self.assertEqual(matrix["release.publish"]["id"], "git.release.publish")
        self.assertNotIn("tool:release_publish", matrix)
        self.assertEqual(FRP.resolve_action_entry("release.publish", matrix)["key"], "git.release.publish")

    def test_without_a_toml_parser_the_matrix_fails_clearly(self) -> None:
        saved = FRP.tomllib
        FRP.tomllib = None
        try:
            with self.assertRaises(SystemExit) as caught:
                FRP.load_action_matrix(Path("action-matrix-v2.toml"))
        finally:
            FRP.tomllib = saved
        self.assertIn("Python 3.11+", str(caught.exception.code))


def _trace_row(page: str, stage_id: str) -> str:
    """The row of `stage_id` in the Full column's dry-run trace table."""
    box = re.search(r'<div class="tier-col tier-full">.*?<details class="trace-box trace-dry">(.*?)</details>', page, re.S).group(1)
    return re.search(rf"<tr><td><code>{re.escape(stage_id)}</code></td>.*?</tr>", box).group(0)


RUN_UUID = "0b5f3a2e-1c4d-4e8f-9a6b-7c8d9e0f1a2b"


def _dry_run_lines(workflow_id: str = "wf-x", mode: str = "dry-run", outcome: str = "succeeded") -> list[dict]:
    """A small made-up `tamma-brain-flows run dry-run` output: two stages, the second visited twice."""
    common = {"schema": "tamma.flow-runner.v1", "engine": 4, "flow_id": workflow_id, "flow_version": "1.0.0", "run_id": RUN_UUID}

    def started(sid: str, visit: int, role: str, turn: bool) -> dict:
        calls = [{"type": "provider_turn", "role": role, "allowed_tools": ["read_file"]}] if turn else []
        return {**common, "type": "stage.started", "stage_id": sid, "kind": "work", "title": f"T {sid}", "visit": visit,
                "inputs": {"role": role, "exact_calls": calls}}

    def finished(sid: str, visit: int = 1, decision: str = "execute") -> dict:
        return {**common, "type": "stage.finished", "stage_id": sid, "visit": visit, "outcome": "pass",
                "decision": decision, "source": "stub", "receipt": {"status": "succeeded", "documents": []}}

    return [
        {**common, "type": "run.started", "mode": mode, "title": "X"},
        {**common, "type": "engine.event", "event": {"kind": "run.started"}},
        started("draft", 1, "implementer", True),
        finished("draft"),
        started("review", 1, "reviewer", True),
        finished("review"),
        started("review", 2, "reviewer", True),
        finished("review", 2, "complete"),
        {**common, "type": "run.finished", "outcome": outcome, "steps": 3, "unused_receipts": []},
    ]


def _write_jsonl(path: Path, lines: list[dict]) -> Path:
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path


def _lite_wf(workflow_id: str = "wf-x") -> dict:
    return {
        "workflow_id": workflow_id,
        "title": "X",
        "stages": [
            {"stage_id": "draft", "role": "implementer", "exact_calls": [{"type": "provider_turn", "allowed_tools": ["read_file"]}]},
            {"stage_id": "review", "role": "reviewer", "exact_calls": [{"type": "provider_turn"}]},
        ],
    }


def _catalog_brain_doc() -> dict:
    """A made-up catalog Brain flow: two AI stages and a human gate."""
    activities = [{"type": f"Tamma.BrainCell.{t}"} for t in ("InitCatalogFlow", "PrepareCatalogStep", "FinishCatalogFlow")]
    return {
        "name": "Flow Y",
        "description": "Y",
        "root": {"activities": activities},
        "customProperties": {
            "tamma:catalogSpec": {
                "max_steps": 9,
                "stages": [
                    {"stage_id": "draft_y", "title": "Draft Y", "role": "architect", "kind": "work", "allowed_tools": ["fs_read"]},
                    {"stage_id": "accept_y", "title": "Accept Y", "role": "orchestrator", "kind": "gate",
                     "human_approval_action": "doc.accept.design", "human_approval_question": "Accept?"},
                    {"stage_id": "store_y", "title": "Store Y", "role": "orchestrator", "kind": "bookkeeping"},
                ],
            }
        },
    }


def _recording() -> dict:
    """A made-up expected/brain/ recording of the flow above, in the shape Tamma.FlowRunner writes."""
    active = {"bridge.active": {"runs": []}}
    return {
        "directives": {
            "draft_y #1": {"kind": "execute", "body": {"stage_id": "draft_y", "role": "architect",
                                                       "exact_calls": [{"type": "provider_turn", "allowed_tools": ["read_file"]}]}},
            "accept_y #1": {"kind": "await_human", "body": {"stage_id": "accept_y", "question": "Accept?"}},
            "store_y #1": {"kind": "execute", "body": {"stage_id": "store_y", "exact_calls": []}},
            "complete #1": {"kind": "complete"},
        },
        "receipts": {
            "draft_y succeeded #1": {"status": "succeeded", "executed_role": "architect"},
            "store_y succeeded #1": {"status": "succeeded", "action_outcome": "done"},
        },
        "runs": {
            "v1, pass": ["started as v1", "finished: complete"],
            "v3, pass": [
                "started as v3",
                "draft_y #1", active, "  -> draft_y succeeded #1",
                "accept_y #1", active, "  -> approve",
                "store_y #1", active, "  -> store_y succeeded #1",
                "complete #1", active, {"bridge.events": {}}, "finished: complete",
            ],
        },
    }


class DryRuns(unittest.TestCase):
    """Dry runs (a stubbed client, nothing executed) are shown, labelled, and never count as real runs."""

    JOB = {"job_id": "y", "title": "Y", "area": "code_and_test", "implemented_tiers": ["lite", "full"],
           "lite_id": "wf-x", "full_id": "flow-y", "pool": "Both", "reach": ["O"]}

    def _bundle(self) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            _write_jsonl(Path(tmp) / "wf-x.jsonl", _dry_run_lines())
            lite = FRP.build_lite_entry(self.JOB, _lite_wf(), "abc1234", {}, lite_dry_runs=Path(tmp))
        full = FRP.build_full_entry_from_catalog_spec(
            self.JOB, _catalog_brain_doc(), ["desktop"], "abc1234", {}, expected_doc=_recording(), version="1.1.0"
        )
        return {"flows_commit": "abc1234", "entries": {"lite:wf-x": lite, "full:flow-y": full}}

    def test_a_dry_run_jsonl_becomes_a_lite_dry_run_trace(self) -> None:
        trace = FRP.lite_dry_run_trace(_dry_run_lines(), "wf-x")
        self.assertEqual(trace["run_id"], RUN_UUID)
        self.assertIs(trace["is_captured"], False)
        self.assertIs(trace["dry_run"], True)
        self.assertEqual([d["stage_id"] for d in trace["directives"]], ["draft", "review", "review"])
        self.assertEqual([r["stage_id"] for r in trace["receipts"]], ["draft", "review", "review"])
        self.assertEqual([d["role"] for d in trace["directives"]], ["developer", "reviewer", "reviewer"])
        self.assertTrue(all(r["executed_role"] is None for r in trace["receipts"]))
        self.assertEqual(trace["executed_roles"], [])
        self.assertEqual(trace["terminal_end"], "completed")
        events = trace["events"]
        self.assertEqual(events[0]["eventType"], "RUN.STARTED")
        self.assertEqual([e["terminal"] for e in events].count(True), 1)
        self.assertEqual((events[-1]["eventType"], events[-1]["status"]), ("RUN.COMPLETED", "completed"))
        self.assertEqual(FRP.lite_dry_run_trace(_dry_run_lines(outcome="failed"), "wf-x")["terminal_end"], "failed")
        self.assertEqual(FRP.lite_dry_run_trace(_dry_run_lines(outcome="paused"), "wf-x")["terminal_end"], "halted")

        entry = self._bundle()["entries"]["lite:wf-x"]
        self.assertEqual(entry["trace_source"], "dry_run_lite_runner")
        self.assertEqual(entry["trace_file"], "wf-x.jsonl")
        self.assertEqual(FRP.dry_run_trace_problems(entry), [])

    def test_a_run_that_is_not_a_dry_run_or_not_this_flow_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "dry-run"):
            FRP.lite_dry_run_trace(_dry_run_lines(mode="live"), "wf-x")
        with self.assertRaisesRegex(ValueError, "dry-run"):
            FRP.lite_dry_run_trace(_dry_run_lines()[1:], "wf-x")
        with self.assertRaisesRegex(ValueError, "flow_id"):
            FRP.lite_dry_run_trace(_dry_run_lines("wf-other"), "wf-x")
        with tempfile.TemporaryDirectory() as tmp:
            _write_jsonl(Path(tmp) / "wf-x.jsonl", _dry_run_lines(mode="live"))
            with self.assertRaises(ValueError):
                FRP.build_lite_entry(self.JOB, _lite_wf(), "abc1234", {}, lite_dry_runs=Path(tmp))
            # No file for a playbook: its real run, and its dry run, are pending.
            entry = FRP.build_lite_entry(self.JOB, _lite_wf("wf-z"), "abc1234", {}, lite_dry_runs=Path(tmp))
            self.assertEqual((entry["trace_source"], entry["trace"]), (FRP.PENDING_TRACE_SOURCE, None))

    def test_dry_runs_never_count_as_real_runs(self) -> None:
        bundle = self._bundle()
        self.assertEqual(FRP.DRY_RUN_TRACE_SOURCES, frozenset({"dry_run_elsa_runner", "dry_run_lite_runner"}))
        self.assertFalse(FRP.DRY_RUN_TRACE_SOURCES & FRP.CAPTURED_TRACE_SOURCES)
        for entry in bundle["entries"].values():
            tc, rv, tv, errs = FRP.validate_trace_entry(entry)
            self.assertEqual((tc, rv, tv), (False, False, False))
            self.assertTrue(any("dry run only; real run pending" in e for e in errs), errs)
        # Even a dry-run trace that says it was captured is not.
        forged = copy.deepcopy(bundle)
        for entry in forged["entries"].values():
            entry["trace"]["is_captured"] = True
        approvals = [[_verified_lawh_approval("y")]]
        for b in (bundle, forged):
            state = FRP.sync_review_status({"jobs": [self.JOB]}, b, approvals)
            row = state["jobs"]["y"]
            self.assertFalse(row["traces_captured"] or row["executed_roles_valid"] or row["terminal_ends_valid"])
            self.assertEqual(row["status"], "blocked_invalid_evidence")
            self.assertFalse(state["epic_exit_ready"])
            self.assertFalse(FRP.init_review_status({"jobs": [self.JOB]}, b)["jobs"]["y"]["traces_captured"])

    def test_pages_say_dry_run_never_real_run(self) -> None:
        bundle = self._bundle()
        page = FRP.render_html([self.JOB], bundle, {}, title="T", subtitle="S")
        boxes = re.findall(r'<details class="trace-box trace-dry">.*?</details>', page, re.S)
        self.assertEqual(len(boxes), 2)
        for box in boxes:
            self.assertTrue(box.startswith('<details class="trace-box trace-dry"><summary>Dry run (stubbed client, not a real run) · '))
            self.assertFalse(re.search(r"(?i)captured|real run trace|real captured", box), "a dry run is called a real run")
        self.assertFalse("trace-captured" in page, "a dry run is shown as captured")
        self.assertFalse(re.search(r"(?i)real captured", page), "the page claims real captured traces")
        self.assertTrue("<strong>2</strong> dry runs" in page, "the stats line does not count the dry runs")
        self.assertTrue("<strong>0</strong> real runs" in page, "the stats line does not say no real runs exist")
        text = visible_text(page)
        self.assertTrue("Tried so far: Lite: dry run only; Full: dry run only. No real run yet." in text)
        self.assertFalse(re.search(r"(?i)captured|real run (?:done|passed)|ran for real", text), "the visible text claims a real run")
        self.assertFalse(re.search(r"(?i)captured", json.dumps(FRP.build_hub_decision(1))), "the decision claims captured traces")

    def test_the_newest_full_version_is_used(self) -> None:
        paths = [
            "brain/a/1.0.0.json", "brain/a/1.1.0.json", "brain/a/1.0.1.json",
            "brain/b/1.0.0.json", "brain/b/1.0.1.json", "brain/c/1.0.0.json", "brain/d/1.9.0.json", "brain/d/1.10.0.json",
            "expected/brain/a/1.1.0.json", "expected/brain/a/1.0.0.json", "expected/brain/b/1.0.0.json",
            "expected/brain/a/cases.json", "expected/brain/pools.json", "brain/a/README.md",
        ]
        got = FRP.pick_full_versions(paths)
        self.assertEqual(got["a"], {"version": "1.1.0", "recording": True})
        self.assertEqual(got["b"], {"version": "1.0.1", "recording": False})
        self.assertEqual(got["c"], {"version": "1.0.0", "recording": False})
        self.assertEqual(got["d"]["version"], "1.10.0")

    def test_a_catalog_flow_keeps_its_spec_stages_and_gets_the_recordings_trace(self) -> None:
        entry = self._bundle()["entries"]["full:flow-y"]
        self.assertEqual([s["stage_id"] for s in entry["stages"]], ["draft_y", "accept_y", "store_y"])
        self.assertEqual([s["title"] for s in entry["stages"]], ["Draft Y", "Accept Y", "Store Y"])
        self.assertEqual(entry["human_gates"], [{"stage_id": "accept_y", "action": "doc.accept.design", "question": "Accept?"}])
        self.assertEqual(entry["limits"]["max_steps"], 9)
        self.assertEqual(entry["trace_source"], "dry_run_elsa_runner")
        self.assertEqual(entry["trace_file"], "expected/brain/flow-y/1.1.0.json")
        self.assertTrue(entry["source"].endswith(":brain/flow-y/1.1.0.json"), entry["source"])
        trace = entry["trace"]
        self.assertIs(trace["is_captured"], False)
        self.assertEqual(trace["run_scenario"], "v3, pass")
        self.assertEqual([d["stage_id"] for d in trace["directives"]], ["draft_y", "accept_y", "store_y"])
        self.assertEqual([r["stage_id"] for r in trace["receipts"]], ["draft_y", "store_y"])
        self.assertEqual(trace["answers"], [{"seq": 2, "stage_id": "accept_y", "answer": "approve", "answered_by": "runner"}])
        self.assertEqual(trace["terminal_end"], "completed")
        self.assertEqual(FRP.dry_run_trace_problems(entry), [])
        # A recording whose stages are not the spec's does not bind.
        unbound = _recording()
        unbound["directives"]["draft_y #1"]["body"]["stage_id"] = "elsewhere"
        other = FRP.build_full_entry_from_catalog_spec(
            self.JOB, _catalog_brain_doc(), ["desktop"], "abc1234", {}, expected_doc=unbound, version="1.1.0"
        )
        self.assertTrue(any("elsewhere" in p for p in FRP.dry_run_trace_problems(other)))
        # Without a recording the spec flow's runs are pending.
        bare = FRP.build_full_entry_from_catalog_spec(self.JOB, _catalog_brain_doc(), ["desktop"], "abc1234", {})
        self.assertEqual((bare["trace_source"], bare["trace"]), (FRP.PENDING_TRACE_SOURCE, None))


    # --- Regression tests for the review of #27 ---

    def test_an_older_bundle_is_refused_and_its_recordings_are_not_real(self) -> None:
        with self.assertRaisesRegex(ValueError, "schema_version 2"):
            FRP.check_trace_bundle({"schema_version": 2, "entries": {}})
        FRP.check_trace_bundle({"schema_version": FRP.TRACE_BUNDLE_SCHEMA_VERSION, "entries": {}})
        # What main's bundle held: a recording labelled captured_elsa_runner and is_captured true.
        old = copy.deepcopy(self._bundle()["entries"]["full:flow-y"])
        old["trace_source"] = "captured_elsa_runner"
        old["trace"] = {k: v for k, v in old["trace"].items() if k not in ("dry_run", "client")}
        old["trace"]["is_captured"] = True
        for r in old["trace"]["receipts"]:
            r["proof_kind"] = "elsa_captured_receipt"
        self.assertEqual(FRP.entry_trace_kind(old), "dry")
        self.assertFalse(FRP.validate_trace_entry(old)[0])

    def test_any_dry_run_or_stub_marker_makes_an_external_trace_a_dry_run(self) -> None:
        markers = ({"dry_run": True}, {"client": "stub"}, {"mode": "dry-run"}, {"receipts": [{"stage_id": "s", "source": "stub"}]})
        with tempfile.TemporaryDirectory() as tmp:
            for tier, want in (("lite", "dry_run_lite_runner"), ("full", "dry_run_elsa_runner"), ("local", "captured_local_runner")):
                (Path(tmp) / tier).mkdir()
                for marker in markers:
                    trace = {"run_id": "r1", "events": [], **marker}
                    doc = {"trace_source": f"captured_{'elsa' if tier == 'full' else tier}_runner", "trace": trace}
                    (Path(tmp) / tier / "x.json").write_text(json.dumps(doc), encoding="utf-8")
                    source, got, _ = FRP._load_external_captured_trace(Path(tmp), tier, "x")
                    self.assertIs(got["is_captured"], False, (tier, marker))
                    self.assertEqual(source, want, (tier, marker))
                    entry = {"tier": tier, "definition_id": "x", "trace_source": source, "trace": got}
                    self.assertEqual(FRP.entry_trace_kind(entry), "dry", (tier, marker))
                    tc, _, _, errs = FRP.validate_trace_entry(entry)
                    self.assertFalse(tc)
                    self.assertTrue(FRP.DRY_RUN_PENDING in errs[0], errs[:1])
        # A marker added after loading is caught by validation too.
        fake = copy.deepcopy(self._bundle()["entries"]["lite:wf-x"])
        fake["trace_source"] = "captured_lite_runner"
        fake["trace"]["is_captured"] = True
        self.assertFalse(FRP.validate_trace_entry(fake)[0])

    def test_runner_answers_stay_answers_and_no_receipt_is_invented(self) -> None:
        bundle = self._bundle()
        trace = bundle["entries"]["full:flow-y"]["trace"]
        self.assertFalse(any(r["stage_id"] == "accept_y" for r in trace["receipts"]))
        page = FRP.render_html([self.JOB], bundle, {}, title="T", subtitle="S")
        row = _trace_row(page, "accept_y")
        self.assertTrue("no receipt" in row and "approve (by the runner)" in row, "the gate row")
        self.assertFalse("answered" in row, "an answer shown as a receipt status")
        # A Lite stage.finished without a receipt has none.
        lines = _dry_run_lines()
        del lines[3]["receipt"]
        lite = FRP.lite_dry_run_trace(lines, "wf-x")
        self.assertEqual([r["seq"] for r in lite["receipts"]], [2, 3])
        self.assertEqual(lite["stage_results"][0]["outcome"], "pass")
        entry = {**bundle["entries"]["lite:wf-x"], "trace": lite}
        self.assertTrue(any("no receipt" in p for p in FRP.dry_run_trace_problems(entry)))

    def test_mixed_or_partial_lite_runs_are_refused(self) -> None:
        cases = {
            "two run.started": lambda ls: ls.insert(1, dict(ls[0])),
            "another run_id": lambda ls: ls[4].update(run_id="1b5f3a2e-1c4d-4e8f-9a6b-7c8d9e0f1a2b"),
            "no schema": lambda ls: ls[2].pop("schema"),
            "other schema": lambda ls: ls[2].update(schema="tamma.flow-runner.v0"),
            "no flow_id": lambda ls: ls[5].pop("flow_id"),
            "other flow_id": lambda ls: ls[5].update(flow_id="wf-other"),
            "no run_id": lambda ls: ls[6].pop("run_id"),
            "two run.finished": lambda ls: ls.append(dict(ls[-1])),
        }
        for name, spoil in cases.items():
            lines = _dry_run_lines()
            spoil(lines)
            with self.assertRaises(ValueError, msg=name):
                FRP.lite_dry_run_trace(lines, "wf-x")

    def test_a_missing_receipt_does_not_shift_the_others(self) -> None:
        rec = _recording()
        del rec["receipts"]["draft_y succeeded #1"]
        entry = FRP.build_full_entry_from_catalog_spec(
            self.JOB, _catalog_brain_doc(), ["desktop"], "abc1234", {}, expected_doc=rec, version="1.1.0"
        )
        self.assertEqual([(r["seq"], r["stage_id"]) for r in entry["trace"]["receipts"]], [(3, "store_y")])
        visits, _ = FRP.bind_trace_visits(entry["trace"])
        self.assertEqual([(d["stage_id"], r and r["stage_id"]) for d, r, _ in visits],
                         [("draft_y", None), ("accept_y", None), ("store_y", "store_y")])
        page = FRP.render_html([self.JOB], {"flows_commit": "abc1234", "entries": {**self._bundle()["entries"], "full:flow-y": entry}}, {},
                               title="T", subtitle="S")
        draft = _trace_row(page, "draft_y")
        store = _trace_row(page, "store_y")
        self.assertTrue("no receipt" in draft, "draft_y row")
        self.assertTrue("succeeded / done" in store, "store_y row")
        self.assertTrue(any("draft_y" in p and "no receipt" in p for p in FRP.dry_run_trace_problems(entry)))

    def test_no_path_or_free_text_from_a_run_reaches_the_page(self) -> None:
        leak = "/Users/someone/secret-flow"
        lines = _dry_run_lines()
        lines[0]["run_id"] = leak
        with self.assertRaisesRegex(ValueError, "UUID"):
            FRP.lite_dry_run_trace(lines, "wf-x")
        lines = _dry_run_lines()
        for ln in lines:
            ln["run_id"] = RUN_UUID
        lines[3]["outcome"] = leak
        lines[3]["decision"] = leak
        lines[3]["receipt"]["status"] = leak
        lines[2]["kind"] = leak
        lines[-1]["outcome"] = leak
        lite = FRP.lite_dry_run_trace(lines, "wf-x")
        self.assertEqual((lite["receipts"][0]["status"], lite["receipts"][0]["outcome"]), (FRP.NOT_SHOWN, FRP.NOT_SHOWN))
        self.assertEqual(lite["terminal_end"], "halted")
        rec = _recording()
        rec["receipts"]["store_y succeeded #1"]["status"] = leak
        rec["receipts"]["draft_y succeeded #1"]["executed_role"] = leak
        rec["runs"]["v3, pass"][6] = f"  -> {leak}"
        full = FRP.build_full_entry_from_catalog_spec(
            self.JOB, _catalog_brain_doc(), ["desktop"], "abc1234", {}, expected_doc=rec, version="1.1.0"
        )
        bundle = self._bundle()
        bundle["entries"]["lite:wf-x"]["trace"] = lite
        bundle["entries"]["full:flow-y"] = full
        page = FRP.render_html([self.JOB], bundle, {}, title="T", subtitle="S")
        self.assertFalse("secret-flow" in page, "text from a run reached the page")
        self.assertTrue(FRP.NOT_SHOWN in page)
        # Even a trace edited after parsing shows no unknown text.
        bundle["entries"]["lite:wf-x"]["trace"]["run_id"] = leak
        bundle["entries"]["lite:wf-x"]["trace"]["receipts"][1]["status"] = leak
        page = FRP.render_html([self.JOB], bundle, {}, title="T", subtitle="S")
        self.assertFalse("secret-flow" in page, "text from an edited trace reached the page")


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True, env=env, stderr=subprocess.PIPE).strip()


def _commit_flows(repo: Path, files: dict[str, object]) -> str:
    for rel, doc in files.items():
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "flows")
    return _git(repo, "rev-parse", "HEAD")


class PlainWords(unittest.TestCase):
    """The visible part of a page is in plain words; the technical facts sit in each flow's "Details"."""

    JOB = DryRuns.JOB

    def _page(self, **kw) -> str:
        return FRP.render_html([self.JOB], DryRuns()._bundle(), {}, title="T", subtitle="S", **kw)

    def test_placeholders_code_marks_keys_and_tickets_become_words(self) -> None:
        got = FRP.plain_text("Triage {{issue.title}} using {{prior.summary}} (`triage-scan`): report `triage.clarity` "
                             "and review_approved (D15-26); read AGENTS.md, e.g. the docs. AC-1, AC-2, ...")
        self.assertEqual(
            got,
            "Triage the issue using the earlier summary: report triage clarity and review approved; read AGENTS.md, "
            "e.g. the docs. AC-1, AC-2, and so on",
        )
        self.assertEqual(FRP.plain_text("plan → implement -> verify"), "plan then implement then verify")

    def test_a_step_line_is_whole_sentences_and_keeps_what_it_does_not_do(self) -> None:
        long_first = "Review the code " + "and the docs " * 40 + "for secrets."
        stage = {"stage_id": "run_scanners", "title": "Review without scanners",
                 "brief": f"{long_first} Write the findings. State that no scanner was run. Report scan.done."}
        self.assertEqual(FRP.plain_step(stage, {}), "Review without scanners. State that no scanner was run.")
        raw = {"stage_id": "triage.context", "title": "triage.context (execute)",
               "brief": f"Use the developer `scan` prompt on the issue. {long_first} This step runs nothing."}
        line = FRP.plain_step(raw, {})
        self.assertEqual(line, long_first + " This step runs nothing.")
        junk = {"stage_id": "hygiene-check", "title": "hygiene-check (HygieneCheck)", "brief": "LocalOp::HygieneCheck in x.rs"}
        self.assertEqual(FRP.plain_step(junk, {}), "Hygiene check")
        gated = {"stage_id": "push", "title": "push (Effect)", "brief": "Governed effect:git.push.", "human_approval_action": "git.push"}
        self.assertEqual(FRP.plain_step(gated, {"git.push": {"about": "Push the run's own branch."}}), "Push the run's own branch")

    def test_approval_questions_come_in_step_order_with_the_step_they_come_before(self) -> None:
        matrix = {"git.history.rewrite": {"about": "Rewrite shared Git history and force-push to purge a leaked secret."},
                  "git.push": {"about": "Push the run's own branch."}}
        entry = {
            "tier": "full",
            "stages": [
                {"stage_id": "rotate", "title": "Rotate the secret"},
                {"stage_id": "approve_rewrite", "title": "Approve the rewrite", "kind": "gate"},
                {"stage_id": "rewrite", "title": "Rewrite git history"},
            ],
            "human_gates": [
                {"stage_id": "approve_rewrite", "action": "git.history.rewrite", "question": "Approve rewriting {{repo.name}}?"},
                {"stage_id": "rotate", "action": "git.push", "question": "Lite gate at stage rotate (git.push)"},
            ],
        }
        self.assertEqual(
            FRP.plain_asks(entry, matrix),
            [
                "Before step 1 of 3 (Rotate the secret), it asks: May it push the run's own branch?",
                "Before step 3 of 3, the last step (Rewrite git history), it asks: Approve rewriting the repo?",
            ],
        )
        self.assertEqual(
            FRP.plain_never_alone([entry], matrix),
            ["Rewrite shared Git history and force-push to purge a leaked secret", "Push the run's own branch"],
        )

    def test_the_visible_part_is_plain_and_the_details_are_closed(self) -> None:
        page = self._page()
        self.assertEqual(visible_problems(page), [])
        section = re.search(r'<section id="job-y".*?</section>', page, re.S).group(0)
        for heading in ("When it runs", "Steps", "What it asks you first", "What it never does by itself",
                        "How it can end", "How Lite and Full differ"):
            self.assertTrue(f">{heading}</h4>" in section, f"no {heading}")
        details = re.findall(r"<details class=\"tech\"><summary>Details</summary>", section)
        self.assertEqual(len(details), 1, "the technical facts are not in one closed Details block")
        self.assertFalse(re.search(r"<details[^>]*\bopen\b", page), "a Details block is open")
        text = visible_text(section)
        for technical in ("draft_y", "accept_y", "doc.accept.design", "architect", "1.1.0", "wf-x", "flow-y"):
            self.assertFalse(technical in text, f"{technical} shows outside Details")
        self.assertTrue("Before step 3 of 3, the last step (Store Y), it asks: Accept?" in text)

    def test_every_page_carries_the_stand_in_line_and_the_theme(self) -> None:
        bundle = DryRuns()._bundle()
        for page in (self._page(), FRP.render_hub([self.JOB], bundle, title="T", lawh_base_url="https://x.invalid/p/t")):
            self.assertTrue(FRP.STAND_IN_LINE == "Checked with a stand-in for Desktop. Not yet run on the real app.")
            self.assertTrue(FRP.STAND_IN_LINE in visible_text(page))
            for needle in ("data-lawh-mode", "lawh:theme", "color-scheme: dark light"):
                self.assertTrue(needle in page, needle)
            self.assertEqual(visible_problems(page), [])

    def test_no_text_is_cut_short_in_the_generator(self) -> None:
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertFalse(re.search(r"\bshorten\(|textwrap", source), "the generator shortens text")
        for m in re.finditer(r"\[:\s*-?\d+\s*\]", source):
            before = source[max(0, m.start() - 40) : m.start()]
            self.assertTrue(re.search(r"(sha|commit|parts)[\w\"\'\]\)]*\s*$", before, re.I),
                            f"a slice cuts text: ...{before[-30:]}{m.group(0)}")

    def test_the_hub_carries_the_one_decision_and_area_pages_none(self) -> None:
        self.assertFalse((REPO_ROOT / "review" / "product-decisions.json").exists(), "product decisions are back")
        self.assertFalse(hasattr(FRP, "load_product_decisions"))
        bundle = DryRuns()._bundle()
        z = {**self.JOB, "job_id": "z", "area": "understand_and_design", "lite_id": "wf-x", "full_id": "flow-y"}
        catalog = {"jobs": [z, self.JOB]}
        with tempfile.TemporaryDirectory() as tmp:
            summary = FRP.generate_review_package(Path(tmp), catalog, bundle, {}, split_by_area=True)
            for area in summary["areas"]:
                self.assertEqual(json.loads((Path(area["dir"]) / "decisions.json").read_text(encoding="utf-8")), [])
            hub_decs = json.loads((Path(tmp) / "decisions.json").read_text(encoding="utf-8"))
            self.assertEqual([d["key"] for d in hub_decs], ["use-flows-as-designed"])
            single = FRP.generate_review_package(Path(tmp) / "one", catalog, bundle, {})
            self.assertEqual(single["decisions_count"], 1)
            one_area = FRP.generate_review_package(Path(tmp) / "area", catalog, bundle, {}, area_filter="code_and_test")
            self.assertEqual(one_area["decisions_count"], 0)
        self.assertFalse("Open question for you" in FRP.render_html(catalog["jobs"], bundle, {}, title="T", subtitle="S"))

    def test_a_lite_approval_step_keeps_its_own_question_and_never_borrows_an_action(self) -> None:
        wf = {"workflow_id": "wf-g", "title": "G", "stages": [
            {"stage_id": "run_updater", "title": "Run the updater", "role": "implementer"},
            {"stage_id": "approve_each_file", "title": "Approve every changed snapshot file", "kind": "review",
             "role": "reviewer", "exact_calls": [{"type": "provider_turn"}]},
            {"stage_id": "verify", "title": "Verify the snapshots", "role": "reviewer"},
            {"stage_id": "approve", "title": "Approve the requirements", "kind": "gate",
             "human_approval_action": "doc.accept.requirements", "human_approval_question": "Accept these requirements?"},
            {"stage_id": "wait", "title": "Collate human answers", "kind": "work"},
            {"stage_id": "store", "title": "Store them"},
        ]}
        job = {"job_id": "g", "title": "G", "area": "code_and_test", "implemented_tiers": ["lite"], "lite_id": "wf-g",
               "pool": "Desktop", "reach": ["O"]}
        entry = FRP.build_lite_entry(job, wf, "abc1234", {})
        gates = {g["stage_id"]: g for g in entry["human_gates"]}
        self.assertEqual(gates["approve_each_file"]["action"], None)
        self.assertEqual(gates["approve"]["action"], "doc.accept.requirements")
        self.assertEqual(gates["wait"]["action"], None)
        self.assertFalse(any(g["action"] == "doc.accept.plan" for g in entry["human_gates"]))
        asks = FRP.plain_asks(entry, {})
        self.assertEqual(asks, [
            "Before step 3 of 6 (Verify the snapshots), it asks: Approve every changed snapshot file?",
            "Before step 5 of 6 (Collate human answers), it asks: Accept these requirements?",
            "Before step 6 of 6, the last step (Store them), it asks: May it go on?",
        ])
        self.assertFalse(any("plan" in a for a in asks))
        self.assertEqual(FRP.plain_never_alone([entry], {}), ["Accept the requirements"])
        page = FRP.render_html([job], {"entries": {"lite:wf-g": entry}}, {}, title="T", subtitle="S")
        self.assertEqual(visible_problems(page), [])

    def test_only_the_tiers_that_ask_are_named(self) -> None:
        def tier(name: str, gated: bool) -> dict:
            stages = [{"stage_id": "work", "title": "Do the work"}, {"stage_id": "push", "title": "Push it"}]
            gates = [{"stage_id": "push", "action": "git.push", "question": "Push?"}] if gated else []
            return {"tier": name, "stages": stages, "human_gates": gates, "pools": ["desktop"]}

        matrix = {"git.push": {"about": "Push the run's own branch."}}
        lines = FRP.plain_tiers([tier("local", True), tier("lite", False), tier("full", True)], matrix)
        self.assertTrue("Only Local and Full ask you before they do these: push the run's own branch." in lines, lines)
        self.assertFalse(any(line.startswith("Only Full asks") for line in lines), lines)
        lines = FRP.plain_tiers([tier("lite", False), tier("full", True)], matrix)
        self.assertTrue("Only Full asks you before it does these: push the run's own branch." in lines, lines)
        lines = FRP.plain_tiers([tier("lite", True), tier("full", True)], matrix)
        self.assertFalse(any(line.startswith("Only ") for line in lines), lines)

    def test_a_version_asking_without_an_action_is_never_said_not_to_ask(self) -> None:
        stages = [{"stage_id": "ok", "title": "Approve every changed file"}, {"stage_id": "push", "title": "Push it"}]
        lite = {"tier": "lite", "stages": stages, "pools": ["desktop"],
                "human_gates": [{"stage_id": "ok", "action": None, "question": "Approve every changed file?"}]}
        full = {"tier": "full", "stages": stages, "pools": ["desktop"],
                "human_gates": [{"stage_id": "push", "action": "git.push", "question": "Push?"}]}
        matrix = {"git.push": {"about": "Push the run's own branch."}}
        lines = FRP.plain_tiers([lite, full], matrix)
        self.assertFalse(any(line.startswith("Only ") for line in lines), lines)
        self.assertEqual(FRP.plain_never_alone([lite, full], matrix), ["Push the run's own branch"])

    def test_when_it_runs_says_only_what_the_catalog_knows(self) -> None:
        when = FRP.plain_when({"reach": ["O", "M", "S", "D", "A"]})
        self.assertTrue("It can also be started automatically (by another flow, an event or a schedule) where that is set up." in when)
        self.assertFalse(any("on a schedule, when something happens" in w for w in when))
        self.assertTrue("It can be started in the Desktop app, on your own computer." in when)
        self.assertTrue("It can be started from Admin Studio." in when)

    def test_flows_being_redesigned_are_labelled_on_their_page_and_the_hub(self) -> None:
        redesign = FRP.load_being_redesigned(FRP.DEFAULT_BEING_REDESIGNED, None)
        note = "Being redesigned in more detail: it will first find out what it works on and how to reach it."
        self.assertEqual(redesign, {"host-maintenance": note, "security-scan": note})
        bundle = DryRuns()._bundle()
        marks = {"y": "It will first find out what it works on."}
        page = FRP.render_html([self.JOB], bundle, {}, title="T", subtitle="S", redesign=marks)
        section = re.search(r'<section id="job-y".*?</section>', page, re.S).group(0)
        self.assertTrue("Being redesigned: It will first find out what it works on." in visible_text(section))
        # A note that already says so is shown as it is.
        self.assertEqual(FRP.redesign_label(note), note)
        self.assertTrue('data-redesign="true"' in section)
        hub = FRP.render_hub([self.JOB], bundle, title="T", lawh_base_url="https://x.invalid/p/t", redesign=marks)
        line = re.search(r'<li id="hub-job-y">.*?</li>', hub, re.S).group(0)
        self.assertTrue("Being redesigned" in visible_text(line))
        self.assertFalse("Being redesigned" in visible_text(self._page()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "being-redesigned.json"
            for bad in ([], {"y": ""}, {"y": 3}, {"nope": "A note."}):
                path.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    FRP.load_being_redesigned(path, [self.JOB])
            path.write_text(json.dumps(marks), encoding="utf-8")
            self.assertEqual(FRP.load_being_redesigned(path, [self.JOB]), marks)
            self.assertEqual(FRP.load_being_redesigned(Path(tmp) / "absent.json", [self.JOB]), {})

    def test_since_ref_marks_the_flows_whose_newest_version_changed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-q")
            old = _commit_flows(repo, {
                "brain/flow-y/1.0.0.json": {}, "brain/flow-q/1.0.0.json": {},
                "lite/reference/1.0.0.json": {"workflows": [{"workflow_id": "wf-x", "version": "1.0.0"}]},
            })
            _commit_flows(repo, {
                "brain/flow-y/1.2.0.json": {}, "brain/flow-new/1.0.0.json": {},
                "lite/reference/1.1.0.json": {"workflows": [{"workflow_id": "wf-x", "version": "1.1.0"}]},
            })
            bundle = {"entries": {
                "lite:wf-x": {"tier": "lite", "job_id": "y", "definition_id": "wf-x"},
                "full:flow-y": {"tier": "full", "job_id": "y", "definition_id": "flow-y"},
                "full:flow-q": {"tier": "full", "job_id": "q", "definition_id": "flow-q"},
                "full:flow-new": {"tier": "full", "job_id": "n", "definition_id": "flow-new"},
            }}
            changes = FRP.changes_since(repo, old, "HEAD", bundle)
            with self.assertRaises(ValueError):
                FRP.changes_since(repo, "no-such-ref", "HEAD", bundle)
        self.assertEqual(changes, {
            "y": [{"tier": "full", "from": "1.0.0", "to": "1.2.0"}, {"tier": "lite", "from": "1.0.0", "to": "1.1.0"}],
            "n": [{"tier": "full", "from": None, "to": "1.0.0"}],
        })
        self.assertEqual(FRP.change_label(changes["y"], "Adds a review step"),
                         "Changed since last review: Full 1.0.0 → 1.2.0, Lite 1.0.0 → 1.1.0. Adds a review step.")
        page = self._page(changes={"y": changes["y"]}, change_reasons={"y": "Adds a review step"})
        self.assertTrue("Changed since last review: Full 1.0.0 → 1.2.0, Lite 1.0.0 → 1.1.0. Adds a review step." in visible_text(page))
        self.assertTrue('data-changed="true"' in page)
        hub = FRP.render_hub([self.JOB], DryRuns()._bundle(), title="T", lawh_base_url="https://x.invalid/p/t",
                             changes={"y": changes["y"]})
        self.assertTrue("Changed since last review: Full 1.0.0 → 1.2.0" in visible_text(hub))
        self.assertFalse("Changed since" in visible_text(self._page()), "a flow is marked with no --since-ref")

    def test_use_them_all_on_the_hub_approves_every_flow_without_its_own_answer(self) -> None:
        jobs = [{"job_id": j, "title": j, "area": "code_and_test", "implemented_tiers": ["full"], "full_id": j} for j in ("a", "b")]
        hub = _verified_lawh_approval("x", "use-all")
        hub["key"] = "use-flows-as-designed"
        state = FRP.sync_review_status({"jobs": jobs}, {"entries": {}}, [[hub, _verified_lawh_approval("b", "request-changes")]])
        self.assertEqual(state["jobs"]["a"]["decision"], "use-all")
        self.assertEqual(state["jobs"]["a"]["status"], "blocked_invalid_evidence")  # no real run: never done
        self.assertEqual(state["jobs"]["b"]["status"], "changes_requested")
        self.assertFalse(state["epic_exit_ready"])
        hub["answer"]["optionId"] = "change-some"
        state = FRP.sync_review_status({"jobs": jobs}, {"entries": {}}, [[hub]])
        self.assertEqual([r["status"] for r in state["jobs"].values()], ["pending", "pending"])

    def test_the_hub_answer_and_per_flow_records_mix_by_the_owners_rule(self) -> None:
        """Use them all: every flow without its own answer, done only after a real run. Change some: all
        pending, except a flow with its own answered decision newer than the hub's."""
        jobs = [{"job_id": j, "title": j, "area": "code_and_test", "implemented_tiers": ["full"], "full_id": j}
                for j in ("job-triage", "b", "c")]
        bundle = {"entries": {f"full:{j['job_id']}": {} for j in jobs}}
        older, hub_at, newer = 1797800000000, 1797900000000, 1798000000000

        def hub(option: str) -> dict:
            item = _verified_lawh_approval("x", option, hub_at)
            item["key"] = "use-flows-as-designed"
            return item

        def sync(*items: dict, real_run: bool = True) -> dict:
            with mock.patch.object(FRP, "validate_trace_entry", return_value=(real_run, real_run, real_run, [])):
                return {jid: r["status"] for jid, r in FRP.sync_review_status({"jobs": jobs}, bundle, [list(items)])["jobs"].items()}

        open_record = {"key": "job-job-triage", "status": "open"}
        self.assertEqual(sync(hub("use-all"), open_record)["job-triage"], "done")
        self.assertEqual(sync(hub("use-all"), open_record, real_run=False)["job-triage"], "blocked_invalid_evidence")
        unverified = {**_verified_lawh_approval("job-triage", "request-changes"), "answer": {"optionId": "request-changes"}}
        self.assertEqual(sync(hub("use-all"), unverified)["job-triage"], "done")
        got = sync(hub("use-all"), _verified_lawh_approval("b", "request-changes", older))
        self.assertEqual(got, {"job-triage": "done", "b": "changes_requested", "c": "done"})

        got = sync(hub("change-some"), _verified_lawh_approval("b", "request-changes", older),
                   _verified_lawh_approval("c", "approve", older))
        self.assertEqual(got, {"job-triage": "pending", "b": "pending", "c": "pending"})
        got = sync(hub("change-some"), _verified_lawh_approval("b", "request-changes", newer),
                   _verified_lawh_approval("c", "approve", newer), open_record)
        self.assertEqual(got, {"job-triage": "pending", "b": "changes_requested", "c": "done"})
        got = sync(hub("change-some"), _verified_lawh_approval("c", "approve", newer), real_run=False)
        self.assertEqual(got["c"], "blocked_invalid_evidence")
        self.assertEqual(sync(_verified_lawh_approval("c", "approve", older))["c"], "done")


class WithDesktop(unittest.TestCase):
    def setUp(self) -> None:
        shared = _shared()
        self.desktop = shared["desktop"]
        self.catalog = shared["catalog"]
        self.matrix = shared["matrix"]
        self.bundle = shared["bundle"]
        self.captured_fixture = shared["captured_fixture"]

    def test_01_trace_bundle_has_zero_synthetic_receipts_and_covers_all_177_tiers(self) -> None:
        counts = self.bundle["catalog_counts"]
        self.assertEqual(counts["jobs"], 120)
        self.assertEqual(counts["local"], 17)
        self.assertEqual(counts["lite"], 40)
        self.assertEqual(counts["full"], 120)
        self.assertEqual(counts["total_tier_entries"], 177)
        self.assertEqual(len(self.bundle["entries"]), 177)
        self.assertEqual(counts["captured_traces"] + counts["pending_real_runs"], 177)
        self.assertLessEqual(counts["dry_run_traces"], counts["pending_real_runs"])
        self.assertEqual(self.bundle["flows_ref"], "HEAD")

        captured_seen = 0
        dry_seen = 0
        pending_seen = 0
        for job in self.catalog["jobs"]:
            for tier, id_field in (("local", "local_id"), ("lite", "lite_id"), ("full", "full_id")):
                if tier not in job["implemented_tiers"]:
                    continue
                key = f"{tier}:{job[id_field]}"
                self.assertIn(key, self.bundle["entries"].keys(), f"Missing tier entry {key}")
                entry = self.bundle["entries"][key]
                self.assertTrue(entry["source"], f"{key} missing source")
                self.assertTrue(entry["stages"], f"{key} has empty stages")

                for st in entry["stages"]:
                    self.assertTrue(st.get("action_keys"), f"{key}/{st['stage_id']} missing action_keys")
                    for ak in st["action_keys"]:
                        self.assertIsInstance(ak["level"], int)
                        self.assertGreaterEqual(ak["level"], 0)
                        self.assertLessEqual(ak["level"], 101)
                        if ak.get("in_matrix", True):
                            self.assertTrue(ak["key"] in self.matrix, f"{key}: {ak['key']} is not in the action matrix")

                ts = entry["trace_source"]
                if ts in FRP.DRY_RUN_TRACE_SOURCES:
                    dry_seen += 1
                    self.assertEqual(ts, "dry_run_elsa_runner", key)  # Lite dry runs come only from --lite-dry-runs
                    self.assertIs(entry["trace"]["is_captured"], False, key)
                    self.assertTrue((entry["trace_file"] or "").startswith(f"expected/brain/{job[id_field]}/"), key)
                    self.assertGreaterEqual(entry["trace"]["recorded_variants_count"], 17, key)  # 17 to 45 for the catalog flows
                    self.assertEqual(FRP.dry_run_trace_problems(entry), [], key)
                    tc, rv, tv, _ = FRP.validate_trace_entry(entry)
                    self.assertFalse(tc or rv or tv, f"{key}: a dry run counted as real evidence")
                elif ts in FRP.CAPTURED_TRACE_SOURCES:
                    captured_seen += 1
                    self.assertIsInstance(entry["trace"], dict)
                    self.assertTrue(entry["trace"]["is_captured"])
                    tc, _, term_ok, errs = FRP.validate_trace_entry(
                        entry,
                        expected_job_id=job["job_id"],
                        expected_tier=tier,
                        expected_definition_id=job[id_field],
                    )
                    self.assertTrue(tc, f"{key} should be marked captured: {errs}")
                    self.assertTrue(term_ok, f"{key} captured terminal validation failed: {errs}")
                else:
                    pending_seen += 1
                    self.assertEqual(ts, FRP.PENDING_TRACE_SOURCE, f"{key} unexpected trace_source {ts!r}")
                    self.assertTrue(entry["trace"] is None, f"{key} must have trace=None while pending_real_run")
                    tc, rv, tv, _ = FRP.validate_trace_entry(entry)
                    self.assertFalse(tc)
                    self.assertFalse(rv)
                    self.assertFalse(tv)

        self.assertEqual(captured_seen, counts["captured_traces"])
        self.assertEqual(dry_seen, counts["dry_run_traces"])
        self.assertEqual(pending_seen + dry_seen, counts["pending_real_runs"])
        # No real run exists yet; every expected/brain/ recording of a flow's newest version is a dry run.
        self.assertEqual(captured_seen, 0)
        self.assertGreaterEqual(dry_seen, 7)

        # Even if all 120 Lawh decisions are approved, pending_real_run MUST block epic_exit_ready
        all_120 = [_verified_lawh_approval(j["job_id"]) for j in self.catalog["jobs"]]
        state_real = FRP.sync_review_status(self.catalog, self.bundle, [all_120])
        if pending_seen > 0:
            self.assertFalse(state_real["epic_exit_ready"])

    def test_02_local_parser_matches_all_17_catalog_local_flows(self) -> None:
        local_defs = FRP.load_all_local_definitions(self.desktop)
        expected_local = {j["local_id"] for j in self.catalog["jobs"] if "local" in j["implemented_tiers"]}
        self.assertEqual(len(expected_local), 17)
        self.assertEqual(set(local_defs.keys()), expected_local)
        for d in local_defs.values():
            self.assertTrue(d["source"].startswith("crates/tamma-workflows/src/"), d["definition_id"])

    def test_03_generator_emits_strictly_120_sections_and_the_one_hub_decision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "review"
            proc = run_tool("--desktop", str(self.desktop), "--out", str(out_dir), "--since-ref", "HEAD")
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["sections_count"], 120)
            self.assertEqual(summary["decisions_count"], 1)
            self.assertEqual(summary["changed_count"], 0)

            html_text = (out_dir / "index.html").read_text(encoding="utf-8")
            decisions_text = (out_dir / "decisions.json").read_text(encoding="utf-8")
            decisions = json.loads(decisions_text)

            section_ids = re.findall(r'<section id="(job-[a-z0-9-]+)"', html_text)
            expected_ids = [f"job-{j['job_id']}" for j in self.catalog["jobs"]]
            self.assertEqual(section_ids, expected_ids)

            self.assertEqual(decisions, [FRP.build_hub_decision(120)])
            for dec in decisions:
                self.assertRegex(dec["key"], LAWH_NAME_RE)
                self.assertTrue(f'id="{dec["section"]}"' in html_text, f"{dec['key']} bookmarks no element of the page")

            # assertIn would print the whole page on failure: check membership by hand.
            for needle in ('class="tier-grid cols-3"', 'class="tier-grid cols-2"', 'class="tier-grid cols-1"',
                           "data-lawh-mode", "lawh:theme", "color-scheme: dark light", "align-items: start"):
                self.assertTrue(needle in html_text, f"page lacks {needle}")
            for pattern in (r'<script[^>]+src="https?://', r'<link[^>]+href="https?://', r"@import url\(", r'<img[^>]+src="https?://'):
                self.assertIsNone(re.search(pattern, html_text), f"page loads something external: {pattern}")
            for name, text in (("index.html", html_text), ("decisions.json", decisions_text)):
                m = SECRET_OR_PATH_RE.search(text)
                self.assertIsNone(m, f"{name} holds a personal path or secret")
                self.assertFalse(str(self.desktop) in text, f"{name} holds the Desktop clone's path")
                self.assertFalse(str(REPO_ROOT) in text, f"{name} holds this repository's path")

    def test_04_html_escaping_prevents_xss_in_reach_and_metadata(self) -> None:
        cat_xss = copy.deepcopy(self.catalog)
        bundle_xss = copy.deepcopy(self.captured_fixture)
        matrix_xss = copy.deepcopy(self.matrix)

        xss_payload = '"><script>alert("xss")</script>'
        cat_xss["jobs"][0]["reach"] = ["O", xss_payload]
        cat_xss["jobs"][0]["title"] = f"Triage {xss_payload}"
        entry = bundle_xss["entries"]["full:desktop-triage"]
        entry["stages"][0]["brief"] = f"Brief {xss_payload}"
        entry["trace"]["run_id"] = f"run-{xss_payload}"
        matrix_xss["fs.read"]["about"] = f"Read {xss_payload}"

        rendered = FRP.render_html(
            [cat_xss["jobs"][0]],
            bundle_xss,
            matrix_xss,
            title=f"Title {xss_payload}",
            subtitle=f"Sub {xss_payload}",
        )
        self.assertFalse('<script>alert("xss")</script>' in rendered, "an unescaped script tag reached the page")
        self.assertTrue("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in rendered, "the payload was not escaped")

    def test_05_split_by_area_emits_6_pages_and_a_hub_listing_all_120_with_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "split"
            summary = FRP.generate_review_package(
                out_dir, self.catalog, self.bundle, self.matrix, split_by_area=True
            )
            self.assertEqual({a["area"]: a["slug"] for a in summary["areas"]}, AREA_SLUGS)
            area_pages: dict[str, str] = {}
            for a in summary["areas"]:
                self.assertEqual(json.loads((Path(a["dir"]) / "decisions.json").read_text(encoding="utf-8")), [])
                area_pages[a["slug"]] = (Path(a["dir"]) / "index.html").read_text(encoding="utf-8")
            self.assertEqual(sum(len(re.findall(r'<section id="job-', p)) for p in area_pages.values()), 120)

            hub = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertEqual(json.loads((out_dir / "decisions.json").read_text(encoding="utf-8")), [FRP.build_hub_decision(120)])
            self.assertTrue('id="use-flows"' in hub, "the hub decision bookmarks no element")
            self.assertFalse('<section id="job-' in hub, "the hub repeats the flows in full")
            links = re.findall(r'<li id="hub-job-([a-z0-9-]+)"><a href="https://lawh\.hamzalabs\.dev/p/tamma/([a-z0-9-]+)#job-([a-z0-9-]+)">', hub)
            self.assertEqual(len(links), 120)
            by_job = {j["job_id"]: j for j in self.catalog["jobs"]}
            self.assertEqual([lk[0] for lk in links], [j["job_id"] for j in sorted(
                self.catalog["jobs"], key=lambda j: FRP.AREA_ORDER.index(j["area"]))])
            for jid, slug, anchor in links:
                self.assertEqual(jid, anchor)
                self.assertEqual(slug, AREA_SLUGS[by_job[jid]["area"]], jid)
                self.assertTrue(f'<section id="job-{jid}"' in area_pages[slug], f"{jid} is not on its area page")
            for line in re.findall(r'<li id="hub-job-[^"]+">(.*?)</li>', hub):
                plain = visible_text(line)
                self.assertTrue(plain.count(":") >= 1 and len(plain) > 10, "a hub line has no summary")

    def test_06_single_job_approval_and_strict_recomputation_never_trusts_persisted_done(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fixture_bundle_path = tmp_path / "captured-bundle.json"
            fixture_bundle_path.write_text(json.dumps(self.captured_fixture), encoding="utf-8")
            status_file = tmp_path / "review-status.yaml"

            # Persist a forged status file with ALL 120 jobs marked `done` and `epic_exit_ready: true`,
            # then run `--sync-status` against all-open Lawh decisions (0 approvals).
            forged = FRP.init_review_status(self.catalog, self.captured_fixture)
            for row in forged["jobs"].values():
                row["status"] = "done"
                row["lawh_status"] = "answered"
                row["decision"] = "approve"
                row["approved_at"] = "2026-12-21T00:00:00Z"
            forged["approved_count"] = 120
            forged["pending_count"] = 0
            forged["epic_exit_ready"] = True
            status_file.write_text(FRP.dump_review_status_yaml(forged), encoding="utf-8")

            all_open_file = tmp_path / "decisions-all-open.json"
            all_open_file.write_text(
                json.dumps({"items": [{"key": f"job-{j['job_id']}", "status": "open", "answer": None} for j in self.catalog["jobs"]]}),
                encoding="utf-8",
            )
            common = ["--desktop", str(self.desktop), "--trace-bundle", str(fixture_bundle_path), "--status-file", str(status_file)]
            run_tool(*common, "--sync-status", str(all_open_file))
            recomputed = FRP.load_review_status_yaml(status_file)
            self.assertFalse(recomputed["epic_exit_ready"])
            self.assertEqual(recomputed["approved_count"], 0)
            self.assertEqual(recomputed["pending_count"], 120)
            for jid, row in recomputed["jobs"].items():
                self.assertEqual(row["status"], "pending", f"Forged persisted done row for {jid} was not reset!")

            # Approve ONLY 1 job (`triage`, 3 tiers); include a non-deciding answer (`decides: false`),
            # an `open` decision, and a `request-changes` decision.
            dec_one_file = tmp_path / "decisions-one.json"
            dec_one_file.write_text(
                json.dumps(
                    {
                        "items": [
                            _verified_lawh_approval("triage", "approve"),
                            {
                                "key": "job-requirements",
                                "status": "answered",
                                "answer": {"optionId": "approve", "decides": False, "answeredAt": 1797900000000},
                            },
                            {
                                "key": "job-research",
                                "status": "open",
                                "answer": {"optionId": "approve", "decides": True},
                            },
                            _verified_lawh_approval("coding", "request-changes"),
                        ]
                    }
                ),
                encoding="utf-8",
            )
            run_tool(*common, "--sync-status", str(dec_one_file))
            state = FRP.load_review_status_yaml(status_file)
            self.assertEqual(state["jobs"]["triage"]["status"], "done")
            self.assertEqual(state["jobs"]["triage"]["tiers"], ["local", "lite", "full"])
            self.assertIsNotNone(state["jobs"]["triage"]["approved_at"])
            self.assertEqual(state["jobs"]["requirements"]["status"], "pending")
            self.assertEqual(state["jobs"]["research"]["status"], "pending")
            self.assertEqual(state["jobs"]["coding"]["status"], "changes_requested")
            self.assertEqual(state["approved_count"], 1)
            self.assertEqual(state["changes_requested_count"], 1)
            self.assertEqual(state["pending_count"], 118)
            self.assertFalse(state["epic_exit_ready"])

    def test_06b_an_older_trace_bundle_is_refused_by_the_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = copy.deepcopy(self.bundle)
            old["schema_version"] = 2
            path = Path(tmp) / "old.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            for extra in (["--out", str(Path(tmp) / "out")], ["--sync-status", str(path), "--status-file", str(Path(tmp) / "s.yaml")]):
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), "--desktop", str(self.desktop), "--trace-bundle", str(path), *extra],
                    capture_output=True, text=True,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertTrue("schema_version 2" in proc.stderr and "Traceback" not in proc.stderr, "unclear refusal")
                self.assertFalse((Path(tmp) / "out").exists() or (Path(tmp) / "s.yaml").exists())

    def test_07_terminal_validation_rejects_contradictory_or_malformed_events(self) -> None:
        base_entry = copy.deepcopy(self.captured_fixture["entries"]["full:status-answer"])
        tc, rv, tv, errs = FRP.validate_trace_entry(base_entry)
        self.assertTrue(tc and rv and tv, f"Valid entry failed: {errs}")

        contradictory = copy.deepcopy(base_entry)
        contradictory["trace"]["events"][-1]["eventType"] = "RUN.FAILED"
        contradictory["trace"]["events"][-1]["status"] = "failed"
        contradictory["trace"]["events"][-1]["outcome"] = "failed"
        _, _, tv_c, errs_c = FRP.validate_trace_entry(contradictory)
        self.assertFalse(tv_c, "Contradictory summary vs final terminal event must fail validation")
        self.assertTrue(any("contradicts" in e for e in errs_c))

        trailing = copy.deepcopy(base_entry)
        trailing["trace"]["events"].append(
            {
                "definitionId": "status-answer",
                "runId": trailing["trace"]["run_id"],
                "generation": 1,
                "eventType": "STAGE.COMPLETED",
                "status": "running",
                "outcome": "succeeded",
                "terminal": False,
            }
        )
        _, _, tv_t, _ = FRP.validate_trace_entry(trailing)
        self.assertFalse(tv_t, "Trace whose final event is non-terminal must fail validation")

        double_term = copy.deepcopy(base_entry)
        double_term["trace"]["events"].append(copy.deepcopy(double_term["trace"]["events"][-1]))
        _, _, tv_d, _ = FRP.validate_trace_entry(double_term)
        self.assertFalse(tv_d, "Multiple terminal events in the same generation must fail validation")

        paused = copy.deepcopy(base_entry)
        paused["trace"]["terminal_end"] = "paused"
        _, _, tv_p, _ = FRP.validate_trace_entry(paused)
        self.assertFalse(tv_p)

    def test_08_epic_exit_gate_strict_conditions(self) -> None:
        all_120 = [_verified_lawh_approval(j["job_id"]) for j in self.catalog["jobs"]]

        self.assertFalse(FRP.sync_review_status(self.catalog, self.captured_fixture, [all_120[:-1]])["epic_exit_ready"])

        with_chg = copy.deepcopy(all_120)
        with_chg[-1]["answer"]["optionId"] = "request-changes"
        self.assertFalse(FRP.sync_review_status(self.catalog, self.captured_fixture, [with_chg])["epic_exit_ready"])

        bad_role = copy.deepcopy(self.captured_fixture)
        bad_role["entries"]["local:adl.triage"]["trace"]["receipts"][0]["executed_role"] = "triager"
        self.assertFalse(FRP.sync_review_status(self.catalog, bad_role, [all_120])["epic_exit_ready"])

        one_pending = copy.deepcopy(self.captured_fixture)
        one_pending["entries"]["local:adl.triage"]["trace_source"] = FRP.PENDING_TRACE_SOURCE
        one_pending["entries"]["local:adl.triage"]["trace"] = None
        self.assertFalse(FRP.sync_review_status(self.catalog, one_pending, [all_120])["epic_exit_ready"])

        state_ok = FRP.sync_review_status(self.catalog, self.captured_fixture, [all_120])
        self.assertEqual(state_ok["approved_count"], 120)
        self.assertEqual(state_ok["pending_count"], 0)
        self.assertEqual(state_ok["changes_requested_count"], 0)
        self.assertTrue(state_ok["epic_exit_ready"])

    def test_09_review_status_never_claims_more_than_the_evidence(self) -> None:
        """review/status.yaml against the bundle built now.

        A flag may lag behind the evidence (say, a new expected/brain/ file adds a captured trace before the
        status is synced): that claims less, not more, so a flow pull request does not have to resync it.
        A flag that is true without evidence, or a `done` row without it, is a forgery and fails.
        """
        state = FRP.load_review_status_yaml(REVIEW_STATUS_PATH)
        self.assertEqual(state["total_jobs"], 120)
        self.assertEqual(len(state["jobs"]), 120)
        self.assertEqual(set(state["jobs"].keys()), {j["job_id"] for j in self.catalog["jobs"]})

        expected_done = 0
        expected_chg = 0
        # The same evidence rules a sync uses, the checks across entries (a trace used twice) included.
        evidence = FRP.init_review_status(self.catalog, self.bundle)["jobs"]
        for jid, row in state["jobs"].items():
            fresh = evidence[jid]
            tc, rv, tv = fresh["traces_captured"], fresh["executed_roles_valid"], fresh["terminal_ends_valid"]
            self.assertTrue(tc or not row["traces_captured"], f"{jid} claims traces_captured without evidence")
            self.assertTrue(rv or not row["executed_roles_valid"], f"{jid} claims executed_roles_valid without evidence")
            self.assertTrue(tv or not row["terminal_ends_valid"], f"{jid} claims terminal_ends_valid without evidence")
            if row["status"] == "done":
                self.assertTrue(
                    row["lawh_status"] == "answered" and row["decision"] in ("approve", "approve-move-tier") and tc and rv and tv
                    and row["traces_captured"] is True and row["executed_roles_valid"] is True and row["terminal_ends_valid"] is True,
                    f"{jid} is done without a verified approval and valid evidence",
                )
                expected_done += 1
            elif row["status"] == "changes_requested":
                expected_chg += 1

        self.assertEqual(state["approved_count"], expected_done)
        self.assertEqual(state["changes_requested_count"], expected_chg)
        self.assertEqual(state["pending_count"], 120 - expected_done - expected_chg)
        self.assertEqual(state["epic_exit_ready"], expected_done == 120)

    def test_10_missing_receipt_or_terminal_marker_is_never_fabricated(self) -> None:
        job = next(j for j in self.catalog["jobs"] if j["full_id"] == "repo-hygiene")
        brain_doc = {"name": "Repo Hygiene", "description": "test"}
        truncated_expected = {
            "directives": {
                "d1": {
                    "kind": "step",
                    "body": {
                        "stage_id": "hygiene-check",
                        "role": "developer",
                        "exact_calls": [{"type": "provider_turn", "allowed_tools": ["read_file"]}],
                        "brief": "Scan repo",
                    },
                }
            },
            "receipts": {},
            "runs": {
                "v3, pass": ["d1"],  # No `-> r1` receipt and no `finished: ...` terminal marker
            },
        }
        entry = FRP.build_full_entry_from_expected(
            job, brain_doc, truncated_expected, ["desktop", "saas"], "abc1234", self.matrix
        )
        trace = entry["trace"]
        self.assertEqual(len(trace["directives"]), 1)
        self.assertEqual(len(trace["receipts"]), 0)
        self.assertIsNone(trace["terminal_end"])
        self.assertFalse(any(ev.get("terminal") is True for ev in trace["events"]))
        _, roles_ok, term_ok, errs = FRP.validate_trace_entry(
            entry,
            expected_job_id=job["job_id"],
            expected_tier="full",
            expected_definition_id=job["full_id"],
        )
        self.assertFalse(roles_ok, f"Missing receipt must fail role validation: {errs}")
        self.assertFalse(term_ok, f"Missing terminal marker must fail terminal validation: {errs}")

    def test_11_reusing_single_trace_across_entries_is_rejected(self) -> None:
        cloned = copy.deepcopy(self.captured_fixture)
        donor = copy.deepcopy(cloned["entries"]["local:adl.triage"]["trace"])
        for entry in cloned["entries"].values():
            entry["trace_source"] = "captured_local_runner"
            entry["trace"] = copy.deepcopy(donor)
        all_120 = [_verified_lawh_approval(j["job_id"]) for j in self.catalog["jobs"]]
        state = FRP.sync_review_status(self.catalog, cloned, [all_120])
        self.assertFalse(state["epic_exit_ready"])
        self.assertEqual(state["approved_count"], 0)
        for jid, row in state["jobs"].items():
            self.assertFalse(row["traces_captured"], f"Reused trace must fail traces_captured for {jid}")
            self.assertEqual(row["status"], "blocked_invalid_evidence", jid)

    def test_13_every_page_is_plain_outside_details(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            split = Path(tmp) / "split"
            FRP.generate_review_package(split, self.catalog, self.bundle, self.matrix, split_by_area=True)
            single = Path(tmp) / "single"
            FRP.generate_review_package(single, self.catalog, self.bundle, self.matrix)
            pages = sorted(split.rglob("index.html")) + [single / "index.html"]
            self.assertEqual(len(pages), 8)
            for path in pages:
                page = path.read_text(encoding="utf-8")
                where = path.parent.name
                # Name the problems, never the page: the flows are private.
                self.assertEqual(sorted(set(visible_problems(page))), [], where)
                decs = json.loads((path.parent / "decisions.json").read_text(encoding="utf-8"))
                for dec in decs:
                    self.assertTrue(f'id="{dec["section"]}"' in page, f"{where}: {dec['key']} bookmarks no element")
                ids = re.findall(r'\bid="([^"]+)"', page)
                self.assertEqual(len(ids), len(set(ids)), f"{where}: an element id is used twice")
            debug = (split / "areas" / "debug-performance-and-databases" / "index.html").read_text(encoding="utf-8")
            self.assertEqual(len(re.findall(r'<details class="tech"><summary>Details</summary>', debug)), 14)

    def test_14_each_flow_names_its_approvals_and_what_it_never_does_alone(self) -> None:
        page = FRP.render_html(self.catalog["jobs"], self.bundle, self.matrix, title="T", subtitle="S")
        sections = dict(re.findall(r'<section id="job-([a-z0-9-]+)".*?>(.*?)</section>', page, re.S))
        self.assertEqual(len(sections), 120)
        for job in self.catalog["jobs"]:
            text = visible_text(sections[job["job_id"]])
            entries = FRP._tier_entries_for_job(job, self.bundle)
            gates = sum(len(t.get("human_gates") or []) for t in entries)
            asks = re.findall(r"Before step \d+ of \d+", text)
            if gates:
                self.assertGreaterEqual(len(asks), 1, f"{job['job_id']}: no approval question shown")
                self.assertFalse("Nothing is held back" in text, job["job_id"])
            else:
                self.assertEqual(asks, [], job["job_id"])
            # Every gate's question, in step order within its tier.
            for entry in entries:
                order = {st["stage_id"]: i for i, st in enumerate(entry["stages"])}
                n = len(entry["stages"])
                pos = 0
                for gate in sorted(entry.get("human_gates") or [], key=lambda g: order.get(g["stage_id"], n)):
                    question = FRP.plain_question(gate, self.matrix)
                    found = text.find("it asks: " + question, pos)
                    self.assertGreaterEqual(found, 0, f"{job['job_id']} {entry['tier']}: the {gate['stage_id']} question is "
                                            "missing or out of step order")
                    pos = found
        leak = visible_text(sections["secret-leak-response"])
        self.assertTrue(re.search(r"Before step (\d+) of \1, the last step \(.*?\), it asks: .*?rewriting git history", leak),
                        "secret-leak-response does not say it asks before rewriting history, as the last step")
        self.assertTrue("no scanner was run" in visible_text(sections["security-scan"]))

    def test_12_event_run_id_and_empty_stages_are_rejected(self) -> None:
        bad_run_id = copy.deepcopy(self.captured_fixture["entries"]["local:adl.triage"])
        bad_run_id["trace"]["events"][-1]["runId"] = "other-shared-run-id"
        tc, rv, tv, _ = FRP.validate_trace_entry(
            bad_run_id,
            expected_job_id="triage",
            expected_tier="local",
            expected_definition_id="adl.triage",
        )
        self.assertFalse(tc)
        self.assertFalse(rv)
        self.assertFalse(tv)

        empty_stages = copy.deepcopy(self.captured_fixture["entries"]["local:adl.triage"])
        empty_stages["stages"] = []
        tc2, rv2, tv2, _ = FRP.validate_trace_entry(
            empty_stages,
            expected_job_id="triage",
            expected_tier="local",
            expected_definition_id="adl.triage",
        )
        self.assertFalse(tc2)
        self.assertFalse(rv2)
        self.assertFalse(tv2)


if __name__ == "__main__":
    unittest.main()

"""Tests of tools/flow_review.py, the owner review of the flow catalog in Lawh.

Most tests need a clone of Tam-ma/tamma-desktop for the catalog, the action matrix and the Local
definitions: set TAMMA_DESKTOP_DIR to it. Without it they skip, except in CI (CI is set), where a missing
clone fails them; a CI job that does not check Desktop out sets SKIP_DESKTOP_TESTS to the reason instead.
The trace bundle is built from the catalog and this repository's HEAD, never read from a committed file.

A failing assertion names ids, never prints a definition or a page: CI logs are public.

Verifies:
  1. Zero synthetic receipts/traces: every tier entry carries a real run (none exist yet), a dry run labelled as
     one (`dry_run_elsa_runner` from the expected/brain/ recordings, `dry_run_lite_runner` from
     --lite-dry-runs), or `trace_source: "pending_real_run"` with `trace: None`. A dry run is never a real run.
  2. The Local 17-flow Rust parser matches the catalog 1-to-1.
  3. Strictly 120 Lawh HTML sections and strictly 120 decisions (1 per job), self-contained dark/light HTML,
     zero external CDNs, zero secrets or personal machine paths.
  4. Full HTML escaping (no raw `<script>` or attribute-breakout XSS).
  5. Area-split Lawh bundles: 6 pages summing to strictly 120 unique decisions (each <= 50), with the
     slugs Lawh already has.
  6. Complete terminal validation.
"""
from __future__ import annotations

import contextlib
import copy
import functools
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from xml.etree import ElementTree
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "tools" / "flow_review.py"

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
    sys.path.insert(0, str(SCRIPT_PATH.parent))  # it imports layout, beside it in tools/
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
        [dec] = FRP.build_decisions_for_jobs(jobs, bundle)
        self.assertEqual((dec["key"], dec["section"]), ("job-triage", "job-triage"))
        self.assertEqual(dec["question"], "triage: approve this flow across its tiers?")
        self.assertEqual([o["id"] for o in dec["options"]], ["approve", "approve-move-tier", "request-changes"])
        self.assertEqual({a: f"flow-catalog-review-{m['slug']}" for a, m in FRP.AREA_META.items()}, AREA_SLUGS)
        self.assertEqual(tuple(FRP.AREA_META), FRP.AREA_ORDER)

    def test_pages_are_published_as_drafts_that_ask_nothing_unless_in_review(self) -> None:
        def publish(tmp: str, *flags: str) -> list[tuple]:
            sent = []

            def client(cmd, **_):
                asked = json.loads(Path(cmd[cmd.index("--decisions") + 1]).read_text(encoding="utf-8"))
                sent.append((cmd[cmd.index("--slug") + 1], cmd[cmd.index("--status") + 1], asked))
                return subprocess.CompletedProcess(cmd, 0, "{}", "")
            out = Path(tmp) / "out"
            out.mkdir(exist_ok=True)
            (out / "index.html").write_text("x", encoding="utf-8")
            (out / "decisions.json").write_text('[{"key": "job-x"}]', encoding="utf-8")
            (Path(tmp) / "bundle.json").write_text('{"catalog_counts": {}}', encoding="utf-8")
            area = {"dir": str(out), "slug": "a", "title": "A", "decisions_count": 1}
            with mock.patch.multiple(FRP, load_catalog=mock.DEFAULT, load_action_matrix=mock.DEFAULT,
                                     check_trace_bundle=mock.DEFAULT, DESKTOP_FILES=(),
                                     generate_review_package=lambda *a, **k: {"areas": [area]}), \
                    mock.patch.object(FRP.subprocess, "run", client), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(FRP.main(["--desktop", tmp, "--trace-bundle", str(Path(tmp) / "bundle.json"),
                                           "--out", str(out), *flags]), 0)
            return sent
        with tempfile.TemporaryDirectory() as tmp:
            page, area, asked = "flow-catalog-review", "a", [{"key": "job-x"}]
            self.assertEqual(publish(tmp, "--publish"), [(page, "draft", [])])
            self.assertEqual(publish(tmp, "--publish", "--in-review"), [(page, "in_review", asked)])
            self.assertEqual(publish(tmp, "--publish-by-area"), [(area, "draft", []), (page, "draft", [])])
            self.assertEqual(publish(tmp, "--publish-by-area", "--in-review"),
                             [(area, "in_review", asked), (page, "draft", [])])
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                publish(tmp, "--publish", "--publish-by-area")  # the hub would withdraw the questions just asked
            with self.assertRaises(SystemExit):
                publish(tmp, "--publish-by-area", "--in-review", "--slug", area)  # so would a hub under an area's address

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
                            'aliases = ["release.publish", "effect:git.release.create", "tool:release_publish"]\n', encoding="utf-8")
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
            self.assertEqual(FRP.validate_trace_entry(entry)[:3], (False, False, False))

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
        [dec] = FRP.build_decisions_for_jobs([self.JOB], bundle)
        self.assertEqual(dec["key"], "job-y")
        self.assertFalse(re.search(r"(?i)captured", json.dumps(dec)), "the decision claims captured traces")
        self.assertTrue("Dry runs: 2/2" in dec["context"])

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


def _shown(svg: str) -> str:
    """What the diagram shows, not the hover titles."""
    return " ".join((t.find("title").tail or "").strip() for t in ElementTree.fromstring(svg).iter("text"))


class Paths(unittest.TestCase):
    """A page shows where each stage goes: every answer, choice and loop, not only the list of stages."""

    LOOPS = {"rounds": {"max": 2}}
    CHECK = {"stage_id": "check", "kind": "work", "result": ["yes", "no"], "routes": {
        "yes": "next", "no": {"goto": "draft", "loop": "rounds", "else": {"ask": {"choices": {
            "retry": {"goto": "draft"}, "stop": {"end": "declined"}}}}},
        "failed": {"ask": {"answers": "orchestrator", "choices": {"abort": "escalate"}}}}}

    def test_every_answer_of_a_step_says_where_it_goes(self) -> None:
        self.assertEqual(FRP.stage_paths(self.CHECK, "store", self.LOOPS), [
            "yes: next (store)",
            "no: back to draft, at most 2 times (rounds); then asks the person [retry: draft · stop: ends declined]",
            "failed: asks, the Orchestrator may answer [abort: escalates]",
        ])

    def test_a_step_without_routes_goes_on_and_a_gate_names_its_choices(self) -> None:
        self.assertEqual(FRP.stage_paths({"kind": "work"}, "store", {}), ["done: next (store)"])
        self.assertEqual(FRP.stage_paths({"kind": "work", "routes": {"failed": "halt"}}, None, {}),
                         ["done: the run completes", "failed: halts"])
        gate = {"kind": "gate", "choices": {"approve": "Accept it", "reject": "Send back"},
                "routes": {"approve": "next", "reject": {"goto": "draft"}}}
        self.assertEqual(FRP.stage_paths(gate, "store", {}), ["Accept it: next (store)", "Send back: draft"])

    def test_a_lite_stage_says_where_pass_fail_and_revise_go(self) -> None:
        stage = {"kind": "review", "on_pass": {"goto": "push"}, "on_fail": "retry", "on_revise": {"goto": "implement"},
                 "on_exhausted": "escalate", "max_retries": 1}
        # The engine leaves a retry only for a goto, or a refused delivery: the count alone stops nothing.
        self.assertEqual(FRP.stage_paths(stage, "push", {}), [
            "pass: push", "fail: retries until it passes", "revise: implement"])
        self.assertEqual(FRP.stage_paths({**stage, "on_exhausted": {"goto": "ask"}}, "push", {})[1:], [
            "fail: retries (at most 1 times)", "revise: implement", "retries used up: ask"])
        deliver = {"kind": "deliver", "on_pass": "complete", "on_fail": "escalate", "on_denied": {"goto": "merge_local"}}
        self.assertEqual(FRP.stage_paths(deliver, None, {}), [
            "pass: the run completes", "fail: pauses for the person", "denied: merge_local"])

    def test_next_skips_undo_stages_and_an_undo_stage_ends_escalated(self) -> None:
        stages = [{"stage_id": "open"}, {"stage_id": "undo", "only_on_fail": True}, {"stage_id": "undo_more", "only_on_fail": True},
                  {"stage_id": "report"}]
        self.assertEqual([FRP.next_stage(stages, i) for i in range(4)],
                         [("report", None), ("undo_more", None), (None, "ends escalated"), (None, None)])
        self.assertEqual(FRP.stage_paths({"only_on_fail": True}, None, {}, "ends escalated"), ["done: ends escalated"])
        self.assertEqual(FRP.stage_paths({"only_on_fail": True, "routes": {"failed": "halt"}}, "undo_more", {}),
                         ["done: next (undo_more)", "failed: ends escalated"])

    def test_no_way_on_is_left_out(self) -> None:
        # A reserved route does not take away the way on; a reported result does.
        self.assertEqual(FRP.stage_paths({"routes": {"blocked": "halt"}}, "b", {}), ["done: next (b)", "blocked: halts"])
        self.assertEqual(FRP.stage_paths({"result": ["yes"], "routes": {"yes": "next"}}, "b", {}), ["yes: next (b)"])
        self.assertEqual(FRP.stage_paths({"on_revise_stage": "draft", "max_revise_rounds": 2}, "b", {}),
                         ["done: next (b)", "revise: back to draft, at most 2 times; then the step fails"])
        self.assertEqual(FRP.stage_paths({"kind": "gate"}, "b", {}), ["approve: next (b)", "decline: ends declined"])
        self.assertEqual(FRP.stage_paths({"routes": {"pass": {"goto": "a", "loop": "r"}, "failed": {"ask": {}}}}, "b", {"r": {"max": 2}}), [
            "pass: back to a, at most 2 times (r); then the step's failed path, or escalates",
            "failed: asks the person [retry \u00b7 abort]"])
        retry = {"ask": {"choices": {"retry": {"goto": "a", "reset": ["r"]}}}}
        self.assertEqual(FRP.stage_paths({"routes": {"failed": retry}}, "b", {})[1],
                         "failed: asks the person [retry: a (starts the count of r again)]")

    def test_the_page_shows_the_paths_escaped(self) -> None:
        doc = _catalog_brain_doc()
        spec = doc["customProperties"]["tamma:catalogSpec"]
        spec["stages"][0]["routes"] = {"<no>": {"goto": "store_y"}}
        job = {"job_id": "y", "title": "Y", "area": "code_and_test", "implemented_tiers": ["full"],
               "full_id": "flow-y", "pool": "Both", "reach": ["O"]}
        entry = FRP.build_full_entry_from_catalog_spec(job, doc, ["desktop"], "abc1234", {})
        html = FRP._render_tier_column(entry, {})
        self.assertIn("Where it goes", html)
        self.assertIn("&lt;no&gt;: store_y", html)
        self.assertNotIn("<no>", html)

    def test_the_diagram_has_every_step_and_an_arrow_for_each_path(self) -> None:
        stages = [{"stage_id": "draft", "kind": "work", "role": "architect"},
                  self.CHECK,
                  {"stage_id": "accept", "kind": "gate", "choices": {"approve": "Accept", "reject": "Send back"},
                   "routes": {"approve": "next", "reject": {"goto": "draft"}}},
                  {"stage_id": "<store>", "kind": "work"}]
        svg = FRP.flow_svg(stages, self.LOOPS)
        ElementTree.fromstring(svg)  # well formed
        for n, sid in enumerate(("draft", "check", "accept", "&lt;store&gt;"), 1):
            self.assertIn(f">{n}. {sid}</text>", svg)
        # Down the middle: draft, check, accept and the last to the end. Back: check and the gate to draft.
        self.assertEqual(svg.count('marker-end="url(#arrow)"'), 6)
        self.assertIn("no (max 2) · no after 2, retry → draft", svg)
        self.assertIn("Send back → draft", svg)
        self.assertIn("failed: asks you, the Orchestrator may", svg)
        self.assertNotIn("<store>", svg)

    def test_a_jump_inside_an_ask_or_after_a_limit_is_drawn_and_named(self) -> None:
        stages = [{"stage_id": "work", "result": ["ok"], "routes": {
                      "ok": "next",
                      "failed": {"ask": {"choices": {"retry": {"goto": "work"}, "undo": {"goto": "restore"},
                                                     "skip": {"goto": "report"}}}}}},
                  {"stage_id": "check"},
                  {"stage_id": "restore"},
                  {"stage_id": "report"}]
        svg = FRP.flow_svg(stages, {})
        texts = _shown(svg)
        # Named in the box, with where each choice goes; a retry of the step itself has no target.
        self.assertIn("failed: asks you (retry · undo→restore ·", texts)
        self.assertIn("skip→report)", texts)
        # The jump to a step of the work is an arrow too; the jumps to the report are only named.
        self.assertIn("failed, undo → restore", svg)
        self.assertNotIn("skip → report", svg)
        limit = [{"stage_id": "a"}, {"stage_id": "b", "result": ["no"], "routes": {"no": {
            "goto": "a", "loop": "r", "else": {"ask": {"choices": {"drop": {"goto": "d"}}}}}}},
            {"stage_id": "c"}, {"stage_id": "d"}]
        svg = FRP.flow_svg(limit, {"r": {"max": 2}})
        texts = _shown(svg)
        self.assertIn("no after 2: asks you (drop→d)", texts)
        self.assertIn("no after 2, drop → d", svg)

    def test_the_diagram_marks_undo_steps_and_steps_no_arrow_enters(self) -> None:
        stages = [{"stage_id": "a", "routes": {"pass": "next", "denied": {"ask": {"choices": {"stop": {"goto": "report_not"}}}}}},
                  {"stage_id": "undo", "only_on_fail": True}, {"stage_id": "b", "routes": {"pass": "halt"}},
                  {"stage_id": "report_not"}]
        svg = FRP.flow_svg(stages, {})
        self.assertIn("undo step: only after a failure", svg)
        self.assertIn("reached from the asks that name it", svg)

    def test_a_flow_without_jumps_still_holds_its_box(self) -> None:
        svg = FRP.flow_svg([{"stage_id": "a"}, {"stage_id": "b"}], {})
        root = ElementTree.fromstring(svg)
        box = root.find("rect")
        self.assertGreaterEqual(float(root.get("width")), float(box.get("x")) + float(box.get("width")))

    def test_no_label_loses_its_target_and_the_page_draws_the_diagram_across_it(self) -> None:
        answers = {f"a_rather_long_answer_{n}": {"goto": "the_target_stage"} for n in range(6)}
        stages = [{"stage_id": "x", "result": list(answers), "routes": answers}, {"stage_id": "y"}, {"stage_id": "the_target_stage"}]
        self.assertRegex(FRP.flow_svg(stages, {}), r">[^<]*… → the_target_stage</text>")
        job = {"job_id": "y", "title": "Y", "area": "code_and_test", "implemented_tiers": ["full"],
               "full_id": "flow-y", "pool": "Both", "reach": ["O"]}
        entry = FRP.build_full_entry_from_catalog_spec(job, _catalog_brain_doc(), ["desktop"], "abc1234", {})
        self.assertNotIn("<svg", FRP._render_tier_column(entry, {}))
        self.assertIn("<svg", FRP._render_diagrams([entry]))

    def test_the_diagram_takes_the_same_way_on_as_the_table(self) -> None:
        stages = [{"stage_id": "open"}, {"stage_id": "undo", "only_on_fail": True}, {"stage_id": "report"}]
        svg = FRP.flow_svg(stages, {})
        ElementTree.fromstring(svg)
        # open jumps over the undo stage; the undo stage ends escalated, with no arrow to the next one.
        self.assertIn("done → report", svg)
        self.assertIn("done: ends escalated", svg)
        self.assertEqual(svg.count('marker-end="url(#arrow)"'), 2)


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


    def test_02_local_parser_matches_all_17_catalog_local_flows(self) -> None:
        local_defs = FRP.load_all_local_definitions(self.desktop)
        expected_local = {j["local_id"] for j in self.catalog["jobs"] if "local" in j["implemented_tiers"]}
        self.assertEqual(len(expected_local), 17)
        self.assertEqual(set(local_defs.keys()), expected_local)
        for d in local_defs.values():
            self.assertTrue(d["source"].startswith("crates/tamma-workflows/src/"), d["definition_id"])

    def test_03_generator_emits_strictly_120_sections_and_120_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "review"
            proc = run_tool("--desktop", str(self.desktop), "--out", str(out_dir))
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["sections_count"], 120)
            self.assertEqual(summary["decisions_count"], 120)

            html_text = (out_dir / "index.html").read_text(encoding="utf-8")
            decisions_text = (out_dir / "decisions.json").read_text(encoding="utf-8")
            decisions = json.loads(decisions_text)

            section_ids = re.findall(r'<section id="(job-[a-z0-9-]+)"', html_text)
            expected_ids = [f"job-{j['job_id']}" for j in self.catalog["jobs"]]
            self.assertEqual(section_ids, expected_ids)

            self.assertEqual(len(decisions), 120)
            self.assertLess(len(decisions_text.encode("utf-8")), 500_000)
            for dec, job in zip(decisions, self.catalog["jobs"]):
                jid = job["job_id"]
                self.assertEqual(dec["key"], f"job-{jid}")
                self.assertEqual(dec["section"], f"job-{jid}")
                self.assertRegex(dec["key"], LAWH_NAME_RE)
                self.assertEqual(dec["question"], f"{jid}: approve this flow across its tiers?")
                self.assertEqual([o["id"] for o in dec["options"]], ["approve", "approve-move-tier", "request-changes"])

            # assertIn would print the whole page on failure: check membership by hand.
            for needle in ('class="tier-grid cols-3"', 'class="tier-grid cols-2"', 'class="tier-grid cols-1"',
                           "data-lawh-mode", "lawh:theme"):
                self.assertTrue(needle in html_text, f"page lacks {needle}")
            for pattern in (r'<script[^>]+src="https?://', r'<link[^>]+href="https?://', r"@import url\("):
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

    def test_05_split_by_area_emits_6_pages_summing_to_120_decisions_under_lawh_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "split"
            summary = FRP.generate_review_package(
                out_dir, self.catalog, self.bundle, self.matrix, split_by_area=True
            )
            self.assertEqual({a["area"]: a["slug"] for a in summary["areas"]}, AREA_SLUGS)
            seen_keys: list[str] = []
            for a in summary["areas"]:
                self.assertLessEqual(a["decisions_count"], 50)
                decs = json.loads((Path(a["dir"]) / "decisions.json").read_text(encoding="utf-8"))
                self.assertEqual(len(decs), a["decisions_count"])
                seen_keys.extend(d["key"] for d in decs)
            self.assertEqual(len(seen_keys), 120)
            self.assertEqual(set(seen_keys), {f"job-{j['job_id']}" for j in self.catalog["jobs"]})
            hub = (out_dir / "index.html").read_text(encoding="utf-8")
            for slug in AREA_SLUGS.values():
                self.assertTrue(f'href="https://lawh.hamzalabs.dev/p/tamma/{slug}"' in hub, f"hub lacks a link to {slug}")

    def test_06b_an_older_trace_bundle_is_refused_by_the_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old = copy.deepcopy(self.bundle)
            old["schema_version"] = 2
            path = Path(tmp) / "old.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            for extra in (["--out", str(Path(tmp) / "out")],):
                proc = subprocess.run(
                    [sys.executable, str(SCRIPT_PATH), "--desktop", str(self.desktop), "--trace-bundle", str(path), *extra],
                    capture_output=True, text=True,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertTrue("schema_version 2" in proc.stderr and "Traceback" not in proc.stderr, "unclear refusal")
                self.assertFalse((Path(tmp) / "out").exists())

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

#!/usr/bin/env python3
"""One report of the jobs of a CI check, and all new Brain results together.

  ci_report.py --jobs JSON --parts DIR --others RESULT... --out DIR

DIR/check-part-<n> is from job n of `check.py --jobs` (one a tier): report.json is what it printed with --json, actual/brain its new results;
the others are the results of the jobs that are not product checks. Writes OUT/check-report.json and
OUT/brain-results/. The report lists those files under `results`. Exit 0 also when checks failed: the report says so.
"""
import argparse
import json
import shutil
from pathlib import Path


def combine(jobs: list[dict], parts: Path, others: list[str], out: Path) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for job in jobs:
        part = parts / f"check-part-{job['n']}"
        f = part / "report.json"
        try:
            r = json.loads(f.read_bytes())
        except (OSError, ValueError):  # it stopped before it could say anything
            r = {"ok": False, "only_results_differ": False}
        # The main it really checked: a PR checks Brain at the tamma main the last run of main saw.
        main = next((c["commit"] for c in r.get("product_checks") or [] if c.get("product") == "main"), job.get("main"))
        rows.append({**job, "main": main, "ok": r["ok"], "only_results_differ": r["only_results_differ"]})
        new = part / "actual/brain"
        if new.is_dir():
            shutil.copytree(new, out / "brain-results", dirs_exist_ok=True)
    fine = all(o in ("success", "skipped") for o in others)  # a job the change did not need is skipped
    ok = fine and all(r["ok"] for r in rows)
    report = {"schema": "tamma.flow-check-report.v1", "ok": ok,
              "only_results_differ": fine and not ok and all(r["ok"] or r["only_results_differ"] for r in rows), "jobs": rows,
              "results": sorted(f.relative_to(out / "brain-results").as_posix() for f in (out / "brain-results").rglob("*.json"))}
    (out / "check-report.json").write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", required=True, type=json.loads)
    ap.add_argument("--parts", required=True, type=Path)
    ap.add_argument("--others", required=True, nargs="+")
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    print(json.dumps(combine(a.jobs, a.parts, a.others, a.out), indent=2))

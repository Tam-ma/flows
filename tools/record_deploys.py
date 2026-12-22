#!/usr/bin/env python3
"""Record a deploy report as GitHub deployments, one per target and channel (environment `<target>-<channel>`).

Run artifacts expire; deployments do not. Needs GH_TOKEN with deployments: write.

  record_deploys.py REPORT
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import clean_env  # noqa: E402


def deployments(report: dict, run_url: str) -> list[tuple[dict, dict]]:
    """(deployment, status) request bodies. A skipped channel was not deployed to, so it gets none."""
    out = []
    for t in report["targets"]:
        if t["status"] == "skipped":
            continue
        out.append((
            {"ref": report["commit"], "environment": f"{t['target']}-{t['channel']}", "auto_merge": False,
             "required_contexts": [], "production_environment": t["channel"] == "production",
             "description": f"flows: {t['status']}",
             "payload": {"schema": "tamma.flow-deployment.v1", "run_id": report["run_id"],
                         "run_attempt": report["run_attempt"], **t}},
            {"state": "failure" if t["status"] == "failed" else "success", "log_url": run_url,
             "auto_inactive": False, "description": (t["reason"] or t["status"])[:140]},
        ))
    return out


def post(path: str, body: dict) -> dict:
    r = subprocess.run(["gh", "api", "-X", "POST", path, "--input", "-"], input=json.dumps(body).encode(),
                       env=clean_env(), capture_output=True, check=False)
    if r.returncode:
        raise SystemExit(f"{path}: {r.stderr.decode(errors='replace').strip()}")
    return json.loads(r.stdout)


def main() -> None:
    report = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    repo = os.environ["GITHUB_REPOSITORY"]
    run_url = f"{os.environ['GITHUB_SERVER_URL']}/{repo}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    for body, status in deployments(report, run_url):
        made = post(f"repos/{repo}/deployments", body)
        post(f"repos/{repo}/deployments/{made['id']}/statuses", status)
        print(f"{body['environment']}: {status['state']}")


if __name__ == "__main__":
    main()

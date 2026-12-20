#!/usr/bin/env python3
"""Give each target that has a `public` name in flows.json its read-only public address. Runs in deploy.yml.

An R2 custom domain serves objects by exact name: no listing and no writing. It covers that one bucket.
Safe to repeat: an address that is there already is left as it is.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy import Failed, R2Store, r2_env  # noqa: E402
from layout import load_layout  # noqa: E402

API = "https://api.cloudflare.com/client/v4"


def call(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None, headers={
        "Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, ValueError) as e:
        raise Failed(f"Cloudflare did not answer ({type(e).__name__})") from None


def explain(code: int, answer: dict) -> str:
    return f"HTTP {code} " + "; ".join(f"{e.get('code')} {e.get('message')}" for e in answer.get("errors") or [])


def ensure(account: str, bucket: str, domain: str, call=call) -> str:
    """Returns the address's state. Raises when it is not there and cannot be made."""
    base = f"/accounts/{account}/r2/buckets/{bucket}/domains/custom"
    code, got = call("GET", f"{base}/{domain}")
    if code == 404:
        zone = domain.split(".", 1)[1]
        code, zones = call("GET", f"/zones?name={zone}&account.id={account}")
        if code != 200 or not zones.get("result"):
            raise Failed(f"cannot find the zone {zone}: {explain(code, zones)}")
        code, made = call("POST", base, {"domain": domain, "zoneId": zones["result"][0]["id"], "enabled": True, "minTLS": "1.2"})
        if code != 200:
            raise Failed(f"cannot add {domain}: {explain(code, made)}")
        return "added"
    if code != 200:
        raise Failed(f"cannot read {domain}: {explain(code, got)}")
    d = got["result"]
    if not d.get("enabled"):
        raise Failed(f"{domain} is switched off in Cloudflare; someone did that, so it stays off")
    status = d.get("status") or {}
    return f"ownership {status.get('ownership')}, certificate {status.get('ssl')}"


def main() -> int:
    ok = True
    for target, t in load_layout()["targets"].items():
        if not t.get("public"):
            continue
        try:
            account, env = r2_env()
            R2Store(t["bucket"], account, env).ensure()
            print(f"{target}: {t['public']}: {ensure(account, t['bucket'], t['public'])}")
        except Failed as e:
            ok = False
            print(f"{target}: {t['public']}: FAILED: {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

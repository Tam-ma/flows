#!/usr/bin/env python3
"""Give each target that has a `public` name in flows.json its read-only public address. Runs in deploy.yml.

An R2 custom domain serves objects by exact name: no listing and no writing. It covers that one bucket.
Safe to repeat: an address that is there already is left as it is.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy import Failed, R2Store, r2_env  # noqa: E402
from layout import load_layout  # noqa: E402

API = "https://api.cloudflare.com/client/v4"
WAITS = [5, 10] + [15] * 19  # seconds between looks: 5 minutes in all, for a new certificate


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


def explain(code: int, answer: dict, account: str) -> str:
    text = f"HTTP {code} " + "; ".join(f"{e.get('code')} {e.get('message')}" for e in answer.get("errors") or [])
    return text.replace(account, "<account>")


def ensure(account: str, bucket: str, domain: str, call=call, sleep=time.sleep) -> str:
    """Returns once the address is active. Raises when it is not there and cannot be made, or stays inactive."""
    base = f"/accounts/{account}/r2/buckets/{bucket}/domains/custom"
    added = False
    for wait in WAITS:
        code, got = call("GET", base)
        if code != 200:
            raise Failed(f"cannot list the addresses of {bucket}: {explain(code, got, account)}")
        d = next((d for d in got["result"]["domains"] if d["domain"] == domain), None)
        if d:
            if not d.get("enabled"):
                raise Failed(f"{domain} is switched off in Cloudflare; someone did that, so it stays off")
            state = {k: (d.get("status") or {}).get(k) for k in ("ownership", "ssl")}
            if set(state.values()) == {"active"}:
                return "added and active" if added else "active"
            if set(state.values()) & {"blocked", "error", "deactivated"}:
                raise Failed(f"{domain} does not work: ownership {state['ownership']}, certificate {state['ssl']}")
        elif not added:
            zone = domain.split(".", 1)[1]
            code, zones = call("GET", f"/zones?name={zone}&account.id={account}")
            if code != 200 or not zones.get("result"):
                raise Failed(f"cannot find the zone {zone}: {explain(code, zones, account)}")
            code, made = call("POST", base, {"domain": domain, "zoneId": zones["result"][0]["id"], "enabled": True, "minTLS": "1.2"})
            if code != 200:
                raise Failed(f"cannot add {domain}: {explain(code, made, account)}")
            added = True
        sleep(wait)
    raise Failed(f"{domain} is still not active after {sum(WAITS) // 60} minutes; run the deploy again later")


def served(domain: str, store, fetch=None) -> str:
    """Compare the production index at the public address with the store's."""
    there = store.get("production/index.json")
    if not there:
        return "no index to serve yet"
    req = urllib.request.Request(f"https://{domain}/production/index.json", headers={"User-Agent": "tamma-flows-deploy"})
    try:
        with (fetch or urllib.request.urlopen)(req, timeout=60) as r:
            data = r.read()
    except (urllib.error.URLError, OSError) as e:
        raise Failed(f"https://{domain} does not answer ({getattr(e, 'code', type(e).__name__)})") from None
    if data != there[0]:
        raise Failed(f"https://{domain} serves another index than the store holds")
    return "serves the store's index"


def main() -> int:
    ok = True
    for target, t in load_layout()["targets"].items():
        if not t.get("public"):
            continue
        try:
            account, env = r2_env()
            store = R2Store(t["bucket"], account, env)
            store.ensure()
            print(f"{target}: {t['public']}: {ensure(account, t['bucket'], t['public'])}, {served(t['public'], store)}")
        except Failed as e:
            ok = False
            print(f"{target}: {t['public']}: FAILED: {e}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

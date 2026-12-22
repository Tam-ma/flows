#!/usr/bin/env python3
"""Wait until the live Lite gateway reads the index a deploy report names. Runs after a deploy.

  lite_live.py REPORT

Lite reads its store again about once a minute. What it answers is checked with the keys built into it, so this
also proves that the gateway trusts the key we signed with.
"""
from __future__ import annotations

import http.client
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout import ID, VERSION  # noqa: E402

URL = "https://brain.tamma.dev/v1/lite/flows"


def wait(report: dict, fetch=None, clock=time.monotonic, sleep=time.sleep, limit: int = 180) -> tuple[bool, str]:
    want = next(r for r in report["targets"] if (r["target"], r["channel"]) == ("lite", "production"))
    if want["status"] not in ("deployed", "unchanged"):
        return True, f"nothing to wait for, the deploy {want['status']}"  # a failure is the deploy step's to report
    end = clock() + limit
    while True:
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "tamma-flows-deploy"})
            with (fetch or urllib.request.urlopen)(req, timeout=20) as r:
                live = json.loads(r.read())
            seq, packs = live["seq"], [f"{i}@{v}" for i, v in live["packs"].items()]
            if live["channel"] != "production" or type(seq) is not int or not packs \
                    or not all(re.fullmatch(f"{ID}@{VERSION}", p) for p in packs):
                raise ValueError
            if seq >= want["seq"]:
                return True, f"live at number {seq}, new runs start on {', '.join(packs)}"
            seen = f"it is at number {seq}"
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError) as e:
            seen = f"no usable answer ({getattr(e, 'code', type(e).__name__)})"
        if clock() >= end:
            return False, f"not at number {want['seq']} after {limit} s: {seen}"
        sleep(10)


if __name__ == "__main__":
    ok, what = wait(json.loads(Path(sys.argv[1]).read_text("utf-8")))
    print(f"lite gateway: {what}")
    sys.exit(not ok)

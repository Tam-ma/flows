#!/usr/bin/env python3
"""Deploy the flows on main to their R2 stores. Runs only in .github/workflows/deploy.yml.

  deploy.py --report FILE             deploy every target in flows.json
  deploy.py --report FILE --folder D  the same into local folders D/<bucket>, with no Cloudflare access

Each target goes to its staging channel, is read back and checked, then to
production. Definitions are written first and never overwritten; the signed
index goes last. Each index entry says whether a person may start the flow (enabled.json, tools/enabled.py).
docs/STORE.md is the contract. Output never holds a flow's content, only ids, versions and hashes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features  # noqa: E402
import enabled  # noqa: E402
from layout import FLOW_PATH, ROOT, Tree, commit_tree, git, load_layout, meets, requires, semver, sha256  # noqa: E402

CHANNELS = ("staging", "production")
MAX_INDEX, MAX_VERSION = 1 << 20, 4 << 20  # docs/STORE.md; readers cap what they read
SIGN = str(Path(__file__).resolve().parent / "sign.mjs")


class Failed(Exception):
    pass


# --- stores -----------------------------------------------------------------

class FolderStore:
    """A store in a local folder: for tests, and for products building a reader."""

    def __init__(self, root: Path):
        self.root = root

    def get(self, key: str):
        """(bytes, tag), or None when there is no such object."""
        f = self.root / key
        if not f.is_file():
            return None
        data = f.read_bytes()
        return data, sha256(data)

    def create(self, key: str, data: bytes) -> bool:
        """False when the object exists already."""
        f = self.root / key
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            with f.open("xb") as out:
                out.write(data)
            return True
        except FileExistsError:
            return False

    def replace(self, key: str, data: bytes, tag: str) -> bool:
        """False when the object is no longer the one `tag` names."""
        now = self.get(key)
        if not now or now[1] != tag:
            return False
        (self.root / key).write_bytes(data)
        return True


class R2Store:
    """An R2 bucket through its S3 API, which has conditional writes."""

    def __init__(self, bucket: str, account: str, env: dict[str, str]):
        self.bucket, self.env = bucket, env
        self.endpoint = f"https://{account}.r2.cloudflarestorage.com"

    def _aws(self, *args: str):
        r = subprocess.run(["aws", "--endpoint-url", self.endpoint, "--output", "json", "s3api", *args],
                           env=self.env, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def _fail(self, what: str, err: str):
        # The CLI's message names the error and operation, not the object's content.
        raise Failed(f"{what} in {self.bucket}: {err.strip().splitlines()[-1] if err.strip() else 'no message'}")

    def ensure(self) -> None:
        code, _, err = self._aws("head-bucket", "--bucket", self.bucket)
        if code and "404" in err:
            code, _, err = self._aws("create-bucket", "--bucket", self.bucket)
        if code:
            self._fail("cannot open the bucket", err)

    def get(self, key: str):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "object"
            code, out, err = self._aws("get-object", "--bucket", self.bucket, "--key", key, str(f))
            if code:
                if "(NoSuchKey)" in err or "(NoSuchBucket)" in err:
                    return None
                self._fail(f"cannot read {key}", err)
            return f.read_bytes(), json.loads(out)["ETag"]

    def _put(self, key: str, data: bytes, *condition: str) -> bool:
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            code, _, err = self._aws("put-object", "--bucket", self.bucket, "--key", key, "--body", f.name,
                                     "--content-type", "application/json", "--cache-control",
                                     "no-cache" if key.endswith("/index.json") else "public, max-age=31536000, immutable",
                                     *condition)
        if code and "(PreconditionFailed)" in err:
            return False
        if code:
            self._fail(f"cannot write {key}", err)
        return True

    def create(self, key: str, data: bytes) -> bool:
        return self._put(key, data, "--if-none-match", "*")

    def replace(self, key: str, data: bytes, tag: str) -> bool:
        return self._put(key, data, "--if-match", tag)


def r2_env() -> tuple[str, dict[str, str]]:
    """S3 credentials from the Cloudflare API token: its id, and the SHA-256 of its value (Cloudflare's documented rule)."""
    token, account = os.environ.get("CLOUDFLARE_API_TOKEN", ""), os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    if not token or not account:
        raise Failed("CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are not set")
    token_id = None
    for path in ("user/tokens/verify", f"accounts/{account}/tokens/verify"):
        req = urllib.request.Request(f"https://api.cloudflare.com/client/v4/{path}", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                token_id = json.load(r)["result"]["id"]
                break
        except (urllib.error.URLError, KeyError, TypeError, ValueError):
            continue
    if not token_id:
        raise Failed("Cloudflare does not accept the API token")
    env = {k: v for k, v in os.environ.items() if k not in ("CLOUDFLARE_API_TOKEN", "FLOWS_SIGNING_KEY")}
    env.update(AWS_ACCESS_KEY_ID=token_id, AWS_SECRET_ACCESS_KEY=hashlib.sha256(token.encode()).hexdigest(),
               AWS_REGION="auto", AWS_CLI_ERROR_FORMAT="legacy", AWS_REQUEST_CHECKSUM_CALCULATION="when_required",
               AWS_RESPONSE_CHECKSUM_VALIDATION="when_required", AWS_EC2_METADATA_DISABLED="true")
    return account, env


# --- the index ----------------------------------------------------------------

def build_flows(tree: Tree, sources, target: str | None = None) -> tuple[dict, dict[str, bytes], list[dict]]:
    """The index's `flows`, each object to store by its path, and the versions held back.

    With `target`, a flow's `active` is its newest version that target's pinned release can run: it has the
    Desktop features the version declares and meets its `requires` (tools/features.py). A newer one is stored and listed, but held back: products start runs only on a
    version at or below `active`. A flow none of whose versions can be active yet is left out of the index;
    its versions are stored all the same.
    """
    flows: dict = {}
    objects: dict[str, bytes] = {}
    held: list[dict] = []
    try:
        reg, needs = features.registry(tree), features.side_needs(tree)
    except ValueError as e:
        raise Failed(f"{features.REGISTRY} or {features.NEEDS} is not valid: {e}") from None
    found = [m for m in map(FLOW_PATH.fullmatch, tree) if m and m[1] in sources]
    for m in sorted(found, key=lambda m: (m[2], semver(m[3]))):
        source, flow, version = m.groups()
        data = tree[m[0]]
        path = f"flows/{flow}/{version}.json"
        if len(data) > MAX_VERSION:
            raise Failed(f"{flow}@{version} is over {MAX_VERSION} bytes")
        entry = flows.setdefault(flow, {"source": source, "active": None, "versions": {}})
        if entry["source"] != source:
            raise Failed(f"{flow} is in both {entry['source']} and {source}")
        doc = json.loads(data)
        entry["versions"][version] = {"path": path, "sha256": sha256(data), "size": len(data),
                                      "requires": requires(source, doc)}
        needed = features.declared(source, flow, version, doc, needs)  # Desktop features; none for Lite
        if needed:
            entry["versions"][version]["features"] = needed
        why = target and features.held(target, source, flow, version, doc, reg, needs)
        if why:
            held.append({"flow": flow, "version": version, **why})
        else:
            entry["active"] = version  # the newest it can be: a rollback is a new version
        objects[path] = data
    flows = {f: e for f, e in flows.items() if e["active"]}
    packs = {f: tree[f"{e['source']}/{f}/{e['active']}.json"] for f, e in flows.items()}
    try:
        flows = enabled.apply(tree, sources, flows, packs)
    except enabled.Invalid as e:
        raise Failed(str(e)) from None
    wrong = enabled.entry_problems(enabled.target_of(sources), flows, packs)
    if wrong:
        raise Failed("; ".join(wrong))
    return flows, objects, held


def node(*args: str, data: bytes) -> bytes:
    r = subprocess.run(["node", SIGN, *args], input=data, capture_output=True)
    if r.returncode:
        raise Failed(r.stderr.decode(errors="replace").strip())
    return r.stdout


SIGNED = {"index": "tamma.signed-flow-index.v1", "holds": "tamma.signed-flow-holds.v1"}


def seal(doc: dict, kind: str = "index") -> bytes:
    """`kind` is index or holds: each is signed under its own domain (tools/sign.mjs)."""
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    signed = {"schema": SIGNED[kind],
              "payload": base64.urlsafe_b64encode(payload).rstrip(b"=").decode(),
              "signatures": json.loads(node("sign", kind, data=payload))}
    return json.dumps(signed, indent=2).encode() + b"\n"


def open_index(data: bytes, keys: Path, kind: str = "index") -> dict:
    return json.loads(node("verify", str(keys), kind, data=data))


def key_ids(data: bytes) -> list[str]:
    return sorted(s["key_id"] for s in json.loads(data)["signatures"])


def choose(flow: dict, product: dict[str, str], refused=frozenset(), has=frozenset()) -> str | None:
    """The version a product starts new runs on: the reference for docs/STORE.md, "Choosing a version".

    `product` is what it offers, e.g. {"engine": "3", "gateway": "0.2.0"}; `refused` holds versions it could not load;
    `has` the engine features it has (a version's `features` must all be among them).
    """
    fits = [v for v, d in flow["versions"].items()
            if v not in refused and semver(v) <= semver(flow["active"])
            and meets(product, d["requires"]) and set(d.get("features", ())) <= set(has)]
    return max(fits, key=semver, default=None)


# --- deploying ------------------------------------------------------------------

def label(path: str) -> str:
    _, flow, name = path.split("/")
    return f"{flow}@{name.removesuffix('.json')}"


# Each store call is a process and a round trip; one after another, a deploy of every version took 17 minutes.
STORE_CALLS = 16


def each(call, items: list, done=None) -> list:
    """call(item) for every item, side by side, in order. done(result) is called for each that worked before the
    first error is raised, after all have ended, so that nothing that happened goes unreported."""
    with ThreadPoolExecutor(STORE_CALLS) as pool:
        futures = [pool.submit(call, item) for item in items]
    results, error = [], None
    for f in futures:
        if f.exception() is None:
            results.append(f.result())
            if done:
                done(f.result())
        elif error is None:
            error = f.exception()
    if error:
        raise error
    return results


def deploy_channel(target: str, channel: str, flows: dict, objects: dict[str, bytes], store, seq: int, commit: str,
                   keys: Path, result: dict) -> None:
    index_key = f"{channel}/index.json"
    before = store.get(index_key)
    new = {"schema": "tamma.flow-index.v1", "target": target, "channel": channel, "seq": seq, "commit": commit, "flows": flows}
    sealed = seal(new)
    if open_index(sealed, keys) != new:  # before any write: an index no reader trusts must never get out
        raise Failed("the signed index does not read back")
    if len(sealed) > MAX_INDEX:
        raise Failed(f"the index is over {MAX_INDEX} bytes")
    unchanged = False
    if before:
        old = open_index(before[0], keys)
        if (old["target"], old["channel"]) != (target, channel):
            raise Failed(f"the index in the store is for {old['target']}/{old['channel']}")
        for flow, entry in old["flows"].items():
            for version, was in entry["versions"].items():
                now = flows.get(flow, {}).get("versions", {}).get(version)
                if not now or now["sha256"] != was["sha256"]:
                    raise Failed(f"{flow}@{version} is in the store and changed or missing in {commit[:12]}")
        unchanged = old["flows"] == flows and key_ids(before[0]) == key_ids(sealed)
        if not unchanged and old["seq"] >= seq:
            raise Failed(f"the store is at number {old['seq']}, this commit is {seq}: an index only moves forward")

    def write(item: tuple[str, bytes]) -> str | None:
        path, data = item
        if store.create(f"{channel}/{path}", data):
            return label(path)
        there = store.get(f"{channel}/{path}")
        if not there or there[0] != data:
            raise Failed(f"{label(path)} is in the store with other content")
        return None
    each(write, list(objects.items()), lambda w: w and result["written"].append(w))
    if not unchanged:
        done = store.replace(index_key, sealed, before[1]) if before else store.create(index_key, sealed)
        if not done:
            raise Failed("the index changed in the store while deploying")

    # Read everything back; what the report calls active is what the store says.
    after = store.get(index_key)
    if not after or after[0] != (before[0] if unchanged else sealed):
        raise Failed("the index read back is not the one deployed")
    live = open_index(after[0], keys)
    listed = [v for entry in live["flows"].values() for v in entry["versions"].values()]
    # Each object once, whether the index names it or it is held back.
    names = list(dict.fromkeys([f"{channel}/{v['path']}" for v in listed] + [f"{channel}/{path}" for path in objects]))
    read = dict(zip(names, each(store.get, names)))
    for v in listed:
        got = read[f"{channel}/{v['path']}"]
        if not got or sha256(got[0]) != v["sha256"] or len(got[0]) != v["size"]:
            raise Failed(f"{label(v['path'])} read back does not match the index")
    for path, data in objects.items():  # held-back versions too, which the index may not name
        got = read[f"{channel}/{path}"]
        if not got or got[0] != data:
            raise Failed(f"{label(path)} read back does not match what was written")
    result.update(status="unchanged" if unchanged else "deployed", seq=live["seq"], commit=live["commit"],
                  active={f: e["active"] for f, e in live["flows"].items()},
                  disabled=sorted([f for f, e in live["flows"].items() if e.get("enabled") is False]
                                  + [w for e in live["flows"].values() for w, x in (e.get("workflows") or {}).items() if x["enabled"] is False]))


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deploy_target(target: str, sources, tree: Tree, store, seq: int, commit: str, keys: Path) -> list[dict]:
    """One result per channel. A channel is tried only after the one before it passed."""
    results, stop = [], None
    for channel in CHANNELS:
        r = {"target": target, "channel": channel, "status": "skipped", "at": now(), "reason": stop,
             "seq": None, "commit": None, "active": None, "held": [], "written": []}
        results.append(r)
        if stop:
            continue
        try:
            flows, objects, r["held"] = build_flows(tree, sources, target)
            if not objects:
                if store.get(f"{channel}/index.json"):
                    raise Failed("this target has published flows, but none are in this commit")
                stop = r["reason"] = "no flows for this target yet"
                continue
            deploy_channel(target, channel, flows, objects, store, seq, commit, keys, r)
        except Failed as e:
            r.update(status="failed", reason=str(e))
            stop = f"{channel} failed"
        except Exception as e:  # its text could hold content
            r.update(status="failed", reason=f"unexpected {type(e).__name__}")
            stop = f"{channel} failed"
        r["at"] = now()
    return results


# --- holds.json: goes once tamma-brain's reader is removed ---------------------------------
# tamma-brain's gateway still reads <channel>/holds.json in the Lite store, and only logs it. Until it confirms that
# reader is gone, each deploy writes it: the disabled ids of each tier, with a seq that only goes up. Nothing reads
# it to refuse a start; enabled in the index does that.

HOLDS_KEY, HOLDS_SCHEMA = "{channel}/holds.json", "tamma.flow-holds.v1"


def write_holds(channel: str, tree: Tree, store, seq: int, commit: str, keys: Path) -> dict:
    """Signed with keys that `keys` trusts, checked before it is written, and read back after: an index or holds
    document no reader trusts never replaces the last good one."""
    r = {"channel": channel, "status": "failed", "at": now(), "reason": None, "seq": None}
    try:
        flags = enabled.read(tree)
        new = {"schema": HOLDS_SCHEMA, "channel": channel, "seq": seq, "commit": commit, "reason": "being rewritten",
               "held": {t: {i: {} for i, on in sorted(flags.get(t, {}).items()) if not on} for t in ("brain", "lite")}}
        sealed = seal(new, "holds")
        if open_index(sealed, keys, "holds") != new:  # before any write
            raise Failed("the signed holds document does not read back")
        key = HOLDS_KEY.format(channel=channel)
        before = store.get(key)
        old = open_index(before[0], keys, "holds") if before else None
        if old and (old.get("schema"), old.get("channel")) != (HOLDS_SCHEMA, channel):
            raise Failed(f"the holds document in the store is not one for {channel}")
        if old and old["seq"] > seq:
            raise Failed(f"the holds in the store are from number {old['seq']}, this commit is {seq}: holds only move forward")
        if old and old["seq"] == seq and old != new:
            raise Failed(f"the holds in the store are from this commit ({seq}) and say something else; they stay")
        unchanged = bool(old) and old == new
        if not unchanged and not (store.replace(key, sealed, before[1]) if before else store.create(key, sealed)):
            raise Failed("the holds document changed in the store while deploying")
        after = store.get(key)
        if not after or after[0] != (before[0] if unchanged else sealed) or open_index(after[0], keys, "holds") != new:
            raise Failed("the holds document read back is not the one deployed")
        r.update(status="unchanged" if unchanged else "deployed", seq=seq)
    except (Failed, enabled.Invalid) as e:
        r["reason"] = str(e)
    except Exception as e:  # its text could hold content
        r["reason"] = f"unexpected {type(e).__name__}"
    return r


def deploy_holds(tree: Tree, stores: dict, seq: int, commit: str, keys: Path) -> list[dict]:
    """Staging, then production only if staging worked."""
    out = []
    for c in CHANNELS:
        if "lite" not in stores:
            out.append({"channel": c, "status": "failed", "at": now(), "reason": "the Lite store is not reachable", "seq": None})
        elif out and out[-1]["status"] == "failed":
            out.append({"channel": c, "status": "skipped", "at": now(), "reason": f"{out[-1]['channel']} failed", "seq": None})
        else:
            out.append(write_holds(c, tree, stores["lite"], seq, commit, keys))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--folder", type=Path)
    ap.add_argument("--keys", type=Path, default=ROOT / "keys.json")
    a = ap.parse_args(argv)
    layout = load_layout()
    commit = git(ROOT, "rev-parse", "HEAD").decode().strip()
    if git(ROOT, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise SystemExit("a full clone is needed: the index number counts the commits on main")
    seq = int(git(ROOT, "rev-list", "--count", "--first-parent", "HEAD"))
    tree = commit_tree(ROOT, "HEAD")

    access, problem = None, None
    if not a.folder:
        try:
            access = r2_env()
        except Failed as e:
            problem = str(e)
    results, stores = [], {}
    for target, t in layout["targets"].items():
        try:
            if problem:
                raise Failed(problem)
            if a.folder:
                store = FolderStore(a.folder / t["bucket"])
            else:
                store = R2Store(t["bucket"], *access)
                if any(p.startswith(tuple(s + "/" for s in t["sources"])) for p in tree):
                    store.ensure()
            stores[target] = store
            results += deploy_target(target, t["sources"], tree, store, seq, commit, a.keys)
        except Exception as e:  # one target never hides or stops another
            reason = str(e) if isinstance(e, Failed) else f"unexpected {type(e).__name__}"
            results += [{"target": target, "channel": c, "status": "failed", "at": now(), "reason": reason,
                         "seq": None, "commit": None, "active": None, "held": [], "written": []} for c in CHANNELS]
    holds = deploy_holds(tree, stores, seq, commit, a.keys)
    run = os.environ.get("GITHUB_RUN_ID")
    report = {"schema": "tamma.flow-deploy-report.v1", "commit": commit, "seq": seq,
              "run_id": int(run) if run else None, "run_attempt": int(os.environ.get("GITHUB_RUN_ATTEMPT", 1)),
              "ok": all(r["status"] != "failed" for r in results + holds), "targets": results, "holds": holds}
    a.report.write_text(json.dumps(report, indent=2) + "\n", "utf-8")
    for r in results:
        print(f"{r['status']:9} {r['target']}/{r['channel']}" + (f": {r['reason']}" if r["reason"] else "")
              + (f" wrote {', '.join(r['written'])}" if r["written"] else ""))
        if r["channel"] == CHANNELS[-1] and r.get("disabled"):
            print(f"disabled  {r['target']}: {', '.join(r['disabled'])}")
        for h in r["held"] if r["channel"] == CHANNELS[-1] else []:
            print(f"held back {r['target']} {h['flow']}@{h['version']}: waiting for "
                  + ", ".join(h["waiting_for"] + [f"{k} {v}" for k, v in h["requires"].items()]))
    for r in holds:
        print(f"{r['status']:9} holds/{r['channel']}" + (f": {r['reason']}" if r["reason"] else "")
              + (f" seq {r['seq']}" if r["seq"] else ""))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

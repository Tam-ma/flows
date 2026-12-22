# The flow stores

After a merge to `main`, CI sends every flow to its target's R2 bucket. A product that reads its store does so
at run time. Nothing else writes to a store.

**Published is not always live.** Today only Lite's gateway reads its store. Brain's servers run a pinned image:
a new Brain version reaches the store, not the running servers. No released Desktop app reads the store yet.
`read_by_product` in [`flows.json`](../flows.json) says this per target.

| Target | Bucket | Holds | Made for |
|---|---|---|---|
| `desktop` | `tamma-flows-desktop` | `shared/` and `local/` | the Desktop app, at a public read-only address with no listing |
| `lite` | `tamma-flows-lite` | `lite/` | Tamma's Lite gateway, through a bucket binding |
| `brain` | `tamma-flows-brain` | `brain/` | Brain cells, with a read-only credential. They don't read it today |

## Objects

```
<channel>/index.json                  the signed index
<channel>/flows/<id>/<version>.json   one per version, exactly the bytes in this repository
```

`<channel>` is `staging` or `production`. A reader's only setting is where its channel's folder is, so it
can read a local folder the same way. [`examples/store`](../examples/store) is such a folder, with made-up
flows and the throwaway key in [`examples/keys.json`](../examples/keys.json). Product repos may copy
`examples/` for their tests.

Desktop's production store is at `https://flows.tamma.dev/production/`. Anyone can read an object there by
its exact name, so every shared and Local flow is readable by anyone: the index gives the names. The
`staging/` folder is just as public, including a version that fails there and never reaches production. The
bucket can't be listed or written through the address. The Lite and Brain stores have no public address.

A version object is written once. It is never overwritten or deleted. The index is written last, after
every object it names.

## The index

`index.json` is an envelope:

```json
{"schema": "tamma.signed-flow-index.v1",
 "payload": "<base64url, no padding>",
 "signatures": [{"key_id": "flows-2026-12-a", "sig": "<base64url Ed25519>"}]}
```

The signature covers the bytes `tamma-flow-index.v1\n` followed by the decoded payload. The payload:

```json
{"schema": "tamma.flow-index.v1", "target": "desktop", "channel": "production",
 "seq": 12, "commit": "<commit of this repository>",
 "flows": {"<id>": {"source": "shared", "active": "1.1.0", "versions": {
   "1.0.0": {"path": "flows/<id>/1.0.0.json", "sha256": "<hex>", "size": 1234, "requires": {"engine": ">=1"}},
   "1.1.0": {"path": "flows/<id>/1.1.0.json", "sha256": "<hex>", "size": 1250, "requires": {"engine": ">=2"}}}}}}
```

- `seq` only goes up (it counts the commits on `main`, first parents only, so it can skip; the history of
  `main` is never rewritten). It changes only when the
  flows or the signing keys do.
- `active` is the newest version the target's supported release can run: one that needs no Desktop feature
  or engine that release lacks (see "Engine features" in the README), and whose every pinned sub-flow version
  (`calls`), and theirs, can be active too. A newer one is listed but held back.
  A flow none of whose versions can be active yet is not in the index; its versions are stored all the same.
  Going back to an older flow is a new version with the old content.
- Every version ever published stays listed. There is no draining or retired state.
- `features` lists the Desktop engine features a Brain, shared or Local version needs (left out when none).
- `requires` is copied from the file: `engine`, and for Lite also `gateway`. `{}` means the file
  declares none. `requires.flows`, the flows a Desktop or Brain flow starts, is not copied: read it
  from the file. A Lite pack has none; the check refuses it.
- `calls`, only on a version that starts other flows: `{"<id>": "<exact version>"}`, the version of each it
  runs, pinned when it was published ([`subflows/lock.json`](../subflows/lock.json)). The file itself may name
  a range; run the version `calls` gives, which is in the same index. A published version's `calls` never
  change. In the `lite` store these are the children inside the pack.
- In the `lite` store a flow is a whole pack, and its version the pack's.
- Unknown fields are allowed and ignored. Any change that would break a reader gets a new `schema`; a
  reader refuses a `schema` it doesn't know. The same goes for the report and for `layout_version`.
- `index.json` is at most 1 MiB and a version at most 4 MiB; the deploy refuses more. Today's indexes are
  a few KiB. Cap what you read before verifying it.

## Holds

The Lite store also has `<channel>/holds.json`, next to `index.json` (path: `HOLDS_KEY` in
[`tools/held.py`](../tools/held.py)). It lists the flows a person must not start yet. It is made from
[`held.json`](../held.json); see the README's "Holding a flow back". Tamma's gateway relays it on a public route, so
it holds no definitions, hashes, version lists, or anything about what is wrong with a flow.

```json
{"schema": "tamma.signed-flow-holds.v1", "payload": "<base64url, no padding>",
 "signatures": [{"key_id": "flows-2026-12-a", "sig": "<base64url Ed25519>"}]}
```

The signature covers the bytes `tamma-flow-holds.v1\n` followed by the decoded payload. The keys are the
index's, but the domain is different, so an index signature never passes as a holds signature, nor the other way
round. The payload:

```json
{"schema": "tamma.flow-holds.v1", "channel": "production", "seq": 12, "commit": "<commit of this repository>",
 "reason": "being rewritten",
 "held": {"brain": {"db": {"until_version": "1.1.0"}, "hold-check": {}}, "lite": {"hold-check": {}}}}
```

- The keys under `brain` and `lite` are the ids a person starts: Full flow ids, and Lite workflow ids. A missing
  tier holds nothing there, and empty tiers lift every hold.
- Deploy writes it after every target, from what each store read back in that run. A hold is left out only when
  all of these are true: its tier's product reads its store (`read_by_product`); the hold has an `until_version`;
  and that tier's deploy succeeded on the same channel with that version active. The gateway doesn't know Full
  versions, so it relies on this.
- `seq` is this commit's number (the index's counter), on every deploy, even when the holds are the same. A
  reader refuses a lower `seq`, and the same `seq` with other content. The deploy refuses a commit whose number is
  below the stored one, and the same number with other content, so a re-run of an older commit can never undo a
  newer decision. A re-run of the same commit writes nothing.
- Lifting every hold publishes empty tiers with a higher `seq`. The document is never deleted, because readers
  keep the last copy they verified.
- Limits, all checked before signing: ids are 1 to 128 characters of `A-Z a-z 0-9 . _ : -`, at most 256 per
  tier; `until_version` is optional `major.minor.patch`; `reason` is 1 to 64 printable characters; `channel` is
  the channel; the payload, and the whole signed document, are at most 64 KiB.
- Each channel's holds are written, read back and verified; production only after staging. The report says what
  happened under `holds` (below).

## What a reader does

**Refreshing the index**
1. Verify the signature with a built-in public key from [`keys.json`](../keys.json). Trust both keys there,
   `current` and `next`. Then check `schema`, `target` and `channel`.
2. Remember the highest `seq` it has trusted and that payload's sha256, durably, for each target and
   channel. Refuse a lower `seq`. Refuse the same `seq` with a different payload. Either way keep the
   trusted index.
3. If anything fails (network, signature, `seq`, a hash), keep using the last index and files that were
   good, and say so in the log. With none yet, flows are
   unavailable: the product still starts, and refuses only a run that needs a flow, with that reason.

A reader of the Lite or Brain store must verify the signature too. Their buckets are private, but the Cloudflare token other
Tamma repos use in CI can write to them; only this repository can sign.

**Comparing versions.** Flow versions are `major.minor.patch` and compare as three numbers. A `requires`
value is always `>=` and dot-separated numbers; they compare one by one, and a missing part counts as 0,
so `3` meets `>=3.0`.

**Choosing a version** for a new run: the newest version that is not newer than `active`, whose every
`requires` the product meets, whose every `features` entry it has, and that it can load. A held-back version
can be older than `active`, so a product that falls back below `active` has to check `features` too. A `requires` key it doesn't know counts as not met.
A version it cannot load (its bytes match the index but, say, fail the schema) is skipped and logged; it
never makes the whole index unusable. Bytes that don't match the index are a bad download, not a version
to skip: retry, and don't start that run meanwhile. If none is left,
the flow is unavailable. `choose` in [`tools/deploy.py`](../tools/deploy.py) is the reference.

**Sub-flows**: a run that a flow starts runs on exactly the version the caller's `calls` names, never another.
If the product cannot run that one (its `requires`, its `features`, or it cannot load it), it refuses the
sub-flow run; it does not fall back to an older version. `sub_flow_version` in `tools/deploy.py` is the reference.

**Getting a version**: fetch `path` when first needed, check `size` and `sha256`, then keep it. It never
changes, so a cached copy whose hash matches is always good.

**Runs stay on the version they started on**, including sub-flows resolved at the start. Store id, version
and sha256 with the run and load that version again by id, whatever is active by then.

**Logs** name ids, versions and hashes, never content.

## Deploying

Each target goes to `staging`, is read back and checked, and only then to `production`, which is read back
too. If staging fails, production is not touched. Targets are independent: one failing does not stop the
others, and the run fails if any did.

A deploy refuses to change or drop a version already in the store, and refuses a commit older than the
store's. Re-running a deploy is safe: what is there already is checked and reported as `unchanged`.

### The report

Every run leaves the artifact `flow-deploy-report` with `flow-deploy-report.json`:

```json
{"schema": "tamma.flow-deploy-report.v1", "commit": "…", "seq": 12, "run_id": 1, "run_attempt": 1, "ok": false,
 "targets": [{"target": "lite", "channel": "production", "status": "deployed", "at": "2026-12-20T16:00:00Z",
              "reason": null, "seq": 12, "commit": "…", "active": {"<id>": "1.1.0"},
              "held": [{"flow": "<id>", "version": "1.2.0", "waiting_for": ["step-outputs"], "requires": {}}],
              "written": ["<id>@1.1.0"]}]}
```

- `status` is `deployed`, `unchanged`, `failed` or `skipped` (no flows yet, or the channel before it
  failed); `reason` says why for the last two. `deployed` means it is in the store, which is not always live (above).
- `held` lists the versions stored but not active: `waiting_for` the Desktop features the pinned Desktop
  lacks, `requires` what the pinned Desktop, tamma or tamma-brain engine does not meet, and `sub_flows` (only when
  there are any) the pinned sub-flow versions, `<id>@<version>`, that are held back themselves or by one they pin. Every object written,
  held ones included, is read back.
- `holds` has one entry per channel: `{"channel", "status", "at", "reason", "seq", "held": {"brain": [ids], "lite": [ids]}}`,
  with `seq` and `held` read back from the store. A failed holds channel makes `ok` false.
- `active`, `seq` and `commit` are read back from the store. They are `null` when that was not reached.
  A product whose engine is older than `active` needs runs the version chosen by the rule above.
- A re-run has the same `run_id` and a higher `run_attempt`. A rollback is an ordinary new version.

The lasting record is a GitHub deployment per target and channel, in the environment
`<target>-<channel>`. Its `payload` is that target's entry, with `run_id` and `run_attempt`. For the
version the store has as `active`, take the newest one whose state is `success`. It does not say what a product
runs. For the last attempt, take the newest one:
`GET /repos/Tam-ma/flows/deployments?environment=lite-production`.

After a Lite deploy, CI also waits until `https://brain.tamma.dev/v1/lite/flows` answers with the new
`seq`. If it never does, the run fails, although the store itself is already updated.

## Known limits

- **No expiry.** Someone who controls what a reader downloads can hold it on an index that is old but
  still valid, also on a first install, which has no `seq` to compare with. They can't make a reader go
  back. A product that ships with a copy of the store starts from that copy's `seq`.
- **No remote revoke.** Trusted keys are built into each product, so dropping one takes a release of it.

## Keys

CI signs with `FLOWS_SIGNING_KEY`. It and `FLOWS_SIGNING_KEY_NEXT` are secrets of the environment
`flows-deploy`, which only `main` can use. To rotate:
1. Sign with both: set the deploy step's `FLOWS_SIGNING_KEY` to the two secrets, comma separated.
2. Make a new next key with `tools/new-key.mjs`, put its public half in `keys.json`, and ship that in the products.
3. Once the products in use trust the key that was next, sign with it alone.

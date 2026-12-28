# The flow stores

After a merge to `main`, CI sends every flow to its target's R2 bucket, and every prompt to all three. A product
that reads its store does so at run time. Nothing else writes to a store.

**Published is not always live.** Lite's gateway reads its store, and so does Desktop from v0.1.69 and Brain's
cells too (see "Who reads the index"). `read_by_product` in [`flows.json`](../flows.json) says this per target.

| Target | Bucket | Holds | Made for |
|---|---|---|---|
| `desktop` | `tamma-flows-desktop` | `shared/`, `local/` and `prompts/` | the Desktop app, at a public read-only address with no listing |
| `lite` | `tamma-flows-lite` | `lite/` and `prompts/` | Tamma's Lite gateway, through a bucket binding |
| `brain` | `tamma-flows-brain` | `brain/` and `prompts/` | Brain cells, with a read-only credential |

## Objects

```
<channel>/index.json                              the signed index
<channel>/flows/<id>/<version>.json               one per version, exactly the bytes in this repository
<channel>/prompts/<role>/<action>/<sha256>.md     one per text of a prompt, exactly the bytes of prompts/<role>/<action>.md
<channel>/prompts/<role>/_system/<sha256>.md      one per text of a role's system prompt
```

`<channel>` is `staging` or `production`. A reader's only setting is where its channel's folder is, so it
can read a local folder the same way. [`examples/store`](../examples/store) is such a folder, with made-up
flows and the throwaway key in [`examples/keys.json`](../examples/keys.json). Product repos may copy
`examples/` for their tests.

Desktop's production store is at `https://flows.tamma.dev/production/`. Anyone can read an object there by
its exact name, so every shared and Local flow is readable by anyone: the index gives the names. The
`staging/` folder is just as public, including a version that fails there and never reaches production. The
bucket can't be listed or written through the address. The Lite and Brain stores have no public address.

A version object and a prompt object are written once. They are never overwritten or deleted: a run paused on
a version or a prompt text loads it again by its name. The index is written last, after every object it names.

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
 "flows": {"<id>": {"source": "shared", "active": "1.1.0", "enabled": true, "versions": {
   "1.0.0": {"path": "flows/<id>/1.0.0.json", "sha256": "<hex>", "size": 1234, "requires": {"engine": ">=1"}},
   "1.1.0": {"path": "flows/<id>/1.1.0.json", "sha256": "<hex>", "size": 1250, "requires": {"engine": ">=2"}}}}},
 "prompts": {
   "security/_system":      {"path": "prompts/security/_system/<sha256>.md", "sha256": "<hex>", "size": 1530, "version": 4},
   "security/threat-model": {"path": "prompts/security/threat-model/<sha256>.md", "sha256": "<hex>", "size": 3920,
                             "version": 5, "variables": ["workItemJson", "planJson"]}}}
```

In the `lite` index a flow is a pack, so the flag is one level down, per workflow of the active pack version:

```json
"flows": {"reference": {"source": "lite", "active": "2.0.0", "versions": {…},
                        "workflows": {"issue-to-pr": {"enabled": true}, "lite-coding": {"enabled": false}}}}
```

- `seq` only goes up (it counts the commits on `main`, first parents only, so it can skip; the history of
  `main` is never rewritten). It changes only when the
  flows, the prompts or the signing keys do. Flows and prompts share it: a change to a prompt alone is a new index
  with a new `seq`.
- `prompts` (see "Prompts") is in every target's index, always written; a reader takes a missing one as empty.
- `enabled` (Full and Desktop entries) and `workflows.<workflow_id>.enabled` (Lite pack entries) say whether a
  person may start that flow or workflow. They are JSON booleans, set per flow, not per version, and always
  written; a reader takes a missing one as true. False means no new starts; runs already
  started go on. A Lite pack entry never has `enabled` of its own, and its `workflows` names exactly the
  workflows of its active version. The flags come from
  [`enabled.json`](../enabled.json) (see the README's "Turning a flow off").
- `active` is the newest version the target's supported release can run: one that needs no Desktop feature
  or engine that release lacks (see "Engine features" in the README), and whose every pinned sub-flow version
  (`calls`), and theirs, can be active too. In the `brain` store it also starts no flow, at any depth, that is
  switched off, unless the flow is off itself or has no other version that can run. In the `desktop` store that release is the floor
  (`targets.desktop.floor` and `floor_engine`), the oldest Desktop the store serves, so an app that reads only
  `active` never gets a version it cannot run. A newer one is listed but held back.
  A flow none of whose versions can be active yet is not in the index; its versions are stored all the same.
  Going back to an older flow is a new version with the old content.
- Every version ever published stays listed. There is no draining or retired state.
- `features` lists the Desktop engine features a Brain, shared or Local version needs (left out when none).
- `min_desktop`, in the `desktop` store only, on every version: the oldest Desktop release that can run it, as
  `major.minor.patch`. It is the newest release that brings a feature the version uses to Desktop's own flows,
  at least the floor, or the higher one the version declares (README, "Engine features"), and at least that
  of every sub-flow version it pins (`calls`), so the whole run fits. Not in `requires`:
  Desktop 0.1.69 counts a `requires` key it doesn't know as not met.
  Desktop 0.1.69 reads neither `min_desktop` nor `features`: it checks `requires` only. When it cannot load
  `active` and falls back, it can reach a held-back version below `active`; keep that in mind before listing one.
- `requires` is copied from the file: `engine`, and for Lite also `gateway`. `{}` means the file
  declares none. `requires.flows`, the flows a Desktop or Brain flow starts, is not copied: read it
  from the file. A Lite pack has none; the check refuses it.
- `calls`, only on a version that starts other flows: `{"<id>": "<exact version>"}`, the version of each it
  runs, pinned when it was published ([`subflows/lock.json`](../subflows/lock.json)). The file itself may name
  a range; run the version `calls` gives. The exception is a Brain cell: it uses `calls` only for a flow that a
  `sub_flow` stage starts, and takes the newest published version in range for any other (README, "What a cell
  runs"). A published version's `calls` never change. In the `lite` store these
  are the children inside the pack.
- In the `lite` store a flow is a whole pack, and its version the pack's.
- Unknown fields are allowed and ignored. Any change that would break a reader gets a new `schema`; a
  reader refuses a `schema` it doesn't know. The same goes for the report and for `layout_version`.
- `index.json` is at most 1 MiB and a version at most 4 MiB; the deploy refuses more. Today's indexes are
  about 57 KB (`desktop`), 61 KB (`lite`) and 106 KB (`brain`), most of it the prompts. Cap what you read before
  verifying it.

An older `<channel>/holds.json` may still be in the Lite store. Deploy no longer writes it, and no product reads it:
the index's `enabled` is the only switch.

## Prompts

The source is `prompts/<role>/_system.md` and `prompts/<role>/<action>.md` in this repository (see the README);
`prompts/_shared/` is a source folder that no store or index holds. Each goes to every store, `desktop`, `lite` and `brain`, as it is: the object's bytes are the file's, front matter
included, and `sha256` and `size` are of those bytes.

In the index, `prompts` maps `"<role>/<action>"`, or `"<role>/_system"` for the system text, to the current text:
- `path`, relative to `<channel>/`. Read it; don't build it. Its form is a setting of each target (`prompt_path` in
  flows.json and tools/layout.py), because each product takes only one:
  - `lite` and `brain`: `prompts/<role>/<action>/<sha256>.md` ("content"). Lite refuses its whole index for any other
    (tamma-brain flow_store.rs `prompt_entry_ok`).
  - `desktop`: `prompts/<role>/<action>.md` ("named"), the only path Desktop 0.1.70 takes (tamma-desktop flow_store.rs
    `prompt_entry`). That object is written over when the prompt changes, before the index that names its new
    bytes, and served `no-cache`. An app still holding the older index refuses the new bytes (their sha256 is not the
    one it lists) and reads them again after its next index. The sha256 object is uploaded too and listed in
    `versioned_path`, which Desktop 0.1.70 leaves alone.
- `sha256` and `size` of the object.
- `version`, the file's front matter `version`.
- `variables`, the front matter's list, left out when it is empty.

The front matter may also list `required`, a part of `variables` that a caller must fill. It stays in the file, not
the index. Readers differ:
- tamma's Tamma.Api from #827 on, which the SaaS server runs, refuses a step that leaves one blank;
- a Tamma.Api older than #827 drops the whole prompt, as it does for any front matter key it does not know;
- Desktop, Lite and Brain's stage prompts ignore it.

So no prompt lists `required` until every tamma that reads the store has #827. The Brain check refuses one when the
tamma it checks would drop it, and a change to such a prompt runs that check.

An entry always names the current text. When a prompt changes, the deploy writes exactly one new object (and, for
`desktop`, writes the named object over) and new indexes; the earlier text stays in the store under its own hash,
and no index lists it any more. Before any write the deploy reads the index as its product would (tools/deploy.py
`store_problems`, from each product's own reader at the release flows.json pins), and the check does the same for
every change. **Nothing ever
deletes an object that any published index has listed**, because a paused run may need it.

A prompt's method part is the text above the line `## Standalone input and reply`, or all of it without that line.
It is what an engine sends; the rest is for callers that are not flows. A flow stage names a prompt as
`"prompt": {"role": "<role>", "action": "<action>"}`: on a Brain catalog spec's stages, and on the stages of shared,
Local and Lite flows. A stage uses both `<role>/_system` and `<role>/<action>`. The check refuses a stage when either
does not exist or its method part does not pass, and refuses removing or renaming a prompt that any published
version names, active or not, since a product may fall back to it. The deploy refuses an index whose target has an
active flow that names a prompt, or its role's `_system`, that the index lacks.

**A reader running a step with a prompt:**
1. Take `<role>/_system` and `<role>/<action>` from the index it trusts.
2. Fetch each `path` when first needed. Check `size` and `sha256`, then cache it by its hash: it never changes.
3. Strip the front matter (from the first line `---` to the next) and keep the method part.
4. Send, in this order: the `<role>/_system` method, the `<role>/<action>` method, then the step's brief.
5. Record both sha256 with the run. A run that goes on later loads those texts by hash, from its cache or by the
   path it recorded, whatever the index says by then.

**Logs** name the prompt key, its version and its hash, never its text.

## Who reads the index

Each reader ignores what it doesn't know, so `prompts` changes nothing for one that predates it:
- **Lite gateway:** tamma-brain `crates/tamma-brain-core/src/flow_store.rs:43` (`FlowIndex`, a serde derive
  that ignores unknown fields), `verify_index` at :221, and the 1 MiB cap at :21.
- **Desktop v0.1.69:** tamma-desktop `crates/tamma-workflows/src/flow_store.rs:435-454` reads only `schema`,
  `target`, `channel`, `seq` and `flows`. The app reads the store at startup and every hour, from
  `crates/tammad/src/daemon.rs:357-360`.
- **Brain cells:** read only the keys they know.

The signed envelope has to stay under 1 MiB. With the prompts it is about 57 KB for `desktop`, 61 KB for `lite`
and 106 KB for `brain` (from 1 KB, 4 KB and 50 KB); a test keeps each under a quarter of the cap.

## What can be started

A pull request and a deploy may leave what a person can start as it is, or take whole flows away. Nothing else: no flow
that is switched on, no other active version, no version or prompt of it that is new, changed or gone. Going back to an
older list is refused as well when that makes something startable. In `brain`, a flow with `"<flow>": false` in
[`enabled.json`](../enabled.json) can be merged and changed freely, unless one that is on can start it. In `desktop`,
every flow and every version counts, whatever the switch says. In `lite`, a pack is skipped only when every workflow of
every version of it is named as off; a workflow, pack version or flag that is missing counts as on, and older compatible
pack versions count too. For `brain` and `lite`, a version above the active one is allowed and named. `tools/live_list.py`
says how it compares.

- **A pull request:** the check `startable-flows` (`.github/workflows/live-list.yml`) runs `main`'s tools and only reads
  the pull request. The workflow file itself is the pull request's, so one that changes it could switch it off: such a
  change is named there and every reviewer reads it. The deploy compares the lists again by itself, but not the tools:
  for a change of those, the reviewers are the only guard. GitHub doesn't run the check while there is a merge conflict,
  when a commit message skips it, or before somebody allows it for a fork: no result says nothing. The check names each
  prompt that is new, changed or gone, also one that no flow file names: a flow built into a product may use it, and
  this repository can't tell. That alone refuses nothing. It also refuses a change of what compares, builds or deploys
  the list, non-Python files and subfolders under `tools/`, and any new file in `tools/`, because Python looks there
  before its own library: such a file could take the place of a library's module. Only an edit of an existing plain
  Python file in `tools/` that none of them uses passes.
- **A deploy:** `tools/deploy.py` reads the live index of all three stores before its first write. It builds each one
  again from the commit it names, which must be on main, with that commit's own tools, and compares it whole. When one
  can't be read or built again, isn't exactly that, or something new could be started, nothing is written and every
  store stays as it is. So a change that makes an older commit impossible to build again stops the next deploy.
  Right before the first production write it reads all three again; when one isn't the one it compared, production stays
  as it is for every target. After that each target is written on its own, and only over the index that was compared.
  So a small gap remains between the targets. When a target's index changes there, the deploy stops when it reaches that
  target, and writes none after it. Those it wrote before stay, also when they came after the change.
- **What the hash of a list covers:** the signed list names the size and SHA-256 hash of every flow file and every
  prompt, and a cell only uses a file that matches, so the hash of the list also covers the prompts. Two lists are
  compared with each other, never a list with a flow file: a file can name a range where the list names one version.
- **What a server loads** was compared with the Brain list of commit `70cde46b` once, and nothing differed. That doesn't
  prove everything: it was an own build with a test key and not the published image, so not the real signature check;
  the list was built from this repository and not read from the store; it was one cell for each pool; and no run was
  started.
- **What it doesn't protect against:** somebody who can write to the stores and signs a list on purpose with our key.
- **A deploy that breaks off** writes nothing more. Before the first target is published to production, before each target
  is published (`open`), and after each target finishes (`done`), the deploy writes the state of every target (`waiting`,
  `open`, `done`, with `target`, `seq` and `sha256`) to `production/live-list/state.json` in the stores, beside the mark.
  On a stop that can be caught (`SIGTERM`, `SIGINT` or an exception), it reads back what is live and finishes the report,
  saying for each target what its production has now: `new`, `old`, `unchanged` or `unknown` (`production` in the report).
  The next deploy checks that state first: for any target left `open`, it reads what is live for it and compares against
  that (never against an assumed list), and refuses if it cannot be read. Stores with no state file yet work as before.
  One that lets nothing new start needs no record, so an ordinary deploy can be finished.

A refusal says "Nothing new can be switched on right now" and names what changed.

**One case** can be let through with a record: an annotated tag `live-list/<commit>` on the pull request's last commit.
Its message is `{"commit", "lists", "files", "live", "by"}`. `lists` and `files` are what
`tools/live_list.py --base main --head <commit> --show` prints; `live` has `{"seq", "sha256"}` of each target's live
index; `by` says where the yes was given. It counts for that commit, or the merge of exactly it, for that difference
and that live list. Before it writes any flow, prompt or index, a deploy that uses a record for a list difference creates
`production/live-list/<commit>.json` in each store and reads it back. When it can't, or when one is there, no flow, prompt
or index goes out (an earlier store may already hold the mark). A record whose only difference is guarded files is checked
on the pull request and leaves no mark at deploy time. So a list record is good once, and a deploy that breaks off after
marking it needs a new one. No product reads files under `production/live-list/`: a reader asks for `index.json` and the
paths it names, and never lists a store. It is a note of a decision, not a proof of who made it.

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
can be older than `active`, so a product that falls back below `active` has to check `features` too. A Desktop
that reads `min_desktop` (0.1.70 and later) takes, instead of "not newer than `active`", "`min_desktop` at most
its own version", and so can start a version newer than `active`; `requires` and `features` still apply. A `requires` key it doesn't know counts as not met.
A version it cannot load (its bytes match the index but, say, fail the schema) is skipped and logged; it
never makes the whole index unusable. Bytes that don't match the index are a bad download, not a version
to skip: retry, and don't start that run meanwhile. If none is left,
the flow is unavailable. `choose` in [`tools/deploy.py`](../tools/deploy.py) is the reference.

**Sub-flows**: a run that a flow starts runs on exactly the version the caller's `calls` names, never another. A Brain
cell does so only for a flow that a `sub_flow` stage starts; see `calls` above.
If the product cannot run that one (its `requires`, its `features`, or it cannot load it), it refuses the
sub-flow run; it does not fall back to an older version. `sub_flow_version` in `tools/deploy.py` is the reference.
Every active version's pinned sub-flows are active and runnable wherever that version is. A reader that finds otherwise refuses the start.

**Getting a version**: fetch `path` when first needed, check `size` and `sha256`, then keep it. It never
changes, so a cached copy whose hash matches is always good.

**Runs stay on the version they started on**, including sub-flows resolved at the start. Store id, version
and sha256 with the run and load that version again by id, whatever is active by then.

**Logs** name ids, versions and hashes, never content.

## Deploying

Each target goes to `staging`, is read back and checked, and only then to `production`, which is read back
too. In `staging`, one target failing does not stop the others, and if any staging target fails, `production`
is not touched for any target. In `production`, targets are published one by one; if one fails, none after it
is published, and the run fails.

A deploy refuses to change or drop a version already in the store, and refuses a commit older than the
store's. It deletes nothing, so every prompt text ever listed stays. Re-running a deploy is safe: what is there already is checked and reported as `unchanged`.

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
  (in the `desktop` store, the floor) lacks, `requires` what the pinned Desktop, tamma or tamma-brain engine
  does not meet, `min_desktop` when the version declares one above the floor, and `sub_flows` (only when
  there are any) the pinned sub-flow versions, `<id>@<version>`, that are held back themselves or by one they pin.
  In the `brain` target `switched_off` (only when there are any) has the ids of the flows it starts, at any depth,
  that `enabled.json` has off. Every object written,
  held ones included, is read back.
- `disabled` lists the ids the index read back has off: flow ids, or for Lite workflow ids.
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

# flows

Every Tamma flow definition, for every tier. This is the only place they live. Engines, schemas,
catalogs, validators and runners stay in the product repos.

| Folder | Flows | Checked with | Deployed to |
|---|---|---|---|
| `shared/` | Local flows any Desktop tier can call | Tam-ma/tamma-desktop | `desktop` |
| `local/` | Desktop's Local tier | Tam-ma/tamma-desktop | `desktop` |
| `brain/` | Full | Tam-ma/tamma | `brain` |
| `lite/` | Lite packs. A pack stays one file. | Tam-ma/tamma-brain | `lite` |

A file is `<folder>/<id>/<major.minor.patch>.json`. An id in `shared/` or `local/` has a dot, like
`project.repos.discover`; Desktop loads no other. [`flows.json`](flows.json) describes this layout for
tools. The product repos are public: never copy a definition into their fixtures, pull requests or logs.

## Changing a flow

1. Copy the flow's newest file to the next version and edit the copy. **A version on `main` is
   published: it never changes and is never removed.** Patch for a fix, minor for a compatible addition,
   major for a contract change; the product's checks work out the smallest bump. A rollback is a new
   version with the old content.
2. Run the check. It needs Python 3.10+, git, Node, and .NET 8 (Brain) or Rust 1.89+ (Lite, shared and local;
   tamma-desktop also needs a C compiler). No Docker.
   ```
   git fetch origin
   python3 tools/check.py --tooling brain=<clone of Tam-ma/tamma> --tooling lite=<clone of Tam-ma/tamma-brain> \
     --tooling shared=<clone of Tam-ma/tamma-desktop>
   ```
   Fetch the product clones first; they are not modified. Only tiers with a change need one. `--json`
   prints a report; the exit code is 0 only when every check that applies ran and passed. In the report
   each version is `published` (on `origin/main`) or `new`.
3. For a Brain flow, commit what the new version does with it, and read the difference. See
   [Expected results](#expected-results-of-the-brain-flows).
4. Open a pull request. Branch `flow/<folder>-<id>-<version>`, title
   `<folder>/<id>@<version>: <what changes>`. The first paragraph of the body is the changelog note; a
   Lite playbook also carries its own `changelog`. A `flow/*` branch changes only flow versions and their
   expected results in `expected/brain/`; CI refuses anything else there, and `check.py --branch <name>` does
   locally. The flow editor has a model review the change before it opens the pull request, puts the result in the
   body, and merges for the person once every check is green. Without the editor: one review by someone (or a
   model) other than the author.
5. Merge. CI deploys it to the target's store; there is no other step here.

**Published is not always live.** A version is live only where a running product reads its store. In `flows.json`
each target has `read_by_product`, and a `note` when that is false. Today only Lite's gateway reads its store.
Brain's servers run a pinned image, so a new Brain version reaches the store but not the running servers. No
released Desktop app reads the store yet. Change the field when a product starts or stops reading.

The checks run at the product's released commit (`released` in `flows.json`) and at its `main`. A version
that needs a newer engine than the released one is left out of the released run, which then proves the
older versions still work there. `main` must accept every version. An existing flow always keeps its older
versions; a new flow that needs a newer engine is simply unavailable in older products until they update. When a product releases, move
`released` in a pull request.

Brain flows are also dry-run: each new version, or the newest of every flow when only the tooling changed.
A dry run has to end at `complete`, not at an escalation.
Each flow is run a second time fanned out. The sub-flows those runs start have to be exactly the ones the flow
lists in `requires.flows`, and each listed range has to match a version here.
A new version is replayed against the one before it, and the log says how many steps differ.

Lite packs are also signed into a throwaway store, which tamma-brain then reads with the gateway's own code.

`shared/` and `local/` go through tamma-desktop's `tamma flow check` together, with what is published as
`--against`, so its version rules apply too. Every file has to come back in `checked` with its own sha256 and
no finding. The check prints only codes, ids, versions and pointers, never a value. At `main` the samples in
`examples/flows/` go through it as well; only a sample made for a newer engine may be refused, and only for that.
One clone serves both folders: `--tooling shared=DIR` and `--tooling local=DIR` mean the same.

Every new Brain and Lite version also has to ask for approval of what its steps actually do
(`tools/approvals.py`, against tamma-desktop's action matrix; `--desktop <clone of Tam-ma/tamma-desktop>`, or the
clone `--tooling shared=` names; CI always runs it). A gate approves an action a later step does, unless it takes a
decision. No step does an action before a later step asks to approve it. An AI step that deploys, sends, publishes
or changes secrets has an approval for each such action (one approval covers lower actions of its own matrix group
only), a bookkeeping step Desktop would not run unasked has one too, and an AI step that says it opens, merges, publishes, sends, posts, pushes,
deploys or announces something is a bookkeeping step with that action key, or an approved one. A decline ends the
run as `not_delivered`; nothing runs after it. A key the matrix lacks is a warning, and fails on a gate. The newest
published version of a flow that breaks these rules is listed as a note.

A tier takes flows once its product checks are wired in `flows.json` and `tools/check.py`.

### Expected results of the Brain flows

`expected/brain/<id>/<version>.json` holds what a version does when tamma's engine runs it with a
stubbed client: on protocols v1, v2 and full v3; with every step passing, failing, blocked or denied; with one
step at a time failing or rejecting; with sub-flows; and with each other answer to, and the expiry of, every
question it asks on v3. It lists each directive once, with its texts, limits and options, and each receipt, and
then each run up to the way it ended. Normal runs also have their run events and active-run view. `expected/brain/<id>/cases.json` adds
runs that need particular answers, as the runner's stub steps. `expected/brain/pools.json` has the pools each
version lists.

The run at tamma's `main` compares all of it, for every published version. A difference fails the check, whether
a flow or tamma caused it. A new version of a flow that others start also changes what those do. If the change
is wanted, commit the new results; the difference in the pull request is what to review. The failed CI run has
them as its artifact `brain-results`, as files to copy over `expected/brain/`. `--record` makes the same files locally, but slowly: outside CI only two
runs go at a time. The same check makes sure that every flow tamma starts is here.

CI runs each Brain version in a job of its own, and a version only other flows start in the jobs of those. When a product check ran, the artifact `check-report` holds
`check-report.json` (`tamma.flow-check-report.v1`): `ok`, each job, and `only_results_differ`, which is true when
the only thing wrong is that expected results are missing or different. `results` lists the files in
`brain-results`. Without that artifact, something else
failed. `check.py --json` has the same field.

## Holding a flow back

A flow a person must not start until its rewritten version is live goes in [`held.json`](held.json), the only list
of them:

```json
{"db": {"tier": "brain", "reason": "Being rewritten so it checks what it changes.", "until_version": "1.1.0"}}
```

The key is the id a person starts: a Full flow's id, or for Lite a workflow's `workflow_id` in the newest pack
(not the pack id). `reason` is for the owner and stays here. Clients are only told "being rewritten".
`until_version` is the rewritten version that clears the hold.

Deploy publishes the list as a signed holds document in the Lite store (see [docs/STORE.md](docs/STORE.md#holds)).
Tamma's gateway reads it and refuses those starts on both the Full and Lite routes with `WORKFLOW.NOT_AVAILABLE`.
The flow indexes don't change.

A hold clears by itself once the flow's active version is at `until_version` or above. For Lite, that is the
workflow's own `version` in the newest pack. Deploy then leaves the hold out, and the check prints that the entry
is stale and can be deleted. `active_versions` in [`tools/held.py`](tools/held.py) is the one place that decides
the active version.

The check fails when a held id isn't in its tier, when an id is in both tiers (the gateway holds by id alone), when
`reason` is empty or longer than 200 characters, or when an entry added or changed here has an `until_version` that
isn't above the active version, because then it holds nothing. A `flow/*` branch can't change the list.

`lite-research` is held at `999.0.0` to test the refusal live. It only reads, so holding it breaks nothing. Remove
it by hand once the test is done.

## Calling other flows

A flow names the flows it starts in `requires.flows`, by id and version range. An id means a flow of the
same tier, or else a shared one; a shared id is used in no other folder. Brain flows do not call shared
flows by id yet. Lite's `spawn` names playbooks in the same pack, and a
playbook that a person can start is in one pack only.

## Deploying

See [docs/STORE.md](docs/STORE.md) for the store contract, the reader rules and the deploy report.

## Reviewing the catalog in Lawh

`tools/flow_review.py` builds the owner's review of the flow catalog: one section and one decision per job,
with each job's Local, Lite and Full definitions side by side. It reads the catalog, the action matrix and the
17 Local definitions from a clone of Tam-ma/tamma-desktop, and the Brain, Lite and `expected/brain/` files from
this repository at `HEAD` (`--flows-repo` and `--flows-ref` change that). It needs Python 3.11+, or 3.10 with
`tomli`.

Build the trace bundle and the pages:
```
python3 tools/flow_review.py --desktop <clone of Tam-ma/tamma-desktop> \
  --capture-traces --out review/out/pages --split-by-area
```
The bundle goes to `review/out/trace-bundle.v1.json` and the pages to `review/out/pages`, one per area plus the
hub. `review/out/` is not committed. `--trace-bundle <file>` reuses a bundle instead of building one.

The pages show a dry run of each flow that has one, labelled as a dry run: the runner with a stubbed client, so
nothing was executed. A Full flow's dry run is its recording in `expected/brain/<id>/<version>.json`, for the
newest version in `brain/<id>/`. A Lite playbook's is `<dir>/<workflow id>.jsonl` given with `--lite-dry-runs <dir>`,
the output of `tamma-brain-flows run dry-run --definition lite/reference/1.3.0.json --workflow <id>`; those files
are not committed. No real runs exist yet, and a dry run never counts as one.

Save the decisions people answered in Lawh as JSON (one file per page is fine), then sync the status:
```
python3 tools/flow_review.py --desktop <clone> --sync-status answers-1.json --sync-status answers-2.json
```
That rewrites [`review/status.yaml`](review/status.yaml) from the answers and the traces; commit it. A job is
`done` only when its approval is answered and decided in Lawh and every tier has a real run.

The Lawh project `tamma`, the page slugs `flow-catalog-review` and `flow-catalog-review-<area>`, and the
decision keys `job-<job id>` must not change: the answers in Lawh are keyed by them. `--publish` and
`--publish-by-area` publish the pages with the Lawh CLI.

Its tests need the Desktop clone in `TAMMA_DESKTOP_DIR`; without it they skip, and in CI they fail.

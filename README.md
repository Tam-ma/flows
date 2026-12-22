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
tools. This repository is public, and so are the product repos. Definitions live only here: never copy one into
a product repo's fixtures, pull requests or logs, which read them from the stores. Anything pushed, written in a
pull request or printed in a CI log here is public too: no secrets, tenant data or machine paths.

## Changing a flow

1. Copy the flow's newest file to the next version and edit the copy. **A version on `main` is
   published: it never changes and is never removed.** Patch for a fix, minor for a compatible addition,
   major for a contract change; the product's checks work out the smallest bump. A rollback is a new
   version with the old content. A Brain flow's `name` is its title in the Full catalog: 1 to 256 characters,
   with no line break or other control character, or the check fails (the gateway would leave it out).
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
   Lite playbook also carries its own `changelog`. A `flow/*` branch changes only flow versions, their
   expected results in `expected/brain/`, and the new versions' lines in `engine-needs.json`; CI refuses anything else there, and `check.py --branch <name>` does
   locally. The flow editor has a model review the change before it opens the pull request, puts the result in the
   body, and merges for the person once every check is green. Without the editor: one review by someone (or a
   model) other than the author.
5. Merge. CI deploys it to the target's store; there is no other step here.

**Published is not always live.** A version is live only where a running product reads its store. In `flows.json`
each target has `read_by_product`, and a `note` when that is false. Lite's gateway reads its store, and so does
Desktop from v0.1.69, at startup and every hour. Brain's servers run a pinned image, so a new Brain version reaches
the store but not the running servers. Change the field when a product starts or stops reading.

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

The same check holds every new Brain and Lite version to the parts of the detail standard a rule can see
(`tools/standard.py`; each finding starts with its rule). A Brain spec is read from `customProperties` and from an
`InitCatalogFlow` activity's `specJson`, as tamma reads it, and a finding names a stage that a route or a read points
to by its position, never by what the file wrote:
- `understand`: a step that changes something outside the repository (deploy, infra, DNS, databases, access,
  secrets, releases, publishing, sending) has an earlier step that reads that same target (the environment, the
  database, the forge, the tracker or the messages), or a sub-flow `understand-*` or `preflight-*`. A step's name
  does not count, only what it can read.
- `verify`: every acting step, merges, pushes and sends included, has a later step that reads the same target: a send
  is read back. On the web only a fetch counts, never a search. Undo stages neither need nor give one. Lite is left
  out until it has a tool that reads a remote.
- `failure`: each step that changes production, data, access, money or releases has an `on_fail` to an undo stage.
  Full flows without one are a warning: they retry and escalate until they use the on-fail feature (engine 4). Every
  Full route is held to engine 4's rules (Tam-ma/tamma#792), on every stage: the goto names a later undo stage
  (`only_on_fail`); an undo stage has no `on_fail`; no undo block is unreachable; no `on_revise_stage` crosses between
  normal and undo stages; no stage reads a stage of another undo. Our standard, stricter than the engine, also gives
  an undo stage with an `action_key` `proof_kind` `action_done`.
- `result`: each step says what it produces and when it is done, in fields the products already read: a Full work step
  has `proof_kind` and `acceptance_checks`, a review vote `acceptance_checks`, a Lite stage `acceptance_checks` and a
  product the engine checks (`requires.documents`, tests, lint, a verify gate, children or a git action that changes
  something). A check of one word, or one that only repeats the step's title, says nothing. A stage that only calls a
  sub-flow (`sub_flow`) states neither: its sub-flow's steps do.
- `promises`: what a flow's name or description, or a step's title or brief, says it does (opens a pull request,
  merges, publishes, sends, files an issue, deploys, rolls back, rotates, pushes, ...) a step on the success path can
  do; an undo stage does not count. Whether a step changes anything is read from its actions and tools, never from
  other words: a step whose only output is a document changes nothing.
- `approval` (a warning): a Brain bookkeeping step whose action Desktop asks approval for at run time, with no earlier
  gate for it. From Full's engine 4 an action that comes back still needing approval ends the run.

A new version fails on any of them; warnings, and the findings of the newest published version of each flow, are
notes.

A step sees an earlier step's output only when Desktop passes it, and today Desktop passes only the issue cycle's: the
plan to tester, implementer, repairer and reviewer steps, the test spec to implementer steps, and the last review to
the implementer that answers it and to the next review (`tools/step_outputs.py` has the exact rule). Any other step
that reads an earlier step's output gets nothing on a real Desktop, and that includes a verify step's written report:
Desktop gives a reviewer its own test output, not the report. [`review/step-reads.json`](review/step-reads.json) records what each step of each Brain
version reads, read by hand; a version without one is judged by its briefs' wording, which catches only some. The
check notes each step of a new Brain or Lite version that reads an output a real Desktop would not pass it, and the
Brain dry runs note it for the order their steps really ran in. A step's own `reads_stages` and what is read by
hand or inferred stay apart: Desktop forwards declared stages, only those are passed, and anything else a step
reads is still a finding. Desktop 0.1.69 (tamma-desktop#1056) forwards a Brain step's declared `reads_stages`, and
the pin to it set `READS_STAGES = True` in `tools/step_outputs.py`: a new version with a finding fails the check,
and a published version's findings stay notes.

A tier takes flows once its product checks are wired in `flows.json` and `tools/check.py`.

### Expected results of the Brain flows

`expected/brain/<id>/<version>.json` holds what a version does when tamma's engine runs it with a
stubbed client: on protocols v1, v2 and full v3; with every step passing, failing, blocked or denied; with one
step at a time failing or rejecting; with sub-flows; and with each other answer to, and the expiry of, every
question it asks on v3. It lists each directive once, with its texts, limits and options, and each receipt, and
then each run up to the way it ended. Normal runs also have their run events and active-run view. `expected/brain/<id>/cases.json` adds
runs that need particular answers, as the runner's stub steps; a case's `"$inputs"` are the flow inputs it starts with. `expected/brain/<id>/cases/<version>.json`, when there is
one, takes its place for that version: a catalog version reports its results in `report`, which a coded version refuses. `expected/brain/pools.json` has the pools each
version lists.

The run at tamma's `main` compares all of it. A difference fails the check, whether
a flow or tamma caused it. A new version of a flow that others start also changes what those do. If the change
is wanted, commit the new results; the difference in the pull request is what to review. The failed CI run has
them as its artifact `brain-results`, as files to copy over `expected/brain/`. `--record` makes the same files locally, but slowly: outside CI only two
runs go at a time. The same check makes sure that every flow tamma starts is here.

### What CI runs, and when

CI bills by the minute, so each run does what the change needs and no more:

- A draft PR gets the structure check alone (paths, publishing rules, tests). The rest runs when it is ready for review.
- Each tier whose flows or expected results changed gets one product job. It builds the product once at each commit
  and runs all of that tier's checks from that build. A change to a pin (`flows.json`, `engine-features.json`), to
  `enabled.json`, or to the checks' own code (`tools/check.py` and what it uses: `CHECKER` there) runs every tier. Docs, review pages, the
  tests and other tooling run no product build.
- Of the Brain versions, only those whose runs could differ run (`brain_versions`): the changed versions, those
  whose expected results changed, and every version that starts one of their flows. The checker's own changes run
  all of them.
- The Windows job runs when `tools/` or `tests/` changed.
- Once a week (and on demand, from the Actions tab, e.g. before a new cell image goes live) everything runs against each product's newest `main`, for a
  product whose `main` moved since. That run keeps tamma's built runners and each version's run events in the
  Actions cache, by the runner's bytes and the code that starts the runs, so a version is run again only when one of
  those or the version changed. A PR checks Brain against the tamma `main` that run last saw, and reuses what it kept.

When a product check ran, the artifact `check-report` holds
`check-report.json` (`tamma.flow-check-report.v1`): `ok`, each job, and `only_results_differ`, which is true when
the only thing wrong is that expected results are missing or different. `results` lists the files in
`brain-results`. Without that artifact, something else
failed. `check.py --json` has the same field.

## Prompts

`prompts/<role>/_system.md` is a role's system text, and `prompts/<role>/<action>.md` one of its actions. A role is
lowercase words joined by `_`, an action lowercase words joined by `-`. Each file starts with front matter: `version`,
and optionally `variables`, `enableTools` and `maxTokens`. The texts came from tamma's
`apps/tamma-elsa/src/Tamma.Api/Prompts`; this is now where they live, and CI publishes them to every store with the
flows ([docs/STORE.md](docs/STORE.md#prompts)).

To change one, edit the file and raise its `version`. Unlike a flow version, the file itself changes: the store keeps
every text it ever published, so a run that recorded an earlier one still finds it. The structure check
(`tools/prompts.py`) checks names and front matter, that every `{{variable}}` is listed and every listed one used,
64 KiB at most, no secret, credential or machine path (documentation placeholders such as `/home/user/` or
`example.com` are allowed), and a `_system.md` for every role.

The rules every role shares are written once, in `prompts/_shared/system-rules.md`, and copied after the role's
identity line into each `_system.md`. That file has no front matter and is never published. The check fails a
`_system.md` whose method part does not hold the method part of the rules byte for byte, and any other file in
`prompts/_shared/`. To change a rule, edit the rules file, copy it into every `_system.md`, and raise each one's
`version`.

Tamma's server parses the replies of many of the copied prompts, so a copied prompt keeps its reply. A rewrite may
reword its method, move its inputs and reply below the standalone line, or add a field beside the old ones with its own
values. [tests/fixtures/prompt-replies.json](tests/fixtures/prompt-replies.json), taken from the 128 copied actions,
records for each: every field path in its JSON samples, fenced or inline and outside input blocks
(`issues[].severity`); each path's allowed values where a sample lists them (`"major|minor"`); and the backticked
values that prose names on a line about a reply field (`` `labels` holds one of `flaky`, … ``). The tests fail when a
recorded path is gone, a path's allowed values change, or such a prose value is dropped or a new one added. A value
named only in prose is checked for the prompt as a whole, not per field.

Tamma publishes the replies it parses, per role and action, in its reply-field list. A copy sits at
[contracts/tamma/reply-fields.v1.json](contracts/tamma/reply-fields.v1.json); `reply-fields.pin.json` beside it records
the tamma commit it came from and its sha256, and the check refuses a copy that does not match. For each role/action
the list covers, [tools/reply_fields.py](tools/reply_fields.py) compares the prompt's largest JSON sample with each of
the cell's shapes: required fields missing, field types, values the prompt allows that tamma does not, values tamma
refuses, and what the cell's `askFor` names among the matched shape's fields. A field required only `when` another
has some value counts where the prompt allows that value, item by item through a list; one with `orElse` is met by
the other field. Tamma's readers ignore fields a shape lacks, so a prompt may state more. A cell with no shapes reads
no fields; one with shapes needs a JSON reply even when its text is also used. Any difference fails the check. Both checks
apply to every prompt: the baseline above keeps each copied prompt's reply, including those the list covers. To move the pin, copy the file from the new
tamma commit and update the commit and sha256 in the pin.

A file may hold the line `## Standalone input and reply` once. Above it is the method part, which is all the engines
send to a step; from it on are the input blocks and the reply format, for callers that are not flows. A file
without that line is all method. A method part may use only `{{role}}` and `{{conventions}}`, and has no
`[name]…[/name]` input block and no reply format: no "Reply with", "Respond with" or "Output" line, no "return only
JSON", no "in this format" or "of this shape", no field rules or JSON sample, and no format for "your final" summary.
A system text may say "Reply with exactly the output the task specifies.", which defers to the task. A flow stage
names a prompt as `"prompt": {"role": …, "action": …}` (from engine 13). The engines send the role's `_system` and
then the action, so a stage may name only an action that exists and whose method part passes, and whose role's
`_system` passes too. A prompt that any published flow version names cannot be removed or renamed, active or not:
a product may fall back to an older listed version. Today every `_system` text passes, and so do the actions
written in that shape: `dba/dry-run-database-change`, `orchestrator/settle-review`, `researcher/investigate-code`,
`reviewer/review-tests`, `sre/verify-service-health` and `support/intake-report`. The other actions, copied from
tamma, still carry their inputs and replies in the method part; splitting them comes next.

A Full cell (tamma engine 13) leaves out every flow version that names a prompt it cannot use, and every version
that calls one of those through a sub-flow. The structure check and the deploy refuse the same first, naming the
prompt or stage and each version a cell would leave out. For every prompt in the index: its object's path is exactly
`prompts/<role>/<action>/<sha256>.md` or `prompts/<role>/_system/<sha256>.md`, with the object's real lowercase
sha256; the object is 1 byte to 64 KiB and its `size`; its first line is `---`; and some text is left to send. For
every Brain stage that names a prompt, the role's `_system`, the action and the longest brief the stage can be sent
with come to at most 127 KiB, and that brief alone to at most 64 KiB. The products allow 128 KiB; the gateway adds a
watermark of a few hundred bytes to the step text, so the check keeps 1 KiB spare. A text counts as the cell sends it:
no front matter, nothing from the standalone line on, no space around it. The longest brief is the brief (or the title, when the
brief is blank or a fill), plus " (Revision round N.)", at most 21 bytes, where a revise round can come back to it.

Lite's gateway (tamma-brain engine 6) has the same bounds for a Lite stage, held to 127 KiB here too, but reads otherwise, and the check follows
it for Lite packs: a text keeps its leading space and line ends, front matter is optional, and the step's own part is
the stage's compiled brief with the working agreements block. A workflow is offered only when each stage it can reach,
its spawned children's included, fits with the least brief it can have, so the check counts that: the brief for an
issue titled `x` on a first attempt, and the shortest block. An index entry Lite may not list (a bad name, path, hash
or size) makes the gateway refuse the whole index, which the message says.

A change to prompts alone runs the structure check and the tests, no product build: the products' checks read flow
files and pins, never a prompt.

## Engine features: when a version becomes active

A version may use what the engines don't have yet. It is merged and stored like any other, but it becomes
`active` only once the release its target is checked against (`released` in `flows.json`) has everything it
needs. Until then the newest version that can run stays active, and the deploy report lists the held-back
version under `held`, with what it waits for.

**Desktop features.** Brain, shared and Local flows run their steps on Desktop. The features Desktop is adding
are in [`engine-features.json`](engine-features.json), each with the Desktop version that brings it (`null`
while there is none). `desktop` is the release that brings it to the Brain runs Desktop drives. An optional
`desktop_local` is the release whose own shared and Local flows have it, when that differs (`null`: none yet;
missing: the same as `desktop`). 0.1.69 has `reads_stages`, `for_each` and `on_fail` in Brain runs only, so those
three features have `desktop_local: null`: a shared or Local version that uses them stays held, and only what
shared and Local flows may use has to be in the released Desktop's flow schema.

| Feature | What | A version uses it when it has |
|---|---|---|
| `step-outputs` | a step reads earlier steps' outputs | `reads_stages` |
| `plan-approval` | an approval shows the full plan, bound to its hash | (no field yet: declare it) |
| `subflow-call` | a step calls a sub-flow by id and exact version, passes it inputs, and later steps read its output (no Desktop release has all of it yet) | `workflow_id` with `version` (Brain: also `sub_flow`, or a shared flow in `requires.flows`) |
| `for-each-target` | a step repeats per target | `for_each` |
| `on-fail-route` | a failed step goes to another; undo stages | `on_fail`, `only_on_fail` |
| `routes` | Full's routing: a step reports a declared result, a person picks a named choice | `routes`, `result`, `choices` on a catalog spec's stage (Brain only; Local and shared take no routes yet) |
| `step-report` | Full engine 8: a step sends the closed values its `output` declares | `output` on a catalog spec's stage (Brain only) |
| `hash-lock` | Full engine 8: a step reports the hash of what it made; a gate's answer is for that hash | `hash` or `binds` on a catalog spec's stage (Brain only) |
| `open-wait` | Full engine 8: a gate or an ask waits until the person answers | `timeout` on a catalog spec's stage (Brain only); an ask's `timeout` inside `routes` is not looked for |
| `seats` | Full engine 10: a review by several roles, who vote (the client declares `seats`) | `seats` on a catalog spec's stage (Brain only) |
| `for-each-flows` | Full engine 11: a child flow per target (the client declares `for_each_flows`) | `for_each` and `sub_flow` on one catalog spec stage (Brain only) |
| `file-issue` | Full engine 12: a step files deferred work as an issue (the client declares `file_issue`) | (no field: a `file_issue` call is a value, so declare it) |
| `stage-prompts` | Full engine 13 and Lite engine 6: a stage names a stored prompt, `prompt` {role, action} (the client declares `stage_prompts`) | `prompt` on a catalog spec's stage (Brain), or a `prompt` field anywhere (shared and Local). Lite's own engine table (`field:StageDef.prompt`, engine 6) covers Lite |
| `calls-and-fill` | Full engine 9: exact calls without a model, texts the client fills, questions the client keeps (the client declares `calls_and_fill`) | `call`, `after`, `questions_from`, or a `fill` brief or question on a catalog spec's stage (Brain only); an ask's `questions_from` inside `routes` is not looked for |

A version declares the ones it uses:
- **Brain**: `customProperties["tamma:needsEngine"]`, a list of feature ids. tamma's schema allows other keys
  there.
- **shared and Local**: [`engine-needs.json`](engine-needs.json), `{"shared/<id>@<version>": ["step-outputs"]}`.
  Desktop's schema refuses unknown fields, so the file itself can't say it. A version's line is added with
  the version and never changes afterwards.
- **Lite** needs none: its steps don't run on Desktop.

The check fails on an unknown feature id, and on a new version that uses a feature (by the fields in the
table, `detect` in the registry; a field set to `null` or `false` does not count, and a `stages.` path is looked
for on a catalog spec's stages only) without declaring it. A new feature is a new entry in the registry, with its
fields once the products have agreed them.

**Engine versions.** Full and Lite say in their own catalogs which engine added each field: tamma's activity
catalog lists `spec_fields_added` per engine, tamma-brain's catalog has `engine.features`. A new version has to
declare `requires.engine` at least as high as every field it uses needs; the product check reads the tables
from the product clone. A Brain version using `reads_stages`, for example, needs `>=3`: an older cell drops the
field without a word. A Brain or Lite version whose `requires` the released tamma or tamma-brain does not meet
is held back the same way. `reads_stages` in a Brain catalog spec also has to follow Full's rules: only on
`work` and `review_vote` stages; ids of letters, digits and `. _ - :`, at most 64 characters; no gate, itself or
repeats; at most 8; and a later stage only when revise steps (not a gate's) lead back within `max_revise_rounds`.
A version that uses routes follows the routing rules below instead. A field set to `null` or `false` counts as
not used, as in tamma.

**Routes (Full engine 5).** A Brain catalog spec that has `loops`, `outcomes`, or a stage with `routes`, `result`,
`choices` or `finally: true` routes its run itself. tamma's author docs are in its `flows/brain/README.md`
("Routing"). `tools/routes.py` applies tamma's checker to every new such version, word for word, so a mistake
shows before the product check, without .NET: closed route keys, a route for every result and choice, targets
that exist, a `loop` on every way back (a person's choice too), `reset` and `retry` only on a person's choice, undo
stages reached only by `failed`, `denied` or `timed_out`, every stage reachable and able to end the run, no
`failed`, `blocked` or the like completing the run unless a person picks it, no stage that changes something
reading a stage the run can skip or whose approval can be refused (undo and `finally` stages too), no named
choices on an undo gate, no `max_retries` above 0 next to `on_fail` (leaving it out means 2, so write `0`; tamma
takes `-1` too), and no `hash_changed`, `depth_limit` or `next_flow` yet. A route object, an `ask`, its `choices`
and a `retry` may not name a field twice; elsewhere the last of two counts, as in tamma. A spec tamma cannot read
(a wrong type, an unknown loop field, a number as text) is refused whether or not it uses routes, and so is a
`tamma:catalogSpec` that is neither an object nor a JSON string. A spec written on the `InitCatalogFlow` activity is
checked too, an object value as its JSON. A spec that also uses a field of engine 6 to 11 (`sub_flow`, `for_each`, `inputs`, `hashes`, a loop
without `max`, a stage's `when`, `output`, `hash`, `binds`, `timeout`, `call`, `after`, `questions_from`, `seats` or `pass`, a `fill` brief or
question, an ask's `timeout` or `questions_from`, or a route's `next_flow`) is checked only by tamma's own checker,
in the product check. Such a version declares `requires.engine` `">=5"`, and the `routes`
feature when a stage sets `routes`, `result` or `choices` to a value.

**What the targets have.** `targets` in `engine-features.json` pins what each target's released commit offers:
Desktop's version and engine API version, tamma's engine, and tamma-brain's engine and gateway. A version whose
`requires` the pinned release does not meet is held back too, in every target. A deploy has no product clone, so
it reads these; the product checks make sure they match the `released` commits, and fail if the catalog, engine
table or Desktop file they read is gone. When a product releases, move `released` and its pin in the same pull
request. That is what makes a held-back version active.

A Desktop feature can become supported only in a change that also moves Desktop's `released` in `flows.json`,
whether its Desktop version is lowered, a feature is added, or the release pin moves. The check of that commit
then also requires the feature's fields (`detect.desktop`) in the released Desktop's flow schema. A feature
with no field yet, like `plan-approval`, has only the release rule.

`tests/fixtures/active-baseline.json` freezes which version was active for every flow when this came in; a test
makes sure those versions still activate the same way.

## Turning a flow off

[`enabled.json`](enabled.json) is the one place that says whether a person may start a flow. It has a section per
index target, and each maps the id a person starts to `true` or `false`:

```json
{"brain": {"db": false}, "lite": {"lite-coding": false}, "desktop": {}}
```

- **Ids:** a Full flow's id under `brain`; a Lite workflow's `workflow_id` in the newest pack under `lite` (not the
  pack id); a shared or Local flow's id under `desktop`.
- **A missing section or id is true.** Today the file lists only flows that are off.
- **Deploy** copies the flag into the signed index entry, next to `active` (see
  [docs/STORE.md](docs/STORE.md#the-index)). The products refuse new starts of a flow that is off: the cells for
  Full, the gateway for Lite.
- **To open a flow,** change `false` to `true` in a pull request, with proof that it runs. Nothing computes the
  flags, and nothing lifts one by itself.
- **The check** fails a flag that isn't `true` or `false`, a section that isn't a target, and an id no flow has.
  For Lite that is a workflow in neither the newest pack version nor the one deploy makes active (a newer one can
  be held back), so typos are caught. A `flow/*` branch can't change the file, except to add a `false` line for
  the new id it publishes: the Brain flow it is named for, or a new workflow in the Lite pack it is named for.
- **A flag that moves** is listed by the check (`opens` or `closes`). Any change to `enabled.json` runs every
  product check, so a Full flow that opens goes through the Brain checks.
- **A Brain or Lite flag that opens** (set `true`, or its line removed), and a new flow id that isn't `false`, need
  an entry in [`review/status.yaml`](review/status.yaml), with `reviewed: true`, for each version that becomes
  active: the newest Full version the pinned tamma can run, or the workflow's own `version` in every Lite pack
  deploy makes active. When all its versions are held, the newest one. Flags that are already on are not touched;
  if a pin move changes the version one runs and that version has no entry, the check gives a note.

`review/status.yaml` records which flow versions were reviewed, and nothing else:

```yaml
schema: tamma.flow-reviews.v1
reviews:
  - flow: brain/research       # <tier>/<id>; for Lite, the workflow id
    version: 1.1.0
    reviewed: true
    reviewer: gpt-6.3-astra    # the reviewing model's id
    date: 2026-12-22
```

(The file itself has no comments.) Each entry has exactly these five keys; the flow version must be in the repo,
the date real, and there is one entry per flow and version. Entries are only added at the end: a change that
edits, removes, reorders or inserts one fails. A `flow/*` branch can't change the file. Grades, findings and notes don't go in it.

The flows off today are those that need what the released app or cell lacks. Full: a tool the released Desktop's
Brain executor doesn't take, a bookkeeping step (`tracker_action`), a step `skill`, git action keys Desktop blocks,
or an earlier step's output Desktop doesn't pass in a flow that acts on production, data, access, money or
releases. Lite: every playbook that released Desktop runs standalone (all but issue-to-pr, bugfix-fast and
parallel-feature), where a step edits files, runs commands, or needs an earlier step's output. desktop-coding,
desktop-issue-cycle and desktop-debug stay on: only their `file_issue` path breaks, and it's being fixed.

The Brain dry runs refuse every call type that the released gateway's or Desktop's protocol file doesn't list
(`known_calls` in `tools/brain_scenarios.py`). A flow that sends one fails the check unless it is off.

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

The Lawh project `tamma`, the page slugs `flow-catalog-review` and `flow-catalog-review-<area>`, and the
decision keys `job-<job id>` must not change: the answers in Lawh are keyed by them. `--publish` and
`--publish-by-area` publish the pages with the Lawh CLI.

Its tests need the Desktop clone in `TAMMA_DESKTOP_DIR`; without it they skip, and in CI they fail.

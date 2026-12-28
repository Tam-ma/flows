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
   expected results in `expected/brain/`, the new versions' lines in `engine-needs.json`, the `known-findings.json` entries of the Brain versions they replace (taken out, nothing else) and the `procedure-steps.json` entries of the new Brain versions (added, nothing else: a `by_procedure` mark still needs its key switched on in `procedures.json`, which a flow branch can't change); CI refuses anything else there, and `check.py --branch <name>` does
   locally. The flow editor asks a model for a review before the pull request opens; the pull request holds
   the result, or the reason a person gave for going on without a review, and the editor merges once every
   check is green.
   That review does not replace the three reviews of
   [AGENTS.md](AGENTS.md): before any merge, with or without the editor, all three are finished and passed for
   the exact commit. Until the editor waits for them, the pull request is opened
   and merged without it.
5. Merge, always with a merge commit, never by rebasing: the check counts each first-parent state of `main` as "was live".
   CI deploys it to the target's store; there is no other step here.

**Published is not always live.** A version is live only where a running product reads its store. In `flows.json`
each target has `read_by_product`, and a `note` when that is false. Lite's gateway reads its store, and so does
Desktop from v0.1.69, at startup and every hour. So do Brain's servers. Change the field when a product starts or stops reading.

The checks run at the product's released commit (`released` in `flows.json`) and at its `main`. A version
that needs a newer engine than the released one is left out of the released run, which then proves the
older versions still work there. `main` must accept every version. An existing flow always keeps its older
versions; a new flow that needs a newer engine is simply unavailable in older products until they update. When a product releases, move
`released` in a pull request.

Brain also has `next` in `flows.json`: a commit of tamma's `main` after `released`. While the pin stays where the live
cells are, a Brain version whose `requires.engine` is above the pin's engine goes to `next`, and so does every version
that calls one of them by the version `subflows/lock.json` pins (a caller runs where its sub-flow does). Those versions'
tamma validator tests, dry runs and scenarios run at `next`, and `--record` records them there. The other runs leave them
out, so they cannot change the other versions' results. `next` never makes a version active: it stays held by its
engine and the feature table, as before, and a deploy never reads `next`.

Which commit a version is compared at depends on the `main` being checked (`--main`; in a pull request, the tamma main
of the last passing run of main, and in the weekly check tamma's newest main). When that main is older than the pin,
the pin's run compares the other versions, and `next` compares the later ones. When that main is newer than the pin
but does not contain `next`, main's run compares the other versions, and `next` the later ones. When that main contains
`next`, `next` has no run, and main's run compares every version, the later ones too. When `released` moves to `next`
or past it, `next` changes nothing: the pin then checks those versions like any other. `next` has to be on tamma's
`main`, and either come after `released` or be behind it: a `released` that has neither relation to `next` (one off
main, say) stops the check until one of the two moves. CI's `brain-runners` job builds the runner at `next` beside the
others, from the same checkout of tamma's main, when a version needs it.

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
  is read back. On the web only a fetch counts, never a search. A `git_action` push, open_pull_request or merge
  `call` is checked whatever its action's level: a later forge or git read, or a later step that lists the call's stage in `reads_stages`, names
  the fields of the result Desktop saves for it (`commit`; `remote` after a push; `remote`, `pull_request`, `number` and
  `url` after a pull request; `merged` after a merge) in its brief or checks, as whole names, and whose failed route
  asks or goes to a stage (a `goto`, also with a `loop` and `else`). An explicit `routes.failed` wins over `on_fail`,
  as in tamma's RouteFor: `on_fail` counts only when `routes.failed` is absent, so a `failed` that halts, ends or
  escalates fails the rule whatever `on_fail` says (the `delivery-result` feature). Undo stages neither need nor give one. Lite is
  left out until it has a tool that reads a remote.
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
- `reach`: a step that names an earlier step's output gets it. In Brain, a brief that names an earlier stage by its
  id (an id with `_` or `-`, or any id in backticks or quotes) lists it in `reads_stages`. In Lite, a template that
  names an earlier stage needs that stage to declare `requires.documents`, and one that gets or works from the plan,
  the test report, the review or the patch needs a stage that can run before it to produce that document; each
  document named after the verb is checked on its own.
- `read_tools`: a step asked to read pull requests, issues or tickets (one named by number too), or web links,
  remote pages and literal http(s) URLs (a short table of verbs and objects in `tools/standard.py`) has
  `forge_read`, `tracker_read` or `web_fetch` in its allowed tools. Making one ("open a pull request"), "pull
  request" as a noun, a sentence that says not, and review feedback the step is given (an earlier step collected it,
  or the step reads earlier output) are no ask.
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

**A new Lite pack** repeats every playbook, changed or not. What a playbook breaks that is exactly as in the pack version
before it isn't new, so it is listed as a note (`as in <version>`), like a published version's. In a playbook that did
change, everything fails, except a step that reads an output it doesn't get when that step and its finding are as before.

A tier takes flows once its product checks are wired in `flows.json` and `tools/check.py`.

### Expected results of the Brain flows

`expected/brain/<id>/<version>.json` holds what a version does when tamma's engine runs it with a
stubbed client: on protocols v1, v2 and full v3; with every step passing, failing, blocked or denied; with one
step at a time failing or rejecting; with sub-flows; and with each other answer to, and the expiry of, every
question it asks on v3. It lists each directive once, with its texts, limits and options, and each receipt, and
then each run up to the way it ended. Normal runs also have their run events and active-run view. `expected/brain/<id>/cases.json` adds
runs that need particular answers, as the runner's stub steps; a case's `"$inputs"` are the flow inputs it starts with, and its `"$capabilities"` what the client declares besides. `expected/brain/<id>/cases/<version>.json`, when there is
one, takes its place for that version: a catalog version reports its results in `report`, which a coded version refuses. A case sets only receipt keys the
engine reads for that stage (`receipt.result` only on a stage with `seats` or one with results but no declared output;
with `output.result_from` it is `receipt.report.<result_from>`, and `receipt.report` holds only declared fields with
values their `enum` lists), and no run of a case ends its reply in `output_invalid`
unless the case's name says `output_invalid` (tools/cases.py). `expected/brain/pools.json` has the pools each
version lists.

Since tamma#817 a version's own `tamma:pools` decide where it may start, and the runner runs it in the desktop
pool when it lists it, else in saas: a pool refusal is the flow's own mistake and always fails the check. A version
with `customProperties["tamma:subflow"]` is only for other flows: the runner lists it under `children`, a dry run
of it alone ends as `not_a_root`, and it has no results of its own; it runs inside the flows that start it.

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
and optionally `variables`, `required`, `enableTools` and `maxTokens`. `required` lists the variables without
which the prompt makes no sense: tamma's SaaS server (from #827) stops a step that leaves one blank before calling the
model, and Desktop and Lite ignore the line. A prompt lists one only when every tamma step that uses it sends it, with
the call sites in `tests/fixtures/required-variables.json`. The texts came from tamma's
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
the other field. Tamma's readers ignore fields a shape lacks, so a prompt may state more, except where a shape says
`"extraFields": "refused"`: there any other field gets the reply refused. A cell with no shapes reads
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
written in that shape: `dba/dry-run-database-change`, `devops/implement-hosting`, `orchestrator/decide-acceptance`,
`orchestrator/decide-escalation`, `orchestrator/settle-review`, `orchestrator/summarize-conversation`,
`researcher/investigate-code`, `reviewer/review-tests`, `sre/verify-service-health`, `support/intake-report` and
`tester/quarantine-test`, and every action written new for
`developer`, `senior_developer`, `dba`, `devops`, `tester` and `tech_writer` since. The other actions, copied from
tamma, still carry their inputs and replies in the method part; splitting them comes next.

A Full cell (tamma engine 25) leaves out every flow version that names a prompt it cannot use, and every version
that calls one of those through a sub-flow. A cell also sets aside the versions that are not for its pool before
it checks sub-flow calls, so a caller whose pinned child is not for one of its pools is left out in that pool. The structure check and the deploy refuse the same first, naming the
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

**Before you merge a prompt change,** go through this list:

- [ ] The file's `version` is raised.
- [ ] The reply is the same, or every reader of it takes the new one.
- [ ] Does the change alter who is asked, what is checked, or what a step may do? Then it needs a flow review too: a review
  of each flow version that names the prompt, by another model than the author's. The check only prints which reviewed
  versions name a prompt that changed ("The review record"); it doesn't stop the change.

A change to prompts alone runs the structure check and the tests, no product build: the products' checks read flow
files and pins, never a prompt.

## Steps shared across tiers

When the same steps run in more than one tier, such as Brain `desktop-coding` and Desktop's local `adl.coding`, their text has one source: `steps/<name>.json`. It lists the two or more flow versions that use it (`targets`) and, for each shared stage id, the role, the stored prompt and the brief. Every file under `steps/` is such a source. `tools/steps.py` (run by `check.py`) makes sure that each target in the tree has a stage for every shared step, with that role. Its brief must start with the shared brief; only the tier's own text follows, such as what it reports and where it routes. It must name that prompt. A prompt that can't yet be sent as a step's method (`tools/prompts.py`) may be left out until it can, but a target never names another one. A shared brief holds no braces: a placeholder is the tier's own text.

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
| `delivery-result` | Desktop saves a push, open_pull_request or merge call's result (`commit`, `branch`, `remote`, `pull_request`, `merged`) as its stage's result, for a later step that reads it (no Desktop release has it yet) | a stage whose `reads_stages` names such a call's stage (found by `tools/features.py`; Brain only) |
| `calls-and-fill` | Full engine 9: exact calls without a model, texts the client fills, questions the client keeps (the client declares `calls_and_fill`) | `call`, `after`, `questions_from`, or a `fill` brief or question on a catalog spec's stage (Brain only); an ask's `questions_from` inside `routes` is not looked for |
| `release-publish` | Full engine 16: a step sends a `git.release.publish` call, which publishes a release at an exact tag and commit (the client declares `release_publish`; no Desktop release has it yet) | a stage's `call` or `after` that sends it (found by `tools/features.py`; Brain only); its version also needs `requires.engine` `>=16` (checked against tamma's engine table, which must name the call at the released pin) |
| `pr-delivery` | Engine 18: a step merges the run's own pull request on the code host at the checked head (`git_action merge_pull_request`), or waits for a pull request's checks in one step (`tracker_action forge.pr.checks.wait`) (the client declares `pr_delivery`; no Desktop release has it yet) | a stage's `call` or `after` that sends either (found by `tools/features.py`; Brain only); its version also needs `requires.engine` `>=18`, which the check enforces |
| `preview-teardown` | Full engine 18, Desktop 0.1.71: a step sends a `preview.teardown` call, which removes only a preview environment Desktop recorded creating, by the id the create step reported, filled into its one param `environment_id` (the client declares `preview_teardown`; no Desktop release has it yet). Once a Desktop release has it or the pinned tamma is at engine 18, the pinned engine table must name the call | a stage's `call` or `after` that sends it (found by `tools/features.py`; Brain only) |
| `read-only-steps` | Full engine 17: a stage with `read_only` true, whose model turn the client holds to reading (no Desktop release has it yet) | `read_only` on a catalog spec's stage (Brain only) |
| `refusal-flows` | Full engine 22, Desktop 0.1.72: a flow a disputed refusal of a coding run starts, `requirement-question` or `tool-availability`; the cell sends codes and Desktop adds the texts (the client declares `refusal_flows`; no Desktop release has it yet) | (no field: such a flow declares it; Brain only) |
| `read-only-tracker-read` | A `read_only` step that reads the tracker. Desktop doesn't hold a read_only step to reading yet (tamma-desktop#1174; no Desktop release has it) | a stage with `read_only` true and `tracker_read` in `allowed_tools` (found by `tools/features.py`; Brain only) |

A version declares the ones it uses:
- **Brain**: `customProperties["tamma:needsEngine"]`, a list of feature ids. tamma's schema allows other keys
  there.
- **shared and Local**: [`engine-needs.json`](engine-needs.json), `{"shared/<id>@<version>": ["step-outputs"]}`.
  Desktop's schema refuses unknown fields, so the file itself can't say it. A version's line is added with
  the version and never changes afterwards. A version that needs a newer Desktop than its features say
  declares it there: `{"shared/<id>@<version>": {"features": ["step-outputs"], "min_desktop": "0.1.70"}}`
  (`features` may be left out). The check fails on a `min_desktop` lower than its features need.
- **Lite** needs none: its steps don't run on Desktop.

The check fails on an unknown feature id, and on a new version that uses a feature (by the fields in the
table, `detect` in the registry; a field set to `null` or `false` does not count, and a `stages.` path is looked
for on a catalog spec's stages only) without declaring it. A new feature is a new entry in the registry, with its
fields once the products have agreed them.

**Engine versions.** Full and Lite say in their own catalogs which engine added each field: tamma's activity
catalog lists `spec_fields_added` per engine, tamma-brain's catalog has `engine.features`. A new version has to
declare `requires.engine` at least as high as every field it uses needs; the product check reads the tables
from the product clone. A Brain version using `reads_stages`, for example, needs `>=3`: an older cell drops the
field without a word. A version that can end with a code a coded flow honours only from an engine on
declares that engine too: `install_requested` needs `>=23`, because `desktop-coding` honours it from there. These codes
are the `coded_rules_added` of tamma's catalog at the released commit, `next` and main, taken together; a note names the
commit when the released one lacks a code, and the check fails when none of them can be read. A Brain or Lite version whose `requires` the released tamma or tamma-brain does not meet
is held back the same way. `reads_stages` in a Brain catalog spec also has to follow Full's rules: only on
`work` and `review_vote` stages, a stage with `call`, a `sub_flow` stage and a gate that shows a filled text or
questions; ids of letters, digits and `. _ - :`, at most 64 characters; no gate without `questions_from`, itself or
repeats; at most 8; and a later stage only when revise steps (not a gate's) lead back within `max_revise_rounds`.
A version that uses routes follows the routing rules below instead. A field set to `null` or `false` counts as
not used, as in tamma.

**Calls.** A new Brain version also declares at least the engine of every call its steps make, as `call` or in `after`:
`tracker_action tracker.issue.comment` needs `>=14`, `forge_action forge.pr.comment` `>=21`. The structure check reads
these from [`contracts/tamma/call-engines.json`](contracts/tamma/call-engines.json), a copy of the `since_engine` of each
call in tamma's catalog at the released commit, `next` and main together. A key without one has its type's, and a call
the table does not have fails, so none passes unchecked. So does a call under the type it had before it moved, from the
engine of the move on: `tracker_action forge.pr.comment` is a `forge_action` from engine 21. In a published version each
is a note. A change of either Brain pin needs the table written again, with a fetched tamma clone:
`python3 tools/call_engines.py --tamma DIR`. The product check compares it with tamma's catalogs, and notes what tamma's
main has added since.

**Routes (Full engine 5).** A Brain catalog spec that has `loops`, `outcomes`, or a stage with `routes`, `result`,
`choices` or `finally: true` routes its run itself. tamma's author docs are in its `flows/brain/README.md`
("Routing"). `tools/routes.py` applies tamma's checker to every new such version, word for word, so a mistake
shows before the product check, without .NET: closed route keys, a route for every result and choice, targets
that exist, a `loop` on every way back (a person's choice too), `reset` and `retry` only on a person's choice, undo
stages reached only by `failed`, `denied` or `timed_out`, every stage reachable and able to end the run, no
`failed`, `blocked` or the like completing the run unless a person picks it, no stage that changes something
(a tool beyond read, grep and glob, a sub-flow, or a call other than a verify_gate and the keys that change nothing,
a known `project_probe` among them) reading a stage the run can skip, a `when` included, or whose approval can be
refused (undo and `finally` stages too), no stage whose questions or filled texts need such a stage, read or not,
no `reads_stages` next to `sub_flow` (a sub-flow names its own in `sub_flow.reads_stages`), no named
choices on an undo gate, `accepts_open_findings` (engine 23) only as `true`, only on a `goto` or an `end`, and only
where a person picks the route (a choice of an ask, or the route of a gate's own choice, an `else` there included;
never in `on_fail`), no `max_retries` above 0 next to `on_fail` (leaving it out means 2, so write `0`; tamma
takes `-1` too), and no `hash_changed`, `depth_limit` or `next_flow` yet. A route object, an `ask`, its `choices`
and a `retry` may not name a field twice; elsewhere the last of two counts, as in tamma. A spec tamma cannot read
(a wrong type, an unknown loop field, a number as text) is refused whether or not it uses routes, and so is a
`tamma:catalogSpec` that is neither an object nor a JSON string. A spec written on the `InitCatalogFlow` activity is
checked too, an object value as its JSON. A spec that also uses a field of engine 6 to 11 (`sub_flow`, `for_each`, `inputs`, `hashes`, a loop
without `max`, a stage's `when`, `output`, `hash`, `binds`, `timeout`, `call`, `after`, `questions_from`, `seats` or `pass`, a `fill` brief or
question, an ask's `timeout` or `questions_from`, or a route's `next_flow`) gets only that reach rule, the
sub-flow reads rule and the `accepts_open_findings` rules here, on the routing graph tamma builds for those fields;
the rest is tamma's own checker's, in the product check. Such a version declares `requires.engine` `">=5"`, and the
`routes` feature when a stage sets `routes`, `result` or `choices` to a value. The entries of tamma's engine table for a
field on a route, or for a shape of the spec, are checked here as well. A version that uses one declares at least the
engine it says: an ask with a `timeout` or a loop without `max` 8, an ask with `questions_from` 9, a `next_flow` 10, a
`for_each` with a `sub_flow` 11, an ask with `answers` 15, a delivery whose `revise` route comes back to it with nobody
asked 20, `accepts_open_findings` 23, and a `nothing_to_do` route on a stage whose `call` is the `git_action` `commit` 24
(on any other stage that is a name the flow gave a result).

One route rule is this repository's own, on every new version that declares `requires.engine` `">=22"` or higher: an
ask with `"answers": "orchestrator"` needs at least one choice the Orchestrator can pick in some state of the run, as
tamma decides it from engine 22 on. Ending the run, `abort`, a `retry` with `attempts`, a `reset`, a loop without `max`, an undo
stage, a choice with `accepts_open_findings` and a second try of a call that changes something are always the
person's, so an ask with nothing else does without `answers`.

**What the targets have.** `targets` in `engine-features.json` pins what each target's released commit offers:
Desktop's version and engine API version, tamma's engine, and tamma-brain's engine and gateway. A version whose
`requires` the pinned release does not meet is held back too, in every target. A deploy has no product clone, so
it reads these; the product checks make sure they match the `released` commits, and fail if the catalog, engine
table or Desktop file they read is gone. When a product releases, move `released` and its pin in the same pull
request. That is what makes a held-back version active.

**The Desktop floor.** `targets.desktop.floor` is the oldest Desktop the `desktop` store serves, at most the pinned
release, and `floor_engine` its engine API version; no product commit is checked for them. That store's `active` is
for the floor (its features and its engine), so an app that reads only `active` stays on what it can run. Each of its versions has `min_desktop`, the oldest Desktop that runs it: the
newest `desktop_local` among the features it uses or declares, at least the floor, or a higher one it declares.
Desktop 0.1.70 and later pick the newest version whose `min_desktop` they meet (docs/STORE.md, "Choosing a
version"). Moving the floor up is what makes such a version active for every app. Brain and Lite have no floor:
Brain runs are held for the pinned release.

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
- **A flow that others start:** Full refuses to start a flow while one it starts, at any depth, is off. So a Brain
  version stays held while that is so, and an older one without that flow stays active ("Engine features"). Opening
  the flow that is off can therefore also make a newer version of its callers active.
- **Naming what comes with it:** when a change to the file lets in a version of another flow, one of its commit
  messages has the line `Activates: brain/<flow>@<version>`, and the check fails without it. That holds too when the
  version still waits for a Desktop feature, since the release then activates it with nothing left to change here.
  A flow whose every version starts the off flow asks for nothing: its active version stays the same.
- **To open a flow,** change `false` to `true` in a pull request, with proof that it runs. Nothing computes the
  flags, and nothing lifts one by itself.
- **The check** fails a flag that isn't `true` or `false`, a section that isn't a target, and an id no flow has.
  For Lite that is a workflow in neither the newest pack version nor the one deploy makes active (a newer one can
  be held back), so typos are caught. A `flow/*` branch can't change the file, except to add a `false` line for
  the new id it publishes: the Brain flow it is named for, or a new workflow in the Lite pack it is named for.
- **A flag that moves** is listed by the check (`opens` or `closes`). Any change to `enabled.json` runs every
  product check, so a Full flow that opens goes through the Brain checks.
- **No version is switched on without a review of its exact content.** Each version that a change makes active needs an
  entry in [`review/status.yaml`](review/status.yaml) with `reviewed: true` and the `sha256` of that version's content,
  or the check fails. See "The review record" below.

The flows off today are those that need what the released app or cell lacks. Full: a tool the released Desktop's
Brain executor doesn't take, a bookkeeping step (`tracker_action`), a step `skill`, git action keys Desktop blocks,
or an earlier step's output Desktop doesn't pass in a flow that acts on production, data, access, money or
releases. Lite: every playbook that released Desktop runs standalone (all but issue-to-pr, bugfix-fast and
parallel-feature), where a step edits files, runs commands, or needs an earlier step's output. desktop-coding,
desktop-issue-cycle and desktop-debug stay on: only their `file_issue` path breaks, and it's being fixed.
desktop-triage is switched off until the app can name the issue a run is about.

The Brain flows `git-commit-push` and `repo-hygiene` stay off for good: Desktop's local flows of the same names
replace them, and Brain will call those by id once a call for running a shared local flow exists. Neither gets a
new Brain version. The Lite playbooks `lite-git-commit-push` and `lite-repo-hygiene` follow when the shared local
versions are published.

The Brain dry runs refuse every call type that the released gateway's or Desktop's protocol file doesn't list
(`known_calls` in `tools/brain_scenarios.py`). A flow that sends one fails the check unless it is off.

### The review record

`review/status.yaml` records which flow versions were reviewed, and nothing else:

```yaml
schema: tamma.flow-reviews.v1
reviews:
  - flow: brain/research       # <tier>/<id>; for Lite, the workflow id
    version: 1.1.0
    reviewed: true
    reviewer: gpt-6.3-astra    # the reviewing model's id
    author: claude-opus-5-6    # the id of the model that wrote this version
    date: 2026-12-22
    sha256: 0a1b...            # of the exact content reviewed
    prompts: none              # or each prompt it names: researcher/_system@5 researcher/investigate-code@2
  - flow: brain/research       # pulled for a problem
    version: 1.1.0
    withdrawn: true
    date: 2026-12-24
    sha256: 0a1b...
```

(The file itself has no comments, and a `sha256` is all 64 digits.) `python3 tools/review_status.py brain/research 1.2.0`
prints the entry to add; only the two models are left to fill in. The `sha256`:

- **Full, shared and Local:** the sha256 of the version's file, the same one the signed index has.
- **Lite:** the sha256 of the playbook alone: its object in the pack, as JSON with sorted keys and no spaces. A pack is
  published whole, so with the pack file's hash one changed playbook would ask for a new review of every other. The
  pack's shared `orc` (which providers each role uses) is outside the hash.

`prompts` lists each prompt the version's steps name in `prompt`, with its role's `_system`, at the version the
review saw. Prompts are not in the hash, so a changed prompt fails nothing: the check prints each one that changed since
the review (`was version 2 at the review and is now 3`).

**`reviewer` and `author` are only a record.** The check refuses an entry where one is missing or both are the same. It can't
tell who really reviewed a version or who wrote it: whoever adds the entry vouches for both.

**A withdrawal** takes back a version that was pulled for a problem. It is of the content, so it ends the review of every
version of that flow with the same content (a rollback copy and what it copies), and only a later review lets that
content run again. A
withdrawal switches nothing off: do that too, and the check prints a withdrawn version that still runs.

Each entry has exactly the keys of one of these two kinds; the flow version must be in the repo, the date real, and the
same content can't have two reviews in a row. The entries from before `author`, `sha256` and `prompts` lack them. They
stay as history, but don't let a version be switched on: a later, whole entry for the same flow and version does. Entries
are only added at the end: a change that edits, removes, reorders or inserts one fails. Grades, findings and notes
don't go in it.

**When the check asks for an entry.** It builds the index deploy would build, before and after the change, and compares
the versions that run of each flow that is on. One that runs only after the change, or with other content, needs its
entry, whatever made it active:

- a flag set to `true` or its line removed (also for the callers that waited for that flow), or a new flow that isn't
  `false`. When all versions of such a flow are held, its newest one needs the entry;
- a new version of a flow that is on. While the version is held, the check gives a note instead, and the change that
  releases it fails without the entry;
- a pin or a feature in `engine-features.json` that lets a held version in. `research` 1.2.0, for example, is on and
  waits for `routes`: the change that marks `routes` as in the pinned Desktop fails without a review of 1.2.0;
- anything else that makes a version active, such as closing a flow that the newer version starts.

Which versions run is wider than the index's `active`:

- every version some Desktop from the floor up would pick counts. A shared or Local version therefore needs its entry
  when it is published, also when its `min_desktop` is a release still to come. For Full, an older Desktop that lacks a
  feature is given an older version, and that one counts too;
- so does each version that one of these starts: the exact pin of a `sub_flow` stage, and for a flow only named in
  `requires.flows` the newest version in range, in the caller's pool.

What already ran, unchanged, asks for nothing.

**An urgent way back needs no entry.** Content that was already live passes: the same version active again (a flag, a
pin or a feature pointed back), or a new version whose content is an earlier one's, without `version`,
`tamma:flowVersion` and `tamma:rollbackOf`. Each version of another flow that it starts must have run already too, or be
reviewed. The check then prints `same content as x.y.z`, with the commit. One changed step is other content,
and needs a review. The check finds out itself what was live: it goes through the commits `main` has been at (first
parents, so never a state inside a merged branch), builds each one's index as above, and looks for that content among the
versions that ran there of the flows that were on. `tamma:rollbackOf` proves nothing here. States from before `enabled.json`
and the pins, or whose index can't be built by today's rules, don't count. Of those
commits only the ones a deploy published count, by the deployments the Deploy workflow records on GitHub. A commit that
never had a deploy, such as one a rebase merge put on `main`, was never live. When the records can't be read, or a
deploy ran and left no result, the check says so and `main`'s history decides alone, so a way back is never stopped by it.

Two things can't come back this way and need a normal review: content that is withdrawn, under any version number; and
a version with no whole entry of its own (from before reviews existed), unless it was live immediately before the version
being rolled back. When the flow is off, that is the version that ran last, or the one before it.

**A change after the review.** A version can change until it is published. An entry is only for the content it was
written for, so after a change the check fails until a review of the new content is recorded (change the entry the pull
request itself adds: only those on `main` are fixed).

**`flow/*` branches** can't change the file. So one can publish a version of a flow that is off, or a version that is
still held, but not a version that would be active at once: that version goes through another branch, with its entry in
the same pull request. There is no exception for the flow editor. A copy of a version that was live needs no entry, so
a `flow/*` branch can publish one.

**What it does not check:**

- who really reviewed or wrote a version (above);
- the prompts a version names, beyond printing which changed, and a Lite pack's `orc`. A prompt that no step names in
  `prompt`, such as one the engine picks itself, isn't listed either;
- a flow that a shared, Local or Lite flow starts while that flow is off: it isn't counted as running;
- an older version that a product falls back to because it can't load the newer one, or because a Full cell or Lite
  gateway runs an older engine than the pin. No lowest engine is recorded for those, so covering it would ask a review
  of every superseded version each time a flow is switched on.

### Switching on: the keys a flow makes Desktop run

A Brain cell or Lite's gateway sends each step's exact calls to Desktop, which runs them. When a flow is switched on
(its flag goes from `false` to `true`, or a new flow id isn't `false`), or a flow that is on gets a new version, the
check ([`tools/action_keys.py`](tools/action_keys.py)) refuses a key the pinned Desktop release can't run. Desktop
keeps its own refusal too. Switching a flow off is never refused, and flows already on are not checked again.

**A version's keys**, as `<type>:<key>`:
- **Brain:**
  - a bookkeeping stage's `action_key`, which tamma sends as a `tracker_action`;
  - a stage's `call`, and each of a work stage's `after` (engine 14);
  - a `verify_gate`, as one `verify_gate:<check>` per check;
  - the keys of each Brain sub-flow version it pins.
- **Lite:** each workflow's `exact_calls`:
  - a `git_action`'s `action_key`;
  - a `verify_gate`'s `required_checks`;
  - an `mcp_tool` as `mcp_tool:<server>.<tool>`.
- **Not counted:** a shared or Local flow's actions. Desktop's own check refuses an action the app lacks.

**What Desktop can run** comes from [`action-keys.json`](action-keys.json):

```json
{"schema": "flows.action-keys.v1",
 "desktop": {"repository": "Tam-ma/tamma-desktop", "path": "<the file in Desktop's repo>",
             "commit": "<Desktop's released commit, as flows.json pins it>", "sha256": "<of that file>"},
 "coded_flows": {"from": "<tamma commit and file>", "flows": ["git-commit-push", "..."]}}
```

- **The Desktop key file.** Desktop ships it from 0.1.70 at `crates/tammad/contracts/brain-call-keys.v1.json`,
  tested against its own dispatch code. `desktop` pins it, and its copy goes at `action-keys.desktop.json`, so moving
  the pin changes only those two files. `path` is relative to Desktop's repository, with no `.` or `..` part.
  - **Read closed:** schema `tamma.brain-call-keys.v1`, source `tamma-desktop`, and each list: `call_types`,
    `unsupported_call_types`, `git_action_keys`, `verify_gate_checks`, `tracker_action_keys` (strings) and
    `mcp_tools` (`{"server", "tool"}` pairs). A wrong or missing one fails the check, and so does a field the check
    doesn't know, so a new restriction can't be passed over: teach `tools/action_keys.py` it first.
  - **Per flow:** any list can also come as `<list>_by_flow`, `{"<flow id>": [...]}`. A flow it names uses that
    list, any other flow the general one. A key is judged with the flow that sends it, so a sub-flow's with the
    sub-flow. Nothing in the check names a flow.
  - **What it runs:** a call type in the flow's `unsupported_call_types`, or not among its `call_types`, is
    refused. A `git_action` is checked against `git_action_keys`, a `verify_gate` check against
    `verify_gate_checks`, an `mcp_tool` against `mcp_tools` as a server and tool pair, and a `tracker_action`
    against `tracker_action_keys`. A `file_issue` or `provider_turn` call has no key list. Every call's type is
    checked, even one with no key; a keyed call with no key, or with malformed checks, runs nowhere. An `mcp_tool`
    pair is compared as a pair.
  - **What waits for 0.1.71:** a gate whose `human_approval_action` is `handoff.person_done`, and a call on an
    earlier stage's list (`params.items`, Desktop's `data_calls`), are refused outright: they need a later Desktop
    key file that lists them, whose new field this check will refuse until it is taught it. The published-documents
    store is the tracker key `tracker.doc.publish`, which `tracker_action_keys` covers.
  - The structure check compares the copy with the pin's sha256. The pin's commit has to be the Desktop commit that
    `flows.json` releases against, so the keys move with the release.
  - The product check, at that commit, compares the copy with Desktop's own file.
- **Until then** (`desktop` is `null`): a key is runnable only if a flow that is on already uses it, as the base of
  the change has it. Two flows switched on together cannot vouch for each other.
- **The versions that count**, for both the flow being switched on and the flows already on: a Brain or Desktop
  flow's newest version and the one deploy makes active (a newer one can be held back), and a Lite workflow in its
  newest and active packs. A change that moves the pin is judged by the Desktop file it pins.

**Coded flows.** Some Brain flows run tamma code that sends keys their flow file doesn't show; for example,
RepoGitPolicy does this for `git-commit-push` and `repo-hygiene`. `coded_flows` lists them: tamma's
`RootWorkflows` and `ChildWorkflows` in `BrainCellBridgeService.cs`. The Brain product check, at tamma's released
commit, fails if the list leaves one out.
- With no Desktop key file pinned, a coded flow, or a flow that pins one as a sub-flow, cannot be switched on and gets
  no new version while on.
- With one, Desktop's file says what it runs for each flow (`call_types` or `call_types_by_flow`), and a coded
  flow's file keys are checked like any other flow's. There is no refusal list of coded flows of its own.
- Coded flows that are on today stay on.

We chose this over a key list per coded flow kept here from tamma's code. Such a list would be a second copy of the
code, and no check could compare it with what the code sends. It would also drift as tamma's main moves ahead of
the pin. Desktop is the one that has to run the keys, so its file is the right place to say what each flow may
use, and refusing until it is pinned is the safe default.

### The tools a Brain step may list

Desktop resolves a Brain step's `allowed_tools` before the step runs (tamma-desktop `brain_tools.rs`,
`resolve_step_tools`): a harness tool or an action of its action matrix. A name it marks `no_tool_yet`, or one it
does not know, stops the step. It exports what it accepts as `crates/tamma-workflows/flows/brain-allowed-tools.v1.json`.
[`brain-tools.json`](brain-tools.json) pins that file at the Desktop release `flows.json` releases shared and local
flows against (repository, path, commit, sha256), and [`brain-tools.desktop.json`](brain-tools.desktop.json) is its
copy. Every Brain version added may list only names in the copy's `accepted_names`. Versions published before are left
as they are. A change of the Desktop pin brings the new release's copy with it, and at the released commit the product
check compares the copy with Desktop's file (`tools/brain_tools.py`).

### Stage fields, and the facts kept beside a flow

A Brain step carries only the fields tamma's `CatalogStageSpec` knows: from engine 17 tamma refuses a version with
any other. [`contracts/tamma/stage-fields.json`](contracts/tamma/stage-fields.json) lists them at the tamma commit
`flows.json` releases Brain flows against, with `known`, the published versions that already carry another field
(none). Every Brain version, whatever engine it declares, keeps to the list, and at the released commit the product
check reads the list from tamma again (`tools/stage_fields.py`). It may have a `later` (none today), which names the
fields a later tamma commit adds, each with the engine that adds it. A version may carry one only when its
`requires.engine` is at least that engine, so the brain target's pinned engine holds it; at tamma's main the product
check finds each of them in `CatalogStageSpec`. A `read_only` step (engine 17) holds to tamma's rules for it: a work or
review_vote step with no approved action, whose tools are only `read`, `grep`, `glob` and `bash`, and from engine 18
(Tam-ma/tamma#853) also `git_read`, `forge_read` and `tracker_read`.

A fact this repository keeps about a step therefore goes beside the flow. [`procedure-steps.json`](procedure-steps.json)
says, by flow, version and stage id, which step runs an approved action by the project's recorded procedure
(`by_procedure`: the action) and which later step confirms its live result (`confirms`: that step's stage id), and
which step checks something (`held`: its results that say the check held, separated by spaces). The approval checks
read it (`tools/standard.py`); a published version's facts never change, except that held marks may be added to it;
the file is not deployed (`tools/procedure_steps.py`). [`procedures.json`](procedures.json) says which actions may be
done by a recorded procedure at all.

### Gate choices and output fields

These rules hold for every Brain version (`tools/client_rules.py`), because of what a client does with it:

- **A choice that approves.** On a gate with a `human_approval_action`, tamma marks each choice whose route is `next`
  as an approval of that action (`approves: true`, Tam-ma/tamma#895). So only a choice whose id is a yes may route
  `next` there: `accept`, `add`, `approve`, `create`, `file`, `go`, `post`, `publish` or `run`. Any other id fails, a
  refusal or not. A "no" after which the run goes on uses a `goto`. A new yes id is added to `YES` in that file. A gate
  without a `human_approval_action` asks a question and is not concerned.
- **A refusal's name.** On any gate, a choice that routes `next` is not named `reject`, `no`, `cancel`, `abort`, `stop`,
  `edit`, `change`, `deny`, `ask-later` or `ask_later`, in any letter case. Desktop up to 0.1.73 ignores `approves` and
  takes such an answer for a refusal, which needs no verified plan. Give such a choice another id.
  On purpose, a `goto` is not covered: `brain/scope-change` 1.1.0's `reject` goes forward to the step that posts the
  rejection. It is a real refusal, a person can always say no, and that step re-checks the hash before it posts.
- **What a step's `output` declares.** Desktop refuses a step before it runs when its fields break these:
  - Each field of `output.local` has `max_chars` (1 to 10,000), `max_items` (1 to 100) or both. Do not use `sections` or
    `documents`: no client supports them.
  - `status`, `data`, `files`, `full_json_path` and `data_omitted_inline` are not field names in `report` or `local`;
    `summary` is one in `local` only; and no name is in both.
  - The caps of `output.local` together, `max_items` (or 1) times `max_chars`, summed, are at most 64 KiB (65,536): that
    is all Desktop keeps of a step's output. A list without `max_chars` adds nothing to the sum, as in Desktop, because
    nothing says how long its entries are. The step still fails when it runs if its saved output does not hold every
    local field whole, so give a list whose entries can be long a `max_chars` too.

### Route-walker rules

`tools/standard.py` walks where a Brain version's routes can take a run (`tools/walk.py`, read as tamma's `EdgesOf`
reads them) and holds every version to these rules: `stops` (a stage a person may refuse routes denied, on a way
that goes on or stops), `acceptance` (no successful end goes round the acceptance gates), `nothing` (a run ends as
nothing_to_do only after a step that looked and decided, with nothing changed), `unknown` (a check routes an unknown
result itself), `question` (a filled gate question fits the client's cap), `orchestrator` (the choices only a person
may make), `merge` (a merge comes only after a passed wait for the run's own pull request's checks) and `draft`
(a post Desktop cannot make yet ends honestly). Desktop 0.1.70 runs only the `tracker_action` key `file_issue`;
any other `tracker.` key, a key standing for one (`labels.write`, `triage.mark`, `triage.unmark`, `split.create`),
`forge.pr.comment` and `forge.pr.review.comment` end `blocked("tracker_action.unsupported")`. On a stage whose own
`call` is such a post (a stage that posts by `action_key` has no routes of its own and is not held to it), the
blocked result goes by a plain goto to a later stage, the report, from which no way, by any route or a person's
choice, reaches the post again or a stage that may post (a call, an `after` call, an `action_key`), read the tracker
or forge back, or run a sub-flow. That the report keeps the exact text and where it was meant to go as a draft file,
gives the reason and says Tamma did not post it is wording, which the review checks. The newest
published version of each flow is held to them too: each finding it has is listed in
[`known-findings.json`](known-findings.json) by flow, version, stage and rule, and an entry that no longer occurs
fails (`tools/known_findings.py`). A rule that cannot read a spec's shape reports that at the stage `spec`.

They need Desktop's action matrix, so `check.py` runs them only with `--desktop <tamma-desktop clone>` (CI has one);
without it, it says they were skipped. Only Brain versions are walked: a shared or local flow is a Desktop flow,
whose stages route by `on` to `complete`, `escalate`, `next` or a step, with no asks, gates, loops, outcomes or
Orchestrator answers for these rules to read. Lite playbooks have rules of their own.

The rules read structure, not words, with these limits:
- A step that checks something is a live check (`confirms`) or one marked `held` in `procedure-steps.json`; a step
  that neither marks is not held to the `unknown` rule, whatever its results are called.
- An Orchestrator choice forward winds the run up when the stage it goes to decides nothing and either changes
  nothing and goes straight to the end, or is off the run's own way (only a choice or a failure leads to it) and
  leads only to the end. A choice forward to a stage on the run's own way that changes something counts as going
  on, even when that stage then ends the run.
- `changes` reads a stage as the engine does for calls, `action_key` and approved actions (a read-only call changes
  nothing), and reads its tools by the matrix: a tool whose action only reads changes nothing. A sub-flow call
  changes something only when the version `subflows/lock.json` pins for the caller has a stage that does, through
  the sub-flows that version calls; a pin it cannot read counts as a change, as the engine counts every sub-flow.
- On its own `denied` route a step that is one action (not an AI turn, with one `action_key`, call or approved
  action, and no `for_each` or `sub_flow`) changed nothing: a person refused its action, so it never ran. This holds
  only the first time the run leaves it: once the run comes back to it by a loop or a retry, its denied route follows
  a change. A step earlier on the way that changed something still counts, and so does a `failed` route, which may
  come partway. The `acceptance` rule's declined ends do not use this exemption.
- The `orchestrator` rule holds only the choices the engine lets the Orchestrator pick: tamma's AskWaitOf and
  KeepsGoing (CatalogFlowPolicy.Routes.cs:451-455 and :463-474 at 74cb1fb) offer halt, end, escalate, a goto to an
  undo stage or to one that may run nothing, and a capped goto whose else does not keep going to a person only.

`infra.apply`, `infra.apply.production` and `dns.apply` can delete or replace what is live. A step that runs one by
procedure is reachable only through an earlier plan step that saves the tool's plan with its hash, reads it in
machine-readable form (`terraform show -json`, or the provider's change set) and declares the result `removes` when
anything would be deleted or replaced, or when the plan cannot be read in full. Its `removes` route is a question
only a person answers (no `answers`), listing what would be removed, and none of its choices, nor the plan step's
failures, leads on to the apply: while `infra.destroy` is off, a yes ends the run with the plan handed over. The plan
step always runs (no `when`, `for_each`, `sub_flow` or `finally`). The run does not come back to the apply, or go on
from such an apply to one of another action, without passing a plan step again, and an undo or finally step never runs one. The apply step checks the saved plan's hash and
applies exactly that plan. The structure check holds the route rules (`removal_gap` in `tools/standard.py`); the
plan's reading and the hash are in the step briefs, and review reads them.

## Calling other flows

A flow names the flows it starts in `requires.flows`, by id and version range. An id means a flow of the
same tier, or else a shared one; a shared id is used in no other folder. Brain flows do not call shared
flows by id yet. Lite's `spawn` names playbooks in the same pack, and a
playbook that a person can start is in one pack only.

### Shared sub-flows

A part that repeats across flows, like review-and-fix or open-pr-and-wait-for-checks, is a sub-flow of its own:
its own id and versions, declared inputs and outputs, tests and a page. A flow calls it from a step instead of
copying its steps. [`tools/subflows.py`](tools/subflows.py) has the rules; `check.py` runs them.

**`tool-availability` waits for the person without a deadline**, and has no route for one. The engine refuses a
`timed_out` route on a wait without a deadline, so the flow cannot carry it unused. A version that sets a deadline has
to route it to `report_not_available`, which ends as `not_available`; `tests/test_tool_availability.py` holds a copy
with a deadline to that.

**A call** is the agreed format: a step's `sub_flow` (Brain and Desktop) or an entry of its `spawn` (Lite) with
`workflow_id`, `version`, `inputs` and, optionally, `reads_stages`. `version` is exact (`1.2.0`) or a range
(`^1.2`, `^1.2.0`, `~1.2`, the ranges tamma-brain takes). `inputs` are values written in the flow, never ones a
run fills in: each is a string with no `{{` or `}}`, a number, `true`/`false`, or a list of those. No object, so
neither a key nor a reference like `{"from_stage": ...}` can carry a run's value. In Brain and Desktop the id is
also in `requires.flows`, at the same version.

**`requirement-question` waits for the person without a deadline.** Only they can answer what it asks, or leave it open,
so time passing decides nothing and the flow has no route for it.

Lite takes only what its released engine takes: tamma-brain's `SpawnDef` refuses any key it lacks. Today (engine 4)
that is `workflow_id`, `role`, `label` and `version`; `reads_stages` comes with engine 5 and `inputs` with engine 6.
Until then a Lite spawn with either key fails, and a Lite sub-flow declares no inputs. The released engine is the
pin `targets.lite.engine` in `engine-features.json`, the one every engine check reads, so moving that pin moves
these rules too. `LITE_SPAWN_FIELDS` in `tools/subflows.py` lists the engine each key came in. CI's Lite check at the
released commit fails when tamma-brain's catalog disagrees with either. A Lite step calls a sub-flow through `spawn` only.

Brain takes `sub_flow` from engine 6 (Tam-ma/tamma#798), and the check applies its rules as tamma does:
- A `sub_flow` stage runs no step of its own. It is `work` or `bookkeeping`, and has none of `skill`,
  `allowed_tools`, `recommended_tier`, `brief`, `acceptance_checks`, `output_schema`, `proof_kind`, `action_key`,
  `human_approval_action`, `human_approval_question`, `on_revise_stage`, `result` or `choices`. It has no
  `reads_stages` (use `sub_flow.reads_stages`) and is not `only_on_fail` or `finally`.
- `version` is `x.y.z`, `^x.y.z` or `~x.y.z`. It has at most 16 inputs, each one line of text, at most 500
  characters, with no `{` or `}`.
- A child's first stage (undo and `finally` stages aside) is a step of its own, not a gate, an approval or another
  `sub_flow`. A child declares no `escalated` or `halted` outcome.
- There are no cycles, and at most three levels: the flow a person starts, its child, and that child's child.
- No `on_revise_stage` goes back over a `sub_flow` stage (`stage 'X': on_revise_stage cannot go back over a stage
  with sub_flow`): that would run the child again without anyone asking. A flow that needs this uses routes.
- An approval inside a child takes only a person's explicit answer; an automatic answer may only decline
  (tamma's `CatalogAnswerRules`, ported as `answer_rule` and `answer_allowed`). tamma doesn't refuse such a child,
  so the check lists each approval in a pinned child as a note.

A new version fails the check when:
- the flow it calls is not here (in its tier; a Local flow may call a shared one; a Lite child is in the pack);
- no version of it fits the range, or the version is neither exact nor a range;
- it passes an input the sub-flow does not declare, leaves out one it requires, or passes one that is not fixed;
- the sub-flow declares no inputs and outputs, or `requires.flows` does not list the call or pins it otherwise.

The same in a published version is a note. `requires.flows` alone, as Brain's fan-out uses it, needs only the
first two.

**The engine of a caller.** A version's `requires.engine` is at least that of every flow version it starts, offers
(`next_flow`) or sends a disputed refusal to (`refusalRoutes`, a `flow:<id>` target), and of what those start in the
same run. A cell applies a flow's rules by the engine that version itself declares, so a lower one would lose them without a word.
- A flow a `sub_flow` stage starts counts at the version the lock pins. For any other, a Brain cell picks the newest
  version in range that runs in its pool, whatever the lock says. So the highest engine of the versions in range that
  run in a pool of the caller counts.
- Of a flow that neither a `sub_flow` stage nor a refusal route starts, the cell starts only the flows of its own refusal
  routes, so only those count below it.
- A published caller that declares less gets a note. A new version that a published caller may pick, and that needs a higher engine
  than the caller declares, fails: publish it outside that range, as a new major version for `^1.0.0`.
- A refusal route to `desktop-debug` starts no flow (debugging is the parent's or the client's to start), so it does not
  count. A target or an offer that `requires.flows` does not list (tamma refuses such a version), or that has no
  fitting version here or none for the caller's pools, is a note, as nothing can be compared.
- A version that declares no engine counts as the lowest. One whose engine cannot be read fails, or is a note when it is
  published.

**What a cell runs.** The lock does not always pick the version a Brain cell runs. A cell uses the pin only for a flow
that a `sub_flow` stage starts. For any other flow in `requires.flows`, such as a `flow:<id>` in `refusalRoutes`, it
takes the newest published version in the range that its pool and engine can run, whatever the lock says: `^1.0.0`
runs 1.0.1 once that is published. So a new version of such a flow reaches its published callers without a change to them.

**Pins.** Desktop resolves no range. [`subflows/lock.json`](subflows/lock.json) holds,
for every version that calls a flow, the exact version of each: the newest that fits when the caller is published.
`python3 tools/subflows.py lock` writes it; commit it with the new version. An entry pins exactly the flows the
version calls, no more. Once the caller is on `main` its entry never changes, not even by an added pin, though
newer sub-flow versions come later: a caller moves to them in a new version of its own. Two pull requests that
publish callers at once each lock against `main`; the second to merge fails until it runs `lock` again, which keeps
the first one's entry and picks up any newer sub-flow. The
file keeps its ranges byte for byte, and the deploy puts the pins into the store index as the version's `calls`
([docs/STORE.md](docs/STORE.md)). The deploy refuses a caller the lock does not pin, a pin that does not fit or is
not here, and a published version whose pins changed. A caller version is active in a target only when every
sub-flow version it pins, and every one those pin, can be active there too ("Engine features"); otherwise it is held
back with them, and the deploy report lists the pins it waits for under `sub_flows`. In the Brain index it is also
held while a flow it starts, at any depth, is off in `enabled.json`: the report lists those flows under
`switched_off`. A flow an end only offers may be off. A flow that is off itself, or has no version without such a
flow, keeps the active version it would have. Holds spread to a fixed point,
so flows that pin each other are held or active together. A sub-flow run uses its exact pin and is never moved to an
older version; a product that cannot run the pin refuses the run. An older caller version can still pin a sub-flow
that is held back and so not in the index; a product never falls back to it (`choose`). A Lite pack never waits on
another flow: its children are inside it. A Brain spec is read wherever tamma reads one: `customProperties`, as an
object or a JSON string, or a literal `specJson` on an `InitCatalogFlow` activity.

**Inputs and outputs.** A sub-flow declares
```json
{"inputs":  [{"name": "checklist", "meaning": "What the reviewer checks", "required": true}],
 "outputs": [{"name": "review", "meaning": "The review document"},
             {"name": "status", "meaning": "How it ended", "codes": ["succeeded", "failed", "approval_denied"]}]}
```
Names are ids (`a-z`, `0-9`, `_`). Every output has a meaning, and at least one has `codes`, a non-empty list: how it ended, from
the closed statuses (`succeeded failed skipped unknown failed_and_undone`) and reason codes (`failed
skipped_after_failure approval_denied plan_changed missing_stage_output truncated_stage_output cancelled
interrupted timed_out unreachable governance_denied unknown_state too_many_items`). Each tier keeps it where its
product's own checks accept it:

| Tier | Where | Why |
|---|---|---|
| Brain | `customProperties["tamma:subflow"]` in the version | tamma's schema leaves `customProperties` open beyond its own keys and Elsa ignores it, so it travels with the version; Elsa's `inputs`/`outputs` are typed variables that change how a run binds, so they stay as they are |
| Desktop | `subflows/shared/<id>/<version>.json`: `id`, `version` and the declaration | `tamma flow check` refuses a key its format schema lacks; only shared flows can be called by id |
| Lite | `subflows/lite/<id>/<version>.json`: the playbook itself, plus the declaration as `subflow` | the pack format refuses unknown fields everywhere; assembly drops the key |

These files are versioned like flows: never changed or removed once published, the path matching the id and
version inside. A Desktop declaration names a shared flow version that is here.

**Lite pack assembly.** A Lite child has to be in its caller's pack, so a Lite sub-flow's source lives once, in
`subflows/lite/`, as a `child_only` playbook, and `python3 tools/subflows.py assemble lite/<pack>/<version>.json`
builds the pack: the pack's own playbooks as they are and in their order, then, by id, one version of each sub-flow
such that every call to it in the pack fits, the chosen children's own calls included, without its declaration. It
tries sub-flows in id order, each from its newest version down, and takes the first choice that fits every call, so
an older child is chosen when a newer one calls something the pack can't take. If nothing fits, it says so and
writes nothing. It refuses a pack that is on `main` (`--base`). Assembling an
assembled pack gives the same bytes, so the check builds every new pack that uses a sub-flow and fails when the
committed file differs. A pack stays one file: what is deployed is that committed file, and the pack's own checks
(`tamma-brain-flows validate` and `versions`, the store read) run on it as on any other pack. A published pack is
never built again, so a newer sub-flow reaches a pack through a new pack version.

**The copy check** lists steps that do what a shared sub-flow's step does instead of calling it: same tier, the
same role and tools or action, and a brief (Lite: template; Desktop: the action's parameters) at least 0.85 alike. A
Brain step's `human_approval_action` is left out of the match; when it differs, the warning says so
(difflib's ratio over words, placeholders left out, both at least four words; a Desktop step with the same action
and the same parameters counts even with none, like `{}`). On `main` in December 2026, steps
that alike are one template with a noun changed (Lite's push and verify steps, 0.85 to 0.97); at 0.80 and below,
steps share a verb but do different things. Only the newest version of each flow counts. It is a warning in CI,
never a failure, and a person reads each one: word overlap cannot see that one "not" turns a step around. `python3 tools/subflows.py copies --all` compares every step with every other, which shows what
is worth sharing.

A `flow/*` branch may add sub-flow sources and lock entries along with its flow versions.

## Deploying

See [docs/STORE.md](docs/STORE.md) for the store contract, the reader rules and the deploy report.

## Reviewing the catalog in Lawh

`tools/flow_pages.py --out <folder>` builds the owner's review page of each flow listed in
`review/flow-pages.json`: a diagram of every step and path, and each step in words. It publishes nothing; publish
each `flow-<id>/up` folder with the Lawh client, its `decisions.json` and the `status` in its `meta.json`. A page is a
draft with an empty list of decisions, which also withdraws a question asked before. Only `--ask <flow>`, for a page the
owner should judge now, makes it `in_review` with the question. The decision's wording must not change.

A Full flow whose order is in engine code has no step list to build from. It is drawn by hand from that code in
`review/drawn/<flow>/<version>.json`, and gets a page too, with every drawn version on it. Its name and first sentence
are in `review/drawn-pages.json`. The page names the engine commit; draw the flow again when the engine changes it.

`tools/flow_review.py` builds the owner's review of the flow catalog: one section and one decision per job,
with each job's Local, Lite and Full definitions side by side. Each stage shows where it goes: every answer, choice and loop (not for flows that are in engine code). It reads the catalog, the action matrix and the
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
`--publish-by-area` publish the pages with the Lawh CLI, as drafts, and withdraw their open
questions. `--in-review` asks the owner the questions; the hub page of `--publish-by-area` asks none and stays a draft.

Its tests need the Desktop clone in `TAMMA_DESKTOP_DIR`; without it they skip, and in CI they fail.

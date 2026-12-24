# Flow standard: grades

Every implemented job and tier, graded against the standard in [RUBRIC.md](RUBRIC.md) on 2026-12-21, from the newest version on `main` (Brain, Lite pack 1.4.0) and Desktop main for Local. Rules added to the rubric after that date are not reflected in these rows. Rows: [grades.json](grades.json). Repeated step groups: [subflows.json](subflows.json). What the code-defined flows cannot yet express in a flow file: [coded-flows.json](coded-flows.json).

A: at the standard. B: at most two partial points and nothing missing that matters. C: real gaps (a needed point missing, or more than two partial). D: thin (acts on something it never identifies or checks, vague throughout, or promises an effect no step performs).

## Counts

| Tier | A | B | C | D | Total |
|---|---|---|---|---|---|
| Full | 0 | 5 | 79 | 36 | 120 |
| Lite | 0 | 3 | 35 | 2 | 40 |
| Local | 1 | 4 | 11 | 1 | 17 |
| **All** | **1** | **12** | **125** | **39** | **177** |

No flow uses a shared flow yet, so there is no shared tier to grade.

## By point

| Point | met | partial | missing | n/a |
|---|---|---|---|---|
| understand | 33 | 105 | 39 | 0 |
| read | 3 | 49 | 91 | 34 |
| method | 18 | 47 | 24 | 88 |
| check_first | 28 | 52 | 39 | 58 |
| plan_approval | 9 | 97 | 25 | 46 |
| do | 108 | 60 | 9 | 0 |
| verify | 66 | 68 | 34 | 9 |
| report | 32 | 81 | 64 | 0 |
| steps | 47 | 96 | 34 | 0 |

## Worst 20

D first, then what acts on production, data, access, money or releases, then the most missing points.

| # | Flow | Tier | Grade | Risk | What must change |
|---|---|---|---|---|---|
| 1 | load-test 1.0.0 | full | D | prod | Call understand-target first (environment, version, owners, shared or not) and choose the load tool with a reason. Add abort thresholds and a post-run recovery check. Approve the exact scenario document, and publish the results against the SLOs. |
| 2 | release-train 1.1.0 | full | D | prod | Call each repo's release flow (prepare) as a child, with real tools. Between deploys, check health and halt or roll back on failure; the announcement reports what shipped and what didn't. |
| 3 | flag-rollout 1.1.0 | full | D | prod | Identify the flag, give each percentage its own step with thresholds, and flag off on failure. |
| 4 | oncall-setup 1.2.0 | full | D | prod | Identify the paging provider and roster, configure rotation and escalation through its API after approval, and send a real non-disruptive test page with evidence. |
| 5 | pipeline-setup 1.1.0 | full | D | prod | Add an understand step that inventories the CI provider, existing workflows, secrets and environments, and a plan document approved before authoring. Verify against the CI run's job results with a fix-and-re-push loop, and keep deploy jobs disabled until approved. |
| 6 | slo-setup 1.1.0 | full | D | prod | Deliver the alert and dashboard config through a PR or an apply action, then verify the alerts evaluate on real telemetry. Identify the service and telemetry backend first. |
| 7 | db 1.0.0 | full | D | prod | Call understand-target for the database first, then preflight (snapshot of affected rows, backup proven restorable). Ask approval on a plan document naming the SQL, batch size and rollback. On a count mismatch, stop and run the rollback. |
| 8 | dns-change 1.1.0 | full | D | prod | Read the zone and current record first, put old/new values in the approval, wait out the old TTL, and revert to the saved record if propagation or health checks fail. |
| 9 | incident-response 1.1.0 | full | D | prod | Choose the mitigation with a reason, check after it, and hand off to postmortem. |
| 10 | preview-env 1.1.0 | full | D | prod | Split into deploy and teardown flows (teardown triggered by the PR close event), identify the platform and head commit first, and tear down on smoke failure. |
| 11 | secret-leak-response 1.2.0 | full | D | prod | Identify the secret and its consumers first and back up before rewriting history. |
| 12 | server-access 1.0.0 | full | D | prod | List the exact commands to run in validate_access_scope and ask approval pointing at that list. Add a step that closes the session and proves it is closed (no live process, credentials revoked) before close_and_audit posts the summary. |
| 13 | access-change 1.0.0 | full | D | prod | Read current grants and the role definitions, show the exact diff in the approval, verify effective permissions after apply, and really schedule the expiry review. |
| 14 | hosting 1.1.0 | full | D | prod | Add understand-target for account, environment and state backend, back up state, and open a PR carrying the real plan that the approval points at. Add a rollback path on failed apply or smoke, and a final report. |
| 15 | release 1.1.0 | full | D | prod | Open the release PR before merging it, and add a health check and rollback after deploy. |
| 16 | branch-sync 1.0.0 | full | D | code | Name the base, choose merge or rebase with a reason, save a backup ref, use a real merge action, loop test failures back to resolve_conflicts, and report. |
| 17 | ci-health 1.0.0 | full | D | code | Add reproduce-problem (local and CI image), then a decided fix-or-revert with reason, delivered through a PR whose CI run is read back. Report culprit commit, action taken and coverage trend. |
| 18 | bugfix-fast 1.1.0 | lite | D | code | Add a short gather/root-cause step before fix (logs, recent changes, file:line cause) and an anti-masking rule in fix and check. Add a review stage before merge_local and a final report of cause, fix, tests and leftovers. |
| 19 | mobile-test 1.0.0 | full | D | code | Discover platform, schemes and device matrix first, allow the Android build tool, split the matrix run into launch, UI suite and lifecycle checks, require the screenshots as an artifact, and handle a failed simulator boot. |
| 20 | coverage-policy 1.0.0 | full | D | code | Propose a threshold from the measured baseline and put that number in the approval. Deliver the gate through a PR and read its CI run, and push a synthetic drop on a throwaway branch to prove CI fails. |

## Shared sub-flows

Repeated groups. **Copies** counts only the flows whose steps really do the observed part today; the proposed part is what the shared sub-flow should add. Details, stages and how the copies differ: [subflows.json](subflows.json).

| Sub-flow | Copies | Observed (every copy does this) | Proposed |
|---|---|---|---|
| review-and-fix | 72 | A reviewer step (another role) checks the work and, on revise, sends it back to a named earlier stage. | Stable ids for each requested change, a progress check that escalates a stalled loop, and a person's sight of the result when the review is the only approval. |
| run-code-checks | 41 | Run the project's tests on the changed code without editing it; the step passes only with passing-tests proof (Lite: tests_pass, most also lint_pass; Brain: tests_passed). | Run the build, the full suite and the linter with the commands understand-codebase found, and keep the command output as evidence. |
| test-and-fix | 24 | When the test step fails, the run goes back to the step that changes the code, capped by that step's retries. | Find the root cause from the failure output before changing code again, never weaken a test to pass, and escalate with the failures when the cap is reached. |
| open-pr-and-wait-for-checks | 23 | Open a pull request for the verified branch. | Push first, wait for the pull request's CI checks and read their result, report the PR link and check state, and merge (where the job merges) only on green checks and approval. |
| person-accepts-document | 17 | A gate asks a person a fixed question to accept a document produced and reviewed earlier in the run. | Show the exact document (link and version) in the approval and record the decision with its reason. |
| file-tracker-issues | 15 | A bookkeeping step creates tracker issues for items drafted or found earlier in the run (tracker.issue.create). | Check for open duplicates before creating, link each issue back to its source, and report the created links. |
| understand-codebase | 15 | Read the repository files the work touches and write findings for later steps. | Name the languages, frameworks and versions, build and test commands, CI and owners, with file:line citations. |
| measure-coverage | 8 | Measure line and branch coverage with the project's test tooling and record the numbers. | Measure before the work and again after it, and report the delta per module. |
| deploy-and-watch | 7 | Apply an approved change to an environment, then a later step checks live health or smoke results. | State the health thresholds before the change, compare against them after it, and undo the change when they fail. |
| plan-and-approve | 7 | A step writes the plan for this case (commands, scenario, query or configuration), then a fixed approval question gates the step that carries it out. | Write the plan to a document and make the approval point at it (link and the exact effect), so the person approves this plan, not a fixed question. |
| baseline-and-prove | 6 | Measure the problem before the change, then measure again after it and pass only when the after-measurement meets the target. | Run the identical measurement N times on both sides, and pass only when the change beats the noise (performance) or reaches 0 of N (flakes). |
| clarify-with-questions | 6 | Judge whether the request is clear; if not, write 1-5 questions, then fold the answers that came back into one clarified requirement. | Wait for the person's answers, and ask again about unanswered decisions instead of turning them into assumptions. |
| final-report | 6 | End with a summary step for the person. | Report what was done, what was not and what is left, with evidence links. |
| lock-and-prove-tests | 6 | Write or lock the tests that define the behaviour before the code change, and check after it that those tests were not altered. | Hash the locked test files (sorted) before and after, and require a stated reason and a reviewer's decision for any change. |
| reproduce-problem | 6 | Run a reproduction (command or test) and record that it fails for the reported problem; the bisect copies also confirm it passes on the good commit. | Reproduce in the runtime where the problem shows, deterministically, and keep the command and failing output as evidence. |
| secret-path-check | 6 | Check, by path name only, that no secret, generated or local file is staged, tracked or about to be pushed. | Already shared in code for Full and Local; Lite should use the same rules. |
| label-tracker-issues | 5 | A bookkeeping step sets or clears labels on existing tracker issues (tracker.issue.label). | Snapshot the labels before the change and read them back after it. |
| publish-document | 5 | A bookkeeping step publishes a document written earlier in the run to the tracker (tracker.doc.publish). | Report the published link, and read it back. |
| read-docs | 5 | Record the dependency versions pinned in lockfiles or manifests and cite documentation for them. | Read the project's own notes first, then the official docs for the exact versions found, and keep the links as evidence. |
| deploy-without-watch | 4 | Deploy or mitigate once in production after a fixed approval question; no later step checks health. | Become deploy-and-watch: health check against stated thresholds after the deploy, and undo on failure. |
| draft-and-send-team-message | 4 | A work step drafts a team message, then a bookkeeping step sends it after a fixed approval question (message.send.team). | Show the exact text in the approval and report where it was sent. |
| fingerprinted-approve | 4 | Ask approval for an exact change set keyed by a fingerprint; any change voids the answer and asks again. | Make it available to flow files, so plan-and-approve can use it. |
| mutation-proof | 4 | Show that the new tests fail against seeded faults in the code under test. | Restore the code after seeding and prove the tree is clean. |
| post-pr-comment | 4 | A bookkeeping step posts a comment or review on the pull request from a result written earlier in the run. | Name the pull request as an input and report the comment link. |
| check-latest-backup | 3 | Find the latest backup of a named database, its age and its verification status, against a freshness threshold. | Part of preflight: also prove the backup restores. |
| live-status-gather-and-reconcile | 3 | List the sources that bear on a status question, read those this tier can read, reconcile with live-over-docs and newest-wins, and answer citing only sources read in this run. | Read every live source (events, runs, threads, PRs and CI, tracker, approvals) and fix or flag stale items. |
| security-review-of-change | 3 | A pentester reviews a diff for security regressions (injection, authz, secrets, dependencies). | Cite file:line or an advisory id for every finding. |
| update-iteration | 3 | A bookkeeping step creates, re-scopes or closes a tracker iteration. | Snapshot the iteration before the change, read it back after it, and report what changed. |
| assess-change-impact | 2 | Assess the impact of a requested change to an accepted plan in two steps, then ask a person to approve and record the result in the tracker. | Write one proposal (add, swap, drop or cancel) that the approval points at, and apply exactly that. |
| compute-velocity | 2 | Compute completed points and carry-over for closed iterations from the tracker. | One definition of velocity and carry-over for both. |
| rotate-secret | 2 | Rotate the secret after approval, then check that every consumer is healthy on the new value. | Find the consumers first, then retire or revoke the old value and check that it no longer works. |

Missing everywhere (gaps to add, not copies to merge):

- **understand-target**: No flow identifies the outside system it acts on (provider, type, version, test or production), tests access read-only, or chooses a method of control.
- **read-docs (project notes first)**: Almost no flow reads the project notes and then the official docs for the exact versions found (3 of 177 met). The read-docs copies above record pinned versions only.
- **preflight**: Current state snapshot, risks, and a backup or undo prepared before acting; only the backup check repeats today (check-latest-backup).
- **verify-and-recover**: Only deployment-pipeline undoes on failure. Needs engine on_fail and only_on_fail (not released in any tier).
- **report**: Few flows end by saying what was done, what was not and what is left; final-report is the closest today.

## Caveats

- Seven Full flows are code-defined: desktop-coding, desktop-debug, desktop-issue-cycle, desktop-requirements, desktop-triage, git-commit-push and repo-hygiene. Their flow files carry no `tamma:catalogSpec`; the steps live in Brain cell code, and they were graded from that code at Tam-ma/tamma main 8a3de752. desktop-debug's code is still there: #777 moved only its definition JSON, and DesktopDebugPolicy is still registered. Their stage names are not checked against a flow file.
- Before these flows can move into flow files the engine needs: `bookkeeping_calls` (desktop-coding, desktop-debug, desktop-issue-cycle, desktop-triage, git-commit-push, repo-hygiene); `on_fail` (desktop-coding, desktop-debug, desktop-issue-cycle, desktop-triage, git-commit-push, repo-hygiene, planned); `output_contracts` (desktop-coding, desktop-debug, desktop-issue-cycle, desktop-requirements, desktop-triage, git-commit-push); `route_on_output` (desktop-debug, desktop-issue-cycle, desktop-requirements, desktop-triage, git-commit-push, repo-hygiene); `templated_text` (desktop-coding, desktop-debug, desktop-requirements, desktop-triage, git-commit-push, repo-hygiene); `ask_on_exhaust` (desktop-coding, desktop-debug, desktop-issue-cycle, desktop-requirements, desktop-triage); `choice_waits` (desktop-debug, desktop-issue-cycle, desktop-requirements, desktop-triage); `conditional_stage` (desktop-coding, desktop-issue-cycle, desktop-triage, git-commit-push); `hash_locks` (desktop-coding, desktop-requirements, git-commit-push, repo-hygiene); `loop_caps` (desktop-coding, desktop-debug, desktop-requirements, desktop-triage); `for_each` (desktop-issue-cycle, desktop-triage, repo-hygiene, planned); `reads_stages` (desktop-debug, desktop-issue-cycle, desktop-triage, planned); `review_progress_settle` (desktop-coding, desktop-debug, desktop-issue-cycle); `sub_flow` (desktop-coding, desktop-debug, desktop-issue-cycle, planned); `next_flow` (desktop-requirements, desktop-triage); `outcome_events` (git-commit-push, repo-hygiene); `runtime_questions` (desktop-debug, desktop-requirements); `review_panel` (desktop-triage). Each case and the code it lives in: [coded-flows.json](coded-flows.json).
- host-maintenance and security-scan are graded at 1.2.0 (planning-only and review-only). 1.3.0, in draft PR #33, is the detailed redesign of both.
- adl.debug has two definitions in Desktop; the devruns port was graded.
- Local versions are recorded as 1.0.0 or 1; Local stage names are not checked against Desktop.


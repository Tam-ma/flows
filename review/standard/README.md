# Flow standard: grades

Every implemented job and tier, graded against the standard in [RUBRIC.md](RUBRIC.md) on 2026-12-21, from the newest version on `main` (Brain, Lite pack 1.4.0) and Desktop main for Local. Rows: [grades.json](grades.json). Repeated step groups: [subflows.json](subflows.json).

A: at the standard. B: small gaps. C: real gaps. D: thin (acts on something it never identifies or checks, vague throughout, or promises an effect no step performs).

## Counts

| Tier | A | B | C | D | Total |
|---|---|---|---|---|---|
| Full | 0 | 7 | 78 | 35 | 120 |
| Lite | 0 | 7 | 31 | 2 | 40 |
| Local | 1 | 4 | 11 | 1 | 17 |
| **All** | **1** | **18** | **120** | **38** | **177** |

No flow uses a shared flow yet, so there is no shared tier to grade.

## By point

| Point | met | partial | missing | n/a |
|---|---|---|---|---|
| understand | 33 | 104 | 40 | 0 |
| read | 3 | 50 | 90 | 34 |
| method | 19 | 46 | 24 | 88 |
| check_first | 28 | 52 | 39 | 58 |
| plan_approval | 9 | 98 | 25 | 45 |
| do | 107 | 60 | 10 | 0 |
| verify | 67 | 67 | 34 | 9 |
| report | 31 | 81 | 65 | 0 |
| steps | 47 | 96 | 34 | 0 |

## Worst 20

D first, then what acts on production, data, access, money or releases, then the most missing points.

| # | Flow | Tier | Grade | Risk | What must change |
|---|---|---|---|---|---|
| 1 | load-test 1.0.0 | full | D | prod | Call understand-target first (environment, version, owners, shared or not) and choose the load tool with a reason. Add abort thresholds and a post-run recovery check. Approve the exact scenario document, and publish the results against the SLOs. |
| 2 | oncall-setup 1.2.0 | full | D | prod | Identify the paging provider and roster, configure rotation and escalation through its API after approval, and send a real non-disruptive test page with evidence. |
| 3 | release-train 1.1.0 | full | D | prod | Call each repo's release flow (prepare) as a child, with real tools. Between deploys, check health and halt or roll back on failure; the announcement reports what shipped and what didn't. |
| 4 | flag-rollout 1.1.0 | full | D | prod | Identify the flag, give each percentage its own step with thresholds, and flag off on failure. |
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
| 19 | mobile-test 1.0.0 | full | D | code | Discover platform, schemes and device matrix first, allow the Android build tool, split the matrix run into launch, UI suite and lifecycle checks, and keep screenshots as evidence. |
| 20 | coverage-policy 1.0.0 | full | D | code | Deliver the gate through a PR and read its CI run, push a synthetic drop on a throwaway branch to prove CI fails, and put the proposed threshold in the approval. |

## Shared sub-flows

Repeated groups, by the number of flows that carry a copy:

| Sub-flow | Flows | Does |
|---|---|---|
| review-and-fix | 43 | Independent reviewer reads the diff and proof, sets review_approved, and on revise sends the work back to a named stage. |
| open-pr-and-wait-for-checks | 28 | Push the branch, open a pull request, and (where the job merges) merge it after approval. None of the copies waits for checks. |
| plan-and-approve | 24 | Write the plan for this case, then ask a person to approve it. |
| test-and-fix | 23 | Run the test suite and linters on a changed branch without editing code; on failure go back to the fixing stage, up to a cap. |
| draft-review-accept | 19 | Draft a document, have independent roles review it and send it back on revise, then have the person accept it and store it. |
| run-code-checks | 17 | Run the project's build, full test suite and linter without editing code, and gate on the results (tests_pass/lint_pass or tests_passed proof). |
| understand-codebase | 14 | Read the code, history, owners and conventions the work touches and write cited findings. |
| file-tracker-issues | 12 | Turn approved findings into tracker issues, after checking for duplicates. |
| deploy-and-watch | 11 | Make one production change after approval, then check health against thresholds, and undo if it fails. |
| tracker-apply | 11 | Snapshot the tracker items about to change, apply the accepted change (create, label, order, scope), read it back, and report links; dedupe before creating. |
| coverage-baseline-and-delta | 8 | Measure line/branch coverage before work, then re-measure after and report the delta per module. |
| clarify-with-questions | 6 | Score how unclear the request is; if unclear, ask the person 1-5 questions, wait, and fold the answers into one clarified requirement. |
| secret-path-check | 6 | Check, by path name only, that no secret, generated or local file is staged, tracked or about to be pushed. |
| draft-and-send-message | 6 | Draft a message from verified facts, then send it after approval. |
| final-report | 6 | End with a closed outcome and counts. |
| lock-and-prove-tests | 6 | Before changing production code, lock the tests that define behaviour (hash over sorted files), then prove after the change that the hashes are unchanged and the suite is green; any test change needs a stated reason and reviewer decision. |
| reproduce-problem | 6 | Turn a reported failure into a deterministic command or test that fails for the reported reason, in the runtime where it shows, and record the command and failing output. |
| baseline-and-prove | 6 | Run the same measurement N times before a change (mean, spread, failure count), then re-run the identical measurement after it and pass only when the change beats the noise (perf) or reaches 0/N (flakes). |
| read-docs | 5 | Find dependency versions pinned in lockfiles and read the docs for those versions, keeping links. |
| fingerprinted-approve | 4 | Ask approval for an exact change set keyed by a fingerprint; any change voids the answer and asks again. |
| mutation-proof | 4 | Seed a realistic fault in the code under test, show the new tests fail, restore the code and prove the tree is clean. |
| security-review-of-change | 3 | A pentester reviews a diff for security regressions (injection, authz, secrets, dependencies). |
| check-latest-backup | 3 | Find the latest backup of a named database, its age and its verification status, against a freshness threshold. |
| live-status-gather-and-reconcile | 3 | Read live sources read-only, reconcile with live-over-docs and newest-wins precedence, and answer with every claim cited to a source read in this run. |
| rotate-secret | 2 | Find consumers by secret name, rotate after approval, check every consumer is healthy, then retire or revoke the old value. |
| assess-change-impact | 2 | For a requested change to an accepted plan, assess engineering, design and schedule impact, write one proposal (add, swap, drop or cancel), get the decision, and apply it. |
| compute-velocity | 2 | Compute completed points and carry-over for closed iterations from the tracker. |

Missing everywhere (gaps to add, not copies to merge):

- **understand-target**: No flow identifies the outside system it acts on (provider, type, version, test or production), tests access read-only, or chooses a method of control.
- **read-docs**: Almost no flow reads the project notes then official docs for the exact versions found, keeping links as evidence (3 of 177 met).
- **choose-method**: Folded into understand-target for outside systems; a job-specific choice elsewhere.
- **preflight**: Current state snapshot, risks, and a backup or undo prepared before acting; only the backup check repeats today (check-latest-backup).
- **undo-on-failure**: Only one flow undoes on failure. Needs engine on_fail and only_on_fail (not released in any tier).

## Caveats

- desktop-debug, desktop-triage, desktop-requirements, git-commit-push, repo-hygiene, desktop-issue-cycle and desktop-coding keep their steps in Brain cell code, not in the flow file; they were graded from that code (a Dec 19 worktree or the last commit before removal) and may be out of date.
- adl.debug has two definitions in Desktop; the devruns port was graded.
- Local versions are recorded as 1.0.0.


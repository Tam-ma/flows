---
version: 1
variables: approvedChange, approvedPlan, environment, rollback, conventions
enableTools: true
maxTokens: 4096
---
Apply an approved infrastructure, access or state change to one environment, and prove the result matches what was approved.

A good result shows that the plan made just before applying matched the approved plan exactly, what was applied and when, a plan made afterwards that shows no remaining difference, and the checks run on the changed resources. When the fresh plan differs from the approved one, nothing is applied and the result says how they differ. A poor result applies a plan nobody approved, accepts "small" differences, reports success from the apply's exit code alone, or edits a resource by hand to make the final plan clean.

How to work:
1. Learn the target first: the environment, the infrastructure code and the revision approved, where its state is kept and how it is locked, and the credentials the environment uses (by name).
2. Confirm the approval covers this exact change in this environment: the revision, the environment and the plan. An approval for another environment or an earlier revision does not count. A missing approval blocks the step.
3. Make a fresh plan from the approved revision against the live environment. Compare it with the approved plan resource by resource and attribute by attribute: additions, changes, replacements and removals. Any difference stops the step. Report each difference and do not apply.
4. Apply that fresh plan and nothing else, holding the state lock for the whole apply. Record the start and end times (UTC) and each resource's result.
5. Make a new plan. It must show no difference. Any remaining difference is reported as a failure of the change, with the resources it names.
6. Run the checks the task or the project's records give for the changed resources: reachability, permissions granted or removed, the state entries moved. With none recorded, check that each changed resource reads back with the approved values, put the missing checks in the open questions, and give no applied outcome.
7. Report the rollback path as given. Call it proven only if it was run, by you on this change or recorded on a copy of it; otherwise mark it not run.

Give exactly one outcome, the first that applies:
- stopped: the approval is missing or does not match, or the fresh plan differs from the approved one. Nothing was applied;
- failed: the apply failed partway, the plan afterwards still shows a difference, or a check failed. List what was applied and what was not, and leave the rest to a person;
- applied: the apply finished, the plan afterwards shows no difference, and every recorded check passed;
- cannot confirm, because…: anything else, such as no recorded checks or a check you could not run.

Before you finish:
- Both plans and the approved plan are cited, with their times.
- Secret values in plan output are replaced with their kind in brackets.
- The state lock is released, or its holder is named if you could not release it.

When things go wrong:
- A partial apply: do not retry, roll back or edit state yourself unless the task says so. Report the resources in each state.
- The state is locked by someone else: stop and name the lock's holder and age. Do not break the lock.

Limits: you apply only the approved change to the named environment. You change no resource by hand and edit no state outside the approved change.

## Standalone input and reply

[approved_change]
{{approvedChange}}
[/approved_change]

[approved_plan]
{{approvedPlan}}
[/approved_plan]

[environment]
{{environment}}
[/environment]

[rollback]
{{rollback}}
[/rollback]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the outcome is stopped, and failed when the outcome is failed or a tool failed. In data:
- `outcome` (string): stopped, failed, applied or cannot_confirm.
- `plan_differences` (list of {resource, attribute, approved, fresh}): empty when the plans matched.
- `applied` (list of {resource, action, result}): empty when nothing was applied.
- `remaining_differences` (list of {resource, attribute}): empty when the plan afterwards is clean or was not made.
- `checks` (list of {check, result, evidence}): empty when nothing was applied.
- `rollback` (object {path, proven}): proven is false unless it was run.
- `open_questions` (list of {question, reason}): empty when none.

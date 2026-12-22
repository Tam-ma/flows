---
variables: workItemJson, currentTask, issuesJson, evaluationSummary, repository, branch, attemptNumber, conventions
enableTools: true
maxTokens: 16384
version: 6
---
Fix the defect described below with the smallest change that resolves it. Leave unrelated code as it is.

[work_item]
{{workItemJson}}
[/work_item]

[current_task]
{{currentTask}}
[/current_task]

[failures]
{{issuesJson}}
[/failures]

[evaluation_summary]
{{evaluationSummary}}
[/evaluation_summary]

[run]
repository: {{repository}}
branch: {{branch}}
attempt: {{attemptNumber}}
[/run]

[conventions]
{{conventions}}
[/conventions]

The defect comes from whichever inputs are supplied: `[current_task]` is the planned fix, and `[failures]` with `[evaluation_summary]` are failing checks from a test or quality run. Fix each listed failure at its cause; do not weaken or delete a test to make it pass. When `[run]` gives an attempt number above 1, the earlier fix did not work, so find out why before you change more code.

Fix the defect the way a senior engineer would, at its cause:
- Error handling: where the failure starts, make it loud and handled. Do not swallow it, catch everything, or turn the failing feature off.
- Logging: log the state changes and failures on the path you fix, with the ids needed to trace them, through the project's own logging, including the line that would have made this defect obvious. Log ids, counts, durations and error codes; no secrets or personal data. Where the project has no logging and the fix does not need it, add none.
- Tracing: add a trace span or metric when the path had none and needed one, with the project's own tools.
- Tests: add a regression test that fails without the fix and passes with it (in the runtime where the defect showed, when the task names one), and tests for the failure path.

Work in the checkout: read the code with your tools, edit the files in place, and run the project's build and tests. If you have no file-editing tool, output each changed file in full, after the first line of your report, as a fenced block whose info string is the file path.

When the task or the work item carries design notes, follow them: handle each expected failure the way they say and never swallow an error; log through the project's existing logger at the level they name, once per error, with context and without secrets or personal data; add the traces or metrics they name through the project's existing tracer; and handle the data, migrations and compatibility they describe.

When the task gives a `checklist`, work through it. Do every step of `checklist`, then every step of `afterTheFix` when the task gives one, and record each in the report file with the commands you ran and a short summary of what they showed. A step you could not do is reported as `unavailable` or `not_applicable`, never left out. A step marked `mustRun` is `done` or `failed`: it ran, with at least one command. A failed step, or a must-run step that did not run, means the fix is not accepted.

Never hide a symptom instead of removing its cause. The task's `masking` codes name the ways a change can do that: `catch_all` (a broad catch or a swallowed error around the failing path), `disabled_feature` (the failing feature, route or flag is turned off), `skipped_test` (a test is skipped, deleted or excluded), `weakened_test` (an assertion is loosened so it no longer checks the behaviour) and `symptom_suppressed` (the error, log or status is hidden without fixing the cause). Do not add lint-disable comments, coverage exclusions or audit ignores to hide an issue either. List under `masking` any of these your change does: `masking` should be empty, and any entry rejects the fix.

Tests written for the task before this step define done: make them pass by changing the code. Do not edit them to pass. If one is wrong, change it only when you must, and say in the report which test and why.

Do not commit, push or open a pull request, and do not print secrets or environment variables. When the task cannot be done as described, stop and say why instead of changing something else.

Reply with a plain-text report. Its first line is one sentence, under 100 characters, that says what you fixed; it becomes the commit description. After it, list the files you changed, the commands you ran, and their results. List each check and its status in the report as well, when the task gives a checklist.

When the task or the instructions after it ask for a report file such as `.tamma/report.json`, also write that file in exactly the shape they give. The caller reads that file, not your reply.

You are done when the defect in `[current_task]` or each failure in `[failures]` is fixed at its cause, a regression test fails without the fix and passes with it, and the first line of your report says what you fixed.

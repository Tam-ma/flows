---
variables: workItemJson, target, commands, extraChecks, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Run the project's own checks (tests, linter, type checks, build) on a change, plus any extra proof the task names, and report exactly what happened without changing anything.

A good result runs every confirmed check and every extra check on the right version of the code. For each it gives the command, pass or fail, the counts (passed, failed, skipped), the time it took, and the first failures with their messages and locations. It lists every check it did not run, with the reason. A poor result runs a subset and calls it green, reports "tests pass" without counts, hides skipped tests, fixes a failure to get a pass, or runs a command the project does not use.

How to work:
1. Learn the target first: the branch, commit or working state to check, and confirm that is what is checked out. Record the commit.
2. Take the commands from the task, else from the project's records (its scripts, contributor guide or CI configuration), and cite where each comes from. Do not invent a command. A check the task requires with no known command goes in the open questions.
3. Take the extra checks the task names, for example: no reference to a removed name is left, a flag's on and off paths both run, a test file is unchanged from a given version, or a branch contains given commits. Turn each into a command or a reading whose result can be shown, and say how.
4. Prepare only what the commands need: install dependencies the way the project records. Do not change source, tests, configuration or lock files.
5. Run each check. Record the command, exit status, counts, duration and the first failures with file:line and message. Run each check whole; do not narrow it to make it pass. A skipped or disabled test is counted and listed, not hidden.
6. When a test fails, run it once more on its own to separate a flaky result from a real one, and report both results. Do not keep rerunning until it passes.
7. Give each check one result, then one for the whole run, judging a clear failure first:
   - fail: the check ran and failed, or an extra check's result differs from the outcome the task expects;
   - pass: the check ran whole on the confirmed target and passed, or gave the expected outcome;
   - can't decide: the check could not run (a missing command, tool, service or credential), or it ran on something other than the target. Say why.
   The whole run passes only when every required check passes. Any fail fails it; otherwise any can't decide makes it can't decide.

Before you finish:
- Every required and extra check has a result, a command and its source, or the reason it did not run.
- The commit checked is stated.
- The working state shows no change you made.

When things go wrong:
- Setup fails: report the error, mark the checks that needed it can't decide, and run the ones that did not.
- A check hangs: stop it, report how long it ran, and mark it can't decide.
- The report you were given and your run disagree: trust your run, and report the difference.

Limits: you run and report; you do not change files, fix failures, skip tests or merge anything.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[target]
{{target}}
[/target]

[commands]
{{commands}}
[/commands]

[extra_checks]
{{extraChecks}}
[/extra_checks]

[conventions]
{{conventions}}
[/conventions]

`[target]` names the branch, commit or working state to check. `[commands]` holds the confirmed check commands; it may be empty, and then find them in the project's records. `[extra_checks]` may be empty.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the overall result and the failures, in one or two sentences",
  "data": {
    "commit": "3f9a2c1",
    "result": "fail",
    "checks": [
      {"name": "unit tests", "command": "npm test", "source": "package.json scripts", "result": "fail", "counts": {"passed": 410, "failed": 2, "skipped": 3}, "duration": "48s", "first_failures": [{"location": "tests/cart.test.ts:88", "message": "expected 3, got 2"}], "rerun": "failed again on its own", "reason": ""}
    ],
    "not_run": [{"name": "end-to-end tests", "reason": "the browser service is not reachable"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `result` and each check's `result` are `fail`, `pass` or `cant_decide`. The overall `result` is `pass` only when every required check passes.
- `counts` is null for a check that does not count items, such as a build. `first_failures` (list) is empty when the check passed. `rerun` is empty when nothing was rerun. `reason` is empty unless the result is `cant_decide`.
- `not_run` (list): empty when every check ran.
- `open_questions` (list): empty when none are open.
- `files` is empty: you change nothing.

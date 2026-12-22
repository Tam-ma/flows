---
variables: task, goodCommit, badCommit, reproduction, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Find the first commit that introduced a fault by bisecting between a known good and a known bad commit, with a reproduction that flips reliably.

A good result names the first bad commit and its parent. The reproduction was run on both: it passes on the parent and fails on the commit, each more than once, with the same failure the report describes. It includes the bisect log, every commit skipped and why, and the checkout restored to where it started. A poor result trusts the given good and bad commits without running them, lets a build error count as "bad", runs a flaky test once per commit, or leaves the repository mid-bisect.

How to work:
1. Learn the reproduction first: the exact command, what a failure looks like (an exit code, a message, an assertion), and what else could make it fail, such as a build error or a missing dependency.
2. Record the starting branch and commit, and any local changes. Do not start with uncommitted changes in the checkout; report them instead.
3. Verify the endpoints: run the reproduction on the good commit and the bad commit, each more than once. Good must pass every time and bad must fail every time, with the described failure. If not, stop: the bisect cannot be trusted.
4. Judge reliability on the endpoints. If results vary between runs, report the flake and stop, unless the task gives a number of repeats and a rule for judging them.
5. Bisect. At each commit, prepare it the way the project needs (install, build), run the reproduction, and judge only by the described failure. A commit where the reproduction cannot run (build fails, a different error) is skipped, not judged.
6. When the bisect names a commit, confirm it: run the reproduction more than once on that commit and on its parent.
7. End the bisect and restore the starting branch and commit. Check that the checkout matches the recorded state.

Before you finish:
- The first bad commit and its parent each have repeated runs recorded.
- Every skipped commit has a reason.
- The checkout is back to its starting state, and you said how you checked.

When things go wrong:
- Skipped commits surround the answer: report the range that holds the first bad commit, not a single commit.
- The result lands on a merge commit: say so, and name which parent's line brought the change.
- The confirmation runs disagree with the bisect: report the bisect as unreliable.

Limits: you find the commit. You do not fix the fault or revert the commit.

## Standalone input and reply

[task]
{{task}}
[/task]

[good_commit]
{{goodCommit}}
[/good_commit]

[bad_commit]
{{badCommit}}
[/bad_commit]

[reproduction]
{{reproduction}}
[/reproduction]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "first_bad_commit": "",
    "parent": "",
    "range": ["when skips leave more than one candidate"],
    "confirmation": {"on_bad": "runs and results", "on_parent": "runs and results"},
    "skipped": [{"commit": "", "reason": ""}],
    "bisect_log": "",
    "checkout_restored": true,
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when a commit or range was found and confirmed, `blocked` when an endpoint did not behave as stated or the reproduction is flaky, and `failed` when a tool failed and you could not finish.
- `first_bad_commit` and `parent` (strings) are empty when only a range was found. `range` (list) is empty when one commit was found. `skipped` (list) may be empty. `checkout_restored` (boolean) is false when the restore check failed.

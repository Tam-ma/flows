---
variables: workItemJson, reproduction, goodCommit, badCommit, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Prove that a reproduction passes on the good commit and fails on the bad one, so a search between them can be trusted.

A good result shows the reproduction run on each commit, with the exact commit, the command, the output, and whether it passed or failed, repeated as many times as the task or the project's records ask. It accepts the bounds only when every run on the good commit passes and every run on the bad commit fails for the reason the reproduction describes. A poor result runs each commit once and trusts it, accepts a failure on the bad commit caused by a build error, or leaves the working copy on a different commit than it found.

How to work:
1. Learn the reproduction first: what it runs, what output means the bug is present, and what it needs (a build, data, a service). Record the commit and state of the working copy before you start.
2. Take the number of repeats from the task, else from the project's records, and cite it. With none recorded, run each commit more than once, say how many, and put the missing number in the open questions.
3. For each commit: check it out cleanly, build it as the project does, and run the reproduction the agreed number of times. Record each run's command, output and result.
4. For each run on the bad commit, confirm the failure shows the bug the reproduction describes. A failure from a build error, a missing dependency or a different error is not the bug.
5. Give the bounds one result:
   - reject: any run on the good commit shows the bug, or any run on the bad commit passes. Results that change between runs mean the reproduction is not reliable: say so;
   - accept: every run on the good commit passes, every run on the bad commit shows the bug, and the agreed number of runs was made on each;
   - can't decide: a commit could not be built or run, a failure is not the described bug, or the number of repeats is not recorded. Say which.
6. Return the working copy to the commit and state it had before you started, and confirm it.

Before you finish:
- Each commit has every run listed with command, output and result.
- Every failure on the bad commit is shown to be the described bug.
- The working copy is back where it started.

When things go wrong:
- A commit does not build: report the error; the bounds are can't decide. Do not move to a nearby commit yourself; suggest one as a question.
- The reproduction needs data or a service you cannot reach: name it and stop.
- The two commits are not on one line of history: report it, because a search between them may skip the cause.

Limits: you verify the bounds; you do not search between them, change the reproduction or fix the bug.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[reproduction]
{{reproduction}}
[/reproduction]

[good_commit]
{{goodCommit}}
[/good_commit]

[bad_commit]
{{badCommit}}
[/bad_commit]

[conventions]
{{conventions}}
[/conventions]

`[reproduction]` holds the command or script and the output that means the bug is present.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the decision on the bounds and why",
  "data": {
    "bounds": "accept",
    "repeats": {"count": 5, "source": "where the number is recorded, or null"},
    "runs": [
      {"commit": "a1b2c3d", "side": "good", "run": 1, "command": "the command", "result": "pass", "output": "the relevant output"}
    ],
    "restored_to": "the commit the working copy is back on",
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `bounds` is `reject`, `accept` or `cant_decide`.
- `repeats` (object): `source` is null when no number is recorded; `bounds` is then not `accept`.
- `runs` (list): every run on both commits. `side` is `good` or `bad`; `result` is `pass`, `fail` or `error`.
- `restored_to` (string): not empty.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

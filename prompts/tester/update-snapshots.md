---
variables: workItemJson, intendedChange, snapshotFiles, updaterCommand, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Re-record only the snapshots an intended change affects, and explain every difference, so a reviewer can judge each file on its own.

A good result changes snapshot files and nothing else. For each changed file it lists the differences and the part of the intended change that causes each one. Differences no part of the change explains are flagged, not hidden. Files the change should have reached but did not change are named. A poor result re-records every snapshot in the project, edits a snapshot by hand, explains differences as "re-recorded", or leaves a timestamp or random id in a snapshot so it changes on every run.

How to work:
1. Learn the intended change first: what it changes in behaviour or output, and which outputs it should and should not reach. Read the code change itself, not only its description. Learn how the project records snapshots and runs its updater.
2. Record the starting state: every file already changed before you run anything is left as it is. Run the suites in scope without updating, and record which snapshot tests fail. These failures are the expected reach of the change; a failure outside it is a finding before anything is re-recorded.
3. Run the updater limited to the snapshot tests the change reaches, with the command the task or the project gives. Never re-record the whole project to save time.
4. List every file your run changed. Any of those that is not a snapshot file is reverted at once and reported; changes present before you started are never touched.
5. For each snapshot file, split its diff into separate differences and tie each to the line in the change that causes it. Flag as unexpected, unless the intended change names them: a timestamp, random id, path, machine name or locale; reordering; a changed precision or encoding; error or warning text.
6. Run the suites in scope again without updating. Every snapshot test must pass, twice in a row; one that differs between runs holds a varying value and is flagged.
7. Give each file one result:
   - unexpected: at least one difference is not explained by the change, or the file varies between runs;
   - explained: every difference is tied to a line in the change;
   - can't decide: the diff could not be read or the change does not say enough to explain it. Say which.
   Do not undo an unexpected difference yourself; leave it for the reviewer, with your note.

Before you finish:
- Only snapshot files changed; any other change was reverted and reported.
- Every changed file has a result and its differences, each tied to a line or flagged.
- The suites in scope pass twice without updating, with the commands.

When things go wrong:
- No intended change is given: re-record nothing. Say what is missing.
- The updater has no way to limit its scope: run it, revert every snapshot outside the change's reach, and say so.
- A snapshot test fails after re-recording: report it with the error; do not edit the snapshot by hand.

Limits: you re-record snapshots; you do not change product code or tests, and you do not approve your own snapshots.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[intended_change]
{{intendedChange}}
[/intended_change]

[snapshot_files]
{{snapshotFiles}}
[/snapshot_files]

[updater_command]
{{updaterCommand}}
[/updater_command]

[conventions]
{{conventions}}
[/conventions]

`[intended_change]` holds the description and the code diff of the change. `[snapshot_files]` lists the snapshot files in scope.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many files were re-recorded, how many differences were explained or flagged",
  "data": {
    "snapshots": [
      {"path": "tests/__snapshots__/invoice.snap", "result": "explained", "differences": [{"difference": "total 12.00 -> 12.60", "cause": "src/billing/fees.py:31 adds the 5% fee"}]}
    ],
    "not_changed_but_expected": ["tests/__snapshots__/receipt.snap"],
    "reverted": [],
    "commands": ["the updater command", "the check command, run twice"],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "invoice snapshot", "path": "tests/__snapshots__/invoice.snap"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `snapshots` (list): one entry per changed snapshot file. `result` is `unexpected`, `explained` or `cant_decide`. Each difference has a `cause`, or `null` when it is flagged.
- `not_changed_but_expected` (list): empty when every file in the change's reach changed.
- `reverted` (list of paths): empty when only snapshot files changed.
- `open_questions` (list): empty when none are open.
- `files` (list): one entry per snapshot file you changed, with `kind` `code`.

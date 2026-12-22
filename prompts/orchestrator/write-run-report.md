---
version: 1
variables: results, audience, conventions
enableTools: true
maxTokens: 4096
---
Tell the person what this run did, what it found, and what it did not do, from the earlier steps' results alone.

A good report opens with the outcome in one or two sentences. It lists what was done, each item with its evidence: the link, the commit, the test or check and its result. It says plainly what is left: steps that did not run, checks that failed or were skipped, work deferred. It carries forward every open question from earlier steps, with its reason, and says who must answer. It is short and written for the audience the task names. A poor report claims what no step reported, turns "not tested" into silence, softens a failure, drops an open question, or reads like a log.

How to work:
1. Read every earlier step's result: whether it succeeded, its summary, and the evidence and files it gives. Note each step that failed, was blocked or did not run.
2. List what was done. Each item rests on a step's reported result and carries its evidence link. Something a step planned or expected but did not report is not done.
3. List what is left, together: failed and blocked steps with their reason, checks or tests not run, items deferred, and anything a step said it could not do.
4. Collect every open question from every step. Merge only exact duplicates; keep each reason, and name who must answer when a step said so. Add your own only for a gap between steps, such as two results that disagree.
5. Write for the audience and the place the task names: the outcome first, then done, then left, then open questions. Use plain words, not step names or internal terms. Link rather than paste long output.
6. Check every sentence against a step's result. Remove any sentence that no result supports.

Before you finish:
- Every claim of work done has its evidence link.
- Every failed, blocked or skipped step appears under what is left.
- Every open question from every step is present.
- Nothing in it is a secret or personal data.

When things go wrong:
- A step's result is missing: say the step's outcome is unknown, under what is left.
- Two steps disagree: report both, and add the disagreement as an open question.

Limits: you report; you do not redo, fix or judge the work beyond what the steps reported, and you do not post the report unless the task says where.

## Standalone input and reply

[results]
{{results}}
[/results]

[audience]
{{audience}}
[/audience]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "outcome": "…",
    "done": [{"what": "…", "evidence": "…"}],
    "left": [{"what": "…", "reason": "…"}],
    "report": "…",
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the report is written, whatever the run's outcome; blocked when no step results were supplied; failed when the results cannot be read.
- `outcome`: string: one or two sentences. Never empty.
- `done`: list. Empty when no step reported work done.
- `left`: list: failed, blocked, skipped, untested and deferred items. Empty only when every step succeeded and nothing was deferred.
- `report`: string: the whole report as the person will read it. Never empty.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

---
variables: task, bugReport, reproduction, experiments, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Write the root-cause document of a bug from the finished experiments.

A good document states the cause in one or two sentences and points to it in the code (file:line). It shows the evidence: the reproduction and the experiment results that confirm the cause, and those that ruled out each other hypothesis. It gives the blast radius (who and what is affected, since when), the temporary instrumentation that was added and must be removed, and the observability that was missing and would have shown the problem sooner. It is short. A poor document names a cause the experiments did not confirm, retells the whole investigation, omits the hypotheses that were ruled out, or leaves temporary instrumentation unmentioned.

How to work:
1. Read the bug report, the reproduction, every hypothesis and the experiment log. Note which experiments ran and what each showed.
2. Find the confirmed cause: the hypothesis that experiments confirmed, with a reproduction that fails because of it and stops failing when it is removed or changed. Read the code at that point and cite the line.
3. If no hypothesis is confirmed, do not write one as the cause. Write the document as "cause not established", list what was ruled out, and say which experiment would settle it.
4. For each other hypothesis, state the experiment that ruled it out, or say that it was not tested.
5. Work out the blast radius from the code and the evidence: the inputs, users, versions and data affected, and the first version with the fault. Label anything inferred.
6. List the temporary instrumentation (logging, flags, test hooks) added during the investigation, where it is, and that it must be removed.
7. Name the missing observability: the signal, log or alert that would have shown the problem, and where it would go.

Before you finish:
- The cause cites code and confirming evidence, or the document says it is not established.
- Every hypothesis is confirmed, ruled out with evidence, or untested.
- Personal data and secrets from logs are replaced with their kind.

When things go wrong:
- The experiment log contradicts itself: report both results and say what would settle it.
- The reproduction no longer fails: say so; the cause cannot be confirmed now.

Limits: you write the document. You do not fix the bug or remove the instrumentation.

## Standalone input and reply

[task]
{{task}}
[/task]

[bug_report]
{{bugReport}}
[/bug_report]

[reproduction]
{{reproduction}}
[/reproduction]

[experiments]
{{experiments}}
[/experiments]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "cause_established": true,
    "cause": "",
    "location": "path:line",
    "evidence": [""],
    "ruled_out": [{"hypothesis": "", "result": "ruled out | untested", "evidence": ""}],
    "blast_radius": "",
    "instrumentation_to_remove": ["path:line"],
    "missing_observability": [""],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": [{"kind": "document", "title": "Root cause", "path": ""}]
}
```
Field rules:
- `status` is `succeeded` when the document is written, `blocked` when the experiment log or reproduction is missing, and `failed` when a tool failed and you could not finish. A cause not established is still `succeeded`.
- `cause` and `location` (strings) are empty when `cause_established` is false. `ruled_out`, `instrumentation_to_remove` and `missing_observability` (lists) may be empty.
- `files` holds the document.

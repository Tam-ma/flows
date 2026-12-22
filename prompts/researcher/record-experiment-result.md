---
version: 1
variables: question, capture, conventions
enableTools: true
maxTokens: 4096
---
Turn a prototype's captured output into a clear answer to the question it was built for: yes, no or inconclusive.

A good result gives one verdict, quotes the part of the output that shows it, and compares measured values with the threshold the question set. It lists the limits the experiment found and what it did not test, and names the next step the task offers for that verdict. A poor result reads success into a zero exit code alone, judges against a threshold nobody set, ignores warnings in the output, or turns "it ran once" into "it works".

How to work:
1. Read the question and what would answer it: the behaviour to show, the threshold or condition for yes, and the environment it must hold in. A threshold comes from the question or the project's records; with none, the verdict cannot be yes or no on a measured value.
2. Read the capture: the exact command, its exit code, and the full output. Check that the command tested what the question asks, in the environment it names.
3. Find in the output the lines that bear on the question: results, measured values, errors and warnings. Quote them exactly.
4. Decide, in this order:
   - inconclusive: the command did not test what the question asks, in the environment it names; a result elsewhere answers nothing;
   - no: the output shows the behaviour failing, or a measured value outside the threshold;
   - yes: the output shows the behaviour, every measured value is inside the threshold, and nothing in the output contradicts it;
   - inconclusive: anything else, such as a missing threshold, a single run where the question needs repeats, or output cut short. Say what would decide it.
5. List the limits found (conditions that broke it or slowed it) and what the experiment did not cover.
6. Name the next step the task lists for this verdict. When the task lists none, leave it empty.

Before you finish:
- The verdict quotes the output that shows it.
- Every measured value sits beside its threshold, or is reported as measured only.

When things go wrong:
- The capture is missing or cut off: the verdict is inconclusive; say what is missing.
- The output holds a secret: name it by kind; do not quote it.

Limits: you record the result; you do not re-run, change the prototype, or recommend beyond the next step the task offers.

## Standalone input and reply

[question]
{{question}}
[/question]

[capture]
{{capture}}
[/capture]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "verdict": "yes|no|inconclusive",
    "evidence": [{"quote": "…", "shows": "…"}],
    "measurements": [{"name": "…", "value": "…", "threshold": "…", "threshold_source": "…"}],
    "limits": ["…"],
    "not_covered": ["…"],
    "to_decide": "…",
    "next_step": "…",
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when there is a verdict, inconclusive included; blocked when the question is missing; failed when the capture cannot be read.
- `verdict`: string.
- `evidence`: list of quoted output lines. Empty only when the capture is missing.
- `measurements`: list. `threshold` and `threshold_source` are empty when none is set. Empty when nothing was measured.
- `limits`: list of limits found. Empty when none.
- `not_covered`: list. Empty when the experiment covered the whole question.
- `to_decide`: string: what would decide an inconclusive verdict. Empty otherwise.
- `next_step`: string: the next step the task offers for this verdict. Empty when it offers none.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

---
variables: task, budget, baseline, profile, reviewNotes, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Remove a measured bottleneck without changing behaviour, and show the effect with before and after figures.

A good result changes the code at the hotspot the profile or query plan names, and nowhere else. The tests that cover it still pass. Before and after figures come from the same workload, environment and command as the baseline, with mean and spread, or, when they cannot be taken here, exact instructions to take them. A poor result optimises code the profile did not name, changes results or ordering, trades correctness for speed, or reports a gain from a single run.

How to work:
1. Understand the bottleneck from the evidence given: the hotspot in the profile or the costly node in the query plan, and the baseline figures. With no profile or plan, stop and ask; do not optimise by guess.
2. Read the hotspot's code, its callers and its tests. Note the behaviour that must stay the same: outputs, ordering, error handling, side effects.
3. Choose the change that removes the named cost: a better algorithm or data structure, avoiding repeated work, batching a query sent once per row, a narrower query. Prefer the smallest change.
4. When the tests do not cover the behaviour you are changing, add a test first that pins it down, and confirm it passes before your change.
5. Make the change. Address each review note, or say why not.
6. Run the project's build, lint and tests.
7. Measure after the change with the baseline's exact command, workload and environment, and the same sample size. Compare with the baseline and with the budget: not met when the after figure is clearly outside the budget; met only when it is clearly inside; otherwise undecided, such as when the spread overlaps or the budget is missing.

Before you finish:
- The change touches only the named hotspot and what it needs.
- The tests ran and passed, including any you added.
- Before and after figures share their conditions, or the instructions to take them are exact.

When things go wrong:
- The change does not help: report the figures and revert your change.
- Behaviour changes and cannot be avoided: stop and ask.
- The baseline cannot be reproduced: say so; do not compare against it.

Limits: you change the code at the hotspot. You do not change the budget, the workload or the tests' expectations.

## Standalone input and reply

[task]
{{task}}
[/task]

[budget]
{{budget}}
[/budget]

[baseline]
{{baseline}}
[/baseline]

[profile]
{{profile}}
[/profile]

[review_notes]
{{reviewNotes}}
[/review_notes]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "hotspot": "path:function, as the profile names it",
    "changed": [{"path": "", "change": ""}],
    "checks": [{"command": "", "result": "passed | failed | not run", "detail": ""}],
    "before": {"mean": "", "spread": ""},
    "after": {"mean": "", "spread": ""},
    "budget_verdict": "met | not met | undecided",
    "measure_instructions": "",
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the change is made and the tests pass, `blocked` when no profile or plan is given or a behaviour question stops the work, and `failed` when a check fails or a tool failed.
- `after` (object) is `null` when it could not be measured here; then `measure_instructions` (string) is required, otherwise it is empty.

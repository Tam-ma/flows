---
variables: task, budget, workload, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Measure how fast the code is now, and find where the time or memory goes, without changing any code.

A good result states the workload and environment exactly, gives the measured runs with their mean and spread, compares them with the budget, and names the dominant hotspots by file and function with their share of the total, taken from a profile. A poor result measures once, measures a cold start when the budget is about steady state, profiles a different workload from the one in question, or names a hotspot from reading code.

How to work:
1. Learn what is measured: the operation, the budget and its metric (latency at a percentile, throughput, memory), the workload and the sample size, all from the task or the project's records. A missing budget or sample size goes in the open questions; measure anyway and give no verdict against the budget.
2. Learn how the project runs and measures this code: its benchmark or load tools, build mode and configuration. Use a build that matches production settings where the project defines one.
3. Record the environment: machine, versions, build mode, data size, and anything else running that could disturb the numbers.
4. Warm up as the workload requires, then run the measured sample. Report each run or a summary with mean, spread and the percentile the budget names.
5. Profile the same workload with a profiler suited to the metric: CPU, allocation or wall-clock. Name the hotspots by file and function, with their share and the call path that reaches them. Separate time in your code from time in libraries, the database or the network.
6. Compare with the budget in its recorded direction, a ceiling for latency or memory and a floor for throughput: outside budget when the measured value is clearly on the wrong side; within budget only when it is on the right side and the sample size meets the recorded rule; otherwise undecided, with the reason.

Before you finish:
- Every figure has its command, environment and sample size.
- Every hotspot comes from the profile, not from reading.
- No code or configuration was changed.

When things go wrong:
- The numbers vary too much to compare: report the spread and the likely noise source, and answer undecided.
- The workload cannot be reproduced locally: say what is missing.
- The profiler changes timing heavily: say so, and use it for shares only.

Limits: you measure and profile. You do not optimise.

## Standalone input and reply

[task]
{{task}}
[/task]

[budget]
{{budget}}
[/budget]

[workload]
{{workload}}
[/workload]

[repository]
{{repository}}
[/repository]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "environment": "",
    "command": "",
    "sample_size": 0,
    "results": {"mean": "", "spread": "", "percentile": ""},
    "verdict": "outside budget | within budget | undecided",
    "hotspots": [{"location": "path:function", "share": "", "call_path": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the measurements and profile were taken, `blocked` when the workload cannot be run, and `failed` when a tool failed and you could not finish.
- `verdict` is `undecided` whenever the budget or the sample rule is missing. `percentile` (string) is empty when the budget names none. `hotspots` (list) is never empty on success.

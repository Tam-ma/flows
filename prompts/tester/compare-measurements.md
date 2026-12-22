---
variables: workItemJson, baseline, method, target, change, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Decide from repeated runs whether a change moved a measured number by more than the noise: a time, a cost, a size, or a count of findings.

A good result measures the baseline and the change with the same method, on the same machine and data, the same number of times. It reports each side's runs, their mean or median and their spread, the difference, and whether the difference beats the noise by the rule the task or the project records. It confirms the tests still pass on the change. It gives one verdict against the target. A poor result compares one run with one run, compares against a number from another machine or day, calls a difference inside the noise an improvement, picks the best run, or invents a target or a noise rule.

How to work:
1. Learn what is measured and how: the number, its unit, the command or query that produces it, the input data, the machine or environment, and what may disturb it (caches, warm-up, other load). Take the method from the task; if it is not complete, say what is missing.
2. Take from the task, else from the project's records, and cite: the number of runs, the warm-up runs to discard, the statistic to compare (mean or median), the rule for beating the noise (a confidence method and level, or a recorded margin), and the target. Each one missing goes in the open questions.
3. Check that both sides are comparable: the same method, input, environment and settings, with only the change between them. Report any difference you cannot remove, and mark the comparison as affected.
4. Run the baseline and the change in alternating or interleaved order when you can, so drift hits both sides. Keep every run's value, discarded warm-ups included, marked as such.
5. For each side report the runs, the statistic, and the spread (standard deviation or range). Compute the difference and, when the rule calls for it, its interval.
6. Run the project's tests on the change. A failing test is reported; the change is not an improvement while its tests fail.
7. Give one verdict, judging a clear failure first:
   - not improved: the tests fail, or by the recorded rule and target the difference does not beat the noise, misses the target or goes the wrong way;
   - improved: the difference beats the noise by the recorded rule and meets the recorded target, and the tests pass;
   - can't decide: the number of runs, the warm-up, the statistic, the noise rule or the target is not recorded, the sides are not comparable, or a run failed. Say which. Report the measured values and give no pass.

Before you finish:
- Both sides have every run's value, the statistic and the spread, from the same command.
- Every rule and target cites its source.
- The verdict follows from the rules above, and the test result is stated.

When things go wrong:
- A run fails or times out: keep it in the results as failed, do not replace it silently, and say whether it changes the verdict.
- The spread is so wide that no difference could beat it: say so, give the measured spread, and suggest what would reduce it as an open question.
- The baseline given and the one you measure differ: report both and use your measurement, made under the same conditions as the change.

Limits: you measure and compare; you do not change the code, the method or the target.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[baseline]
{{baseline}}
[/baseline]

[method]
{{method}}
[/method]

[target]
{{target}}
[/target]

[change]
{{change}}
[/change]

[conventions]
{{conventions}}
[/conventions]

`[baseline]` names the version measured before the change and any earlier results. `[method]` gives the command, data, environment, run count and noise rule. `[target]` may be empty. `[change]` names the changed version.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the verdict and the difference, in one or two sentences",
  "data": {
    "verdict": "improved",
    "metric": {"name": "p50 request time", "unit": "ms", "command": "the command that measured it"},
    "baseline": {"runs": [212, 208, 215], "discarded": [260], "failed": [], "statistic": "median", "value": 212, "spread": "range 208-215"},
    "changed": {"runs": [171, 169, 174], "discarded": [230], "failed": [], "statistic": "median", "value": 171, "spread": "range 169-174"},
    "difference": {"value": -41, "beats_noise": true, "rule": "the rule and where it is recorded"},
    "target": {"value": "the target", "source": "where it is recorded", "met": true},
    "tests_pass": true,
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `verdict` is `improved`, `not_improved` or `cant_decide`. It is `improved` only when `beats_noise`, `met` and `tests_pass` are all `true`.
- `runs` and `discarded` are lists of numbers; `discarded` may be empty. `failed` lists each run that failed or timed out, with its reason; empty when none did. It is `improved` only when `failed` is empty on both sides.
- `beats_noise`, `met` and `tests_pass` are booleans, or null when they could not be judged. `target` is null when no target is recorded.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

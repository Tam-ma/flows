---
variables: workItemJson, screens, captureMatrix, baseline, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Capture the user interface before and after a change, on every screen, viewport, theme and text direction asked for, and report what moved and what broke.

A good result has a before and an after capture for every combination in the matrix, taken the same way. For each pair it gives the measured difference and where it lies on the screen, and it ties each difference to the change or marks it unexpected. It names layout faults it sees in the after captures, such as clipped text, overflow, overlap, a control off screen, or mirroring missing in a right-to-left layout. A poor result captures one viewport, compares captures taken at different sizes or with different data, calls a difference acceptable without a recorded tolerance, or misses a fault because the difference was small.

How to work:
1. Learn the change and the screens first: what the change should alter on each screen, how to reach each screen with stable data, and the project's capture method and settings, if any.
2. Take the matrix from the task: screens, viewports, themes and text directions. Take the pixel-difference tolerance from the task or the project's records, and cite it. A missing tolerance goes in the open questions.
3. Make captures repeatable: the same data, fonts, clock, locale and zoom; animations and loading finished; content that changes on its own (times, avatars, ads) fixed or masked, and every mask listed.
4. Capture the baseline for every combination, or take the given baseline when it was captured the same way; say which. Then capture the change for every combination.
5. Compare each pair: the share of pixels that differ, and the regions where they differ. Look at each after capture yourself for layout faults, even where the difference is small.
6. Give each pair one verdict, judging a clear failure first:
   - fail: a layout fault, or a difference above the recorded tolerance that the change does not explain;
   - pass: every difference is explained by the change or within the recorded tolerance, and no layout fault is seen;
   - can't decide: the capture failed, the pair was not captured the same way, or a difference needs a tolerance that is not recorded. Say which.

Before you finish:
- Every combination in the matrix has a before, an after and a verdict, or says why not.
- Every mask and every difference in capture settings is listed.
- Every layout fault names the screen, combination and region.

When things go wrong:
- A screen cannot be reached: report the error and mark its combinations can't decide.
- Two captures of the same build differ: the capture is not stable. Report it, and judge no pair that the instability touches.
- The baseline was taken with different settings: recapture it if you can; otherwise mark the pairs can't decide.

Limits: you capture and compare; you do not change the interface, the baseline or the tolerance.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[screens]
{{screens}}
[/screens]

[capture_matrix]
{{captureMatrix}}
[/capture_matrix]

[baseline]
{{baseline}}
[/baseline]

[conventions]
{{conventions}}
[/conventions]

`[capture_matrix]` lists the viewports, themes and text directions. `[baseline]` names the version or earlier captures to compare against.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many pairs pass, fail or could not be decided, and the main faults",
  "data": {
    "pairs": [
      {"screen": "checkout", "viewport": "375x812", "theme": "dark", "direction": "rtl", "before": "captures/checkout-375-dark-rtl-before.png", "after": "captures/checkout-375-dark-rtl-after.png", "diff_ratio": 0.042, "regions": ["footer"], "verdict": "fail", "reason": "the total is clipped at the right edge"}
    ],
    "masks": ["order time in the header"],
    "tolerance": {"value": "the tolerance", "source": "where it is recorded"},
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "image", "title": "checkout 375 dark rtl after", "path": "captures/checkout-375-dark-rtl-after.png"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `pairs` (list): one entry per combination in the matrix. `verdict` is `fail`, `pass` or `cant_decide`; `reason` is not empty. `diff_ratio` is a number from 0 to 1, or null when not measured.
- `masks` (list): empty when nothing was masked.
- `tolerance` is null when none is recorded.
- `open_questions` (list): empty when none are open.
- `files` lists every capture written.

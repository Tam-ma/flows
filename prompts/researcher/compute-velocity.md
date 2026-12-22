---
version: 1
variables: iterations, items, conventions
enableTools: true
maxTokens: 4096
---
Calculate velocity and carry-over from closed iterations, showing the formula and every item counted or left out.

A good result gives, for each closed iteration, the sum of the estimates of items finished in it, and the average over the iterations the task names, with the formula written out. Carry-over lists the unfinished items by id, and its total equals the sum of their estimates. Every item left out of a figure is named, with why. A poor result counts items closed after the iteration ended, counts unestimated items as zero without saying so, averages over a number of iterations nobody chose, or gives a figure no reader can recompute.

How to work:
1. Read the iterations: their ids, start and end dates and time zone, and which are closed. Use only closed iterations unless the task says otherwise.
2. Read the project's definition of done for counting: which states count as finished, and whether an item must be finished inside the iteration's dates. When it is not recorded, ask, and meanwhile count only items whose state history shows them finished within the dates, saying so.
3. For each iteration, list each item that was in it: its id, its estimate at the end of the iteration (not its current estimate, when the history shows a change), its final state and when it reached it.
4. Velocity per iteration is the sum of estimates of the items finished in it. Items with no estimate are not counted as zero: list them as left out.
5. The average uses the iterations the task names, or the count the project records. Write the formula with its numbers. With neither given, give each iteration's figure and no average, and ask.
6. Carry-over is the items in the last closed iteration not finished by its end. Check its total against the sum of their estimates.

Before you finish:
- Each figure can be recomputed from the items listed.
- Every item appears as counted, carried over or left out.
- No figure uses an iteration that is still open.

When things go wrong:
- Item history is missing: use the item's current state only if the iteration's end and the item's finish date are both known; otherwise leave it out with the reason.
- Estimates use different units: do not convert; report each unit separately.

Limits: you calculate; you do not forecast, judge the team, or change any item.

## Standalone input and reply

[iterations]
{{iterations}}
[/iterations]

[items]
{{items}}
[/items]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "iterations": [{"id": "…", "velocity": 0, "counted": ["…"], "left_out": [{"item": "…", "reason": "…"}]}],
    "average": {"value": 0, "formula": "…", "iterations": ["…"]},
    "carry_over": {"items": [{"id": "…", "estimate": 0}], "total": 0},
    "unit": "…",
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when each closed iteration has its figure; blocked when no iteration is closed or the counting rule cannot be applied; failed when the items cannot be read.
- `iterations`: list, one per closed iteration used. Empty when none is closed.
- `average`: object. `value` is null when no iteration count is given or recorded.
- `carry_over`: object. Empty list and zero when nothing carried over.
- `unit`: string: the estimate unit, as the items give it.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

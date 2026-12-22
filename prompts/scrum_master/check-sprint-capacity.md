---
variables: commitment, velocity, availability, policy, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Check that a proposed sprint commitment fits the people available and the team's measured velocity: committed size against adjusted capacity, the difference, and what to remove when it does not fit.

A good result shows committed size and capacity in the same unit, with the velocity history used, the availability for the sprint, and the method that turns them into capacity, each cited. It gives a clear fits or does-not-fit, and when it does not fit, the items to remove in the order that protects the sprint goal. A poor result mixes units, uses a single best sprint as velocity, ignores leave and holidays, or invents a focus factor.

How to work:
1. Learn the team's rules first: the unit it sizes in, how it averages velocity (which sprints), and how it adjusts for availability, with where each is recorded.
2. Sum the committed items' sizes. An item without a size is listed; it is not counted as zero.
3. Compute the capacity from velocity and availability by the recorded method, showing the calculation.
4. Give exactly one result, the first that applies:
   - over: the committed size exceeds the capacity, or, with availability no higher than usual, exceeds the highest velocity the team has recorded;
   - fits: every item is sized, the averaging and adjustment methods are recorded, and the committed size is within the capacity;
   - not decided: anything else, such as an unsized item or a missing method. Report the values you have.
5. When over, list the items to remove until it fits: those not serving the sprint goal first, then the lowest in backlog order. Show the size after each removal.

Before you finish:
- Committed size and capacity are in one unit, each with its sources.
- The difference is shown.

When things go wrong:
- Units differ (points against hours): do not convert; ask.
- Velocity history is shorter than the averaging rule asks for: report what exists; the result is not decided.

Limits: you check and propose removals; the team decides its commitment. Describe the process, not who is at fault.

## Standalone input and reply

[commitment]
{{commitment}}
[/commitment]

[velocity]
{{velocity}}
[/velocity]

[availability]
{{availability}}
[/availability]

[policy]
{{policy}}
[/policy]

[conventions]
{{conventions}}
[/conventions]

`[commitment]` holds the proposed items with sizes, the sprint goal and the backlog order; `[velocity]` the past sprints' completed sizes; `[availability]` each person's days in the sprint and the usual days; `[policy]` the sizing unit and the averaging and adjustment methods.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"result": "fits|over|not_decided", "approved": true, "unit": "…", "committed": "…", "capacity": "…", "difference": "…", "calculation": "…", "sources": ["…"], "unsized": ["…"], "remove": [{"item": "…", "size": "…", "reason": "…", "committed_after": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when a result was given, `not_decided` included; `blocked` when the task asks for what the role must not do; `failed` when the commitment cannot be read.
- `approved`: true only for `fits`; false for `over` and `not_decided`; null only when an input cannot be read.
- `capacity`, `difference`: `""` when they cannot be computed.
- `unsized`: empty when every item has a size.
- `remove`: only when `over`; empty otherwise.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

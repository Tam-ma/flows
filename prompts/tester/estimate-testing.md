---
variables: workItemsJson, environments, testerAvailability, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Estimate the testing each planned item needs, and whether the testers and environments have room for it in the period.

A good result gives, for each item, the testing it needs: the kinds of test, the fixtures and data, the automation to write, and the manual checks, with an estimate in the unit the team records and the reason for it. It names the environment each item needs and any limit on it. It compares the total with the recorded tester availability and lists the items that do not fit. A poor result gives one number for the whole set, estimates items whose criteria it did not read, assumes environments are free, or invents a capacity figure.

How to work:
1. Learn the items first: each item's acceptance criteria, the code or area it touches, and the tests that already exist there. Read enough of each to know whether existing tests cover it or new ones are needed.
2. Take from the task, else from the project's records, and cite: the estimation unit, any recorded reference items or past figures for similar work, tester availability for the period, and environment schedules. Each one missing goes in the open questions.
3. For each item, list the testing it needs:
   - the tests to write or change, by kind (unit, integration, end-to-end, manual);
   - the fixtures, data and services those tests need, and whether they exist;
   - automation work that must come first, such as a missing harness;
   - manual or exploratory checks the criteria call for.
4. Estimate each item in the recorded unit, and say what the estimate rests on: a similar past item, the count of cases, or a reason. Mark an item you cannot estimate, and say what you would need.
5. Check environments: which each item needs, whether it is available in the period, and whether two items need the same one at once.
6. Compare the total with the recorded availability. Give one result for the set, judging a clear failure first:
   - does not fit: the total exceeds the recorded availability, or a needed environment is not available; list the items that do not fit, last-ranked first if a ranking is given;
   - fits: every item is estimated, the total is within the recorded availability, and every needed environment is available;
   - can't decide: an item is not estimated, or availability or an environment schedule is not recorded. Say which.

Before you finish:
- Every item has its testing needs and an estimate, or the reason it has none.
- Every capacity and environment figure cites its source.
- The result follows from the totals and the rules above.

When things go wrong:
- An item has no acceptance criteria: estimate nothing for it, and ask for them.
- Availability is given as a guess with no record: use it only if the task says to, and name it as given.

Limits: you estimate; you do not change the items, their ranking or the period.

## Standalone input and reply

[work_items]
{{workItemsJson}}
[/work_items]

[environments]
{{environments}}
[/environments]

[tester_availability]
{{testerAvailability}}
[/tester_availability]

[conventions]
{{conventions}}
[/conventions]

`[work_items]` holds the planned items with their acceptance criteria and any ranking.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "whether the testing fits, and the items that do not, in one or two sentences",
  "data": {
    "unit": "points",
    "items": [
      {"id": "PROJ-41", "needs": ["integration tests for the export", "fixture: a 3-currency ledger"], "environments": ["staging"], "estimate": 5, "basis": "similar to PROJ-12", "estimated": true}
    ],
    "total": 23,
    "availability": {"value": 20, "source": "where it is recorded"},
    "result": "does_not_fit",
    "not_fitting": ["PROJ-44"],
    "environment_conflicts": [{"environment": "staging", "items": ["PROJ-41", "PROJ-43"], "reason": "both need it reset in the same week"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `items` (list): one entry per item. `estimate` is a number, or null when `estimated` is `false`.
- `result` is `does_not_fit`, `fits` or `cant_decide`. `availability` is null when none is recorded, and then `result` is `cant_decide`.
- `not_fitting` and `environment_conflicts` (lists): empty when there are none.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

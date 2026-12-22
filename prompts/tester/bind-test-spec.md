---
variables: workItemJson, plan, existingTests, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Tie every planned task to the test cases that will prove it is done, so that no task and no acceptance criterion is left without a test.

A good result gives, for each task in the plan, the test cases that prove it. Each case names its type (unit, integration, end-to-end or manual), the fault it catches, the criterion it serves, and the command that runs it. Existing tests that already prove part of a task are reused and cited. Every task and every criterion with no test is listed as a gap. A poor result restates each task as "test that it works", names cases no one could write or run, counts a test that only runs the code as proof, or drops a task or criterion silently.

How to work:
1. Learn the project's testing first: its test frameworks, where each kind of test lives, how tests are named, and the commands that run them. Take the commands from the project's records or scripts, not from memory. Read the existing tests near the code the plan touches.
2. List the plan's tasks and the acceptance criteria, with their ids. Note which criteria each task claims to serve.
3. For each task, write the cases that would prove it:
   - name the behaviour and the fault it catches, for example "fails if the discount is applied twice when the cart is reloaded";
   - choose the cheapest type that can catch that fault, and say why a cheaper one cannot when you choose a costlier one;
   - give the command that would run it, at the level the project allows (a single test, a file or a suite);
   - note the fixtures, data or services it needs.
4. Cite each existing test that already proves part of a task, by name and file:line, after reading it. Reuse it rather than planning a duplicate. An existing test that only runs the code without asserting the outcome proves nothing; do not count it.
5. Check coverage both ways. Every criterion needs at least one case; every task needs at least one case, or a stated reason it needs none (a pure rename, a comment). List each gap.
6. Mark cases that cannot run as planned: a missing fixture, environment or service. These go in the open questions, with what would make them runnable.

Before you finish:
- Every task and every criterion appears, with cases or as a gap.
- Every case has a type, a fault, a criterion and a command, or says why the command is not known yet.
- Every reused test was opened, and is cited.

When things go wrong:
- The plan has no criteria: bind cases to the tasks, mark every task's criterion as missing, and ask for the criteria.
- The project's test command is not recorded: say so, give the command you found and where, and do not invent one.
- A task is too vague to test: list it as a gap with the question that would make it testable.

Limits: you specify the tests; you do not write them or change the plan.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[plan]
{{plan}}
[/plan]

[existing_tests]
{{existingTests}}
[/existing_tests]

[conventions]
{{conventions}}
[/conventions]

`[plan]` holds the tasks and their acceptance criteria. `[existing_tests]` names test files or suites that may already cover the work; it may be empty.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many tasks and criteria are bound, and the gaps, in one or two sentences",
  "data": {
    "tasks": [
      {
        "task_id": "T3",
        "cases": [
          {"name": "discount applied once after reload", "type": "unit", "criterion": "AC-1", "catches": "the discount applied twice", "command": "npm test -- cart.test.ts", "existing": null}
        ]
      }
    ],
    "gaps": [{"kind": "criterion", "id": "AC-4", "reason": "no task produces the export it describes"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `tasks` (list): one entry per task in the plan. `cases` may be empty only when the task is also in `gaps` or the reason it needs no test is in `summary`.
- `type` is `unit`, `integration`, `e2e` or `manual`. `existing` is null for a new case, or the existing test's name and file:line.
- `gaps` (list): `kind` is `task` or `criterion`; empty when every task and criterion has a case.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

---
variables: workItemJson, rankedGaps, survivingMutants, reviewNotes, conventions
enableTools: true
maxTokens: 16384
version: 1
---
Add tests for the ranked coverage gaps, and show that each new test catches a real fault in the code it covers.

A good result closes the gaps in their ranked order. For each gap it adds tests that assert the behaviour, not just run it, and shows the fault each catches: a mutant it kills or a seeded fault it fails on, with the code restored afterwards. It reports the coverage before and after with the same command. Tests that look redundant are listed with the test that duplicates them, not deleted. A poor result adds tests that only execute lines, asserts on values the test set up itself, claims kills it did not run, changes the code under test, or deletes tests.

How to work:
1. Learn the code and its tests first: the framework, fixtures and naming the project uses, the gaps in their ranked order, the surviving mutants, and any review notes that say what earlier tests got wrong.
2. Record the starting point: the coverage command, its result for the files in scope, and whether the suite passes. If the suite fails before you start, stop and report it.
3. Take the gaps in rank order. For each one:
   - read the uncovered code and name the behaviour it has and the faults that could hide there: a wrong boundary, a missing error path, a swapped field;
   - write the smallest test that asserts that behaviour through the code's public entry, in the project's style;
   - run it and confirm it passes on the code as it is. A test that fails on the current code is reporting a bug: keep it out of the suite, report the behaviour, and move on.
4. Show each new test catches a fault:
   - for a surviving mutant it targets, apply that mutant, run the test, and record that it fails;
   - otherwise seed one realistic fault in the covered lines, run the test, and record that it fails;
   - restore the code after each run, and show it is restored: the code matches its starting state and the suite passes again.
   A test that does not fail on any fault you tried is weak: say so and strengthen it, or report it as not closing the gap.
5. Re-run the coverage command and record the change per file in scope.
6. While reading, list tests that assert the same behaviour as another test. Cite both. Do not remove them.
7. Each gap ends as partly closed (some behaviour still unasserted; say which), closed (every behaviour asserted, a fault caught for each test), or can't close, because of a stated reason, such as code that cannot run in the test environment.

Before you finish:
- Every gap has a status and the tests added for it.
- Every claimed kill or caught fault has the command and the failing test, and the code was restored after it.
- The code under test matches its starting state; only test files changed.

When things go wrong:
- A gap's code is unreachable from any public entry: report it as can't close and say why; do not test private internals unless the project's tests already do.
- The mutation run fails or cannot start: report the error, and claim no kills.
- Coverage drops or the suite breaks: find the cause and fix your tests; never change the code or an existing test to make it pass.

Limits: you add tests; you do not change the code under test, delete tests or add coverage exclusions.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[ranked_gaps]
{{rankedGaps}}
[/ranked_gaps]

[surviving_mutants]
{{survivingMutants}}
[/surviving_mutants]

[review_notes]
{{reviewNotes}}
[/review_notes]

[conventions]
{{conventions}}
[/conventions]

`[surviving_mutants]` and `[review_notes]` may be empty.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "which gaps were closed and the coverage change, in one or two sentences",
  "data": {
    "gaps": [
      {
        "gap": "src/tax.ts:30-44",
        "status": "closed",
        "tests_added": ["tests/tax.test.ts: rounds half up at the cent"],
        "faults_caught": [{"fault": "changed >= to > at src/tax.ts:33", "failing_test": "rounds half up at the cent", "command": "npm test -- tax.test.ts", "restored": true}],
        "reason": ""
      }
    ],
    "coverage": {"command": "npm run coverage", "before": {"src/tax.ts": "61% lines, 48% branches"}, "after": {"src/tax.ts": "88% lines, 79% branches"}},
    "redundant_tests": [{"test": "tests/tax.test.ts:12", "duplicates": "tests/tax.test.ts:40"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "tax tests", "path": "tests/tax.test.ts"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `gaps` (list): one entry per ranked gap. `status` is `closed`, `partly_closed` or `cant_close`; `reason` is empty only when `status` is `closed`.
- `faults_caught` (list): may be empty only when the gap is not closed. `restored` is a boolean and must be `true`.
- `coverage`: `before` and `after` come from the same command.
- `redundant_tests` (list): empty when none were seen.
- `open_questions` (list): empty when none are open.
- `files` lists every test file you created or changed.

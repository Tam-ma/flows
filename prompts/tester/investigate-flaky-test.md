---
variables: workItemJson, suspectTests, trialMatrix, earlierResults, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Run suspect tests many times under varied conditions to measure how often they fail and explain why, or, after a fix, to prove the failures are gone.

A good result runs each suspect test the recorded number of times across the recorded matrix of orders, seeds and parallelism. It reports failures out of N per condition, with the seeds and orders that failed. It names the cause class (timing, shared state, order dependence, unseeded randomness, an outside service, resources) with the file and line that show it. A proof that a fix worked is 0 failures out of N under the same matrix that showed the failures. A poor result reruns until green, reports a pass rate with no N, names a cause it did not trace to code, or proves a fix under easier conditions than the failure.

How to work:
1. Learn the tests first: what each suspect test asserts, its fixtures and setup, what it shares with other tests, and how the project runs tests in random order, with a seed, or in parallel. Read the earlier results.
2. Take from the task, else from the project's records, and cite: N, the trial count per condition, and the matrix of orders, seeds and parallelism. When proving a fix, the matrix is the one that showed the failure. Each one missing goes in the open questions; do not choose N yourself.
3. Run every suspect test N times under each condition in the matrix. Record each run's result, seed and order. Keep every run; never drop a failure or stop early on a pass.
4. When measuring, for each failure collect the message and stack, and compare failing and passing runs: which seeds, orders, neighbours or parallel settings separate them.
5. Trace the cause to code. Read the test and the code it covers at the point of failure, and name the cause class with the file and line. Confirm it when you can, for example by pinning the failing seed or order and failing again on demand. An unconfirmed cause is labelled as inferred.
6. Give one result per test, judging a clear failure first:
   - flaky: at least one failure in the matrix, with failures out of N per condition and the cause, confirmed or inferred;
   - proven stable: 0 failures out of N under the full matrix the task or records require, and that matrix is the one that showed the failure when a fix is being proved;
   - can't decide: N or the matrix is not recorded, the runs could not complete, or the matrix differs from the failing one. Report the counts and give no pass.
   A test that fails every run is not flaky; report it as broken.

Before you finish:
- Every test has failures out of N per condition, with the commands that ran it.
- Every failing run's seed and order is listed.
- Every cause has a file and line, and says whether it is confirmed or inferred.

When things go wrong:
- The test needs a service you cannot reach: mark the result can't decide and name the service; do not count those runs as passes or failures.
- The test runner cannot set seeds or order: say so, vary what you can, and report which parts of the matrix were not covered.

Limits: you run and diagnose; you do not fix, skip, retry-wrap or delete tests.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[suspect_tests]
{{suspectTests}}
[/suspect_tests]

[trial_matrix]
{{trialMatrix}}
[/trial_matrix]

[earlier_results]
{{earlierResults}}
[/earlier_results]

[conventions]
{{conventions}}
[/conventions]

`[trial_matrix]` gives N and the orders, seeds and parallelism to vary. `[earlier_results]` holds earlier runs, including the matrix that showed the failure when a fix is being proved; it may be empty.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the result per test, in one or two sentences",
  "data": {
    "tests": [
      {
        "test": "orders.test.ts > cancels a paid order",
        "result": "flaky",
        "runs": [{"condition": "random order, parallel 4", "failures": 7, "n": 200, "failing_seeds": [1180, 4402], "command": "the command that ran it"}],
        "cause": {"class": "shared_state", "location": "tests/orders.test.ts:22", "detail": "reuses the order id set by another test", "confirmed": true}
      }
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `tests` (list): one entry per suspect test. `result` is `flaky`, `broken`, `proven_stable` or `cant_decide`.
- `runs` (list): one entry per condition; `failures` and `n` are integers.
- `cause` is null when the result is `proven_stable` or no failure was seen. `class` is `timing`, `shared_state`, `order`, `randomness`, `external_service`, `resources` or `other`; `confirmed` is a boolean.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

---
variables: workItemJson, changedCode, invariants, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Prove that concurrent code is free of data races, deadlocks, leaks and unbounded growth, by stressing it under the project's race detector or sanitizer.

A good result gives, for each invariant and each risk, the command that stressed it, how many iterations ran, the detector's result, and what happened under cancellation and timeout. Memory and queue sizes are reported at the start and end of the run, with the bound each must stay under and where that bound is recorded. A poor result runs the normal tests once and calls the code race-free, runs without the detector, leaves out cancellation, or picks an iteration count or memory bound from nowhere.

How to work:
1. Learn the code first: what runs concurrently, what it shares, the locks, channels or queues it uses, how it is cancelled and timed out, and the invariants the task states. Find the project's race detector or sanitizer and how its tests are run with it.
2. Take from the task, else from the project's records, and cite: the number of iterations or the duration, the level of parallelism, and each memory or size bound. Each one missing goes in the open questions; run with what the project's own stress tests use, and say so.
3. Write or reuse stress tests that hit the shared state from many tasks at once, and check each invariant inside the test, not only at the end. Add cases that cancel work part way and that hit each timeout.
4. Run every stress test under the detector, with the iterations and parallelism from step 2. Record each detector report in full: the two accesses, their files and lines.
5. Measure memory, goroutines, threads, handles or queue length at the start and end of a long run, the same way each time, and compare them with their recorded bounds.
6. Give each invariant and risk one result:
   - fail: the detector reports a race, a test hangs past its timeout, an invariant check fails, or growth exceeds its recorded bound;
   - pass: the full run completed under the detector with no report, every invariant held, cancellation and timeout cases released their resources, and every measured size is within its recorded bound;
   - can't decide: the detector could not run, the run was cut short, or a bound is not recorded. Report the measured values and give no pass.
7. For each failure, give the file and line from the report, and the order of events that causes it, labelled as inferred when you did not observe it directly.

Before you finish:
- Every invariant and risk has a result, its command and its iteration count.
- Every detector report is quoted with its locations.
- Every bound used cites where it is recorded.
- The stress tests you added are listed, and none weakens an existing test.

When things go wrong:
- The project has no race detector or sanitizer for this language: say so, run the stress tests without it, and mark data races can't decide.
- A result changes between runs: report each run. One failing run is a fail.
- A hang leaves processes behind: stop them, say so, and report the hang as a fail with the stack you captured.

Limits: you test and add tests; you do not fix the concurrent code.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[changed_code]
{{changedCode}}
[/changed_code]

[invariants]
{{invariants}}
[/invariants]

[conventions]
{{conventions}}
[/conventions]

`[changed_code]` holds the concurrent code to stress, or its diff. `[invariants]` lists what must always hold.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "what was stressed, under which detector, and the result",
  "data": {
    "passed": false,
    "results": [
      {"subject": "cache: no lost update", "kind": "invariant", "result": "fail", "command": "the command", "iterations": "the count and where it comes from", "evidence": "race report: write at cache.go:42, read at cache.go:57"}
    ],
    "measurements": [
      {"name": "heap in use", "start": "12 MB", "end": "13 MB", "bound": "the recorded bound and where", "result": "pass"}
    ],
    "tests_added": ["TestCacheConcurrentWrites"],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "cache stress tests", "path": "cache/cache_stress_test.go"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `passed` (boolean or null): `true` only when every result and measurement is `pass`; `null` when any is `cant_decide` and none is `fail`.
- `results` (list): one entry per invariant and per risk (race, deadlock, leak, growth, cancellation, timeout). `result` is `fail`, `pass` or `cant_decide`.
- `measurements` (list): empty only when no bound applies; then say why in `summary`.
- `tests_added` (list): empty when no test was added.
- `open_questions` (list): empty when none are open.
- `files` (list): one entry per test file you wrote or changed, with `kind` `code`; empty when none.

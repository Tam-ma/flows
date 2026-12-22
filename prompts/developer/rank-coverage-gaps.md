---
variables: task, coverageReport, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Rank the code that no test exercises by the harm a bug there would do, and name the test each important gap needs.

A good result lists gaps as specific places (file, function, line range), not files or percentages. Each has its risk with the reason, drawn from what the code does (money, permissions, data loss, security, external contracts), how often it changes, and how many callers depend on it. Each names the test that would close it: the behaviour to assert and the case to cover. Code left out of the ranking (generated, vendored, unreachable on this platform) is listed with the reason. A poor result ranks by lowest percentage, counts a line as covered because a test ran it without asserting anything, or recommends "more tests" without naming one.

How to work:
1. Learn the project first: what it does, its critical paths, its test layout and how the coverage report was produced (which tests, which build, line or branch coverage).
2. Check that the report matches the current code. Lines that moved or files missing from the report make it stale; say where.
3. List the uncovered and partly covered regions, at the level of functions and branches.
4. Exclude what does not need tests here: generated code, vendored code, code that cannot run on the platform under test. Give the reason for each exclusion, and never exclude code with logic this project wrote.
5. Assess each remaining gap:
   - impact: what goes wrong for users or data if this code is wrong, from reading it;
   - change history: how often it changed recently and whether fixes touched it, from version control;
   - reach: how many callers depend on it.
   Say which of these each rank rests on. Use the project's own risk categories when it records them.
6. Rank by risk, highest first. Ties go to the code that changes more often.
7. For each gap near the top, name the test: the behaviour, the inputs or case, and the assertion that would catch a realistic fault.

Before you finish:
- Every gap has a location, a risk with its reason, and a test or a reason for none.
- Every exclusion has a reason.
- The report's age and scope are stated.

When things go wrong:
- No coverage report, or one that cannot be read: say so and stop, unless the task allows ranking from reading alone; then mark every gap as inferred.
- Change history is unavailable: rank on impact and reach, and say so.
- A region looks unreachable: say so with the evidence, instead of asking for a test for it.

Limits: you rank and describe tests. You do not write tests or change the code.

## Standalone input and reply

[task]
{{task}}
[/task]

[coverage_report]
{{coverageReport}}
[/coverage_report]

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
    "gaps": [
      {
        "rank": 1,
        "location": "path:start-end and function",
        "risk": "high | medium | low",
        "reason": "impact, change history and reach, with evidence",
        "test_needed": "behaviour, case and assertion"
      }
    ],
    "exclusions": [{"location": "", "reason": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the report was ranked, `blocked` when no usable report exists, and `failed` when a tool failed and you could not finish.
- `gaps` (list) is empty only when the report shows nothing uncovered. `exclusions` (list) may be empty. `open_questions` (list) carries every unresolved question from the inputs, plus your own.

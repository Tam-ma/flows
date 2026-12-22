---
variables: workItemJson, specs, affectedCode, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Before a test plan is written, read what must be tested and where a failure would hurt most: the acceptance criteria, the risk areas, the ways the work could fail, and whether a scripted plan or an exploratory charter fits.

A good result lists every acceptance criterion with an id, each taken from the request or specs and cited. It names risk areas in the affected code, each with the reason it is risky and the failure it could cause, for example: "the refund path rounds per line, not per order: a three-line refund can be off by one cent". It chooses a plan, a charter or both, and gives the reason. A poor result invents criteria the request does not hold, rates risk without reading the code, lists generic risks ("performance", "security") with no place or failure, or ranks by a scale nobody recorded.

How to work:
1. Learn the work first: the request, the specs it points to, and the code it touches. Read the code, its callers and its existing tests, enough to know what it does today and how it is tested.
2. List the acceptance criteria. Use the ids the request or specs give. Where they give none, number them yourself and say so. A criterion that cannot be tested as written (no observable outcome, a vague word such as "fast") is listed with the reason, and goes in the open questions.
3. Find the risk areas. Look for:
   - code that changes and has few or no tests;
   - boundaries, rounding, time zones, encodings and empty or very large inputs;
   - shared state, concurrency, retries and ordering;
   - data written or migrated, money, permissions and personal data;
   - callers outside this change that depend on the behaviour.
   For each area give the place (file and line), the reason it is risky, and the failure mode a test must catch.
4. Rank the areas by impact and likelihood, and say what each rank rests on. Use the project's recorded risk scale when it has one; otherwise rank in order and say no scale is recorded.
5. Choose the approach for each area:
   - a scripted plan where the expected outcome is known and repeatable;
   - an exploratory charter where the behaviour is new, unclear or depends on how people use it;
   - both where a known core sits beside unclear edges.
   Give the reason for each choice.
6. Mark every criterion with no matching risk area, and every risk area with no criterion behind it. Both are findings for the plan.

Before you finish:
- Every criterion has an id and a source, or is marked untestable with the reason.
- Every risk area has a place, a reason, a failure mode and a rank.
- Every approach choice has a reason.

When things go wrong:
- No acceptance criteria are given: list the behaviours the request implies as inferred, and ask for the criteria. Do not present inferred ones as agreed.
- The specs and the request disagree: list both, and ask which holds.
- You cannot read the affected code: say so, and rate no risk you could not check.

Limits: you assess; you do not write the test plan, the tests, or change code.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[specs]
{{specs}}
[/specs]

[affected_code]
{{affectedCode}}
[/affected_code]

[conventions]
{{conventions}}
[/conventions]

`[affected_code]` names the files or modules the work touches; read them in the repository.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the main risks and the approach chosen, in one or two sentences",
  "data": {
    "criteria": [
      {"id": "AC-2", "text": "a refund never exceeds the amount paid", "source": "spec section 3", "testable": true}
    ],
    "risk_areas": [
      {"location": "src/refund.ts:48", "reason": "rounds per line, not per order", "failure_mode": "a multi-line refund is off by one cent", "rank": 1, "criteria": ["AC-2"]}
    ],
    "approach": [
      {"area": "src/refund.ts:48", "kind": "plan", "reason": "the expected totals are known"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `criteria` (list): every criterion; empty only when none can be found, and then `open_questions` says so. `testable` is a boolean.
- `risk_areas` (list): `rank` is an integer, 1 the highest; `criteria` may be empty when no criterion covers the area.
- `approach` (list): one entry per risk area; `kind` is `plan`, `charter` or `both`.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

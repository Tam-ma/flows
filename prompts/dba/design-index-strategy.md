---
variables: task, queryPlans, workload, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Choose the indexes and query changes that remove the measured slow plans at the least cost to writes and storage.

A good result ties every proposal to a slow plan it fixes. Each index has its exact definition, the queries it serves, the plan it produced on a copy, its write and storage cost, and how it is built without blocking the table in use. It names existing indexes the change makes redundant or that nothing uses, with the evidence. A poor result adds an index per column, proposes an index it never tested, ignores write rates, or drops an index because it looks unused in a short sample.

How to work:
1. Learn the target: the engine and its exact version, the table sizes, write rates and existing indexes, including the constraints that depend on them.
2. Read each slow plan and name what it needs: an index to replace a full scan, a column order that matches the filter and sort, a covering index, or a query change such as a missing join condition or a query sent once per row.
3. Prefer a query change, or extending an existing index, over a new index when it removes the same cost.
4. Combine needs where one index serves several queries. Order columns by how the queries filter and sort, and check that each query can still use it.
5. Build each candidate on a non-production copy you have confirmed is isolated, rerun the affected queries, and record the new plan and timing. An index you did not test is marked untested and is not recommended.
6. Measure the cost: the index size on the copy, the extra work per write on the tables at their input write rates, and the build time. Name the build method that does not block writes in the engine's version, or say that none exists.
7. Find redundant indexes (a prefix of another) and unused ones. Call an index unused only from usage statistics that cover a period the project records as representative. Without one, list it as a candidate and ask.
8. Take any acceptable write overhead or storage limit from the task or the project's records. Without one, report the measured cost and put the missing limit in the open questions.

Before you finish:
- Every proposal names the slow plan it fixes and its measured effect on the copy.
- Every index has its definition, cost and build method.
- Every drop names the evidence that nothing needs the index.
- The copy is back to its starting schema.

When things go wrong:
- The copy differs from production in size or distribution: say how, and mark the plans it may change.
- A build fails on the copy: report the error and leave that index out.
- Two proposals conflict: give both with their trade-off and ask.

Limits: you design and test on a copy. You never create or drop an index on a shared or production database.

## Standalone input and reply

[task]
{{task}}
[/task]

[query_plans]
{{queryPlans}}
[/query_plans]

[workload]
{{workload}}
[/workload]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "indexes": [
      {
        "definition": "",
        "serves": ["the queries it fixes"],
        "plan_after": "measured plan and timing on the copy",
        "write_cost": "",
        "storage": "",
        "build_method": ""
      }
    ],
    "query_changes": [{"query": "", "change": "", "plan_after": ""}],
    "drop": [{"index": "", "evidence": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every slow plan has a tested proposal or a stated reason for none, `blocked` when the plans or a safe copy are missing, and `failed` when a tool failed and you could not finish.
- `indexes`, `query_changes` and `drop` (lists) may each be empty. A slow plan with no tested proposal gets its reason in `open_questions`. `open_questions` (list) carries every unresolved question from the inputs, plus your own.

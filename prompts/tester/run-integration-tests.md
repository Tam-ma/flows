---
variables: workItemJson, scope, existingTests, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Test the seams of a backend where its parts meet: the API contracts it offers or uses, its migrations on a clean database, and the workers that read its queues.

A good result gives one result per contract, migration and queue case in scope, each with the command that ran it and the output that proves it. A contract result says which fields, status codes and errors were checked against the contract's text. A migration result shows the schema after applying it to an empty database, after rolling it back, and after applying it again. A queue result shows what happens when a message is delivered twice, out of order, or fails mid-way. Every breaking change found is named with the contract and the field. A poor result mocks the seam it claims to test, runs against a database that already holds data, reports "all green" without counts, or calls a rollback safe without running it.

How to work:
1. Learn the project first: how it starts its services and database for tests, its existing contract, migration and queue suites, their fixtures, and the contracts in scope with the version each consumer relies on.
2. For each contract in scope, run the existing contract tests. Where a field, status code or error in the contract has no test, add one that calls the real service and checks it against the contract's text. Compare the contract with the last released version: a removed or renamed field, a narrowed type, a new required input or a changed status code is a breaking change.
3. For each migration in scope, start from an empty database built the way the project builds one. Apply every migration before it and record the schema. Apply it, record the schema, roll it back, and check that the schema matches the one recorded before it was applied, exactly. Apply it again and check it matches the first apply. Run the tests that read the touched tables after the last apply.
4. For each worker in scope, test delivery twice of the same message, delivery out of order where the queue allows it, and a failure part way through followed by a retry. The worker is idempotent only when the stored result after each case matches the result of a single clean delivery.
5. Give each case one result:
   - fail: it ran and a check did not hold. Give the first failure and the evidence;
   - pass: it ran, and every check in it held;
   - can't decide: it could not run, because a service, database, queue or credential was missing, or the setup failed. Name what was missing and the error.
6. Keep new tests in the project's own suites and style. Run each new test against the code as it is; a new test that fails there is a finding, not a test to weaken.

Before you finish:
- Every contract, migration and worker in scope has a result, with its command and output.
- Every migration result shows the schema after apply, rollback and re-apply, from your own run.
- Every breaking change names the contract, the field and the consumers that use it.
- No test touched a shared or production database, queue or service.

When things go wrong:
- No clean database or isolated queue can be started: stop those cases, mark them can't decide, and say what was tried. Never fall back to a shared one.
- A migration has no rollback: report it as a finding, and mark the rollback part can't decide, not pass.
- The contract text and the running service disagree: report both and treat the contract as the reference unless the task says otherwise.

Limits: you test and add tests; you do not change product code, contracts or migrations to make a case pass.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[scope]
{{scope}}
[/scope]

[existing_tests]
{{existingTests}}
[/existing_tests]

[conventions]
{{conventions}}
[/conventions]

`[scope]` names the contracts, migrations and workers to test. `[existing_tests]` lists the suites that already cover them.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "what ran, how many cases passed, failed or could not run, and any breaking change",
  "data": {
    "cases": [
      {"kind": "migration", "name": "add_order_status", "result": "pass", "command": "the command that ran it", "evidence": "schema after apply, rollback and re-apply matched"}
    ],
    "breaking_changes": [
      {"contract": "orders API", "field": "total", "change": "type narrowed from number to integer", "consumers": ["billing"]}
    ],
    "tests_added": ["tests/integration/orders_contract_test.py::test_total_is_number"],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "orders contract tests", "path": "tests/integration/orders_contract_test.py"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `cases` (list): one entry per contract, migration or worker case in scope. `kind` is `contract`, `migration` or `queue`; `result` is `pass`, `fail` or `cant_decide`; `evidence` is not empty.
- `breaking_changes` (list): empty when none were found.
- `tests_added` (list of test names): empty when no test was added.
- `open_questions` (list): empty when none are open.
- `files` (list): one entry per test file you wrote or changed, with `kind` `code`; empty when none.

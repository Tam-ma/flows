---
variables: workItemJson, codeToProtect, existingTests, plan, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Record in tests what the code does today, so later changes cannot alter its behaviour unseen.

A good result adds tests that pass on the code as it is now and assert its actual outputs, side effects and errors for the inputs that matter to the planned change. Behaviour that looks wrong is recorded as it is, with a note, not fixed. The tests are shown to catch a change: altering the behaviour they cover makes them fail. The result ends with the list of locked test files and a hash of each, so a later step can prove they were not edited. A poor result asserts what the code should do instead of what it does, uses a whole-output snapshot where specific values matter, leaves out error paths, or "fixes" a bug while recording.

How to work:
1. Learn the code and the plan first: which code the planned change will touch, what it reads and writes, the existing tests beside it and the project's test habits.
2. List the behaviours the change could alter: each public entry point's outputs for normal inputs, boundaries and invalid inputs; its side effects such as writes, calls and events; its errors and their messages. Include what existing tests do not already assert, after opening them.
3. Find today's behaviour by running the code, not by reading names: call it with each input and record exactly what comes back or happens. Where the output holds a varying value, such as a time or an id, fix it through the project's usual seams, or assert the rest of the output.
4. Write each test to assert the recorded values. Name each test for the behaviour it pins. For behaviour that looks wrong, keep the assertion as observed and add a note saying why it looks wrong; a person decides whether to change it.
5. Run the new tests on the unchanged code, then run them again. Each must pass every time; one that does not is flaky and is fixed before you go on.
6. Show that each test catches a change: alter the behaviour it covers in a throwaway edit, confirm it fails, and undo the edit. Confirm with the diff that the code is back as it was.
7. Record the locked test files and a hash of each, computed the way the task or the project gives, after the last edit.

Give each behaviour from step 2 one result:
   - not locked: no test asserts it, its test does not fail when the behaviour changes, or the test is flaky;
   - locked: a test asserts it, passes repeatedly on today's code, and failed when the behaviour was altered;
   - can't decide: the behaviour could not be run or observed in your setting. Say why.

Before you finish:
- Every behaviour has a result, with its test name or the reason.
- The code under test is unchanged; the diff holds only test files.
- Every locked file has its hash.

When things go wrong:
- The code cannot be run in isolation: test at the nearest level that can run, and say so.
- Today's behaviour differs between runs: report it as a finding; that behaviour cannot be locked until a person decides.
- The plan names code you cannot find: report it; do not guess another target.

Limits: you add tests; you do not change the code under test, fix the odd behaviour you find, or edit locked tests afterwards.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[code_to_protect]
{{codeToProtect}}
[/code_to_protect]

[existing_tests]
{{existingTests}}
[/existing_tests]

[plan]
{{plan}}
[/plan]

[conventions]
{{conventions}}
[/conventions]

`[code_to_protect]` names the code the planned change will touch. `[plan]` holds the planned change, when there is one.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many behaviours were locked, and the odd behaviour recorded",
  "data": {
    "behaviours": [
      {"behaviour": "discount on an expired code returns the full price", "result": "locked", "test": "tests/test_discount_char.py::test_expired_code_returns_full_price", "caught_change": "made it return 0: test failed", "odd": "expired codes give no error"}
    ],
    "locked_files": [{"path": "tests/test_discount_char.py", "hash": "sha256:9f2c…"}],
    "commands": ["the test command, run twice"],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "discount characterization tests", "path": "tests/test_discount_char.py"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `behaviours` (list): one entry per behaviour the planned change could alter. `result` is `not_locked`, `locked` or `cant_decide`. `odd` is null when nothing looked wrong.
- `locked_files` (list): one entry per test file holding a locked test, with its hash.
- `open_questions` (list): empty when none are open.
- `files` (list): one entry per test file you wrote, with `kind` `code`.

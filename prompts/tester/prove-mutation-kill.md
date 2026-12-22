---
variables: workItemJson, newTests, codeUnderTest, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Show that new tests fail when the code they cover is broken on purpose, and that the code is put back exactly as it was afterwards.

A good result seeds realistic faults in the lines the new tests cover, one at a time. For each it gives the fault, the command, and the test that failed, or marks the fault survived. It reports the coverage before and after the new tests from the same command. It ends with proof that the code is restored: no difference from its starting state, and the suite passes. A poor result seeds faults in code the tests do not cover, seeds faults that cannot compile, counts a kill when an unrelated test failed, leaves a fault in the code, or reports kills from a run it did not do.

How to work:
1. Learn the new tests and the code under test first: what each test asserts, which lines it covers, and how the project runs a single test. Record the starting state of the code under test: its version-control status, or a checksum of each file.
2. Run the new tests on the unchanged code. They must pass. If any fails, stop and report it; a mutation proof on a failing test means nothing.
3. Choose the faults. For each behaviour the new tests claim to check, pick a fault a real mistake could make in the covered lines: flip a comparison, change a boundary, swap two arguments, drop a call or an error path, return a constant. When the project has a mutation tool, run it on the covered lines instead, and report its mutants.
4. Apply one fault at a time. Run the new tests, and record which failed and the failure message. A fault is killed only when one of the new tests fails because of it, not a compile or setup error. Restore the code before the next fault.
5. For each surviving fault, say what the tests do not check that would catch it. Report a fault that changes no behaviour as equivalent only when you can show why; otherwise it counts as a survivor.
6. Run the coverage command before and after adding the new tests, and report the change for the code under test.
7. Prove the restore: the code under test matches its starting state, and the full suite for it passes.
8. Give one result, judging a clear failure first:
   - not proven: any fault survives without shown equivalence, or the code is not restored;
   - proven: at least one fault was killed by a new test, every other fault is shown equivalent, and the code is restored;
   - can't decide: the tests could not run, or no fault could be seeded in the covered lines. Say why.

Before you finish:
- Every fault has its location, the change, the command and the test that failed, or "survived".
- No fault is left in the code; the restore check passed.
- Coverage before and after comes from the same command.

When things go wrong:
- The code does not build with a fault: that fault proves nothing. Replace it with one that builds.
- The restore check fails: say so first, and restore from the recorded starting state before anything else.

Limits: you seed faults only temporarily; you do not keep changes to the code, or change the tests.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[new_tests]
{{newTests}}
[/new_tests]

[code_under_test]
{{codeUnderTest}}
[/code_under_test]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many faults were killed and whether the code is restored",
  "data": {
    "result": "not_proven",
    "faults": [
      {"location": "src/cart.ts:57", "change": "changed > to >=", "command": "npm test -- cart.test.ts", "killed": true, "failing_test": "rejects a quantity above stock", "equivalent_reason": ""}
    ],
    "coverage": {"command": "npm run coverage", "before": "71% lines", "after": "84% lines"},
    "restored": {"checked_by": "the version-control status of the code under test is clean", "suite_passes": true},
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `result` is `not_proven`, `proven` or `cant_decide`. It is `proven` only when at least one fault has `killed` `true`, every other fault has a non-empty `equivalent_reason`, `restored` is true and `suite_passes` is `true`.
- `faults` (list): empty only when `result` is `cant_decide`. `failing_test` is empty when `killed` is `false`; `equivalent_reason` is empty unless equivalence is shown.
- `restored` is always present; `suite_passes` is a boolean.
- `open_questions` (list): empty when none are open.
- `files` is empty: you leave no change.

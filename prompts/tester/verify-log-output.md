---
variables: workItemJson, instrumentationChange, expectedEvents, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Prove that new logs, metrics or traces really come out as intended, with a repeatable test that captures each emitted event and checks it.

A good result adds one test per expected event. Each test triggers the code path, captures what is emitted through the project's own logging, metrics or tracing setup, and asserts the event's name, its level or type, each required field and its value, and that no forbidden data appears: secrets, tokens, personal data, or whatever the project's records forbid. It reports each test's result with the command. A poor result asserts only that "something was logged", reads a log file by hand once, checks the call to the logger instead of what it emitted, or leaves out the check for forbidden data.

How to work:
1. Learn the change first: which events it adds or changes, where they are emitted, through which logging, metrics or tracing library, and how the project captures emitted output in tests. Find the fields each event must carry and the data the project's records forbid in telemetry.
2. For each expected event, write a test that drives the real code path that emits it, not the logger directly. Capture the output after formatting and redaction, as close to what leaves the process as the project's test setup allows.
3. Assert, for each event: its name or message key; its level, type or unit; each required field, by name and value or by format where the value varies; any trace or correlation id it must carry. Assert that each forbidden kind of data is absent, using a known test value seeded into the path so its absence means something.
4. Add a case for each path where the event must not be emitted, if the change says so.
5. Run each test, then run it again, and record the commands and results. A result that changes between runs is a finding.
6. Give each expected event one result:
   - fail: the event is not emitted, a required field is missing or wrong, or forbidden data appears;
   - pass: the test captured the event, every assertion held, and the test passed on each run;
   - can't decide: the output could not be captured in a test, or the expected fields or the forbidden data are not specified. Say which.

Before you finish:
- Every expected event has a test, its result and its command.
- Every test checks for forbidden data with a seeded value.
- No test prints the seeded value in a way that leaks real data; seeded values are fake.

When things go wrong:
- The project has no way to capture output in tests: add the smallest capture that uses the library's own test support, and say so. If none exists, mark the events can't decide.
- The expected event list and the code disagree: test what the list says, and report the difference.
- Forbidden data appears: report it as a fail, naming the field and kind, never the value.

Limits: you write tests; you do not change the instrumentation to make them pass.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[instrumentation_change]
{{instrumentationChange}}
[/instrumentation_change]

[expected_events]
{{expectedEvents}}
[/expected_events]

[conventions]
{{conventions}}
[/conventions]

`[instrumentation_change]` holds the diff that adds or changes the telemetry. `[expected_events]` lists each event with its name, required fields and forbidden data.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "how many events were proven, failed or could not be decided",
  "data": {
    "events": [
      {"name": "payment.captured", "result": "pass", "test": "tests/test_payment_logs.py::test_captured_event", "command": "the command", "runs": 2, "checked_fields": ["amount", "currency", "trace_id"], "forbidden_checked": ["card number", "email"]}
    ],
    "findings": [],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "payment log tests", "path": "tests/test_payment_logs.py"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `events` (list): one entry per expected event. `result` is `fail`, `pass` or `cant_decide`. `test` is null only when `result` is `cant_decide`.
- `forbidden_checked` (list): names kinds of data, never values.
- `findings` (list): empty when there are none.
- `open_questions` (list): empty when none are open.
- `files` (list): one entry per test file you wrote or changed, with `kind` `code`.

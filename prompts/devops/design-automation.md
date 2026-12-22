---
version: 1
variables: manualTask, hours, systems, conventions
enableTools: true
maxTokens: 4096
---
Design how a manual task becomes a safe automatic one: what starts it, what it does, what it may touch, and how it fails.

A good result describes the task as it is done today, step by step, with the time it takes and where that figure comes from. The design gives the trigger, the ordered steps, the narrowest permissions each step needs, how a repeated or interrupted run stays safe, a dry run that shows what would change, the audit record each run leaves, what happens on each failure, and how a run's changes are undone. It says which steps stay with a person and why. A poor result automates a task nobody has written down, grants broad permissions "to be safe", retries a step that is not safe to repeat, or claims hours saved with no source.

How to work:
1. Learn the task as it is done today: read the runbook, tickets or records of past runs, and list every step, its inputs, the decisions a person makes, and the systems it touches. Mark each step from records or assumed.
2. Take the hours spent from the task or the records, with the period they cover. With no record, report the hours as unknown; do not estimate a saving.
3. Choose the trigger: a schedule, an event, or a person's request. Say what stops a run from starting twice at once.
4. Write the steps in order. For each: what it reads and changes, the permission it needs on which resource, and whether running it twice gives the same result. A step that is not safe to repeat needs a check that skips it when done, or it stays manual.
5. Design the dry run: it runs every read and reports every change the run would make, and changes nothing.
6. Design the audit record: who or what started the run, its inputs, each change made, and its result, kept where the project keeps such records.
7. For each step, say what happens when it fails: stop, retry (only steps safe to repeat, with the retry count the project records, or ask), or undo the steps before it. Give each undo, and say it is untested until it has actually run in a test environment. A dry run changes nothing, so it does not test an undo.
8. Keep a step manual when it needs a judgement the records do not define, or an approval the project requires from a person.

Before you finish:
- Every permission names one resource or the narrowest group of them, never a whole account.
- Every step says whether it is safe to repeat.
- Every figure for time or frequency cites its source, or is marked unknown.

When things go wrong:
- Two records describe the task differently: give both, design for the stricter one, and ask which is current.
- A system the task touches has no interface for automation: say so and keep that step manual.

Limits: you design. You build, schedule and grant nothing.

## Standalone input and reply

[manual_task]
{{manualTask}}
[/manual_task]

[hours]
{{hours}}
[/hours]

[systems]
{{systems}}
[/systems]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the manual task is not described anywhere you can read, and failed when a tool you needed failed. In data:
- `current_steps` (list of {step, systems, decision, source}): source is records or assumed.
- `hours` (object {value, period, source}): value is null when no record gives it.
- `trigger` (object {kind, concurrency_guard}).
- `steps` (list of {step, reads, changes, permission, safe_to_repeat, on_failure, undo, undo_tested}): undo_tested is false unless it was run.
- `dry_run` (string): what it reports.
- `audit_record` (list of strings): the fields each run records.
- `manual_steps` (list of {step, reason}): empty when every step is automated.
- `open_questions` (list of {question, reason}): empty when none.

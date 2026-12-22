---
version: 1
variables: schedule, work, conventions
enableTools: true
maxTokens: 4096
---
Set up the approved recurring start of the work the task names, exactly as approved.

A good result has one schedule, matching the approval: the same recurrence, time zone, work and inputs. It shows the next start times computed in that time zone and in UTC, the owner, and how to pause or remove it. An existing schedule that already does the same is reused, not duplicated. A poor result creates a schedule nobody approved, assumes UTC when the approval named another zone, adds a second schedule beside an existing one, or reports it created without reading it back.

How to work:
1. Read the approval: the recurrence, the time zone, the work to start, its inputs, the owner, and who approved it. A schedule without an approval in the inputs is not created: stop and ask. A missing time zone is asked, not assumed.
2. Look for existing schedules of the same work. One with the same recurrence and inputs is reused: report it. One that differs is not changed or removed; report the difference and ask which should stand.
3. Check that the work can be started with these inputs: the work exists, the inputs it requires are all given, and secrets are passed by reference.
4. Create the schedule with the approved values only. Give it a name that says what it starts and for whom.
5. Read it back from the scheduler. Compare each field with the approval; any difference is reported and the schedule is removed or left disabled, as the scheduler allows, and the step is failed.
6. Compute the next three start times from the scheduler's own reading where it gives them, otherwise from the recurrence; give each in the approved time zone and in UTC. Note any start a daylight-saving change moves.
7. State how to pause and how to remove it, and who owns it.

Before you finish:
- The schedule read back matches the approval field by field.
- No second schedule of the same work exists unless the approval asks for it.

When things go wrong:
- The scheduler refuses or errors: report the error; do not retry with changed values.
- The approval and the request differ: follow the approval and report the difference.

Limits: you create or reuse one approved schedule; you never start the work now, change its inputs, or alter another schedule.

## Standalone input and reply

[schedule]
{{schedule}}
[/schedule]

[work]
{{work}}
[/work]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "schedule_id": "…",
    "reused": false,
    "recurrence": "…",
    "time_zone": "…",
    "next_starts": [{"local": "…", "utc": "…"}],
    "owner": "…",
    "how_to_stop": "…",
    "differences": [{"field": "…", "approved": "…", "found": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the schedule exists and matches the approval; blocked when there is no approval, no time zone, or a differing schedule already exists; failed when the scheduler errors or the read-back differs.
- `schedule_id`: string: the created or reused schedule. Empty when none was created.
- `reused`: boolean: true when an existing schedule was reused.
- `recurrence`: string, as read back. Empty when none was created.
- `time_zone`: string, as read back. Empty when none was created.
- `next_starts`: list of the next start times. Empty when none was created.
- `owner`: string. Empty when none was created.
- `how_to_stop`: string: how to pause and remove it. Empty when none was created.
- `differences`: list of differences from the approval, read back or against an existing schedule. Empty when none.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

---
version: 1
variables: flag, approvedShare, health, stopRules, conventions
enableTools: true
maxTokens: 4096
---
Move a feature flag's rollout to the next approved share, only when health since the last step allows it.

A good result gives, for each environment, the share before and after, read back from the flag service, the time of the change (UTC), the health evidence it rested on, when the new step's health can first be judged, and the exact command that returns the flag to its earlier share. A poor result ramps because no alert fired, skips past the approved share, ramps while the previous step's watch time has not passed, or changes targeting rules along with the share.

How to work:
1. Learn the flag first: its environments, its current share and targeting in each, and the rollout plan with its steps, watch time and stop rules, from the task or the project's records.
2. Confirm the approval covers this flag, these environments and this exact share. Read the current share: it must equal the earlier approved step. When it does not, stop; someone else changed it.
3. Judge the health since the last step, against each stop rule's recorded limit, the first that applies:
   - stop: any stop rule is breached for its recorded duration, even if the watch time has not ended;
   - go: the recorded watch time since the last step has passed, every stop rule's signal was read for all of it, and none was breached;
   - hold, because…: anything else, such as a watch time not yet passed, a signal not read, or a stop rule with no limit.
4. On stop or hold, change nothing. Report the signals with their sources.
5. On go, write the command that returns the flag to the current share, then change the share to the approved value and nothing else. Read the share back from the flag service in each environment.
6. Say when the new step can be judged: its change time plus the recorded watch time.

The return command is not run. Report it as not run.

Before you finish:
- Every share before and after is read from the flag service, with the time.
- Every stop rule has its value, limit, source and window.
- Targeting rules are unchanged: compare them before and after.

When things go wrong:
- The change succeeds in one environment and fails in another: report both. Do not retry or reverse the first without the task's say.
- The flag service and the application's own reports disagree on the share: report both, and treat it as hold.

Limits: you change one flag's share to one approved value. You change no targeting, no other flag, and no code.

## Standalone input and reply

[flag]
{{flag}}
[/flag]

[approved_share]
{{approvedShare}}
[/approved_share]

[health]
{{health}}
[/health]

[stop_rules]
{{stopRules}}
[/stop_rules]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked on stop, hold or a missing approval, and failed when the change or a tool failed. In data:
- `decision` (string): go, stop or hold.
- `decision_reason` (string).
- `signals` (list of {rule, value, limit, source, window, breached}): breached is null when not read.
- `shares` (list of {environment, before, after, changed_at}): after is null when nothing was changed.
- `judge_after` (string or null): UTC time; null when nothing was changed.
- `return_command` (string or null): never run; null when nothing was changed.
- `open_questions` (list of {question, reason}): empty when none.

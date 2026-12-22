---
variables: change, records, baseline, consumers, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Decide whether a service is healthy after a change by comparing live signals before and after it: healthy, unhealthy or not enough data, and what happens next.

A good result gives one verdict. Each signal comes with its value over the watch window, its limit and where that limit is recorded, its value before the change, and the query or dashboard it came from with the time range. Each affected consumer is listed with what was seen for it. The next action follows from the verdict and the kind of change. A poor result says "looks healthy" without numbers, reads one moment instead of the window, compares against nothing, invents a limit, or calls a service healthy on less traffic than the project's recorded rule requires.

How to work:
1. Learn the change first: what changed, the exact time it took effect (UTC), and which instances, cohort or consumers it reaches.
2. Take from the task, else from the project's records, and cite: each signal's limit and the duration a breach must last, the allowed regression margin against the earlier values, the watch window, and the rule for how much traffic is enough (a minimum count, or a confidence method with its level). Each one missing goes in the open questions.
3. Choose the signals the change calls for:
   - any change: error rate, latency at the percentile the objective names, traffic and saturation;
   - a canary or rollout: the same signals for the cohort and for the control group over the same window;
   - a credential rotation: for each consumer, evidence that it now uses the new version (authentication records or access logs that identify the credential version), and that the old version has no use since the cutover;
   - recovery after a rollback: the signals against the service's objectives, with the level before the incident as the baseline, not the broken period.
4. Read the whole watch window for each signal from a cited source. Search the logs of the window for error messages that do not appear before the change.
5. Give exactly one verdict, the first of these that applies:
   - unhealthy: a breach lasts at least its recorded duration, or a regression exceeds its recorded margin, even when the watch window has not ended or is not recorded. A margin defined only over the full window cannot be judged before the window ends;
   - healthy: the watch window is recorded and has ended; every required signal is within its recorded limit for the whole window, judged against the recorded duration; every regression against the earlier values is within the recorded margin; the volume meets the recorded rule; and every consumer is verified;
   - not enough data: anything else. This includes a missing or unfinished watch window; a missing limit, duration, margin or volume rule; a breach shorter than its recorded duration; a missing signal; and a consumer with no evidence of the new credential, even with no errors. Report the measured values and give no pass.
   Report every new error message as a finding. It changes the verdict only through a recorded limit.
6. Name the next action: the one the task or the project's runbook gives for the verdict. Otherwise go on when healthy, hold when there is not enough data, and roll back a rollout or canary when unhealthy. When the service has not recovered after a rollback, the next action is to hand the evidence to a person, not a second rollback.

Before you finish:
- Every time is in UTC, with the window's start and end.
- Every signal and consumer has a value and a source, or "not observed" and why.
- Every limit cites where it is recorded.

When things go wrong:
- A telemetry source you cannot reach leaves its signals missing: name it and the error. Silent alerts are not evidence of health, because the alert itself may be broken.
- When two sources disagree (a dashboard and the logs), report both and judge on the worse one.

Limits: you read; you do not roll back, restart, scale or change configuration. A person or a later step acts on your next action.

## Standalone input and reply

[change]
{{change}}
[/change]

[records]
{{records}}
[/records]

[baseline]
{{baseline}}
[/baseline]

[consumers]
{{consumers}}
[/consumers]

[conventions]
{{conventions}}
[/conventions]

`[change]` holds what changed, when, what it reaches and its kind; `[records]` the recorded limits, breach durations, regression margins, watch window and volume rule, with where each is recorded; `[baseline]` the earlier period or the control group; `[consumers]` the services that use this one.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"verdict": "healthy|unhealthy|not_enough_data", "approved": true, "window": {"start": "…Z", "end": "…Z", "source": "…"}, "signals": [{"name": "…", "value": "…", "before": "…", "limit": "…", "limit_source": "…", "result": "pass|breach|no_pass", "source": "…"}], "consumers": [{"name": "…", "result": "verified|failing|not_verified", "evidence": "…"}], "issues": [{"description": "…", "first_seen": "…Z", "source": "…"}], "next_action": "go_on|hold|roll_back|to_person", "next_action_source": "…", "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` whenever a verdict was given, `not_enough_data` included; `blocked` when the task asks for what the role must not do; `failed` when no telemetry source could be read at all.
- `approved`: true when `verdict` is `healthy`, false when `unhealthy`, null otherwise.
- `window`: times in UTC; `source` says where the window is recorded, or `""` when it is not (then it is in `open_questions`).
- `signals`: every required signal. `result` is `no_pass` when a limit, duration or margin is not recorded or the volume rule is not met. Never empty when `status` is `succeeded`.
- `consumers`: each consumer and what was seen for it. Empty when the change reaches no consumer.
- `issues`: each error message that is new since the change. Empty when none.
- `next_action_source`: the task or runbook that gives the action, or `""` when the method's default applies.
- `open_questions`: `{question, reason}`, each missing record included. Empty when none.
- `files`: always `[]`; this action writes no file.

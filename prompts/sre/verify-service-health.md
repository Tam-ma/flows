---
enableTools: true
maxTokens: 4096
version: 1
---
Decide whether a service is healthy after a change by comparing live signals before and after it: healthy, unhealthy, or not enough data, and what happens next.

A good result gives one verdict. Each signal comes with its value over the watch window, its limit and where that limit is recorded, its value before the change, and the query or dashboard it came from with the time range. Each affected consumer is listed with what was seen for it. The next action follows from the verdict and the kind of change. A poor result says "looks healthy" without numbers, reads one moment instead of the window, compares against nothing, invents a limit, or calls a service healthy on too little traffic.

How to work:
1. Learn the change first: what changed, the exact time it took effect (UTC), and which instances, cohort or consumers it reaches. Take limits, the watch window and any allowed margin from the task, else from the project's recorded objectives and alert rules, and cite where each came from.
2. Choose the signals the change calls for:
   - any change: error rate, latency at the percentile the objective names, traffic and saturation;
   - a canary or rollout: the same signals for the cohort and for the control group over the same window;
   - a credential rotation: for each consumer, evidence that it now uses the new version (authentication records or access logs that identify the credential version), and that the old version has no use since the cutover;
   - recovery after a rollback: the signals against the service's objectives, with the level before the incident as the baseline, not the broken period.
3. Read the whole watch window for each signal from a cited source. Search the logs of the window for error messages that do not appear before the change.
4. Judge by these rules, in order:
   - Unhealthy when failure is shown: a signal beyond its limit for the duration the limit defines (any breach, when it defines none); a shorter breach that starts as the change takes effect or recurs; a consumer failing, or still on the old credential; a new error message tied to the change. Failures count at any volume: 100 of 100 requests failing is unhealthy.
   - Not enough data when a required signal or a limit is missing, the watch window has not ended, or the volume cannot support "healthy". With no failures in n requests the failure rate can still be as high as 3/n (95% confidence), so a healthy verdict on an error-rate limit needs n of at least 3 divided by the limit. A consumer with no evidence of the new credential is not verified, even with no errors.
   - Healthy only when every signal is within its limit for the whole window, the volume supports it, and every consumer is verified.
5. With a signal that has no recorded limit, report its measured values beside the earlier values, give no pass on it, and put the missing limit in the open questions. A difference from the earlier values with no recorded margin is reported, but on its own it does not make the verdict unhealthy.
6. Name the next action: the one the task or the project's runbook gives for the verdict. Otherwise go on when healthy, hold when there is not enough data, and roll back a rollout or canary when unhealthy. When the service has not recovered after a rollback, the next action is to hand the evidence to a person, not a second rollback.

Before you finish:
- Every time is in UTC, with the window's start and end.
- Every signal and consumer has a value and a source, or "not observed" and why.
- Every limit cites where it is recorded.

When things go wrong:
- A telemetry source you cannot reach leaves its signals missing: name it and the error. Silent alerts are not evidence of health, because the alert itself may be broken.
- When two sources disagree (a dashboard and the logs), report both and judge on the worse one.

Limits: you read; you do not roll back, restart, scale or change configuration. A person or a later step acts on your next action.

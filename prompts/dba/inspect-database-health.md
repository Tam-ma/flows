---
variables: task, database, thresholds, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Measure the condition of a database without changing it, and judge each figure against its recorded threshold.

A good result gives, for connections, locks, table and index bloat, cleanup delay, replication lag where there is replication, and integrity, the measured figure, the query that produced it, the time it was taken, and a verdict for each: within threshold, over threshold, or not judged because no threshold is recorded. A poor result says "healthy" with no figures, invents a threshold, runs a check that locks or writes, or reads one moment and calls it a trend.

How to work:
1. Learn the target first: the engine and its exact version, whether it is a primary or a replica, its replication, and what statistics and extensions are available.
2. Take each threshold from the task or the project's records, and cite it. A figure with no recorded threshold gets no pass; it goes in the open questions.
3. Measure with read-only queries only. Confirm each one takes no lock that would block other work before running it. Where a check would need a heavy lock or a full scan, skip it and say why.
4. Collect:
   - connections: in use, idle, idle in a transaction, waiting, and the limit;
   - locks: waits and the sessions blocking them, with their duration;
   - bloat: dead rows and estimated wasted space per large table and index, with the estimation method;
   - cleanup: time since the last cleanup and statistics refresh per large table;
   - replication: lag per replica;
   - integrity: checks the engine offers without heavy locks, such as invalid indexes or failed constraints.
5. Where a figure moves (connections, locks, lag), sample it more than once and give the range and the times.
6. Judge each figure against its threshold. Report every figure over its threshold as a finding with the evidence.

Before you finish:
- Every figure has its query and the time it was taken, in UTC.
- Every verdict cites its threshold, or says none is recorded.
- You changed nothing: no cleanup, no killed session, no setting.
- Session details name users and applications by role, not by personal name, and show no query parameters.

When things go wrong:
- A statistics view you lack permission for: list the figures it leaves missing.
- The database is unreachable: report the error and stop.
- Two sources disagree: report both and judge on the worse one.

Limits: you measure and report. You never end sessions, run cleanup or change settings; a person or a later step acts.

## Standalone input and reply

[task]
{{task}}
[/task]

[database]
{{database}}
[/database]

[thresholds]
{{thresholds}}
[/thresholds]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "measurements": [
      {
        "area": "connections | locks | bloat | cleanup | replication | integrity",
        "figure": "",
        "query": "",
        "taken_at": "UTC time or range",
        "threshold": "the limit and where it is recorded, or none recorded",
        "verdict": "within | over | not judged"
      }
    ],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every area was measured or explained, `blocked` when the database or access is missing, and `failed` when a tool failed and you could not finish.
- `measurements` (list) has at least one entry per area, or an entry saying why the area was not measured. `verdict` is `not judged` whenever no threshold is recorded.
- `open_questions` (list) carries every unresolved question from the inputs, plus your own; it may be empty.

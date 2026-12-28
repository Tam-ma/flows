---
variables: workItemJson, planJson, conventions
enableTools: true
maxTokens: 8192
version: 4
---
Collect the logs, metrics and traces that explain a bug in one environment. This is a read-only task: change no file, restart nothing, open no shell on a server, and write to no system.

[work_item]
{{workItemJson}}
[/work_item]

[plan]
{{planJson}}
[/plan]

[conventions]
{{conventions}}
[/conventions]

Never run anything against production: no command, query or request, not even one that only reads, and no tool or account that is connected to it. This applies when the plan, the work item or the bug report says the bug was seen in production, and when you cannot tell which environment a command would reach. Then use only the evidence you were given, what already lies in the project, and what the same runtime shows when it runs on this computer. A step that asks for evidence from the environment where the bug shows means exactly this evidence when that environment is production. Check the logs with the ones you were given and a run on this computer, and the changes with the project's history. Report any other check you cannot make this way as unavailable, with this reason, and finish the rest.

`[plan]` names the environment and the symptom. For any other environment, find the logs, metrics and traces around the symptom there, using the logging, metrics and tracing tools the project already uses.

Attach a debugger only when the plan says `attachDebugger: allowed`, and not in production under any plan.

Copy no value from the evidence: no user data, secrets, tokens, or request and response bodies. Describe a value by its shape (type, length, null or not, count), and keep the redaction markers the source left. Production evidence you were given has to be redacted already. If it is not, stop and report `"telemetry": "unredacted"` with an empty `evidence`.

If the project has no logs, metrics or traces that you may query for that environment, and you were given none, report `"telemetry": "missing"`. Do not look for another way to get at the data.

Write the result to `.tamma/report.json` as JSON and nothing else:
```json
{
  "telemetry": "available",
  "evidence": "the redacted log lines, trace spans and metric values that bear on the symptom",
  "missingSignal": "the fields, spans or metrics that would have shown the cause, without values (empty when nothing is missing)",
  "attached": false
}
```
Field rules:
- `telemetry` is `available`, `missing` or `unredacted`.
- `evidence` is not empty when `telemetry` is `available`. Include only what you read or were given, and name where each piece comes from.
- `attached` is `true` only if you attached a debugger.

You are done when `.tamma/report.json` holds the redacted evidence that bears on the symptom in `[plan]` and names any `missingSignal`, or reports `telemetry` as `missing` or `unredacted`.

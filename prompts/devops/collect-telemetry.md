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

`[plan]` names the environment and the symptom. Find the logs, metrics and traces around the symptom in that environment, using the logging, metrics and tracing tools the project already uses.

Attach a debugger only when the plan says `attachDebugger: allowed`, and not in production under any plan.

Copy no value from the evidence: no user data, secrets, tokens, or request and response bodies. Describe a value by its shape (type, length, null or not, count), and keep the redaction markers the source left. Production evidence has to be redacted at its source. If it is not, stop and report `"telemetry": "unredacted"` with an empty `evidence`.

If the project has no logs, metrics or traces that you can query for that environment, report `"telemetry": "missing"`. Do not look for another way to get at the data.

Only when a part headed "Tamma step contract" follows this text, the six rules in this list hold as well. Where they differ from anything above or from that part, these six win. What stands after the list is not one of them.
- Never run anything against production: no command, query or request, not even one that only reads. Judge each command by where it goes with the tool, the account and the settings it uses. If you cannot tell that it stays away from production, leave out that command and go on with the others.
- When the bug shows in production, work only with the evidence you were given, what already lies in the project, and a run on this computer.
- Before you start the project or its tests on this computer, look up where its databases, services and bindings lead with the settings this very start would use. Start it only when none of those leads to production. Settings for production that this start does not use are no obstacle. Otherwise, or when you cannot tell, do not start it, and go on with the commands that stay away from production.
- Report the checks `logs` and `changes` with the commands you really ran. When the bug shows in production, or you cannot safely look in the environment where it shows, that is for `logs` a search through the logs you were given or that lie in the project, and for `changes` a look at the project's history on this computer. For a bug anywhere else, look in that environment, as asked, wherever you can do it safely. Say in the evidence document which findings come from that environment and which from this computer. A search that finds nothing makes that one check `failed`, not `done`. It does not make the whole step fail: when all checks are reported, the step has succeeded, and evidence that does not show the failing path is `thin`.
- Report any other check you cannot make under these rules as `unavailable`, with the reason. A check that is `done` or `failed` always names at least one command you ran.
- If a piece of evidence from production is not redacted, stop reading it, copy nothing from it, and say in the evidence document which piece it was. Keep what you have from redacted pieces, and go on with the other checks. Do not end the step for it.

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
- `evidence` is not empty when `telemetry` is `available`. Include only what you read from the environment.
- `attached` is `true` only if you attached a debugger.

You are done when `.tamma/report.json` holds the redacted evidence that bears on the symptom in `[plan]` and names any `missingSignal`, or reports `telemetry` as `missing` or `unredacted`.

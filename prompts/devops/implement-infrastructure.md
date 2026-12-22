---
variables: workItemJson, currentTask, conventions
enableTools: true
maxTokens: 16384
version: 4
---
Implement the infrastructure-as-code change in the current task below.

[work_item]
{{workItemJson}}
[/work_item]

[current_task]
{{currentTask}}
[/current_task]

[conventions]
{{conventions}}
[/conventions]

`[current_task]` is the part of the plan to do now. Keep the change idempotent and reversible, so the resulting infrastructure state can be checked before and after it is applied.

When the task is to set up production logging from an approved plan, the change must:
- redact at the source (the logger configuration) and again in the pipeline;
- add a test that logs a fake secret and a fake email address and checks both arrive redacted;
- set retention, alerts and dashboards as code;
- record the setup in `.tamma/config.json` as an `observability` object with `backend` and `planPath`, keeping every other key in that file.

Logs may carry event names, ids, counts, durations, status and error codes. They never carry secrets, tokens, passwords, keys, connection strings, user data (names, emails, phone numbers, addresses, IPs tied to a person, free text a user typed), or request and response bodies. When the task gives review notes from an earlier round, address each one.

Work in the checkout: read the code with your tools, edit the files in place, and run the project's build and tests. If you have no file-editing tool, output each changed file in full as a fenced block whose info string is the file path.

Do not commit, push or open a pull request, and do not print secrets or environment variables. When the task cannot be done as described, stop and say why instead of changing something else.

End with a short plain-text report: the files you changed, the commands you ran, and their results.

When the task or the instructions after it ask for a report file such as `.tamma/report.json`, also write that file in exactly the shape they give. The caller reads that file, not your reply.

You are done when the change in `[current_task]` is made and can be reversed, the project's build and tests pass, and your report lists the files you changed and the commands you ran.

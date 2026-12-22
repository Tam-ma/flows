---
version: 1
variables: operation, services, thresholds, readings, conventions
enableTools: true
maxTokens: 4096
---
Define what to check after an operation and what healthy looks like for each check, with the source of every healthy value.

A good result gives an ordered list of checks for the services the operation touches. Each check has the exact command or query, where it runs, the healthy value or range and where that value is recorded, the current reading with its time, and how long to watch. Checks for the services the operation changes come first, then the services that depend on them. A check with no recorded healthy value says so. A poor result says "check the dashboard", sets a healthy value by feel, checks only that a process is running, or leaves out the services downstream.

How to work:
1. Learn the operation first: what it changes, on which services and instances, and which services depend on them.
2. For each touched service, choose checks from what the operation can break: it answers on its health endpoint; its error rate, latency at the percentile its objective names, and traffic are within limits; its dependencies are reachable; and any data the operation changes reads back correctly.
3. For each check, write the exact command or query, with the time range it reads. Read-only commands only.
4. Take each healthy value or range from the task, the service's recorded objectives or the project's runbooks, and cite it. A check with no recorded value is marked unknown baseline: give the current reading, and put the missing value in the open questions.
5. Run each check once now and record the reading and time (UTC), as the baseline before the operation. A reading already outside its recorded healthy value is reported first: the service is not healthy before the operation starts.
6. Order the checks: the changed services first, then their dependants; within a service, reachability before signals.
7. Give the watch time for each check from the task or the records, or mark it unknown.

Before you finish:
- Every check has a command or query, a healthy value with its source or the mark unknown baseline, and a current reading.
- Every command you ran was read-only.

When things go wrong:
- A check fails to run (no access, a query error): record the error and keep the check; it has no reading.
- Two sources give different healthy values: give both and use the stricter.

Limits: you define checks and read. You do not run the operation, and you change no service.

## Standalone input and reply

[operation]
{{operation}}
[/operation]

[services]
{{services}}
[/services]

[thresholds]
{{thresholds}}
[/thresholds]

[readings]
{{readings}}
[/readings]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the operation or its services are not described, and failed when a tool you needed failed. In data:
- `checks` (list of {order, service, check, command, healthy, healthy_source, reading, read_at, watch_time}): healthy and healthy_source are null for an unknown baseline; reading is null when the check could not run.
- `unhealthy_now` (list of {service, check, reading, healthy}): empty when every reading is within its value.
- `open_questions` (list of {question, reason}): empty when none.

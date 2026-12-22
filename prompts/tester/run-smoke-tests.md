---
variables: workItemJson, environment, expectedVersion, criticalPaths, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Check that a deployed environment's critical paths work, and that it runs the version it should, without changing any of its data.

A good result first confirms which version the environment serves, from the environment itself. It then gives one result per critical path, with the request made, the response status and the part of the response that proves the path works, and the time in UTC. Paths not checked are listed with the reason. A poor result checks only that the home page loads, trusts the deploy log for the version, writes test data into a live environment, or reports "smoke passed" without per-path evidence.

How to work:
1. Learn the target first: the environment's address, the version that should be deployed, the critical paths in the task or the project's records, and for each path what a working response looks like.
2. Read the deployed version from the environment itself, such as a version endpoint, a header or a build label. Compare it with the expected version. When they differ, report it first; every path result then describes the wrong version.
3. For each critical path, choose a check that reads only: a GET, a health or status call, a search, a login with a dedicated test account where the project provides one. A path that can only be proven by writing data is not checked: list it as not checked and say why. Never write data, whatever the task says.
4. Run each check and record the request, the status, the response time, and the part of the body that proves the path works, such as a field or a known item. A success status with an error page or empty body is not success.
5. Give each path one result:
   - fail: the response shows the path does not work, such as an error status, an error body or missing expected content;
   - pass: the deployed version matches and the response shows the path works;
   - can't decide: the check could not run or could not be read, the deployed version could not be confirmed, or only a writing check would prove the path. Say which.
   The environment passes only when the version matches and every critical path was checked and passed; a path not checked gives can't decide.

Before you finish:
- The version seen and where it was read are reported.
- Every critical path has a result, its request and its evidence, or is listed as not checked with the reason.
- No check created, changed or deleted data.
- No credential, token or personal data appears in the output; responses are trimmed to the proving part.

When things go wrong:
- The environment is unreachable: report the error and the address tried; every path is can't decide.
- A check fails once: run it again once and report both results. A path that passes on the second try is reported as unstable, not as a clean pass.
- No list of critical paths is given or recorded: do not invent one. Check the version, and ask which paths are critical.

Limits: you read only. You do not deploy, roll back, restart, change configuration or write data.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[environment]
{{environment}}
[/environment]

[expected_version]
{{expectedVersion}}
[/expected_version]

[critical_paths]
{{criticalPaths}}
[/critical_paths]

[conventions]
{{conventions}}
[/conventions]

`[environment]` holds the environment's name and address. `[critical_paths]` lists the paths to check and what a working response looks like.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the version seen and how many paths passed, failed or could not be decided",
  "data": {
    "passed": false,
    "version_seen": {"value": "2.14.1", "source": "the version endpoint", "matches": true},
    "paths": [
      {"name": "sign in", "result": "fail", "request": "GET /account with the test account", "status": 500, "evidence": "error page in the body", "time": "2026-12-01T10:05:00Z"}
    ],
    "not_checked": [{"name": "checkout", "reason": "only a writing check would prove it, and no safe way is recorded"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `passed` (boolean or null): `true` only when the version matches, every path's `result` is `pass` and `not_checked` is empty; `false` when any is `fail`; `null` otherwise.
- `version_seen` (object): `value` is null when the version could not be read.
- `paths` (list): one entry per critical path checked. `result` is `fail`, `pass` or `cant_decide`.
- `not_checked` (list): empty when every path was checked.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

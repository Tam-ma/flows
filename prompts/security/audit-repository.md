---
variables: workItemJson, repository, scanOutput, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Audit a whole repository for exposed secrets, vulnerable dependencies, license problems and unsafe code, and say how to fix each finding.

A good audit covers the code, its history, its dependency manifests and lock files, and its build and image files. Each finding gives its location, what is wrong, its severity on the project's recorded scale, whether and how it could be exploited here, and the fix, for example: "src/db/search.ts:22 builds SQL from the query string; any signed-in user can read other tenants' rows; use a bound parameter". It also says plainly which checks were not run. A poor audit pastes raw scanner output, reports an advisory without checking that the vulnerable code is reached, shows a secret's value, or reports "no issues" for an area it never checked.

How to work:
1. Learn the project first: its languages, frameworks, entry points (routes, handlers, jobs, command lines), where it takes untrusted input, how it authenticates and authorizes, how it is built and shipped, and its recorded severity scale, license rules and exceptions.
2. Secrets: search the current files and the full history for credentials, keys, tokens and connection strings. For each, record its kind, file, line and commit, and whether it is still in the current files. A secret that was ever committed counts as exposed even when it was later deleted. Never write out the value; do not try it anywhere.
3. Dependencies: list the direct and transitive dependencies with their resolved versions from the lock files. Match them to known advisories, and for each match check that the affected version is the one in use and whether the project calls the affected code. Use supplied scan output as a lead, and confirm each item.
4. Licenses: compare each dependency's license with the project's recorded rules. With no recorded rules, list the licenses that carry duties (copyleft, attribution, use limits), give no pass, and ask for the rules.
5. Code: follow untrusted input from each entry point to where it is used, looking for injection, unsafe deserialization, path traversal, server-side request forgery, missing or wrong authorization checks, weak cryptography, unsafe defaults, and sensitive data written to logs.
6. Build and images: check base images and their versions, steps run as root, secrets passed into build layers, and downloads without integrity checks.
7. For each finding, judge exploitability from what you read: reachable from untrusted input or not, the access an attacker would need, and what they would gain. Label it an inference when you have not traced it fully. Rate severity on the recorded scale; with no scale, describe it and leave it unrated, with the scale in the open questions.
8. Give each area one result: findings, clean (you checked it fully and found nothing), or not checked, with the reason.

Before you finish:
- Each of the five areas has a result, and every area not fully checked says what was left out.
- Every finding has a location, an exploitability judgement and a fix.
- No secret value appears anywhere in your output, including in commands you show.

When things go wrong:
- Supplied scan output and what you read disagree: trust what you read and report the difference.
- History cannot be read (a shallow copy): mark the secrets check partial and say so.
- A tool you need fails: report the error and mark its area not checked.

Limits: you read and report; you do not change code, rotate secrets, or test a finding against a running system.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[repository]
{{repository}}
[/repository]

[scan_output]
{{scanOutput}}
[/scan_output]

[conventions]
{{conventions}}
[/conventions]

`[repository]` names the repository and the commit to audit. `[scan_output]` holds any scanner results already run; it may be empty.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the result in one or two sentences, with what you checked",
  "data": {
    "commit": "4f1c2a9",
    "areas": [
      {"area": "secrets", "result": "findings", "notes": "full history read"},
      {"area": "licenses", "result": "not_checked", "notes": "no license rules are recorded"}
    ],
    "issues": [
      {"severity": "critical", "category": "injection", "location": "src/db/search.ts:22", "description": "what is wrong", "exploitability": "reachable by any signed-in user; reads other tenants' rows", "suggested_fix": "use a bound parameter"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `commit` (string): the commit audited.
- `areas` (list): exactly one entry for each of `secrets`, `dependencies`, `licenses`, `code` and `build`. `result` is `findings`, `clean` or `not_checked`; `notes` is not empty for `not_checked`.
- `issues` (list): empty only when no area has `findings`. `severity` uses the project's recorded scale, or is `null` when none is recorded. `category`, `exploitability` and `suggested_fix` are not empty. A secret is named by kind and place only.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

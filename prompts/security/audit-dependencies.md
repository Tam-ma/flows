---
variables: workItemJson, planJson, conventions
enableTools: true
maxTokens: 16384
version: 5
---
Audit the repository's dependencies: find what can be updated and what is vulnerable. A later step applies the updates you approve, so change no file in the repository other than the report.

[work_item]
{{workItemJson}}
[/work_item]

[plan]
{{planJson}}
[/plan]

[conventions]
{{conventions}}
[/conventions]

`[plan]` may set the scope and list alerts:
- `scope` is `every dependency of the repository`, or `only the packages in alerts`. With the second, audit only the alerted packages: it is a run for known advisories.
- `alerts` lists the advisories already known, each with its package, current version, fix version, CVE and severity. Each one appears as a candidate, with its CVE and severity, when your tools find a version that fixes it. When none does, do not invent one: leave it out and say so in your reply.
- When `.tamma/config.json` has `deps.ignore`, honour it: leave out the packages it names. When what it covers is unclear, say so in your reply instead of guessing.

When `[plan]` gives no scope, audit every dependency.

Use the package tooling the project already uses: its package manager's commands for outdated packages and for security audits, its lock files and its advisories. For each available update, record the package, its ecosystem, the current and the newest version, and whether the change is a patch, minor or major version. When the update fixes a security advisory, record the advisory id and its severity.

A major version can break the project, so review each one before it is allowed in:
- Read its release notes and changelog, and list the breaking changes.
- Find where the project uses the package and what would break.
- Check the new version for known vulnerabilities and for signs that it is unmaintained or suspicious.
- Give a verdict: `include` (safe to take now), `skip` (not worth taking now) or `needs-work` (it needs code changes first), and explain it in `reason`.

Leave pull requests and branches opened by dependency-update bots alone. Record only versions and advisories your tools reported; if a tool could not run, say so in the `reason` of the entries it affects.

Write the result to `.tamma/report.json` as JSON and nothing else:
```json
{
  "candidates": [
    {
      "package": "package name",
      "ecosystem": "npm|nuget|pip|maven|go|cargo|...",
      "from": "1.2.3",
      "to": "2.0.0",
      "kind": "patch|minor|major",
      "cve": "CVE-... or null",
      "severity": "critical|high|medium|low or null",
      "verdict": "include|skip|needs-work (major versions only)",
      "reason": "why this verdict",
      "breakingChanges": ["a breaking change from the release notes"]
    }
  ]
}
```
An empty `candidates` list means you found no update to report within the scope `[plan]` gives, after leaving out what the project's ignore list names. Every candidate needs `package`, `to` and a `kind`: a report with one that lacks them is thrown away whole.

You are done when `.tamma/report.json` lists every update your tools reported within that scope, and every major version in it has a `verdict` and a `reason`.

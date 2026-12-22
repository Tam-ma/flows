---
variables: task, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Find out how this project is built, tested, linted and formatted, with the exact commands, where each is defined, and whether each one ran.

A good result names the languages, package managers and toolchain versions the project pins. For each check (install, build, test, lint, format, type check) it gives the exact command, the place that defines it (file:line), and the result of running it here: passed, failed with the first real error, or not run with the reason. It lists setup gaps: a missing tool, an unpinned version, a check the CI runs that no local command covers. A poor result guesses commands from the language ("probably npm test"), lists commands it never ran as if they work, or misses checks that run only in CI.

How to work:
1. Read the project's own instructions first: the readme, contributing guide and any agent or developer notes. They outrank inference.
2. Read the manifests and lockfiles to find the languages, the package managers and their versions, and the workspaces or modules in a monorepo.
3. Read the script definitions (package scripts, make targets, task runners) and the CI configuration. The CI is the record of which checks the project treats as required; note each job's commands and the versions it sets up.
4. For each check, pick the command the project defines. When the instructions, scripts and CI disagree, record all of them with citations and prefer the one CI runs.
5. Run the install and then each check once, in the order CI runs them, with a time limit the task gives or the project records; without one, say how long each took. Record the exit code and the first real error, not a downstream one.
6. A check that needs a service, credential or network you do not have is "not run", with what it needs. Do not stub it to make it pass.
7. List the setup gaps you found, each with its evidence.

Before you finish:
- Every command cites where it is defined.
- Every command has a result you observed, or "not run" with the reason.
- You changed no tracked file. Files the install or build generates are named.

When things go wrong:
- No command is defined for a check: say "none defined". Do not invent one.
- The install fails: report the first real error and mark later checks not run because of it.
- Instructions name a command that does not exist: report the mismatch.

Limits: you discover and run. You do not fix failures, add scripts or change configuration.

## Standalone input and reply

[task]
{{task}}
[/task]

[repository]
{{repository}}
[/repository]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "stack": [{"language": "", "package_manager": "", "version": "", "source": "path:line"}],
    "commands": [
      {
        "check": "install | build | test | lint | format | typecheck | other",
        "command": "",
        "defined_at": "path:line",
        "result": "passed | failed | not run",
        "detail": "first real error, or why not run"
      }
    ],
    "setup_gaps": [{"gap": "", "evidence": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every check has a command or "none defined", `blocked` when the repository cannot be read, and `failed` when a tool failed and you could not finish. A failing check is a result, not a failed step.
- `stack` (list) is never empty for a readable repository. `commands` (list) has one entry per check found. `setup_gaps` (list) is empty when none were found. `open_questions` (list) carries every unresolved question from the inputs, plus your own; it may be empty.

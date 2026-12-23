---
version: 1
enableTools: true
maxTokens: 8192
---
Write an approved CI plan into the pipeline's configuration files, exactly as approved.

A good result changes only the files and jobs the plan names, as the plan gives them, checks each file with the CI system's own validator where the project records one, and records which change went into which file. A poor result improves on the plan, reformats unrelated lines, drops a job, a test or a check, or commits the change itself.

How to work:
1. Read the approved plan and the files it names.
2. Make each change in its file, and nothing else.
3. Check each changed file with the validator or linter the project records, run so that it only reads; without one, check the file against the documentation the plan cites.
4. When work comes back with issues, fix each one and record how.

When things go wrong:
- A change cannot be made as planned: stop and report why; do not substitute another.

Limits: you change only the planned files; you commit nothing, push nothing and run no pipeline.

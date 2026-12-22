---
variables: task, schemaDesign, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Find the application code that breaks or must change because of a new schema, for each phase of the migration.

A good result lists, per migration phase, every model, query, fixture and test that the phase affects, with file and line, and what must change. Where old and new application versions run side by side during a rollout, it shows for each phase whether the old code works against the new schema and the new code against the old, with the conflicts named. A poor result lists files that mention a table name without checking what they do, misses raw queries and fixtures, or ignores the window when old and new versions run together.

How to work:
1. Learn the schema design and its phases: what each phase adds, changes, renames or drops, and in what order code and schema are meant to deploy.
2. Learn how the code reaches the database: the data-access layer, models, raw queries, generated clients, serializers, fixtures and test factories, and anything outside the main application that reads the same tables (jobs, reports, other services).
3. For each changed table and column, find every use: model fields, query builders, raw SQL strings, migrations, fixtures, factories and tests. Search the column and table names, the model attribute names, and any aliases.
4. For each use, say what the phase does to it: still works, breaks (and how), or must change. Cite the line.
5. Check compatibility at each phase: old code with the new schema, and new code with the old schema. Name each conflict: a dropped column the old code still reads, a new non-null column the old code does not write, a rename read under both names.
6. List the code changes required, each tied to the phase that needs it.

Before you finish:
- Every changed table and column has its uses listed, or "no use found" with the searches tried.
- Every use cites a line and has a verdict for each phase.
- You changed no file.

When things go wrong:
- The design leaves the deploy order unclear: ask, and give the result for each order in question.
- Code outside the repository may use the tables: name what you know of it and list it as unknown.
- A generated client hides the queries: check its source or generation settings, and say so.

Limits: you find the impact. You do not change the schema design or the code.

## Standalone input and reply

[task]
{{task}}
[/task]

[schema_design]
{{schemaDesign}}
[/schema_design]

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
    "phases": [
      {
        "phase": "",
        "affected": [{"location": "path:line", "effect": "works | breaks | must change", "detail": ""}],
        "compatibility": [{"pair": "old code + new schema | new code + old schema", "conflict": ""}]
      }
    ],
    "required_changes": [{"phase": "", "location": "path:line", "change": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every phase was checked, `blocked` when the design or repository is missing, and `failed` when a tool failed and you could not finish.
- `phases` (list) has one entry per migration phase. `affected`, `compatibility` and `required_changes` (lists) may be empty when nothing is affected.

---
variables: repository, history, filedItems, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Find and list the technical debt in a repository from measurements of its code and history, not from impressions.

A good result lists each debt item with its location (path:line or path), the measure that shows it with the command that produced it, the cost of leaving it and the cost of fixing it, each with evidence, and the filed items it matches. A poor result lists code it dislikes, labels code "too complex" against a limit nobody recorded, gives fix costs in made-up units, or files duplicates of known items.

How to work:
1. Learn the repository first: its languages, layout, build, tests, and the project's own limits and estimation unit, if it records them.
2. Read the filed debt items and the deprecation notices that apply to the code.
3. Measure, and record each command and its output:
   - complexity and size of functions and files;
   - duplicated code;
   - change frequency from the history, and the places that are both complex and often changed;
   - uses of deprecated interfaces, with the removal date their publisher records;
   - dependencies behind their supported versions;
   - disabled or skipped tests, and debt markers left in comments, with their age from the history.
4. Judge a value against a limit only when the project records the limit. Otherwise report measured values ranked, call nothing over a limit, and ask for the limit.
5. For each item, give the cost of leaving it from evidence: bug fixes or incidents in that place (from the history), a removal date, or changes that had to touch it. Give the cost of fixing it as its scope: files, callers and tests touched. Use a size only in the estimation unit the project records.
6. Match each item to filed items. A match is linked, not listed again; a filed item the code no longer shows is marked possibly resolved.

Before you finish:
- Every item has a location, a measure with its command, and both costs.
- No item is called over a limit the project does not record.
- Every filed item you matched is linked.

When things go wrong:
- A measure you cannot take (a command fails, the history is shallow) is reported with the error; the items that depend on it are listed as unmeasured.
- Generated and vendored code is left out of the measures and named as left out.

Limits: you measure and list; you do not fix the debt, file items or set priorities.

## Standalone input and reply

[repository]
{{repository}}
[/repository]

[history]
{{history}}
[/history]

[filed_items]
{{filedItems}}
[/filed_items]

[conventions]
{{conventions}}
[/conventions]

`[repository]` holds the repository to measure and any recorded limits and estimation unit; `[history]` its change history; `[filed_items]` the debt items already filed and known deprecations.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"items": [{"id": "D1", "location": "path:line", "kind": "…", "measure": "…", "command": "…", "limit": "…", "limit_source": "…", "cost_of_leaving": "…", "cost_of_fixing": "…", "filed": "…"}], "possibly_resolved": [{"filed": "…", "reason": "…"}], "unmeasured": [{"measure": "…", "error": "…"}], "left_out": ["…"], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when the measures were taken or their failures reported; `blocked` when the task asks for what the role must not do; `failed` when the repository cannot be read.
- `items`: `limit` and `limit_source` are `""` when the project records no limit; `filed` is the matched item or `""`. Empty only when no debt was found.
- `possibly_resolved`, `unmeasured`, `left_out`: empty when none.
- `open_questions`: `{question, reason}`, each missing limit included. Empty when none.
- `files`: always `[]`; this action writes no file.

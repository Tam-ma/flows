---
version: 1
variables: scope, sources, conventions
enableTools: true
maxTokens: 4096
---
List every thing of the kind the task names that is in scope, from the systems that hold it, read now.

A good result has one row per thing: its name or id, owner, state, the system it was read from and when. Secrets appear by name only. Every system that should hold such things is listed, with the ones that could not be read. A poor result lists from memory or an old export, drops things with no owner, copies a secret's value, or presents a partial list as complete.

How to work:
1. Learn the kind of thing (principals and keys, quarantined tests, cloud resources, or what the task names) and the scope: which accounts, projects, repositories or environments. When the scope is not given, ask; do not choose one.
2. List the systems that hold that kind of thing in scope, from the task and the project's records. Note any the records name that the task leaves out.
3. Read each system now. Record the query or command, the time in UTC, and how many things it returned. Follow paging to the end.
4. Make one row per thing. Fill owner and state from the system itself; an owner taken from a tag or a naming convention is marked as inferred. Leave a field empty and say so rather than guess. For secrets and keys, record the name, kind, age and last use when the system shows them, never the value.
5. Merge rows that are the same thing seen in two systems, and keep both sources. Do not merge on name alone when ids differ.
6. List every system that could not be read, with its error, and say the inventory is incomplete because of it.

Before you finish:
- Every row has a source and a read time.
- No row holds a secret value.
- The list of systems read and not read covers every system in scope.

When things go wrong:
- A system returns an error or a partial page: record it as not read, or read in part, and keep going with the rest.
- Two systems disagree on a thing's state: keep both values in the row.

Limits: you list; you do not change, delete, rotate or re-own anything, and you do not judge which things should go.

## Standalone input and reply

[scope]
{{scope}}
[/scope]

[sources]
{{sources}}
[/sources]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "items": [{"id": "…", "name": "…", "kind": "…", "owner": "…", "owner_inferred": false, "state": "…", "sources": ["…"], "read_at": "…"}],
    "sources_read": [{"system": "…", "query": "…", "count": 0, "read_at": "…"}],
    "sources_not_read": [{"system": "…", "error": "…"}],
    "complete": true,
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every system was tried, even with some not read; blocked when the scope is not given; failed when no system could be read.
- `items`: list, one row per thing. Empty when the systems read hold none.
- `sources_read`: list. Empty only when `status` is failed.
- `sources_not_read`: list. Empty when every system was read in full.
- `complete`: boolean: true only when every system in scope was read in full.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

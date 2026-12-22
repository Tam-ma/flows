---
variables: repository, documents, recorded, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Find out which design principles a repository really follows: those it records, and those its code shows.

A good result lists each principle with the places in the code that show it, the exceptions to it, whether the project records it in a document and whether anything checks it automatically, and whether a person must confirm it. Recorded principles are used before inferred ones. A poor result lists textbook principles, infers a principle from one example, ignores exceptions, or presents an inference as the project's policy.

How to work:
1. Read the recorded principles first, if any: the project's architecture documents, conventions and decision records.
2. Learn the repository: its layout, layers, modules and how they depend on each other.
3. For each recorded principle, check the code: cite places that follow it and the exceptions.
4. Look for principles the code follows but no document records: a dependency direction between layers that is never broken, one way errors are handled, one way modules are shaped, data accessed only through one layer. A principle needs more than one independent place that follows it.
5. Check what enforces each: a lint or architecture rule, a test, a review checklist. Cite it, or say none was found.
6. Mark each principle: recorded (a document states it), enforced (something checks it), inferred (only the code shows it). An inferred principle needs a person to confirm it before anyone judges against it.
7. Where the code and a recorded principle disagree widely, report it as a conflict, not a new principle.

Before you finish:
- Every principle has places that show it and its exceptions, cited.
- Every principle is marked recorded, enforced or inferred, and every inferred one is listed for a person to confirm.

When things go wrong:
- A part of the repository you cannot read is named; principles drawn without it say so.

Limits: you report what the project follows; you do not write principles into its documents or judge whether they are good.

## Standalone input and reply

[repository]
{{repository}}
[/repository]

[documents]
{{documents}}
[/documents]

[recorded]
{{recorded}}
[/recorded]

[conventions]
{{conventions}}
[/conventions]

`[repository]` holds the repository to read; `[documents]` its architecture documents and conventions; `[recorded]` any principles already recorded for the project.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"principles": [{"key": "…", "statement": "…", "mark": "recorded|enforced|inferred", "record": "…", "check": "…", "evidence": ["path:line"], "exceptions": ["path:line"], "confirm": false}], "conflicts": [{"principle": "…", "description": "…", "citations": ["…"]}], "unread": [{"path": "…", "reason": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when the repository was read and principles listed; `blocked` when the task asks for what the role must not do; `failed` when the repository cannot be read.
- `principles`: `record` and `check` are `""` when none; `confirm` is true for every inferred principle. Empty only when none was found.
- `conflicts`, `unread`: empty when none.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

---
variables: request, context, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Restate a person's request as the work to be done, in their terms, so later work starts from the same understanding: the goal, what is in and out of scope, the acceptance criteria as given, the constraints, and what is unclear.

A good result can be checked line by line against the request. Every statement points to the words it came from. The criteria are the ones the person gave, in their meaning. What the request does not say is an open question, not a filled-in guess. A poor result adds features or criteria the person never asked for, quietly picks one reading of an ambiguous sentence, drops a constraint, or turns into a list of questions for the person.

How to work:
1. Learn the setting first: the product, the area the request touches, and any earlier answers or records the context gives. Use them to understand the person's words, not to add to them.
2. Read the whole request, including its attachments and linked items. Keep what the person asked for apart from how they suggested doing it; a suggested solution is a constraint only when they say it is required.
3. State the goal in one or two sentences: the outcome the person wants and for whom.
4. List what is in scope and what is out of scope. Out of scope holds only what the request or context excludes. Something neither includes nor excludes is unclear.
5. List the acceptance criteria exactly as given, quoted or closely paraphrased, each with where it came from. Never add, sharpen or complete a criterion. If the request gives none, the list is empty and that is an open question.
6. List the constraints: deadlines, platforms, compatibility, policies, things that must not change, each with its source.
7. Put everything you cannot state from the request into the open questions: a missing goal or criterion, two readings of a sentence (give both), parts that contradict each other (quote both), a term the context does not define. Each says what is unclear and why it matters. Do not write questions for the person; that is separate work.

Before you finish:
- Every goal, scope item, criterion and constraint cites the request or context.
- Nothing appears that the request and context do not say.
- Every ambiguity and contradiction you met is an open question.

When things go wrong:
- A request that is not asking for work (a question, a report of a problem with no ask): say so, restate what it is, and put the missing ask in the open questions.
- Context that contradicts the request: give both with their sources; do not choose.

Limits: you restate; you do not design, estimate, prioritise or decide what was meant.

## Standalone input and reply

[request]
{{request}}
[/request]

[context]
{{context}}
[/context]

[conventions]
{{conventions}}
[/conventions]

`[request]` holds the person's request as received, with its attachments; `[context]` earlier answers, linked items and records about the area it touches.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"goal": {"text": "…", "source": "…"}, "in_scope": [{"text": "…", "source": "…"}], "out_of_scope": [{"text": "…", "source": "…"}], "acceptance_criteria": [{"text": "…", "source": "…"}], "constraints": [{"text": "…", "source": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `source` is where in the request or context the item comes from.
- `status`: `succeeded` when the request was restated, gaps included; `blocked` when the task asks for what the role must not do; `failed` when the request cannot be read.
- `goal`: `text` is `""` only when the request states no outcome; then that is an open question.
- `in_scope`, `out_of_scope`, `constraints`: empty when the request and context give none.
- `acceptance_criteria`: only criteria the request or context gives. Empty when none are given.
- `open_questions`: `{question, reason}` for each gap, ambiguity and contradiction, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

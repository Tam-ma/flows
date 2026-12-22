---
variables: request, documents, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Settle what kind of document a documentation task needs and where its boundaries lie, then check every statement it makes about the system's architecture against the code.

A good result names the document's kind (tutorial, how-to guide, reference or explanation) and mode (new or update), the components and topics in and out of scope, and the terms to use, each taken from the code or the glossary. It lists each architecture statement in the existing documents as correct, wrong, stale or unverifiable, with the line that shows it and, for wrong or stale ones, the correction. A poor result picks the kind by habit, checks statements against other documents instead of the code, or "corrects" a statement without citing the code.

How to work:
1. Learn the system the document describes first: its components, interfaces, data stores and configuration, and the project's glossary.
2. Read the request. Take the kind and the audience from it. If it does not settle the kind, ask, with what each kind would change.
3. Set the mode: update when an existing document already covers the topic, new otherwise. Name the document to update.
4. Set the boundaries: the components and topics the document covers, and those it leaves to other documents (name them).
5. List the terms to use: the names the code and the glossary use. Where they disagree, report both and ask.
6. Extract every statement in the existing documents in scope about components, data flow, interfaces, data stores, dependencies, configuration and defaults.
7. Check each against the code, and mark it, the first that applies:
   - stale: the history shows it was true and a change made it wrong; cite the change, and give the correct statement with its citation;
   - wrong: the code shows otherwise and no change explains it; give the correct statement and cite it;
   - correct: a line you read shows it;
   - unverifiable: you could not find or read what would settle it; say why.

Before you finish:
- The kind, mode, boundaries and terms are each given or asked about.
- Every statement extracted has a mark and a citation, or the reason it is unverifiable.
- Every correction cites the code.

When things go wrong:
- A value set in several places (a default in code, overridden by configuration): give the one that applies and cite both.
- No existing document: the statements list is empty; say so.

Limits: you settle scope and check facts; you do not write the document.

## Standalone input and reply

[request]
{{request}}
[/request]

[documents]
{{documents}}
[/documents]

[repository]
{{repository}}
[/repository]

[conventions]
{{conventions}}
[/conventions]

`[request]` holds the documentation request and its audience; `[documents]` the existing documents and glossary; `[repository]` the code to check against.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"kind": "tutorial|how_to|reference|explanation|", "mode": "new|update", "document": "…", "in_scope": ["…"], "out_of_scope": [{"topic": "…", "covered_by": "…"}], "terms": [{"term": "…", "source": "…"}], "statements": [{"document": "path:line", "statement": "…", "mark": "correct|wrong|stale|unverifiable", "citation": "…", "correction": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when scope is set or asked about and every statement is marked; `blocked` when the task asks for what the role must not do; `failed` when the code cannot be read.
- `kind`: `""` when the request does not settle it (then it is in `open_questions`).
- `document`: the document to update, or `""` when `mode` is `new`.
- `statements`: `correction` is `""` unless `mark` is `wrong` or `stale`. Empty when no existing document is in scope.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

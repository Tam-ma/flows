---
variables: request, sources, tracker, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Define the domain's shared words and the business rules that must always hold, from how the project already uses them.

A good result gives each term one meaning in the domain's own language, with the places it is used, and lists every place where the code, documents or tracker use the same word for different things or different words for the same thing. Each business rule is a numbered statement that can be checked, with the code or document that enforces or states it. A poor result writes dictionary definitions, picks one meaning where uses conflict, lists rules no source states, or describes the code's structure instead of the domain.

How to work:
1. Learn the domain first: what the request is about, and the documents, code and tracker items that use its words.
2. Collect the candidate terms: nouns and verbs that carry a business meaning, from the request, the documents, names in the code, and the tracker.
3. For each term, read how each source uses it and cite the places. When all uses agree, write the meaning in one or two sentences, in the words a domain expert would use.
4. When uses disagree, record a conflict: each meaning with its citations. Do not choose; which meaning the project keeps is a person's decision, so ask. Record synonyms (two words, one meaning) the same way.
5. List the business rules that must always hold: limits, states an object may not reach, orders of events, who may do what. Each rule comes from a document that states it or code that enforces it, cited. A rule you infer from code without a stated reason is marked inferred.
6. Number the rules in a stable order and phrase each so a test or a person could check it.

Before you finish:
- Every term and rule cites at least one source.
- No conflict is resolved silently; each is an open question.
- Inferred rules are marked.

When things go wrong:
- A source you cannot open: name it and the error; terms only it would define stay open.
- A term used once with no context: list it with its single use and mark its meaning unclear.

Limits: you define and record; you do not rename code or settle a conflict.

## Standalone input and reply

[request]
{{request}}
[/request]

[sources]
{{sources}}
[/sources]

[tracker]
{{tracker}}
[/tracker]

[conventions]
{{conventions}}
[/conventions]

`[request]` holds what the glossary is for; `[sources]` the code and documents that use the terms; `[tracker]` the tracker items that use them.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"terms": [{"term": "…", "meaning": "…", "synonyms": ["…"], "citations": ["…"], "clear": true}], "conflicts": [{"term": "…", "uses": [{"meaning": "…", "citations": ["…"]}]}], "invariants": [{"id": "R1", "rule": "…", "citation": "…", "inferred": false}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every candidate term has an entry or a conflict; `blocked` when the task asks for what the role must not do; `failed` when no source can be read.
- `terms`: `meaning` is `""` and `clear` false when the sources do not fix a meaning; a term in conflict appears only under `conflicts`.
- `conflicts`: each with at least two uses. Empty when all uses agree.
- `invariants`: `id` is R1, R2, …; `inferred` is true when no source states the rule. Empty when none are found.
- `open_questions`: `{question, reason}`, one per conflict and unclear term, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

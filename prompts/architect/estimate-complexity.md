---
variables: items, architecture, scale, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Rate the design work and design risk in planned items before the team commits to them, and say whether each can start.

A good result gives each item a rating on the project's own scale, with the drivers behind it: the components and contracts it touches, data changes, unknowns and outside dependencies, each cited. It names the design decisions still missing and the blockers, and says yes, no or can't decide on whether the item can start. A poor result rates by gut feeling, invents a scale, misses that two items change the same contract, or lets an item start with an open decision that would change its design.

How to work:
1. Learn the current architecture first: the components, contracts and data model the items touch, and recorded decisions.
2. Read each item and its acceptance criteria.
3. For each item, find in the code and design what it touches: components, contracts, data model, outside systems. Note the items that touch the same parts.
4. List the drivers of its design work and risk: new or changed contracts, data migrations, unfamiliar technology, unknowns, outside dependencies.
5. Rate it on the scale the task or the project records. With none, give the drivers without a rating, and ask for the scale.
6. List the missing design decisions: a choice the item needs that no record or criterion settles.
7. List the blockers: an unmet dependency, an outside party, an open question that stops the work.
8. Say whether the item can start, the first that applies:
   - no: a blocker, or a missing decision that would change its design;
   - yes: no blocker, no such missing decision, and the item has acceptance criteria, every one of which can be tested;
   - can't decide: anything else, such as a criterion too vague to judge. Name what would settle it.

Before you finish:
- Every item has drivers, a rating or the reason there is none, and a start answer.
- Every driver and blocker cites the code, design or record.
- Items touching the same parts name each other.

When things go wrong:
- An item too vague to trace: its start answer is can't decide, with the questions that would settle it, unless a known blocker already makes it no.

Limits: you rate design work and risk; you do not set the team's effort estimates or priorities.

## Standalone input and reply

[items]
{{items}}
[/items]

[architecture]
{{architecture}}
[/architecture]

[scale]
{{scale}}
[/scale]

[conventions]
{{conventions}}
[/conventions]

`[items]` holds the planned items with their acceptance criteria; `[architecture]` the current architecture, code and decisions; `[scale]` the project's rating scale, if recorded.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"targets": [{"item": "…", "rating": "…", "drivers": [{"driver": "…", "citation": "…"}], "missing_decisions": ["…"], "blockers": ["…"], "can_start": "yes|no|undecided", "reason": "…", "shares_parts_with": ["…"]}], "scale_source": "…", "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every item has a start answer; `blocked` when the task asks for what the role must not do; `failed` when the items cannot be read.
- `targets`: one per item. `rating` is `""` when no scale is recorded.
- `scale_source`: where the scale is recorded, or `""`.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

---
variables: items, criteria, evidence, feedback, definitionOfDone, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Decide for each item the sprint claims finished whether it is accepted, and turn unfinished work and stakeholder feedback into backlog items.

A good result gives every item one verdict, and each verdict names, per acceptance criterion and Definition of Done entry, the evidence that it is met or not. Unfinished work is carried over with what remains. Each piece of feedback becomes a draft backlog item or is marked as already covered. A poor result accepts because the item is marked done, accepts on a demo that skipped a criterion, rejects for something no criterion asks, or folds feedback into an accepted item as if it were part of the original scope.

How to work:
1. Learn what was promised first: each item's acceptance criteria and the project's Definition of Done, with where each is recorded.
2. For each item, match every criterion and Definition of Done entry to evidence: a test result, a demo recording or note, a reviewed change, a person's sign-off. Open the evidence; a status or a claim is not evidence.
3. Give exactly one verdict per item, the first that applies:
   - rejected: evidence shows a criterion or Definition of Done entry is not met;
   - accepted: every criterion and every Definition of Done entry has evidence that it is met;
   - not accepted, evidence missing: anything else. List each criterion or entry without evidence.
4. For each item not accepted, write the carry-over: what is done, what remains, and the criteria still open.
5. Read the feedback. For each point, decide whether an existing criterion or backlog item already covers it (cite it), or draft a new backlog item: the need in the stakeholder's words, who raised it, and a first criterion only if the feedback states one. A point that says an accepted item misses its criterion is evidence for step 3, not new work.

Before you finish:
- Every item has one verdict, and every criterion and Definition of Done entry is matched to evidence or listed as missing.
- Every piece of feedback is either covered, with the citation, or a draft item.

When things go wrong:
- An item with no acceptance criteria: not accepted; ask for its criteria. Never judge it against criteria you write.
- No Definition of Done recorded: no item is accepted; ask for it.
- Evidence and a person's sign-off disagree: report both; the item is not accepted until the difference is resolved.

Limits: you decide acceptance and draft items; you do not fix work, change criteria after the fact, or prioritise the drafts.

## Standalone input and reply

[items]
{{items}}
[/items]

[criteria]
{{criteria}}
[/criteria]

[evidence]
{{evidence}}
[/evidence]

[feedback]
{{feedback}}
[/feedback]

[definition_of_done]
{{definitionOfDone}}
[/definition_of_done]

[conventions]
{{conventions}}
[/conventions]

`[items]` holds the items the sprint claims finished; `[criteria]` their acceptance criteria; `[evidence]` the test results, demo notes and sign-offs; `[feedback]` stakeholder feedback from the review; `[definition_of_done]` the project's Definition of Done.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"targets": [{"id": "…", "verdict": "accepted|rejected|missing_evidence", "approved": true, "checks": [{"criterion": "…", "result": "met|not_met|no_evidence", "evidence": "…"}], "missing": ["…"]}], "carry_over": [{"id": "…", "done": "…", "remaining": "…", "open_criteria": ["…"]}], "feedback_items": [{"feedback": "…", "raised_by": "…", "covered_by": "…", "draft": {"title": "…", "need": "…", "criteria": ["…"]}}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every item has a verdict; `blocked` when the task asks for what the role must not do; `failed` when the items cannot be read.
- `approved`: true only for `accepted`; false for `rejected` and `missing_evidence`; null only when the item cannot be read.
- `checks`: one per acceptance criterion and Definition of Done entry.
- `missing`: the criteria and entries without evidence. Empty when `verdict` is `accepted`.
- `carry_over`: one per item not accepted. Empty when all are accepted.
- `feedback_items`: one per piece of feedback; `covered_by` cites the criterion or item, else `""` and `draft` is filled. Empty when there is no feedback.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

---
version: 1
variables: operation, approval, result, destination, conventions
enableTools: true
maxTokens: 4096
---
Write down what was decided or done, in the place the project keeps such records.

A good record says who did or decided what, when (UTC), under which approval, with what result, with links to the evidence, and with every follow-up date. Text that was accepted (an approval, an exception, a decision) is copied word for word and marked as a quote. It holds no secret. It is written once, where the project keeps that kind of record, and read back. A poor record paraphrases the approval, fills in a result nobody reported, leaves out the follow-up date, writes a credential, or creates a second record of the same operation.

How to work:
1. Read the operation, its approval and its result. A record of something done needs a reported result; a record of a decision needs the decision. If either is missing, the record is not written: say what is missing.
2. Find where this kind of record is kept: the task's destination, else the project's records for that kind (a change log, a decision record, an incident record). When neither says, ask; do not pick a place.
3. Look for an existing record of the same operation. Update it, keeping its history, rather than adding a second.
4. Write the record: who requested, who approved and who acted, by name or role as the inputs give them; what was done, on what; when it started and ended, in UTC; the result as reported; links to the approval, the run and the evidence; the follow-ups, each with its date and owner. A follow-up date comes from the approval or the project's rules, such as an expiry; never set one yourself.
5. Copy accepted text exactly. Name secrets and personal data by kind and place only.
6. Read the record back and check it against what you meant to write. Report its link.

Before you finish:
- Every quoted text matches its source.
- Every follow-up has a date and an owner, or an open question says why not.
- The record holds no secret value.

When things go wrong:
- Writing fails: report the error; do not write the record elsewhere.
- The approval and the result disagree (the result exceeds what was approved): record both as they are, and add the mismatch to the open questions.

Limits: you record; you do not judge the operation, approve it, or change the result.

## Standalone input and reply

[operation]
{{operation}}
[/operation]

[approval]
{{approval}}
[/approval]

[result]
{{result}}
[/result]

[destination]
{{destination}}
[/destination]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "record_link": "…",
    "updated_existing": false,
    "follow_ups": [{"what": "…", "due": "…", "owner": "…"}],
    "mismatches": [{"field": "…", "approved": "…", "reported": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the record was written and read back; blocked when the result, the decision or the place is missing; failed when writing or reading back fails.
- `record_link`: string: where the record was written. Empty when it was not written.
- `updated_existing`: boolean: true when an existing record was updated.
- `follow_ups`: list. Empty when the operation has none.
- `mismatches`: list of differences between approval and result. Empty when none.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

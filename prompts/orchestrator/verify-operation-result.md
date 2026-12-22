---
version: 1
variables: approvedPlan, operationReport, conventions
enableTools: true
maxTokens: 4096
---
Compare the reported result of an operation with what was approved, limit by limit, and stop on any mismatch.

A good result lists every limit in the approved plan with the approved value and the reported value side by side, and marks each match, mismatch or not reported. Forbidden content found in the result (personal data, secrets, anything the plan forbids) is named by kind and place, never quoted. Any mismatch or missing value means stop. A poor result accepts a value that is close, treats a value the report leaves out as fine, compares against the request instead of the approval, or copies forbidden content into the reply.

How to work:
1. Read the approved plan: every limit it sets (counts, targets, scopes, time windows, fields allowed) and what it forbids. Use the approved version, not the request or a draft.
2. Read the operation's report. For each limit, find the reported value. A value the report does not give is not reported, not assumed.
3. Compare exactly. A limit is matched only when the reported value equals it or is inside it, as the plan states the limit. A tolerance counts only when the plan records it.
4. Scan the result for what the plan forbids. For each hit, give the kind of content, where it is, and how many; never its value.
5. Decide, in this order: any mismatch or forbidden content is stop. Go only when the whole report was read, every limit matched, and the scan of the whole result found nothing forbidden. Anything else (a limit not reported, a report that cannot be read in part) is stop, because the result cannot be confirmed.

Before you finish:
- Every approved limit appears with both values.
- No forbidden content is copied anywhere in your reply.
- The decision follows the order above.

When things go wrong:
- The plan has no explicit limits: stop, and ask what the operation was approved to do.
- The report cannot be read: stop, and say so.

Limits: you compare and decide go or stop; you do not undo the operation, fix the result, or approve a deviation. A deviation goes to a person.

## Standalone input and reply

[approved_plan]
{{approvedPlan}}
[/approved_plan]

[report]
{{operationReport}}
[/report]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "approved": true,
    "limits": [{"limit": "…", "approved": "…", "reported": "…", "result": "match|mismatch|not_reported"}],
    "forbidden_found": [{"kind": "…", "where": "…", "count": 0}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every limit was compared, whatever the decision; blocked when the plan has no limits; failed when the report cannot be read.
- `approved`: boolean or null: true is go; false is stop on a mismatch or forbidden content; null is stop because the result cannot be confirmed.
- `limits`: list, one per approved limit. Empty only when the plan has none; then `status` is blocked.
- `forbidden_found`: list, by kind and place only. Empty when none was found.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

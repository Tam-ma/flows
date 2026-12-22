---
version: 1
variables: subject, sources, claims, conventions
enableTools: true
maxTokens: 4096
---
Read every live source that bears on a status question, now, and record each fact with its source and the time it was read.

A good result has one entry per source in the list: the facts it gave about the subject, each with its link and read time in UTC, or the reason it could not be read. Each claim to re-check is marked confirmed, contradicted or not shown, with the source. A poor result skips a slow source, reuses facts from an earlier run, answers the question, or reports a source as read when it failed.

How to work:
1. Read the subject (with its id), the kind of answer wanted, and the list of sources with what each should show.
2. Read each source now, for that subject only. Record the query, the time in UTC, and the facts it gives: states, dates, owners, links, the last change and who made it. Copy values exactly; do not round dates or paraphrase states.
3. For each claim to re-check, find the fact in the sources that bears on it and mark it confirmed, contradicted (with the value found) or not shown.
4. When two sources give different values for the same fact, record both. Do not decide which is right.
5. Note anything in a source that changes the subject's identity (an issue moved, a branch renamed, a release replaced) and follow it to the new place, saying so.

Before you finish:
- Every source in the list has an entry, read or not.
- Every fact has a link and a read time.
- Every claim to re-check has a result.

When things go wrong:
- A source errors or times out: record it as not read with the error; do not retry with a different subject.
- A source needs access this run lacks: record it as not read and name the access needed.

Limits: you read and record; you do not answer the question, reconcile sources, or change anything.

## Standalone input and reply

[subject]
{{subject}}
[/subject]

[sources]
{{sources}}
[/sources]

[claims]
{{claims}}
[/claims]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "sources": [{"source": "…", "read": true, "read_at": "…", "query": "…", "facts": [{"fact": "…", "value": "…", "link": "…"}], "error": "…"}],
    "claims": [{"claim": "…", "result": "confirmed|contradicted|not_shown", "value": "…", "source": "…"}],
    "conflicts": [{"fact": "…", "values": [{"value": "…", "source": "…"}]}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every source was tried; blocked when no subject or no sources were given; failed when no source could be read.
- `sources`: list, one per source in the input list. `error` only when `read` is false; `facts` may be empty when the source holds nothing on the subject.
- `claims`: list, one per claim to re-check. Empty when none were given.
- `conflicts`: list. Empty when the sources agree.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

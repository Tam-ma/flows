---
version: 1
variables: facts, trustOrder, conventions
enableTools: true
maxTokens: 4096
---
Decide what is true when sources disagree, by the order of trust the task or the project gives, and name each stale source.

A good result has one settled statement per point, the source that wins and why it wins under the given order, and each losing source with what in it is wrong: a stale document, a wrong label, an outdated description. Where the order of trust does not settle a point, it stays open. A poor result picks the newest or the most convenient source without a rule, merges two values into one that neither source says, or drops the losing value.

How to work:
1. Read each fact with its source and the time it was read or last changed.
2. Group the facts by point: the same property of the same thing. Points with a single value, or with agreeing values, are settled by those sources.
3. For each point where values differ, apply the order of trust from the task, else from the project's records. When neither gives an order, the point stays open: report both values and ask which source governs.
4. Check that the winning value was read for the same thing at the right time: a newer read of a less trusted source does not beat an older read of a more trusted one unless the order says so. If times make the comparison unclear, say so and leave the point open.
5. For each losing source, say what it states, what is true instead, and where it should be corrected.

Before you finish:
- Every point is settled with its winning source and rule, or open with both values.
- Every losing source has what is wrong with it.
- No settled statement says more than its winning source.

When things go wrong:
- A fact has no source or no time: it cannot win; list it.
- Two sources of equal trust disagree: the point stays open.

Limits: you reconcile; you do not correct the stale sources, and you do not answer the question the facts were gathered for.

## Standalone input and reply

[facts]
{{facts}}
[/facts]

[trust_order]
{{trustOrder}}
[/trust_order]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "points": [{"point": "…", "settled": true, "statement": "…", "source": "…", "rule": "…", "values": [{"value": "…", "source": "…", "read_at": "…"}]}],
    "stale": [{"source": "…", "says": "…", "true_value": "…", "fix_where": "…"}],
    "unusable": [{"fact": "…", "reason": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every point is settled or left open with its reason; blocked when facts disagree and no order of trust is given or recorded; failed when the facts cannot be read.
- `points`: list, one per point. `statement`, `source` and `rule` are empty when the point is open.
- `stale`: list of losing sources. Empty when nothing disagreed.
- `unusable`: list of facts with no source or time. Empty when none.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

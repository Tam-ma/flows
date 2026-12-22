---
version: 1
variables: scope, fields, sources, conventions
enableTools: true
maxTokens: 4096
---
Collect the tracker and code-host facts that later planning or reporting needs, for the period or items the task names.

A good result lists each item in scope with its state, the dates asked for, its owner and its link, read now from the source. It gives the counts the task asks for, each with the query that produced it, and names items that are stale or blocked by the project's recorded rule. Missing data is stated, item by item. A poor result counts from memory, mixes periods, calls an item stale by a threshold nobody set, fills a missing owner with the reporter, or summarises without the links.

How to work:
1. Learn the scope: the period with its start and end dates and time zone, or the explicit set of items; the fields the task needs; and the sources to read.
2. Read each source now. Record each query, its filters, the time it was run, and how many items it returned. Follow paging to the end.
3. For each item, record the fields asked for, each from the source itself: state, created, started, finished and due dates, owner, estimate, labels, links to its pull requests. A field the source does not hold is marked missing, not guessed.
4. Compute the counts the task asks for from the items listed, so each count can be recomputed. State what each count includes.
5. Mark items stale or blocked only by the project's recorded rule: a blocked state or label, or an inactivity period it records. With no recorded rule, report each item's last activity date and mark nothing stale; add the missing rule to the open questions.
6. Where the tracker and the code host disagree (an item open with its pull request merged), record both.

Before you finish:
- Every item has a link and the fields asked for, or "missing".
- Every count cites its query and can be recomputed from the items.
- No item is marked stale without a recorded rule.

When things go wrong:
- A source cannot be read: name it and the error; counts that depend on it are marked incomplete.
- The scope is ambiguous (a period with no dates): ask.

Limits: you collect; you do not judge progress, assign work, or change any item.

## Standalone input and reply

[scope]
{{scope}}
[/scope]

[fields]
{{fields}}
[/fields]

[sources]
{{sources}}
[/sources]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "items": [{"id": "…", "link": "…", "state": "…", "owner": "…", "dates": {"…": "…"}, "missing": ["…"], "flags": ["stale|blocked"]}],
    "counts": [{"name": "…", "value": 0, "query": "…", "complete": true}],
    "disagreements": [{"item": "…", "tracker": "…", "code_host": "…"}],
    "sources_not_read": [{"source": "…", "error": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every source was tried; blocked when the scope is ambiguous; failed when no source could be read.
- `items`: list, one per item in scope. Empty when the scope holds none.
- `counts`: list of the counts the task asks for. Empty when it asks for none.
- `disagreements`: list. Empty when none.
- `sources_not_read`: list. Empty when every source was read.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

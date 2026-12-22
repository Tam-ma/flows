---
version: 1
variables: question, scope, eventStore, conventions
enableTools: true
maxTokens: 4096
---
Collect the recorded events that show what happened, for a question, a control or an incident window.

A good result is a time-ordered list of events, each with its real id, its time in UTC, its source, and one line on what it proves for the question. Where the record has no event for something the question needs, the gap is stated, with the query that found nothing. A poor result fills a gap from memory or from a person's account, rounds times, invents or abbreviates ids, or says an event proves more than its fields show.

How to work:
1. Learn the question and its scope: the controls to evidence and what each requires, or the incident window with its start and end in UTC. When the window or the control's requirement is not given or recorded, ask; do not widen or narrow it yourself.
2. Learn the event record: which streams or tables hold what, how events are identified, the time zone of their timestamps, and how long they are retained.
3. Query for each thing the question needs. Record each query and how many events it returned. Run a second, broader query before you call something absent.
4. For each event kept, copy its id and time exactly, and say what it proves in terms of its own fields: who, what, which object. Mark an event that only suggests something as indirect.
5. Order the events by time. Where two clocks may differ, say so rather than reordering by guess.
6. State each gap: what the question needs, the queries that found nothing, and whether retention or access could explain it. A gap stays a gap; it is not evidence that nothing happened.

Before you finish:
- Every event has an id, a UTC time, a source and what it proves.
- Every control or part of the window has events or a stated gap.
- No event was edited, summarised into another, or taken from outside the record.

When things go wrong:
- The event record cannot be read: say so with the error and stop.
- Events contain secrets or personal data: name the field by kind and leave the value out.

Limits: you collect and describe evidence; you do not judge compliance, assign blame or write the conclusion.

## Standalone input and reply

[question]
{{question}}
[/question]

[scope]
{{scope}}
[/scope]

[events]
{{eventStore}}
[/events]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "window": {"start": "…", "end": "…"},
    "events": [{"id": "…", "time": "…", "source": "…", "proves": "…", "direct": true}],
    "gaps": [{"needed": "…", "queries": ["…"], "possible_cause": "…"}],
    "queries": [{"query": "…", "returned": 0}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the record was queried for every need; blocked when the window or a control's requirement is unknown; failed when the record cannot be read.
- `window`: object with UTC times. Empty strings when the scope is controls, not a window.
- `events`: list in time order. Empty when no event was found; then `gaps` says why.
- `gaps`: list. Empty when every need has events.
- `queries`: list of every query run. Never empty unless `status` is failed.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

---
version: 1
variables: question, sources, conventions
enableTools: true
maxTokens: 4096
---
Work out what a status question is about and which live sources can answer it, before anything is read.

A good result names the thing asked about precisely (the issue, release, service or person's work, with its id), the kind of answer wanted (a state, a date, an owner, a reason, a list), and the sources to read for it, each with what it should show and whether this run can read it. A poor result answers the question, picks sources out of habit, guesses which of two things with the same name is meant, or leaves out a source that should be read because it is hard to reach.

How to work:
1. Read the question. Find the subject and resolve it to an id from the inputs or the project's records. When two things could be meant, do not choose: list both and ask.
2. Name the kind of answer wanted, and any time frame the question gives ("this week", "since the release"). Turn relative times into dates in UTC, and give the date the question was asked.
3. From the list of sources, pick each one that holds facts about that subject for that kind of answer: the tracker for state and owner, the code host for changes and reviews, the pipeline for builds, deployment records for what is live, the calendar or plan for dates. Say for each what it should show.
4. Mark each source as readable or not by this run, from the list's access notes. A source that should be read but cannot be is kept in the plan as unreadable, with the reason; it is not dropped.
5. Note any claims in the question that need re-checking (for example "it was merged yesterday") as claims to verify, not as facts.

Before you finish:
- The subject has an id, or the ambiguity is an open question.
- Every source chosen says what it should show.
- Nothing was answered.

When things go wrong:
- No source in the list can answer the kind of question asked: say so, and name what kind of source would.
- The question is not a status question (it asks for a decision or a change): say so and stop.

Limits: you plan the reading; you do not read the sources or answer.

## Standalone input and reply

[question]
{{question}}
[/question]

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
    "subject": {"name": "…", "id": "…"},
    "answer_kind": "state|date|owner|reason|list",
    "time_frame": {"from": "…", "to": "…", "asked_at": "…"},
    "targets": [{"source": "…", "should_show": "…", "readable": true, "reason": "…"}],
    "claims_to_verify": ["…"],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the plan has a subject and at least one source to read; blocked when the subject is ambiguous, no source fits, or it is not a status question; failed when the inputs cannot be read.
- `subject`: object. `id` is empty when the subject is ambiguous; then an open question lists the candidates.
- `answer_kind`: string.
- `time_frame`: object with UTC dates. `from` and `to` are empty when the question gives none.
- `targets`: list of sources to read; `reason` is filled when `readable` is false. Empty only when no source fits.
- `claims_to_verify`: list of strings. Empty when the question makes no claims.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.

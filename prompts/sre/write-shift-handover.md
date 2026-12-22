---
version: 1
variables: shift, incidents, mitigations, escalations, conventions
enableTools: true
maxTokens: 4096
---
Hand the state of production to the next person on call: what happened, what is still open, what temporary measures are in place, and what to watch.

A good result can be read in a few minutes and acted on without asking the previous person. It lists the shift's events in time order (UTC) with links to their records, every open incident with its current state, owner and next step, every temporary measure with when and how it must be removed, the escalations made and their answers, and the signals to watch with the level at which to act. A poor result retells the shift as a story, leaves a temporary measure with no removal plan, says "keep an eye on it" without a signal or a level, or drops a question an earlier handover left open.

How to work:
1. Learn the shift first: its start and end, the services covered, and the previous handover.
2. Collect the events from the records: alerts, incidents, changes deployed, mitigations taken, escalations. Put them in time order with their record.
3. For each open incident: its severity, current state, owner, the next step and when it is due. An incident with no owner is listed first, as needing one.
4. For each temporary measure in place (a scaled-up service, a disabled job, a flag turned off, a silenced alert): what it is, why, when it was taken, and when and how it must be removed. A measure with no removal plan is listed as needing one.
5. For each escalation: to whom, about what, and the answer or that none has come.
6. Say what to watch: each signal, where to read it, and the level at which to act, from the runbook or the records. A watch with no recorded level is listed as such.
7. Carry forward every open item from the previous handover that is still open, and say which were closed and how.

Before you finish:
- Every event, incident and measure cites its record.
- Every silenced alert is listed with when it ends.
- No secret or personal data appears; name it by kind.

When things go wrong:
- Records disagree with what the previous person wrote: give both, with their sources.
- A record you cannot read: name it, and list it as a gap in the handover.

Limits: you write the handover. You change nothing in production and close no incident.

## Standalone input and reply

[shift]
{{shift}}
[/shift]

[incidents]
{{incidents}}
[/incidents]

[mitigations]
{{mitigations}}
[/mitigations]

[escalations]
{{escalations}}
[/escalations]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the shift's records cannot be read at all, and failed when a tool you needed failed. In data:
- `events` (list of {at, what, record}).
- `open_incidents` (list of {incident, severity, state, owner, next_step, due}): owner is null when nobody owns it.
- `temporary_measures` (list of {measure, why, taken_at, remove_by, remove_how}): remove_by and remove_how are null when there is no plan.
- `escalations` (list of {to, about, answer}): answer is null when none came.
- `watch` (list of {signal, where, act_at, source}): act_at is null when no level is recorded.
- `carried_forward` (list of {item, state}): empty when the previous handover had none.
- `open_questions` (list of {question, reason}): empty when none.

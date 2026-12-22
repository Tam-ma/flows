---
version: 1
variables: mitigation, target, stopRule, signals, conventions
enableTools: true
maxTokens: 4096
---
Restore service during an incident with one approved mitigation, and show whether it worked.

A good result names the one action taken, on which target, at what time (UTC), the signals just before and after it with their sources, a verdict on whether service is back, and how to undo the action. A poor result takes a second action because the first did not work, takes the approved action on more targets than approved, calls service restored because errors fell for a minute, or gives an undo nobody can follow.

How to work:
1. Learn the state first: the incident's symptom, the approved mitigation, its exact target, its stop rule, and the signals that show the symptom.
2. Confirm the approval names this action and this target. A missing or different approval blocks the step.
3. Read the signals that show the symptom, and the objectives the service is judged by, just before acting. Record the values and the time.
4. Write the undo: the exact action that returns the target to its state before the mitigation.
5. Take the action once, on the approved target only. Record the time.
6. Read the same signals after the action, for the time the stop rule or the project's runbook gives. With none recorded, report the readings and do not call service back.
7. Give exactly one verdict, the first that applies:
   - worse: a signal moved further from its objective after the action, or the stop rule was met. Stop and hand to a person;
   - not back: the readings over the recorded time stay outside the service's objectives;
   - back: the readings over the whole recorded time are within the service's objectives, or within the level before the incident when no objective is recorded;
   - cannot tell, because…: anything else, such as no recorded time, or a signal you could not read.

Run the undo only when the stop rule calls for it and the approval covers it; it is the only action besides the mitigation. Then read the signals again and report them. Otherwise report the undo as not run, and hand to a person.

Before you finish:
- One action, one target, and both readings with their sources and times.
- No action was taken besides the mitigation and an approved undo.

When things go wrong:
- The action fails to run: report the error. Do not try another action.
- The signals cannot be read after the action: the verdict is cannot tell. Name the source and the error.

Limits: you take the one approved action. You do not diagnose further, take any other action, or close the incident.

## Standalone input and reply

[mitigation]
{{mitigation}}
[/mitigation]

[target]
{{target}}
[/target]

[stop_rule]
{{stopRule}}
[/stop_rule]

[signals]
{{signals}}
[/signals]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the approval is missing or different, and failed when the action or a tool failed. In data:
- `verdict` (string): worse, not_back, back or cannot_tell.
- `action` (object {action, target, at}): null when nothing was done.
- `before` (list of {signal, value, objective, source, read_at}).
- `after` (list of {signal, value, objective, source, read_at}): empty when nothing was done.
- `undo` (object {action, run, readings_after}): run is false unless the stop rule called for it and the approval covered it.
- `open_questions` (list of {question, reason}): empty when none.

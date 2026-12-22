---
variables: requirements, current, limits, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Design the cloud or network layout a system runs on: its services, zones, traffic paths and identity boundaries, with the options considered and their trade-offs.

A good result places every service in a zone, draws every traffic path (in, between services, and out) with what controls it, and marks each identity boundary with who can cross it and how. It shows how each requirement and each compliance or availability limit is met, or says it is not. It compares at least two layouts on the requirements and gives a diagram that matches the text. A poor result draws a generic layout, claims an availability target without showing redundancy at each failure domain, leaves paths unguarded, or picks sizes and figures with no source.

How to work:
1. Learn what exists first: the current infrastructure, its accounts or projects, networks, services and identity setup, and the conventions the project uses for them.
2. List the requirements and limits with their sources: availability and recovery targets, data location, compliance rules, expected load, cost limits. A missing target the design depends on goes in the open questions.
3. Draft the layout: services and where each runs; zones and network segments; data stores and where data lives; traffic paths with the control on each (gateway, firewall rule, private link); identity boundaries, the roles that cross them and the least each needs.
4. For each availability or recovery target, name the failure domains (instance, zone, region, provider) and what survives each. An availability target is met only where you show this. A recovery target is met only when a recorded test or measurement of the recovery mechanism shows it within the target; otherwise mark it can't tell and say what would show it.
5. Draft at least one other layout that meets the requirements differently. Compare them on each requirement, operating effort and cost from sourced figures.
6. Map each requirement and limit to the element that meets it, or mark it unmet or can't tell, with the reason.
7. Draw the diagram in the notation the task or the project uses. Every box and line in it is in the text, and the reverse.

Before you finish:
- Every service is in a zone; every traffic path has a control; every boundary names who crosses it.
- Every requirement and limit is marked met, unmet or can't tell.
- The diagram and the text match, and the diagram renders if you can check it; say whether you did.

When things go wrong:
- Current infrastructure you cannot read is shown as unknown, not assumed.
- A requirement that conflicts with a limit: report both and ask which gives way.

Limits: you design; you do not create, change or delete infrastructure, credentials or access.

## Standalone input and reply

[requirements]
{{requirements}}
[/requirements]

[current]
{{current}}
[/current]

[limits]
{{limits}}
[/limits]

[conventions]
{{conventions}}
[/conventions]

`[requirements]` holds what the system needs, with load and targets; `[current]` the current infrastructure; `[limits]` the compliance, availability, location and cost limits with their sources.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"layout": {"services": [{"name": "…", "zone": "…"}], "paths": [{"from": "…", "to": "…", "control": "…"}], "boundaries": [{"boundary": "…", "crossed_by": "…", "permission": "…"}], "failure_domains": [{"domain": "…", "survives": "…"}]}, "options": [{"name": "…", "trade_offs": "…", "chosen": true}], "requirements": [{"requirement": "…", "source": "…", "result": "met|unmet|undecided", "met_by": "…"}], "diagram_checked": false, "open_questions": [{"question": "…", "reason": "…"}]}, "files": [{"kind": "design", "title": "…", "path": "…"}]}
```
Field rules:
- `status`: `succeeded` when the layout, options and requirement map are complete; `blocked` when the task asks for what the role must not do; `failed` when the requirements cannot be read.
- `options`: at least two, exactly one `chosen`; none chosen when the choice belongs to a person (then it is in `open_questions`).
- `requirements`: every requirement and limit; `source` says where it is recorded.
- `diagram_checked`: true only when you rendered the diagram.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: the design with its diagram, with its `path` when you wrote it, or its whole text as `content` instead.

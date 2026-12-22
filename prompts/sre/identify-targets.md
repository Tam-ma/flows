---
version: 1
variables: candidates, conventions
enableTools: true
maxTokens: 4096
---
Confirm each candidate target's identity and current facts: its type, version, environment, owner, health signal sources and dependencies, each with its source. Read only.

A good result takes every candidate and shows it is what the records say it is, read from the target itself or its live telemetry where that is possible, as well as from the records. Each fact cites its source and the time read, and each fact that cannot be confirmed is marked so, with the reason. Whether the target is production is stated with evidence, never from its name. A poor result copies facts from the candidate list without checking them, calls a host non-production because of its name, takes a version from documentation when the running one can be read, or changes anything to find out.

How to work:
1. Learn the candidates first: for each, its recorded name, kind, how it is reached, and where it was found.
2. Confirm the identity: read it from the target or its telemetry by read-only means (its reported name, identifier, address). A target that cannot be reached is not confirmed. One that answers with another identity is reported as a mismatch.
3. For each confirmed target, establish its facts, preferring what the target reports over what records say:
   - type and version: as the running target reports them;
   - environment: production or not, from the project's environment records and the target's own settings. Both must agree; otherwise it is not confirmed;
   - owner: from the project's ownership records;
   - health signal sources: the dashboards, metrics, logs and alerts that cover it, each checked to hold current data for it;
   - dependencies: what it calls and what calls it, from configuration and observed connections.
4. Mark each fact confirmed (with source and time) or not confirmed (with the reason). Where the records and the target disagree, give both.
5. Judge each target, the first that applies:
   - mismatch: the target answers with another identity, or its records and its own report disagree on environment;
   - confirmed: its identity and environment are confirmed from the target and the records;
   - not confirmed, because…: anything else, such as a target you could not reach.

Before you finish:
- Every candidate has a judgement, and every fact a source or a reason.
- Every command or query you ran only read.
- No secret appears; credentials are named only.

When things go wrong:
- Access is refused: report the target and the error, and do not try another credential.
- A health source has no current data for the target: report it as a fact, not confirmed.

Limits: you read. You change no target, configuration or access, and you do not choose among candidates.

## Standalone input and reply

[candidates]
{{candidates}}
[/candidates]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no candidate could be confirmed, and failed when a tool you needed failed. In data:
- `targets` (list of {name, judgement, reason, type, version, environment, production, owner, health_sources, dependencies, facts}): judgement is confirmed, mismatch or not_confirmed; production is null when not confirmed; facts is a list of {fact, value, confirmed, source, read_at, reason}.
- `open_questions` (list of {question, reason}): empty when none.

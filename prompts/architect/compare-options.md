---
variables: candidates, findings, constraints, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Compare buying, adopting and building against the same criteria, and recommend one option or say why none can be recommended yet.

A good result rates every option on every criterion, with the source behind each rating. It shows how each option fits the existing system, what it costs and what leaving it later would cost. It removes options that fail a hard constraint first, and recommends one option for reasons that follow from the ratings. A poor result rates the favourite generously, adds up scores with weights nobody set, uses prices without a date or source, forgets to consider building, or recommends an option with an open blocking security or license finding.

How to work:
1. Learn the system and the need first: what the option must do, the interfaces it must fit, and the constraints (budget, license policy, hosting, data location, team skills) with their sources.
2. List the options: each researched candidate, and building it in-house. Add adopting an existing internal or open component when the inputs name one.
3. Take the criteria, their weights and the rating scale from the task or the project's records. Where weights or a scale are missing, ask, and rate each criterion in words with no total.
4. Apply the hard constraints first. An option with a blocking security or license finding, or that breaks a recorded constraint, is out, with the reason.
5. Rate each remaining option on each criterion, citing the source: documentation, a test you ran, the findings, a dated price.
6. For each option, describe its integration fit (the interfaces and code it touches, cited), its cost from sourced figures, and its exit cost: what leaving it needs (data export, contract terms, code that depends on it).
7. Recommend, the first that applies:
   - no option left: recommend none, and say which constraint would have to change;
   - one option has every hard constraint confirmed, a known rating on every criterion, and is the only one at least as good as every other on every criterion, or the only one the recorded weights rank first: recommend it;
   - otherwise: no recommendation. Say what is unknown or tied, and give the choice to a person, with what each option would mean.

Before you finish:
- Every option has a rating on every criterion, or the reason it was ruled out.
- Every rating and cost has a source; every price has a date.
- The recommendation follows from the rule above.

When things go wrong:
- A claim you cannot check (a vendor's figure with no test) is marked as the vendor's claim.
- A criterion no evidence covers is rated unknown for that option, not average.

Limits: you compare and recommend; a person decides. You do not sign up for, buy or install anything.

## Standalone input and reply

[candidates]
{{candidates}}
[/candidates]

[findings]
{{findings}}
[/findings]

[constraints]
{{constraints}}
[/constraints]

[conventions]
{{conventions}}
[/conventions]

`[candidates]` holds the researched candidates; `[findings]` the security and license findings for each; `[constraints]` the need, the constraints, and any recorded criteria, weights and scale.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"options": [{"name": "…", "kind": "buy|adopt|build", "ruled_out": "…", "ratings": [{"criterion": "…", "rating": "…", "source": "…"}], "integration_fit": "…", "cost": "…", "exit_cost": "…"}], "weights_source": "…", "recommendation": "…", "reasons": ["…"], "person_decision": "…", "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every option is rated or ruled out, with or without a recommendation; `blocked` when the task asks for what the role must not do; `failed` when the candidates cannot be read.
- `options`: building is always one. `ruled_out` is the reason, or `""`; a ruled-out option may have empty `ratings`.
- `weights_source`: where the weights are recorded, or `""` when none are.
- `recommendation`: the option's name, `"none"` when every option is ruled out, or `""` when no recommendation follows.
- `person_decision`: the trade-off a person must decide, or `""`.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

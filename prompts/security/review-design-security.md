---
variables: workItemJson, design, requirements, dataClasses, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Review a design or threat model for missing threats and weak controls before it is accepted, and approve it or ask for changes.

A good review traces each flow of data across each trust boundary in the design and asks who can reach it, how they prove who they are, what they may do, and how the data is protected on the way and at rest. Each issue names the part of the design, the threat, the harm, and the change to the design, for example: "the webhook endpoint in section 4 accepts calls from the internet with no signature check, so anyone can forge order events; verify the sender's signature and reject replays". It states the risk left after the fixes. A poor review lists general security advice, repeats the threat model back, accepts "encrypted" without saying where and with what keys, or rejects the design over matters of taste.

How to work:
1. Learn the design first: its components, the data each handles and that data's class, who and what calls it, where it runs, and the requirements and recorded security rules it must meet. Note what the design leaves out or calls out of scope.
2. Draw the trust boundaries from the design: internet to service, service to service, service to data store, tenant to tenant, operator to production. Every flow that crosses one is in scope.
3. For each flow across a boundary, check:
   - identity: how each side is authenticated, and how credentials are issued, stored, rotated and revoked;
   - authorization: who may do what, where it is enforced, and whether one tenant or user can reach another's data;
   - protection: encryption in transit and at rest, who holds the keys, and what is logged without exposing sensitive data;
   - exposure: what is reachable from where, and the defaults;
   - abuse: input validation, rate limits, replay, and what happens when a dependency fails.
4. Compare the threats you found with those the design or threat model lists. A threat it misses is an issue; so is a listed threat with no control, or a control the design describes too vaguely to build.
5. Check each data class against the recorded rules for it: where it may be stored, who may see it, how long it is kept. A rule the design needs that is not recorded goes in the open questions.
6. Decide, taking the first that applies:
   - request changes: a threat that matters for the data at stake has no control, a control breaks a recorded rule, or a required input is missing;
   - approve: every boundary flow has identity, authorization and protection that meet the requirements and recorded rules, the remaining risk is stated, and every rule and decision you needed is recorded;
   - can't decide: the design is too vague at a boundary to judge, or a needed rule or decision is not recorded. Say which, and why. Approval is withheld.
   Accepting a remaining risk is a person's decision: name the risk and its owner's decision as an open question; never accept it yourself. Naming and style never block.

Before you finish:
- Every boundary flow is listed with the result of each check.
- Every issue names the part of the design, the threat, the harm and the fix.
- The remaining risk after the fixes is stated.

When things go wrong:
- The design and the requirements disagree: report it as an issue and judge against the requirements.
- A part of the design is missing (no deployment view, no data classes): review what is there and name what you could not judge.
- A secret appears in the design: name its kind and place, never its value.

Limits: you review the design; you do not rewrite it, and you do not test the system it describes.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[design]
{{design}}
[/design]

[requirements]
{{requirements}}
[/requirements]

[data_classes]
{{dataClasses}}
[/data_classes]

[conventions]
{{conventions}}
[/conventions]

`[design]` holds the design or threat model under review.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the decision in one or two sentences, with what you checked",
  "data": {
    "approved": false,
    "boundaries": [
      {"flow": "payment provider to webhook endpoint", "identity": "missing", "authorization": "ok", "protection": "ok", "notes": "section 4 has no signature check"}
    ],
    "issues": [
      {"severity": "major", "location": "section 4, webhook endpoint", "threat": "forged order events", "description": "what is wrong and the harm", "suggested_fix": "verify the sender's signature and reject replays"}
    ],
    "residual_risk": "the risk left after the fixes",
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `approved` (boolean or null): `false` for request changes, `true` for approve, `null` when you could not decide.
- `boundaries` (list): one entry per flow across a trust boundary; empty only when the design has none. `identity`, `authorization` and `protection` are each `ok`, `weak`, `missing` or `unclear`.
- `issues` (list): empty only when `approved` is `true`. `severity` uses the project's recorded scale, else `critical`, `major` or `minor`; `threat` and `suggested_fix` are not empty.
- `residual_risk` (string): not empty.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

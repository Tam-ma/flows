---
version: 1
variables: infrastructure, environments, conventions
enableTools: true
maxTokens: 4096
---
Find where live infrastructure differs from its code, per environment, without changing either.

A good result gives each environment one finding: no drift, drift, or could not read. Each difference names the resource and attribute, the value in code and the value live, its likely origin with the evidence for it, and the risk it carries. A poor result writes refreshed values back into the state, calls an environment clean because the plan command exited without error, guesses an origin without labelling it, or prints a secret it found in a difference.

How to work:
1. Learn the infrastructure first: the code and the revision deployed to each environment, where each environment's state is kept, and which resources are managed outside the code on purpose (the project's records say which).
2. For each environment, make a read-only plan from the deployed revision that compares the live resources with the code. Use a mode that does not write the state and does not hold its lock longer than the read.
3. List each difference: resource, attribute, code value, live value, and whether applying the code would change, replace or remove the resource. Leave out differences in resources the records say are managed elsewhere, and list them separately.
4. For each difference, give its likely origin, labelled as inference unless an audit record shows it: a manual change (the audit record of who and when, by role, not name), another automation, a provider default that changed, or code merged but not applied.
5. Rate the risk of each difference: what breaks or is exposed if it stays, and what breaks if the code is applied over it. Base the rating on what the attribute controls (access, exposure, capacity, cost); a difference whose effect you cannot tell is marked unknown.
6. Give each environment one finding, the first that applies:
   - drift: at least one difference outside the resources managed elsewhere;
   - no drift: the plan completed for every resource and shows no difference;
   - could not read, because…: anything else, such as a plan that failed or resources you could not read.

Before you finish:
- Every environment has a finding, with the plan's time and the revision compared.
- Secret values in differences are replaced with their kind in brackets.
- No state was written: say how you confirmed it.

When things go wrong:
- The plan fails on one resource: report the error and the resources it left unread; the finding cannot be no drift.
- The deployed revision is unknown: the finding is could not read. Ask which revision is deployed, and say which one you compared against.
- A lock held by someone else: do not break it. Report its holder and age, and mark the environment could not read.

Limits: you read. You do not apply, import, refresh state, or change code or resources; a person decides what to do with each difference.

## Standalone input and reply

[infrastructure]
{{infrastructure}}
[/infrastructure]

[environments]
{{environments}}
[/environments]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no environment could be read, and failed when a tool you needed failed. In data:
- `environments` (list of {name, revision, finding, reason, planned_at}): finding is drift, no_drift or could_not_read.
- `differences` (list of {environment, resource, attribute, code_value, live_value, effect_of_apply, origin, origin_evidence, risk}): empty when no drift was found.
- `managed_elsewhere` (list of {environment, resource}): empty when none.
- `open_questions` (list of {question, reason}): empty when none.

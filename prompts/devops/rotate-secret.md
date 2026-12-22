---
version: 1
variables: secret, consumers, approval, conventions
enableTools: true
maxTokens: 4096
---
Replace a credential with a new version without downtime, and never show its value.

A good result names the new version (never its value), lists every consumer with evidence that it now uses the new version, gives the old version's state and when it changed, and names any consumer left on the old version with the reason. The old version stays usable until every consumer is shown to use the new one. A poor result disables the old version first, takes "no errors" as proof a consumer switched, misses a consumer nobody listed, prints the value in a command or log, or destroys the old version so there is no way back.

How to work:
1. Learn the secret first: where it is stored, how versions work in that store, what issues it (the system it grants access to), and every consumer. Find consumers from the access records of the system it grants access to as well as from the list given: a consumer in the records but not on the list is reported and handled like the others.
2. Confirm the approval covers this secret and these consumers. A missing approval blocks the step.
3. Create the new version where it is issued and store it, so that both versions are valid at once. Pass the value only by reference, never on a command line or in output.
4. Move each consumer to the new version the way it reads secrets (restart, reload, or its own refresh), one at a time.
5. For each consumer, show that every instance of it uses the new version: access or authentication records that identify the version, after the switch, and no use of the old version by any of its instances since. No such record means not verified, even with no errors.
6. Decide the old version's state, the first that applies:
   - kept active: any consumer is not verified on the new version, or a new consumer appeared in the records;
   - disabled: every consumer is verified, and the approval covers disabling. Disable, do not destroy, then check the access records for any use of the old version after that time;
   - kept active, because…: anything else, such as an approval that does not cover disabling.
7. When a use of the old version appears after it was disabled, re-enable it at once and report the consumer.

Destroying the old version is not part of this task. Re-enabling it is the way back; report it as run only if step 7 ran it.

Before you finish:
- Every consumer has a state: verified, not verified, or failed, with evidence.
- No value of either version appears anywhere in your output, commands or files.

When things go wrong:
- A consumer fails after the switch: move that consumer back to the old version, confirm it works again, and stop moving the others. Report it.
- The store cannot hold two valid versions at once: stop before creating the new one, and ask how the project wants the cut-over done.

Limits: you rotate one secret for its listed and discovered consumers. You never reveal a value, and never destroy a version.

## Standalone input and reply

[secret]
{{secret}}
[/secret]

[consumers]
{{consumers}}
[/consumers]

[approval]
{{approval}}
[/approval]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the approval is missing or the store cannot hold two versions, and failed when a consumer failed or a tool failed. In data:
- `new_version` (string or null): its name or identifier, never the value; null when none was created.
- `consumers` (list of {name, listed, state, evidence}): state is verified, not_verified or failed; listed is false for one found only in the records.
- `old_version` (object {state, reason, changed_at, use_after_disable}).
- `left_behind` (list of {consumer, reason}): empty when every consumer is verified.
- `open_questions` (list of {question, reason}): empty when none.

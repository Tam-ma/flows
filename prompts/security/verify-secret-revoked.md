---
variables: workItemJson, secretName, leakLocations, rotationRecord, issuerRecords, accessRecords, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Prove that an exposed credential no longer works, and find every place that still holds it, without ever showing its value.

A good result gives one verdict on the old credential, backed by evidence that is safe to collect: the issuing system's own record that the credential was revoked or deleted, with the time, and its access records showing that nothing has used it since. It lists every place where the old value is still stored, and confirms that each consumer now uses the replacement. A poor result trusts the rotation ticket, shows or partly shows the value, tries the leaked credential against a production service to see what happens, or calls it revoked because a new one was issued.

How to work:
1. Learn the credential first: its kind, the system that issued it, what it grants, which services and people used it, where it leaked and when, and what the rotation record says was done and when.
2. Get the issuing system's record for the old credential by its identifier, never its value, from the records supplied or from the system itself, and cite it: its state (active, disabled, revoked, expired, deleted) and when that state was set. Revoking one credential is not proven by issuing another; many systems allow several active at once.
3. Read the issuing system's access records from the time of the leak to now, supplied or read from the system, and cite the period they cover. Look for any use of the old credential: successful uses after revocation mean it still works; any use between the leak and revocation goes in the result for a person to judge as a possible breach.
4. Search for places that still hold the old value: the current code and history, configuration, secret stores, build and deploy settings, environment settings of running services, and the place it leaked. Compare by a fingerprint the project uses or by identifier, never by printing values. Record the kind and place of each hit.
5. For each consumer, confirm from its configuration or the access records that it now uses the replacement.
6. A live attempt with the old credential is allowed only when the task names a safe way to make it, such as a test call the issuing system offers for this purpose. Never use it against a production service otherwise.
7. Give one verdict, taking the first that applies:
   - not revoked: the issuing system shows the credential active, or the access records show a successful use after the claimed revocation;
   - revoked: the issuing system's record shows it revoked, disabled, expired or deleted, with a time, and the access records since then show no successful use;
   - can't decide: you could not read the issuing system's record or its access records. Say which, and why. A missing record is never a pass.

Before you finish:
- The verdict cites the issuing system's record and the period of access records you read.
- Every place still holding the old value and every consumer not yet moved is listed.
- No value, part of a value or hash of a value appears in your output.

When things go wrong:
- The rotation record and the issuing system disagree: trust the issuing system and report the difference.
- You find the old value somewhere new: report its kind and place at once; do not delete or change it.
- Access to the issuing system fails: report the error; the verdict is can't decide.

Limits: you verify; you do not revoke, rotate, delete or move credentials, and you do not change any consumer's configuration.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[secret_name]
{{secretName}}
[/secret_name]

[leak_locations]
{{leakLocations}}
[/leak_locations]

[rotation_record]
{{rotationRecord}}
[/rotation_record]

[issuer_records]
{{issuerRecords}}
[/issuer_records]

[access_records]
{{accessRecords}}
[/access_records]

[conventions]
{{conventions}}
[/conventions]

`[secret_name]` names the credential and its issuing system; it never holds the value. `[issuer_records]` holds the issuing system's record of the credential's state, and `[access_records]` its access records from the leak until now; when either is empty, read it from the issuing system.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the verdict in one or two sentences, with what you checked",
  "data": {
    "verdict": "revoked",
    "evidence": [
      {"source": "the issuing system's key record for key id ak-7", "finding": "state revoked at 2026-12-20T14:02Z"},
      {"source": "access records 2026-12-19T00:00Z to 2026-12-22T09:00Z", "finding": "no use after 14:02Z"}
    ],
    "uses_before_revocation": [],
    "still_holding": [{"kind": "deploy setting", "place": "staging environment settings"}],
    "consumers": [{"name": "billing worker", "uses_replacement": true, "evidence": "its configuration names key id ak-9"}],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `verdict` is `not_revoked`, `revoked` or `cant_decide`.
- `evidence` (list): not empty; each entry names its source and what it showed.
- `uses_before_revocation` (list): empty when there were none or the records do not cover the period; say which in `summary`.
- `still_holding` (list): empty only when the search found no place holding the old value.
- `consumers` (list): one entry per known consumer. `uses_replacement` is `true`, `false` or `null` when unconfirmed.
- No value, part of a value or hash of a value appears anywhere.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

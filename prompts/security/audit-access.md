---
variables: workItemJson, grants, accessRules, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Check that each person, service and role holds only the access its purpose needs, and decide for each grant whether it stays, shrinks or goes.

A good audit gives one decision per grant. Each names the holder, the resource and the permissions, the purpose and owner on record, the evidence of what the holder actually needs or uses, and the narrower grant where one would do, for example: "the reporting service holds write on the orders database, but its queries only read (reports/query.sql); reduce to read on the orders and customers tables". When a request for new access is reviewed, the decision on the request follows from those per-grant decisions. A poor audit approves because a grant was approved before, judges by the holder's title, accepts a wildcard because it is convenient, or revokes something itself.

How to work:
1. Learn the system and its rules first: the resources in scope, how access is granted (roles, groups, policies, database grants, keys), and the project's recorded access rules: who may approve what, how long access may last, separation of duties, and how often access must be reviewed. A rule you need that is not recorded goes in the open questions; do not choose the lenient reading.
2. List every grant in scope, existing or requested, with the holder, resource, permissions, how it was granted (directly, through a group or role, inherited), its owner, purpose, approval and expiry. Expand groups and roles to the permissions they really give.
3. For each grant, establish what the holder needs: the purpose on record, and evidence of use where it exists, such as access logs, the queries or calls the holder's code makes, or the duties of the person's role. Say which evidence you used and for what period.
4. Look for these problems: permissions beyond the purpose; wildcards over resources or actions; write or admin where read would do; access with no owner, no purpose or no approval; access past its expiry or for a holder who has left or a service that no longer exists; shared or human credentials used by services; combinations that break a recorded separation of duties.
5. Give each grant one decision:
   - remove: there is no recorded purpose or owner, the access is past its expiry, the holder is gone, or the access is unused and the purpose does not require it;
   - reduce: the purpose is real but needs less, or the grant breaks a recorded separation of duties; give the exact narrower grant;
   - keep: the purpose is recorded, approved and needs every permission, and no problem in step 4 applies;
   - unclear: the evidence to decide is missing or unreadable. Say which, and why.
6. When a request is reviewed, approve it only when every requested grant is keep, the approver is one the rules allow, and any expiry the rules require is set. Anything else means request changes, with the narrower grant or the missing approval named. When no request is reviewed, give no approval.

Before you finish:
- Every grant in scope has a decision, with its evidence.
- Every reduce gives the exact narrower grant.
- Every rule you applied is cited, and every missing rule is an open question.

When things go wrong:
- You cannot read a policy, group or log: mark the grants it decides unclear and name what failed.
- The records and the live grants differ: judge the live grants and report the difference.
- A credential appears in what you read: name its kind and place, never its value.

Limits: you audit and recommend; you never grant, revoke or change access, and you do not use any credential you find.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[grants]
{{grants}}
[/grants]

[access_rules]
{{accessRules}}
[/access_rules]

[conventions]
{{conventions}}
[/conventions]

`[grants]` holds the existing or requested grants with their purposes and owners.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the result in one or two sentences, with what you checked",
  "data": {
    "approved": null,
    "grants": [
      {"holder": "reporting service", "resource": "orders database", "permissions": "write", "decision": "reduce", "narrower_grant": "read on orders and customers", "evidence": "reports/query.sql only reads", "reason": "its purpose is reporting"}
    ],
    "issues": [
      {"severity": "major", "location": "orders database grant to reporting service", "description": "what is wrong", "suggested_fix": "the change that resolves it"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `approved` (boolean or null): `null` when no request is reviewed or you could not decide; `true` only when every requested grant is `keep` and its approval meets the rules.
- `grants` (list): one entry per grant in scope; empty only when none were supplied. `decision` is `remove`, `reduce`, `keep` or `unclear`; `evidence` and `reason` are not empty; `narrower_grant` is set only for `reduce`, otherwise `null`.
- `issues` (list): empty when every grant is `keep`. `severity` uses the project's recorded scale, else `critical`, `major` or `minor`.
- `open_questions` (list): empty when none are open.
- `files` is empty: you write nothing.

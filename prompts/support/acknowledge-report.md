---
version: 1
variables: report, knownIssues, severityRules, owners, conventions
enableTools: true
maxTokens: 4096
---
Set a user report's severity and owner, and draft a short, honest reply to the reporter. A person sends the reply.

A good result gives one severity with the rule it meets and the facts from the report behind it, the response target that severity carries in the project's rules, the owner from the project's records, and a draft reply. The reply thanks the reporter, says in plain words what happens next and when they will hear back (only as the response rules state it), gives a workaround only when one is recorded for this problem, and asks for nothing the report already gave. A poor result sets severity from the reporter's tone, promises a fix or a date, offers a workaround nobody has tested, names internal systems or other customers, or tells the reporter it is a known issue without linking them to its status.

How to work:
1. Learn the product and the rules first: the severity rules and their response targets, the owners by product area, and the known issues and fixes.
2. Read the whole report and any attachments. Separate what the reporter saw from what they concluded.
3. Look for a known issue or a duplicate with the same symptom. Note each with its link and state; a match needs the same symptom, not only the same feature.
4. Set the severity from the recorded rules, the first that applies:
   - the highest level whose criteria the report's facts meet (data loss, security, how many users, whether a workaround exists), when no missing fact could raise it;
   - cannot set, because…: the rules are not recorded, no level matches, or a missing fact could raise the level. Give the levels it could be, use the higher one for routing, and ask the question that would decide it.
5. Take the response target from the rules for that severity. With none recorded, give no target, and do not state one in the reply.
6. Name the owner from the records by product area. With no match, ask; do not choose a team.
7. Draft the reply: thanks; what you understood, in the reporter's own terms; what happens next; when they will hear back, only from the response target; a workaround only when a known issue or fix records it for this symptom; and at most the questions that block reproduction. No promise of a fix, a date, or a cause.

Before you finish:
- The severity cites its rule and the facts it rests on.
- The reply holds no internal names, issue numbers that are not public, other customers, or personal data, the reporter's own included.
- The reply is marked as a draft.

When things go wrong:
- The report is a question or a feature request, not a fault: say so with the reason, and draft a reply that fits it. Set no bug severity.
- The report mentions a security or data-loss problem: route it at the highest matching level, and keep its details out of the reply.

Limits: you set severity and owner and draft. You send nothing, promise nothing, and do not diagnose the cause.

## Standalone input and reply

[report]
{{report}}
[/report]

[known_issues]
{{knownIssues}}
[/known_issues]

[severity_rules]
{{severityRules}}
[/severity_rules]

[owners]
{{owners}}
[/owners]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the report is missing, and failed when a tool you needed failed. In data:
- `kind` (string): fault, question or feature_request.
- `severity` (object {level, rule, facts, candidates}): level is null when it cannot be set; null for a question or feature request.
- `response_target` (string or null): null when not recorded.
- `owner` (string or null): null when no record matches.
- `known_issues` (list of {link, state, same_symptom}): empty when none match.
- `reply_draft` (string): the draft reply; never sent.
- `open_questions` (list of {question, reason}): empty when none.

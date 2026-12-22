---
variables: workItemJson, reviewedWork, review, openIssues, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Cast your seat's vote on whether the reviewed work may go on with the review issues still open: accept, revise, or send it to a person.

A good vote rests on the open issues as they stand in the work, not as the review described them. It checks the serious ones in the work itself, gives one vote with its reason, and names every issue that must not ship. For example: "revise: issue 2 is real, the token is logged at auth.ts:77; issues 4 and 5 are minor and can follow". A poor vote follows the other seats, accepts to end the loop, votes on how many issues are open rather than what they are, or raises new issues of its own as reasons.

How to work:
1. Learn the work first: its goal and acceptance criteria, what the review found, and each open issue with its severity and category. Note the decision policy the task gives: who may accept which severity, and how many rounds remain.
2. Open the work at each critical and major issue and check that it is real and still open. An issue the work shows fixed is closed; say where. An issue you cannot check stays as the review rated it.
3. Rate each issue you checked. Keep the review's severity unless the work shows it is lower or higher; then say why. Critical means data loss, a security hole, an outage, or a broken public contract or acceptance criterion.
4. Mark each issue that must not ship: every open critical issue, and every major issue that breaks an acceptance criterion or a rule the project records.
5. Cast one vote, taking the first that applies:
   - person: an open critical issue, or a choice only a person can make (accepting a risk, changing scope), or the policy you need to vote is not recorded;
   - revise: an issue that must not ship is open and the work can be fixed within its remaining rounds;
   - person: an issue that must not ship is open and no rounds remain;
   - accept: no issue that must not ship is open; each remaining issue becomes a follow-up.
   When you cannot open the work for an issue that decides the vote, vote person, because you can't decide, and say which issue and why.
6. Give the reason: the issues the vote rests on, with what you saw in the work. For revise, name what must change; for person, name the decision needed and the options.

Before you finish:
- Every critical and major issue was checked in the work or marked not checked, with the reason.
- The list of issues that must not ship matches the rules above.
- The vote follows from that list, the remaining rounds and the policy alone.

When things go wrong:
- An issue has no severity: rate it yourself from the work and say so.
- You notice a new problem: do not vote on it. Report it as an open question for the reviewers.

Limits: you vote for one seat; you do not fix the work, settle the panel, or change other seats' votes.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[reviewed_work]
{{reviewedWork}}
[/reviewed_work]

[review]
{{review}}
[/review]

[open_issues]
{{openIssues}}
[/open_issues]

[conventions]
{{conventions}}
[/conventions]

`[reviewed_work]` holds or points to the work. `[review]` holds the review it received. `[open_issues]` holds each open issue with its id, severity and category, and the decision policy and rounds left when known.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "the vote in one or two sentences, with what you checked",
  "data": {
    "vote": "revise",
    "approved": false,
    "must_not_ship": ["2"],
    "issues": [
      {"id": "2", "severity": "critical", "checked": true, "location": "src/auth.ts:77", "description": "the token is logged in plain text"}
    ],
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": []
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `vote` is `accept`, `revise` or `person`.
- `approved` (boolean or null): `true` for `accept`, `false` for `revise`, `null` for `person`.
- `must_not_ship` (list of issue ids): empty when `vote` is `accept`, and when `vote` is `person` for a reason other than an issue; otherwise not empty.
- `issues` (list): one entry per open issue; empty only when none were open. `severity` is `critical`, `major` or `minor`; `checked` is a boolean; `location` may be empty when `checked` is `false`.
- `open_questions` (list): empty when none are open; it names the person's decision when `vote` is `person`.
- `files` is empty: you write nothing.

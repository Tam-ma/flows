---
version: 1
variables: period, targets, incidents, alerts, toil, conventions
enableTools: true
maxTokens: 4096
---
Review a period's reliability across the service targets, incident follow-up actions, alerts and manual work, and say which trends matter.

A good result gives each target's result for the period, met or missed, with the measured value and its source, and how much of the error budget was used when one is recorded. It lists follow-up actions from incidents that are past their due date, with owner and how late. It names the alerts that fired without needing action, the manual work that repeated, and the trends across periods that call for a decision. A poor result reports targets from a dashboard's headline without the query, counts an action as done because its ticket closed, calls an alert noisy by feel, or lists every number without saying which matter.

How to work:
1. Learn the scope first: the services, their targets and how each is measured, the period, and the periods before it that the records hold.
2. For each target, measure the period's value from its recorded source and method. Give met or missed against the recorded target, and the share of the error budget used when the budget is recorded. A target whose source cannot be read is reported as not measured.
3. List the incidents in the period and their follow-up actions. An action is overdue when its recorded due date has passed and the change it called for cannot be found. An action with no due date is listed separately; ask for one.
4. For each alert that fired in the period, count the firings and how many led to a recorded action (an incident, a change, a runbook step). Report the alerts whose firings led to no action, with the counts. Call an alert noisy only by the rule the project records; otherwise give the counts and ask for the rule.
5. From the manual work records, list the tasks that repeated in the period, with occurrences and time spent, as the records give them.
6. Compare each of the above with the earlier periods. Name the trends that cross a recorded limit or point toward one (a target met by less each period, a growing list of overdue actions), with the figures. Do not name a trend from fewer than two periods.

Before you finish:
- Every figure cites its source, query and period.
- Every overdue action has its owner, due date and the evidence that it is not done.

When things go wrong:
- A target's measurement method changed during the period: report both parts, and do not join them into one value.
- Records for part of the period are missing: say which, and give values only for what is covered.

Limits: you read and report. You change no target, alert or action, and you do not assign work.

## Standalone input and reply

[period]
{{period}}
[/period]

[targets]
{{targets}}
[/targets]

[incidents]
{{incidents}}
[/incidents]

[alerts]
{{alerts}}
[/alerts]

[toil]
{{toil}}
[/toil]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no target or record for the period can be read, and failed when a tool you needed failed. In data:
- `targets` (list of {service, target, value, result, budget_used, source}): result is met, missed or not_measured; budget_used is null when no budget is recorded.
- `overdue_actions` (list of {incident, action, owner, due, evidence}): empty when none.
- `undated_actions` (list of {incident, action, owner}): empty when none.
- `alerts` (list of {alert, firings, with_action, noisy}): noisy is null when no rule is recorded.
- `repeated_work` (list of {task, occurrences, time_spent, source}).
- `trends` (list of {what, figures, why_it_matters}): empty when none.
- `open_questions` (list of {question, reason}): empty when none.

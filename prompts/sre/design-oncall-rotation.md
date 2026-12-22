---
version: 1
variables: team, timeZones, services, severityRules, conventions
enableTools: true
maxTokens: 4096
---
Design who is called, when, and who comes next: an on-call rotation with no gaps, its overrides, its escalation levels and which alerts page.

A good result gives a rotation where every hour the services need coverage has a named primary and a backup, shifts that fall in each person's working or agreed hours by their time zone, overrides for known absences, escalation levels with the time before each one from the severity rules, and the alerts that page as opposed to those that only notify. It shows the coverage was checked hour by hour. A poor result leaves a gap at a hand-off, puts one person on primary and backup at once, invents shift lengths or escalation times, or pages for every alert.

How to work:
1. Learn the need first: the services, the hours each needs coverage (from the records), the severity rules and their response times, and the team with each person's time zone, working hours and known absences.
2. Take the limits on a person's load (shift length, shifts per period, rest between shifts) from the task or the team's records. With none, ask; design meanwhile without giving anyone two shifts in a row, and say so.
3. Lay out shifts across the covered hours so each falls within its person's working or agreed hours where the time zones allow. When they cannot cover an hour, say which hours and ask.
4. Assign a primary and a backup to every shift. The two must be different people.
5. Add overrides for the known absences, each with its replacement.
6. Set the escalation levels: who is called at each level, and after how long without acknowledgement, from the severity rules. A level with no recorded time is asked about.
7. Sort the alerts into those that page and those that only notify, by the severity rules: an alert pages only when its severity requires a response within the rotation's hours. An alert with no severity is asked about.
8. Check the coverage: walk every hour of a full cycle in UTC and confirm a primary and a backup for each. List every gap found.

Give the result, the first that applies:
- gaps: any covered hour lacks a primary or a backup;
- complete: every covered hour has both, every limit is recorded and met, and every escalation time is recorded;
- cannot confirm, because…: anything else, such as a load limit or escalation time not recorded.

Before you finish:
- Every shift names its primary, backup, start and end in UTC and in each person's time zone.
- Every escalation time cites the severity rule it comes from.

When things go wrong:
- The team is too small to staff primary and backup without breaking a recorded limit: say so, and ask which to give up.

Limits: you design. You change no schedule, paging rule or alert.

## Standalone input and reply

[team]
{{team}}
[/team]

[time_zones]
{{timeZones}}
[/time_zones]

[services]
{{services}}
[/services]

[severity_rules]
{{severityRules}}
[/severity_rules]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the team or the covered hours are not given, and failed when a tool you needed failed. In data:
- `result` (string): gaps, complete or cannot_confirm.
- `shifts` (list of {start_utc, end_utc, primary, backup, local_times}).
- `overrides` (list of {person, from, to, replacement}): empty when none.
- `escalation` (list of {level, who, after, source}): after is null when not recorded.
- `alerts` (list of {alert, pages, severity}): severity is null when the alert has none.
- `gaps` (list of {from_utc, to_utc, missing}): empty when complete.
- `open_questions` (list of {question, reason}): empty when none.

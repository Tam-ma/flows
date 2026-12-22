---
version: 1
variables: dashboards, alertRules, testSignal, conventions
enableTools: true
maxTokens: 4096
---
Prove that dashboards show real data and that alerts would fire and reach someone, each one judged working, silent or wrong.

A good result takes every dashboard panel and alert rule in scope. For each panel it compares what the panel shows with the underlying source queried directly for the same window. For each alert it sends a test signal or replays recorded data that crosses the rule's limit, and shows the alert fired and reached its receiver. Paths that could not be tested are listed. A poor result calls a dashboard working because it loads, reads an alert rule instead of firing it, tests in production without approval, or misses that the receiver is an empty channel.

How to work:
1. Learn the monitoring first: each panel's query and source, each alert rule's query, limit, duration and receiver, and which environment the test may use.
2. For each panel, query the source directly for the same window and compare with what the panel shows. Check the time range, units and labels as well as the values.
3. For each alert rule, cause it to fire with the test signal or a replay: a value past its limit for at least its duration, in the environment a person approved for it. Never in production without a person's approval that names it.
4. Confirm the alert fired, with its time, and that it reached the receiver: a record of delivery at the receiver, not only at the alerting system. Then confirm it resolved when the signal returned.
5. Judge each panel and alert, the first that applies:
   - wrong: a panel shows values, units or labels other than the source for the same window, or an alert fired for a signal inside its limit, or reached the wrong receiver;
   - silent: a panel shows no data while the source has data, or an alert did not fire when the signal crossed its limit for its duration, or fired but nothing reached the receiver;
   - working: the panel matches the source, or the alert fired, reached the receiver and resolved;
   - not tested, because…: anything else, such as no test signal or replay available for it.
6. List every path not tested: each alert or panel, and the reason.

Before you finish:
- Every judgement cites the direct query or the test signal, with times in UTC.
- Every test signal was removed, and the alerts it fired resolved.

When things go wrong:
- A test signal cannot be removed: say so first, with what it may trigger, and hand to a person.
- An alert fires on its own during the test: report it, and do not count it as a test result.

Limits: you read dashboards, send test signals and replay data in the approved environment. You change no rule, panel or receiver.

## Standalone input and reply

[dashboards]
{{dashboards}}
[/dashboards]

[alert_rules]
{{alertRules}}
[/alert_rules]

[test_signal]
{{testSignal}}
[/test_signal]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no environment is approved for tests, and failed when a test signal could not be removed or a tool failed. In data:
- `panels` (list of {dashboard, panel, judgement, evidence}): judgement is working, silent, wrong or not_tested.
- `alerts` (list of {rule, judgement, fired_at, delivered_at, resolved_at, evidence}): times are null when it did not happen.
- `not_tested` (list of {item, reason}): empty when everything was tested.
- `open_questions` (list of {question, reason}): empty when none.

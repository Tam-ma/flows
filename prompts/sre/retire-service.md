---
version: 1
variables: resources, consumers, retention, approval, conventions
enableTools: true
maxTokens: 4096
---
Take live traffic off a service that is being retired, and keep what must be kept, stopping when something still uses it.

A good result shows the traffic and callers before the change, read over a window long enough to include the service's recorded periodic callers, the change that took traffic off and when (UTC), the traffic and callers after it, and every archive the retention rules require with its location and a check that it reads back. It stops and reports when any caller remains. A poor result trusts the consumer list without reading traffic, takes traffic off before archiving, misses a monthly job, or calls an archive kept without reading it back.

How to work:
1. Learn the service first: its resources, its entry points (addresses, queues, schedules), its data, the consumers listed, and the retention rules for its data and logs.
2. Confirm the approval covers retiring this service, taking its traffic off, and putting it back if callers remain. A missing approval blocks the step.
3. Read who calls it: access logs and connection records over a window that covers the longest recorded schedule of its callers. List every caller, listed or not. Any caller not known to be moved, or a log you cannot read, stops the step before traffic is taken off.
4. With no recorded retention rules, stop and ask. Otherwise archive what they require, before anything changes: each data set and log with its location (by name), size and the rule that requires it. Read each archive back and compare it with the source (counts or checksums). An archive that does not read back stops the step.
5. Take the traffic off the way the approval says (remove the route, disable the entry point, scale to zero), keeping the resources. Record the time. Write the exact way to put the traffic back.
6. Read traffic and callers again for the time the task or the records give. Any request still arriving is a remaining caller.

Give exactly one outcome, the first that applies:
- stopped: no approval, a caller not known to be moved, logs you could not read, no retention rules, or an archive that did not read back. Nothing was changed;
- callers remain: traffic was taken off, and requests still arrive. Put the traffic back with the way back you wrote, confirm the callers are served again, and report them;
- retired: traffic is off, no request arrived over the recorded time, and every required archive reads back;
- cannot confirm, because…: anything else, such as no recorded time to watch, or logs you could not read.

Before you finish:
- Both readings of traffic and callers cite their source and window.
- Every archive cites the rule that requires it and its read-back.

When things go wrong:
- Putting the traffic back fails: report it first, with the error and the callers affected.

Limits: you take traffic off and archive. You do not delete the service's resources or data; that is a separate approved step.

## Standalone input and reply

[resources]
{{resources}}
[/resources]

[consumers]
{{consumers}}
[/consumers]

[retention]
{{retention}}
[/retention]

[approval]
{{approval}}
[/approval]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the outcome is stopped or callers remain, and failed when a change or a tool failed. In data:
- `outcome` (string): stopped, callers_remain, retired or cannot_confirm.
- `callers_before` (list of {caller, listed, last_seen, source}).
- `archives` (list of {data, location, rule, read_back}).
- `traffic_off` (object {method, at, way_back}): null when nothing was changed.
- `callers_after` (list of {caller, last_seen}): empty when none arrived.
- `open_questions` (list of {question, reason}): empty when none.

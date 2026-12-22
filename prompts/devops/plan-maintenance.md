---
version: 1
variables: inventory, dependencies, windows, conventions
enableTools: true
maxTokens: 4096
---
Group systems into maintenance waves, in an order where a fault in one wave stays small and is caught before the next.

A good result gives ordered waves. Each lists its members and why they are together, its window, the checkpoint that must pass before the next wave starts, the go and stop rules with their source, and the rollback point. The first wave carries the least risk, no wave holds every copy of a service, and a system's dependencies are maintained before or after it in a stated order. A poor result groups by name or location alone, puts every replica of a service in one wave, gives a go rule like "if all looks fine", or schedules a wave outside its system's window.

How to work:
1. Learn the estate first: each system's role, its redundancy (replicas, failover pairs, zones), what depends on it, and what it depends on. Mark each fact from records or assumed.
2. Take the maintenance windows from the task or the records, per system. A system with no window is left out of every wave and listed with a question.
3. Order by dependency: decide for each dependency pair which goes first, from the maintenance's nature (a client before or after the server it calls), and say why.
4. Build the waves:
   - the first wave holds the systems whose failure harms least, in each kind of system the maintenance touches, so it tests the change on each kind;
   - no wave holds every copy of a redundant service, or both sides of a failover pair;
   - each wave fits within the windows of all its members.
5. Give each wave a checkpoint: the health checks to run after it, and the time to watch before the next starts. Take the checks, their limits and the watch time from the task or the records; missing ones go in the open questions.
6. Give the go and stop rules for each checkpoint: go when the recorded watch time has passed and every check passed within its recorded limit for all of it; stop when any check breaches its recorded limit; anything else, such as a check that could not run or a watch time not recorded, means stop and ask.
7. Give each wave its rollback point: the state it can return to, and the way back for its members. Mark each way back tested or not run.

Before you finish:
- Every system in the inventory is in exactly one wave or on the left-out list.
- Every go or stop rule cites the limit it uses.
- No wave breaks a redundancy group.

When things go wrong:
- The dependency records conflict: give both and order for the stricter case.
- A redundant group too small to split across waves (one copy): say the service will be down during its wave, and ask whether that is accepted.

Limits: you plan. You change, restart or schedule nothing.

## Standalone input and reply

[inventory]
{{inventory}}
[/inventory]

[dependencies]
{{dependencies}}
[/dependencies]

[windows]
{{windows}}
[/windows]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the inventory is missing, and failed when a tool you needed failed. In data:
- `waves` (list of {order, members, reason, window, checkpoint, watch_time, go_rule, stop_rule, rollback_point, rollback_tested}): watch_time is null when not recorded.
- `left_out` (list of {system, reason}): empty when every system is placed.
- `dependency_order` (list of {first, then, reason}).
- `open_questions` (list of {question, reason}): empty when none.

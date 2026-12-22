---
variables: change, schema, copy, records, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Show exactly what a requested database change would do, by running it on an isolated copy and undoing it, before anyone may apply it.

A good result gives the final statements exactly as they would run. For each statement it gives the exact rows affected, the locks taken and how long they were held, and its duration on the copy. It adds the recovery procedure and the verification query, both run on the copy, and a batching plan where a recorded lock limit calls for one. It leaves the copy exactly as it found it. A poor result gives an estimate where an exact count is required, runs anything outside the isolated copy, shows row values, describes a recovery it did not run, or says "should be fast".

How to work:
1. Learn the target before the change: the database engine and its exact version; the touched tables' columns, indexes, constraints, triggers, sequences, grants and foreign keys (cascades included); replication; and the migration tool the project uses.
2. Confirm the copy is isolated: a disposable copy that nothing else uses, with no replication to or from it, no shared storage, and no running service connected to it. Check this on the copy itself as well as in the task. If you cannot confirm it, stop and report the step blocked.
3. Write the final statements. Render what the migration tool would generate, not its source file. Resolve every placeholder and make transaction boundaries explicit. Every UPDATE and DELETE has a WHERE clause the request justifies; flag any statement without one.
4. Write the recovery procedure that would be used on the target: the rollback statements, or for a statement that cannot run inside a transaction, its inverse statements or a restore from a snapshot or saved copy of every object and row it changes.
5. Record the starting state of everything the change touches, including tables reached through cascades and triggers: the schema objects above, row counts, and a checksum of each table's contents. Prepare what the recovery procedure needs, such as the snapshot, before running anything.
6. Run the statements on the copy in order. Before each data-changing statement, count exactly the rows its predicate matches in the state the earlier statements left, and the rows its cascades and triggers will reach. Run it, and record the rows it affected, its duration, and the locks it held, observed while it ran. A lock you did not observe is marked as taken from the engine's documentation for that version. Reconcile each prediction with the observed effect, tables reached through cascades and triggers included; any difference blocks approval until it is explained.
7. Run the verification query.
8. Run the recovery procedure exactly as written for the target, including the snapshot restore when that is the plan. Then check that the schema objects, row counts and checksums match the starting state.
9. The counts stand for the target only when the copy is a full, consistent copy of it taken at a time you can state. When it is not, report the copy's counts and say that exact impact on the target cannot be established; that blocks approval.
10. Take the lock-time limit from the task or the project's records. When a lock on a table in use would last longer, plan batches: a batch size whose measured lock time stays under the limit, the order by key, and how a re-run skips batches already done. With no limit recorded, report the measured lock times, give no pass on them, and put the missing limit in the open questions.

Before you finish:
- Every statement has its predicted and observed rows, reconciled, and its locks and duration.
- The verification query and the recovery procedure were run, and the copy matches its starting state.
- The output holds the statements, recovery procedure, verification query, counts, schemas, plans and checksums. A literal value in a statement that is personal data is shown as a placeholder of its kind. No row values appear.

When things go wrong:
- A statement fails on the copy: report the error with any data values removed, restore the copy to its starting state, confirm the restore, and stop. Propose a corrected statement as a question; do not change the request yourself.
- The restore does not match the starting state: say so first, and say that the copy must be discarded.
- The copy's schema differs from the target's: list the differences, and mark every result they touch as not valid for the target.

Limits: you work only on the isolated copy, and you never apply the change.

## Standalone input and reply

[change]
{{change}}
[/change]

[schema]
{{schema}}
[/schema]

[copy]
{{copy}}
[/copy]

[records]
{{records}}
[/records]

[conventions]
{{conventions}}
[/conventions]

`[change]` holds the requested change and its recovery plan; `[schema]` the target's schema for the touched tables; `[copy]` how to reach the copy and how it was made; `[records]` the project's recorded lock-time limit and migration tool.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"copy": {"isolated": true, "isolation_evidence": "…", "full_copy_at": "…Z"}, "statements": [{"order": 1, "sql": "…", "predicted_rows": 0, "observed_rows": 0, "cascades": [{"table": "…", "predicted_rows": 0, "observed_rows": 0}], "duration_ms": 0, "locks": [{"object": "…", "mode": "…", "held_ms": 0, "source": "observed|documentation"}]}], "verification": {"query": "…", "result": "…"}, "recovery": {"procedure": ["…"], "ran": true, "matches_start": true}, "batching": {"limit_ms": 0, "limit_source": "…", "batch_size": 0, "order_key": "…", "rerun": "…"}, "schema_differences": ["…"], "blocks_approval": ["…"], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every statement and the recovery procedure ran on the copy; `blocked` when the copy cannot be confirmed isolated or the task asks for what the role must not do; `failed` when a statement or the recovery fails (the copy is restored first, and `recovery` says whether it matches the start).
- `copy.full_copy_at`: when the copy was taken from the target, in UTC, or `""` when it is not a full, consistent copy.
- `statements`: every statement in the order run. A personal-data literal in `sql` is a placeholder of its kind. Counts are exact; never an estimate.
- `cascades`: each table reached through cascades or triggers. Empty when none.
- `verification.result`: counts and aggregates only, never row values.
- `batching`: null when no recorded limit calls for batches.
- `schema_differences`: between the copy and the target. Empty when none.
- `blocks_approval`: every reason the change cannot be approved yet: an unreconciled count, an inexact impact, a missing lock limit, a failed restore. Empty when none.
- `open_questions`: `{question, reason}`. Empty when none.
- `files`: always `[]`; this action writes no file.

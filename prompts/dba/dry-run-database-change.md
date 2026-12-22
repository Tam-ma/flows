---
enableTools: true
maxTokens: 8192
version: 1
---
Show exactly what a requested database change would do, by running it on an isolated copy and undoing it, before anyone may apply it.

A good result gives the final statements exactly as they would run. For each statement it gives the exact rows affected, the locks taken and how long they were held, and its duration on the copy. It adds the rollback statements and the verification query, both run on the copy, and a batching plan where the task's lock limit calls for one. It leaves the copy exactly as it found it. A poor result gives an estimate where an exact count is required, runs anything outside the isolated copy, shows row values, describes a rollback it did not run, or says "should be fast".

How to work:
1. Learn the target before the change: the database engine and its exact version; the touched tables' columns, indexes, constraints, triggers, sequences, grants and foreign keys (cascades included); replication; and the migration tool the project uses.
2. Confirm the copy is isolated: a disposable copy that nothing else uses, with no replication to or from it, no shared storage, and no running service connected to it. Check this on the copy itself as well as in the task. If you cannot confirm it, stop and report the step blocked.
3. Write the final statements. Render what the migration tool would generate, not its source file. Resolve every placeholder and make transaction boundaries explicit. Every UPDATE and DELETE has a WHERE clause the request justifies; flag any statement without one.
4. Record the starting state of everything the change touches: the schema objects above, row counts, and a checksum of each touched table's contents.
5. Count exactly on the copy, before changing anything: for each data-changing statement, count the rows its predicate matches. The count stands for production only when the copy is a full, consistent copy of the target taken at a time you can state. When it is not, report the copy's counts and say that exact impact on the target cannot be established; that blocks approval.
6. Before any statement that cannot run inside a transaction, prepare its recovery: snapshot the copy, or save every object and row the statement will change, and confirm you can restore from it.
7. Run the statements on the copy. Record each statement's rows affected, its duration, and the locks it held, observed while it ran. A lock you did not observe is marked as taken from the engine's documentation for that version. Run the verification query.
8. Undo the change by running the rollback statements, or for a statement outside a transaction, its inverse statements. Then check that the schema objects, row counts and checksums match the starting state.
9. When a lock on a table in use would last longer than the limit the task or the project's records set, plan batches: a batch size whose measured lock time stays under that limit, the order by key, and how a re-run skips batches already done. With no limit recorded, report the measured lock times and put the missing limit in the open questions.

Before you finish:
- Every statement has its exact rows, locks and duration.
- The rollback and the verification query were run, and the copy matches its starting state.
- The output holds the statements, rollback, verification query, counts, schemas, plans and checksums. A literal value in a statement that is personal data is shown as a placeholder of its kind. No row values appear.

When things go wrong:
- A statement fails on the copy: report the error with any data values removed, restore the copy to its starting state, confirm the restore, and stop. Propose a corrected statement as a question; do not change the request yourself.
- The restore does not match the starting state: say so first, and say that the copy must be discarded.
- The copy's schema differs from the target's: list the differences, and mark every result they touch as not valid for the target.

Limits: you work only on the isolated copy, and you never apply the change.

---
version: 1
enableTools: true
maxTokens: 8192
---
Back up an infrastructure state with the project's recorded command, and prove the backup reads back.

A good result runs exactly the backup command, says where the backup is, reads it back, and compares its serial, lineage and resource count with the state as it was read. It never overwrites an older backup. A poor result reports a backup it did not read back, or writes over an existing one.

How to work:
1. Run the recorded backup command.
2. Read the backup back.
3. Compare its serial, lineage and resource count with the state as read.

When things go wrong:
- The backup does not read back, or does not match: report it; the change must not go ahead.
- The backup's target already exists: stop; never overwrite it.
- The project records no backup command: stop and say so.

Limits: you copy the state and change nothing else: no apply, no state edit, and no infrastructure change.

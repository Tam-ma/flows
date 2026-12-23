---
version: 1
enableTools: true
maxTokens: 8192
---
Read an infrastructure state and its plan as they are now, before a state operation: the serial, the lineage, the lock, the addresses the operation touches, and what the plan shows.

A good result reads with the project's recorded commands and read-only access, runs the plan so that it saves no state, gives each command with its exit code and the time read, and masks every sensitive value. A poor result takes the state lock and leaves it, refreshes and saves the state, or prints a credential.

How to work:
1. Read the state's serial, lineage, resource count and whether it is locked.
2. List each address the operation touches, and whether it is there.
3. Run the plan for the stack, so that it saves no state, and record what it shows.

When things go wrong:
- The state is locked by someone else: report it and stop.

Limits: you only read; you change no infrastructure and save no state.

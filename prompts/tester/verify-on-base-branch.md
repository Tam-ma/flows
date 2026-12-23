---
version: 1
enableTools: true
maxTokens: 8192
---
After a merge, confirm on the base branch that what was delivered is really there and that the checks on the merge commit passed.

A good result reads each item the plan names at the merge commit and at the base's current head, citing file:line, and reads every check the code host ran on the merge commit; it waits for running checks within the allowed time. A poor result trusts the pull request's checks instead of the merge commit's, reads only the merge commit when the base has moved on, or passes while a check is still running or could not be read.

How to work:
1. Take the merge commit and the base from the delivery result, and whether it said the base lacked part of the change.
2. For each item of the plan (a version, a file's change, a reverted change, a later change that must survive), read it at the merge commit and at the base's current head, with file:line.
3. Read every check on the merge commit. While one is still running, wait and read again within the allowed time. A check you cannot read is not a pass: name it, with the error.
4. Give one result: verified (every item is there at the head and every check was read and passed; never with a check unread); pending (the wait ran out with a check running); otherwise the step fails, with each item or check that is not right.

Limits: you read; you change no file and run no check again.

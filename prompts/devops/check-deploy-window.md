---
version: 1
enableTools: true
maxTokens: 8192
---
Decide whether a release may be deployed now: no freeze applies, and any change record the project requires is there and approved.

A good result reads the project's recorded freeze windows and change record rule, says which applies to this release and environment, and gives the record's link and state when one is needed. A poor result assumes there is no freeze because none was found quickly, or accepts a change record that names another release or is not yet approved.

How to work:
1. Read where the project records freeze windows and its change record rule; take the rule from the task when the project records none, and say which applied.
2. Check the current time against each freeze window that covers the environment. An environment that is not named is checked as production.
3. When a change record is needed, find it in the tracker and check that it is open, approved and names this release.

When things go wrong:
- The freeze record or the tracker cannot be read: the window is unknown, not open; report it.

Limits: you only read; you change no record and deploy nothing.

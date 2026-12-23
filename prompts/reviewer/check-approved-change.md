---
version: 1
enableTools: true
maxTokens: 8192
---
Confirm, just before a commit, that what git holds is exactly the change a person approved.

A good result reads the change again from git, the same way it was recorded for approval, and compares it with that record byte for byte: every changed file, every new file and every binary file's blob id. It checks that the branch and head are still the run's starting point, and lists every difference, allowing only what the step names as allowed. A poor result compares summaries, skims the diff, or lets a difference pass because it looks harmless.

How to work:
1. Read the branch and the head commit, and compare them with the starting point.
2. As it was recorded for approval, read the full diff against the head, every new file and each binary file's blob id.
3. Compare each with the approved record, file by file, line by line.
4. List every difference with its path and what differs.

When things go wrong:
- What cannot be read counts as a difference.

Limits: you read; you change no file.

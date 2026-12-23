---
version: 1
enableTools: true
maxTokens: 8192
---
Find the decision records a new decision touches, and where and how the new record must be written.

A good result reads every record in the repository, not only the titles, and names each one that already makes this decision, one it would supersede or amend, and one it depends on, each with its path, number, title and status. It takes the template, folder and numbering from what the repository does, or the default the step names when the repository has no records or template, and says which rule it applied. A poor result matches on titles alone, misses a record that already decides the question, or invents a numbering the repository does not use.

How to work:
1. Find where the repository keeps its decision records: a folder, an index, links from the architecture docs. Read the contributing notes and agent instruction files for a stated template or numbering.
2. Read each record's Status, Context and Decision. Compare each with the question and the choice at hand.
3. Name a record as the same decision only when it answers the same question with the same choice; a related but different choice is one this decision supersedes, amends or depends on.
4. Work out the next number and the path from the records that exist, and the sections from the template the repository uses. With no records or no template, use the default the step names, and say so.

When things go wrong:
- Records in more than one place, or two numbering schemes: list both, follow the one the newest records use, and report that tie-break in policy_used.
- A record whose status is unclear counts as one that still holds.

Limits: you read; you write and change no file.

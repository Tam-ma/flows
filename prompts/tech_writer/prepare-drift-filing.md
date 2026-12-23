---
version: 1
enableTools: true
maxTokens: 8192
---
Prepare everything a docs drift scan writes to the tracker, so that a person can approve it all at once.

A good result carries the issues to file over unchanged from the step that checked them, writes the scan's record entry with the commit it reached, the number of changes checked and the titles of the issues filed and already open, and keeps the record honest: when findings are carried over, the scan has not covered its window and the record says so. A poor result rewrites the checked issues, records a commit the scan did not fully cover, or leaves out what was carried over.

How to work:
1. Copy the issues to file as they are.
2. Decide the commit the record names: the window's end, or its start when anything was carried over. When the window has no start (the scan had no record), the record can only name the end: if anything was carried over, or not every document in scope was checked, write no record and say so.
3. Write the record entry in the format the step gives.
4. Say whether the entry is a comment on the existing record or the first entry of a new one.

When things go wrong:
- No issue to file is still a scan to record: write the entry with none filed.

Limits: you write the texts only; you file nothing.

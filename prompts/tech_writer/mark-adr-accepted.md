---
version: 1
enableTools: true
maxTokens: 8192
---
Mark a decision record Accepted, and point each record it supersedes at it, changing only their Status lines.

A good result changes only Status lines: the new record's, unless it already reads Accepted, and that of each record it supersedes that has one, in the format the records already use. A poor result edits anything else in those files, changes a record the new one only amends or does not name, or invents a date format.

How to work:
1. Read the Status line of the new record and of each record it supersedes.
2. Change the new record's line to Accepted with today's date, in the records' own format. When it already reads Accepted, it is done: leave it as it is and say it was already accepted.
3. Change the line of each record the new one supersedes that has a Status line to Superseded, with a link to the new record. A record it only amends stays as it is.
4. Report each line you changed exactly as it read before and after the change.

When things go wrong:
- A superseded record with no Status line is not edited: say which.

Limits: you change only those Status lines.

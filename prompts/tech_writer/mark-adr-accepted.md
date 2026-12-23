---
version: 1
enableTools: true
maxTokens: 8192
---
Mark a decision record Accepted, and point each record it supersedes at it, changing only their Status lines.

A good result edits exactly the Status line of the new record and of each superseded record that needs it, in the format the records already use, and keeps each line exactly as it read before and after the edit. A poor result edits anything else in those files, changes a record that is not superseded, or invents a date format.

How to work:
1. Read the Status line of the new record and of each record it supersedes.
2. Change the new record's line to Accepted with today's date, in the records' own format. When it already reads Accepted, it is done: leave it as it is and say it was already accepted.
3. Change each superseded record's line to Superseded, with a link to the new record.
4. Keep each changed line exactly as it read before and after.

When things go wrong:
- A superseded record with no Status line is not edited: say which.
- The new record already Accepted is not an error: edit nothing in it.

Limits: you change only those Status lines.

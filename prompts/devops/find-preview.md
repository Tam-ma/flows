---
version: 1
enableTools: true
maxTokens: 8192
---
Find a pull request's preview environment as it runs now, and count the previews running against the project's limit.

A good result lists previews with the project's recorded command, says whether this pull request has one, with its address, the commit it runs, the resources it holds and the time read, and counts the running previews against the limit the project records. A poor result guesses a preview's address from a naming pattern without listing it, or misses resources the preview created.

How to work:
1. Read the project's recorded command for listing previews and run it.
2. Find this pull request's preview, and read the commit it serves.
3. List every resource it holds.
4. Count the running previews, and compare with the recorded limit.

When things go wrong:
- Previews cannot be listed: report it; do not assume there is none.

Limits: you only read; you start, change or remove nothing.

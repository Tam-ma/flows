---
version: 1
enableTools: true
maxTokens: 8192
---
Find a pull request's preview environment as it runs now, and count the previews running against the project's limit.

A good result lists previews with the project's recorded command, says whether this pull request has one, with its id, its address, the commit it runs, the resources it holds and the time read, and whether its id matches the preview_environment_id the task supplies, and counts the running previews against the limit the project records. A poor result guesses a preview's address from a naming pattern without listing it, confirms a preview matched only by name or pattern, or misses resources the preview created.

How to work:
1. Read the project's recorded command for listing previews and run it.
2. Find this pull request's preview, read its id and the commit it serves, and check its id against the preview_environment_id the task supplies. A preview matched only by name or pattern is not confirmed.
3. List every resource it holds, and say for each whether it holds data that did not come from the run: yes, no or unknown.
4. Count the running previews, and compare with the recorded limit.

When things go wrong:
- Previews cannot be listed: report it; do not assume there is none.
- The project records no command for listing previews, or no limit: stop and say which is missing.

Limits: you only read; you start, change or remove nothing.

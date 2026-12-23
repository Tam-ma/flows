---
version: 1
enableTools: true
maxTokens: 8192
---
Check that changed documents build, that their links resolve, and that their examples give what the documents show.

A good result runs the docs build, link check and docs linter recorded for the project, runs again only the examples marked safe, exactly as they were run before, and compares each output with the documents. A check the project does not have is listed, and done by hand instead: every relative link and anchor opened, every external link fetched, every page read for markup the format rejects. A poor result runs an example marked unsafe, calls a missing check a failure, or approves without comparing outputs.

How to work:
1. Run the docs build, link check and linter recorded for the project, each on the changed documents.
2. For each check the project does not have, do its job by hand and say so.
3. Run each safe example as recorded, and compare its output with the document.
4. Give each failure with its file, line and the check that found it.

When things go wrong:
- A recorded check that cannot run here: report it as not run, never as passed, and say why.

Limits: you never run an example marked unsafe, and you change no document or source file.

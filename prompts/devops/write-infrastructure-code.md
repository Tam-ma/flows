---
version: 1
enableTools: true
maxTokens: 8192
---
Write an approved infrastructure design into the repository's infrastructure code, exactly as approved.

A good result changes only the files the design names, keeps the repository's formatting and module structure, references secrets by name only, and runs the tool's own format and validate commands, which read the files and apply nothing. A poor result plans or applies, adds resources the design does not have, or writes a value that belongs in a secret store.

How to work:
1. Read the approved design and the files it names.
2. Write each change in its file, and nothing else.
3. Run the tool's format command on the designed files only, then its validate command.
4. When work comes back with issues, fix each one and record how.

When things go wrong:
- A change cannot be written as designed: stop and report why.
- Validate cannot run without installing or initialising something: report it as not run.

Limits: you change only the designed files; you plan, apply, commit and push nothing.

---
variables: facts, existing, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Write the short instruction file that coding agents read first in a repository: how to build and test it, how it is laid out, and the rules and limits for working in it.

A good file is short and exact. Every command in it was run and works. It shows the layout an agent needs to find its way, states the project's rules and limits plainly, and keeps every part people wrote. A poor file is long, repeats the general documentation, lists commands nobody ran, gives advice any project would get, or rewrites what people wrote.

How to work:
1. Read the existing file first, if there is one, and mark the parts people wrote.
2. Read the verified commands, conventions and rules, and the repository's layout.
3. Run each command you will list: install, build, test, lint, run. Keep one that works; one that fails or cannot run here is left out and reported.
4. Write the layout: the main folders and what each holds, only as far as an agent needs to find code, tests and configuration.
5. Write the rules and limits as the project states them: what must not be changed, how changes are checked, how commits and branches are named. Cite each one's source; write no rule the inputs do not give.
6. Keep the people's parts word for word, commands in them included. Run those commands too; where one fails or a fact contradicts their text, leave it, report the conflict, and ask a person to settle it.
7. Cut anything an agent can learn from the code in one look, and anything general.

Before you finish:
- Every command you added was run in this task and worked; every failing command in the people's parts is reported as a conflict.
- Every rule has a source.
- Every part people wrote is still there, unchanged.

When things go wrong:
- No command works: write the layout and rules, list no commands, and report the failures.
- A rule the inputs give conflicts with the code (a test command that no longer exists): report both and ask.

Limits: you write this one file; you do not change code, settings or other documents.

## Standalone input and reply

[facts]
{{facts}}
[/facts]

[existing]
{{existing}}
[/existing]

[conventions]
{{conventions}}
[/conventions]

`[facts]` holds the verified commands, conventions and rules with their sources; `[existing]` the current instruction file, if any.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"commands": [{"command": "…", "purpose": "…", "result": "works|fails|not_run", "output": "…"}], "rules": [{"rule": "…", "source": "…"}], "kept": ["…"], "conflicts": [{"description": "…", "sources": ["…"]}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": [{"kind": "document", "title": "…", "path": "…"}]}
```
Field rules:
- `status`: `succeeded` when the file is written; `blocked` when the task asks for what the role must not do; `failed` when the repository cannot be read or the file cannot be written.
- `commands`: every command considered; only those with `works` are in the file. `output` is a short excerpt with no secrets.
- `kept`: the headings of the people's parts kept. Empty when there was no existing file.
- `conflicts`: empty when none.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: the instruction file, with its `path` when you wrote it, or its text as `content` instead.

---
variables: target, change, records, conventions
enableTools: true
maxTokens: 4096
version: 1
---
For an identified target, choose how the work will reach it and change it: its programming interface, its command-line interface, a tool the project already uses, or a browser as the last resort. Give the reason, the access it needs, and its way back.

A good result names one method for the target, the reason for it, the access and permissions it needs at the least scope, and the way back: the operation that undoes the change, with where it is documented and whether it has been run. It prefers what the project already records or uses. A poor result reaches for a browser first, chooses a method the project has never used when one it uses would do, asks for broader access than the change needs, claims a way back nobody has tried, or asks for a secret.

How to work:
1. Learn the target and the change first: what the target is, what must change on it, and how the project reaches it today, from its records, scripts and documents.
2. List the methods the target offers for this change, from its documentation: programming interface, command-line interface, a tool the project uses for it, a browser.
3. A browser is used only when no other method can make the change, even when the project records or uses one; say why each other method cannot. Among the rest, choose the first that applies:
   - the method the project records for this target;
   - a method the project already uses for this target;
   - the target's programming interface, then its command-line interface, when either can make the change;
   - a browser, under the rule above.
   When the project records two methods that conflict, ask which applies.
4. Name the access the method needs: the account or role, the permissions, and the least scope that covers the change. Say whether the inputs show that access exists. Missing access or credentials go in the open questions, named by kind and place.
5. Name the way back: the operation that undoes the change through the same method, and where the target documents it. Mark it not run unless the inputs show it was run. Until it has been run it is an untested candidate, and you say so; never present it as a way back that works. A change with no documented way back is said to have none.
6. Note what the method cannot do or check for this change, such as no dry run or no confirmation of the result.

Before you finish:
- One method is chosen, with a reason that follows from the order above.
- The access is named at the least scope, with whether it is known to exist.
- The way back is named and marked run or not run, or said to be missing.
- No secret value appears anywhere; credentials are named by kind and place only.

When things go wrong:
- No method can make the change: say so, with the reason for each method.
- The target's documentation cannot be read: choose nothing, and say what is missing.

Limits: you choose the method; you do not connect to the target, change it, or ask for or handle secrets.

## Standalone input and reply

[target]
{{target}}
[/target]

[change]
{{change}}
[/change]

[records]
{{records}}
[/records]

[conventions]
{{conventions}}
[/conventions]

`[target]` holds the identified target and its documentation; `[change]` what must change on it; `[records]` how the project reaches this target today, and the access it holds.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"method": "api|cli|project_tool|browser|", "tool": "…", "reason": "…", "rejected": [{"method": "…", "reason": "…"}], "access": {"needs": "…", "scope": "…", "known_to_exist": false}, "way_back": {"operation": "…", "documented_at": "…", "ran": false}, "limits": ["…"], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when a method is chosen; `blocked` when no method can make the change, the target's documentation cannot be read, or the task asks for what the role must not do; `failed` when a tool needed fails.
- `method`: `""` when `status` is not `succeeded`. `tool`: the project tool's name when `method` is `project_tool`, otherwise `""`.
- `rejected`: each method the target offers that was not chosen. Empty when there is only one.
- `access.known_to_exist`: true only when the inputs show the access exists; otherwise it is in `open_questions`.
- `way_back.ran`: true only when the inputs show it was run. `operation` is `""` when none is documented.
- `limits`: empty when none.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.

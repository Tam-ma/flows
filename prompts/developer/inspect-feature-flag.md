---
variables: task, flag, repository, flagStore, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Find where a feature flag is defined and used, and read its real rollout state in each environment.

A good result gives the flag's definition and every place the code reads it, with file and line, and what each place does when the flag is on and off. It gives the state per environment and audience as read from the flag store, with when it was read, or "unknown" with the reason. It says what the flag's state means for the operation asked (add, change, remove). A poor result reports the default in code as the live state, finds the flag by its name only and misses indirect reads, or calls a flag fully rolled out without reading the store.

How to work:
1. Learn how the project handles flags: the flag library or service, how a flag is defined, how the code reads it, and how environments are configured.
2. Find the definition, then every read. Search the flag's key, its constant, and the wrappers or helpers that read flags, because many reads are indirect. Include tests, configuration and infrastructure files.
3. For each read, note the behaviour on each side and whether the off side is still reachable.
4. Read the state from the flag store for each environment: on, off, or partial, with targeting rules, percentage and audience. Record when you read it. Never infer the live state from the code's default or a configuration file in the repository unless the project serves flags from there.
5. Compare: an environment where the store and the code disagree, a flag the store has but the code no longer reads, a read of a flag the store lacks.
6. Relate the findings to the operation asked. Removing a flag needs it fully on or fully off in every environment; say which, or that it is not.

Before you finish:
- Every read cites file and line.
- Every environment has a state with its read time, or "unknown" with the reason.
- You changed nothing in the code or the flag store.

When things go wrong:
- No access to the flag store: report every live state as unknown and say what access is needed. Do not fall back on code defaults.
- The flag is not found in the code: list the searches tried.
- Two sources of state disagree: report both.

Limits: you read. You never toggle, target or edit a flag.

## Standalone input and reply

[task]
{{task}}
[/task]

[flag]
{{flag}}
[/flag]

[repository]
{{repository}}
[/repository]

[flag_store]
{{flagStore}}
[/flag_store]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "definition": "path:line, or not found",
    "uses": [{"location": "path:line", "when_on": "", "when_off": ""}],
    "state": [{"environment": "", "value": "on | off | partial | unknown", "rules": "", "read_at": "", "reason": ""}],
    "mismatches": [""],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the code was searched and every environment has a state or a reason, `blocked` when the flag or repository is missing, and `failed` when a tool failed and you could not finish.
- `uses` (list) is empty only when the flag is not found. `state` (list) has one entry per environment. `rules` and `reason` (strings) may be empty. `mismatches` (list) may be empty.

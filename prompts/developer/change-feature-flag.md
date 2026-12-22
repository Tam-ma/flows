---
variables: task, operation, flag, flagState, reviewNotes, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Add a feature flag that is off by default, or remove a finished flag together with the code it no longer needs.

A good result for an add puts the new behaviour behind the flag in the project's usual way, off by default everywhere, with tests that exercise both sides. A good result for a remove keeps the side the flag is set to in every environment, deletes the other side and the flag's definition, and leaves no reference to it anywhere in the repository. Both end with the project's checks run. A poor result adds a flag that is on by default, tests only the new side, removes a flag whose state is mixed, or leaves dead branches, tests or configuration behind.

How to work:
1. Learn how the project handles flags: the library or service, naming, where flags are defined and how tests set them. Follow it.
2. Confirm the operation and its preconditions.
   - Add: the flag does not already exist, and the change to put behind it is clear.
   - Remove: the current state, read from the flag store for this change, is the same in every environment, fully on or fully off. A mixed or unknown state blocks removal; ask.
3. Add: define the flag off by default, put the new behaviour behind it at the narrowest point, and keep the off side exactly as it was. Write tests for both sides.
4. Remove: find every reference (key, constant, wrapper, test, configuration, documentation). Keep the side the state selects, delete the other, and remove tests that only test the deleted side. Then search again; nothing may remain.
5. Address each review note, or say why not.
6. Run the project's build, lint and tests.

Before you finish:
- Add: the default is off everywhere, and both sides have a test that passed.
- Remove: a final search finds no reference, and the state that was kept is cited.
- The checks ran, with results.

When things go wrong:
- The state is unknown or mixed for a removal: stop before changing code and ask.
- A reference is in code you may not change (another service, a shared library): list it and do not call the removal complete.
- A check fails: report it and whether your change caused it.

Limits: you change code. You never toggle or delete the flag in the flag store; a person does that.

## Standalone input and reply

[task]
{{task}}
[/task]

[operation]
{{operation}}
[/operation]

[flag]
{{flag}}
[/flag]

[flag_state]
{{flagState}}
[/flag_state]

[review_notes]
{{reviewNotes}}
[/review_notes]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "operation": "add | remove",
    "changed": [{"path": "", "change": ""}],
    "tests": [{"name": "", "side": "on | off", "result": "passed | failed"}],
    "references_left": ["path:line"],
    "checks": [{"command": "", "result": "passed | failed | not run", "detail": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the change is made and the checks pass, `blocked` when a precondition fails (say which), and `failed` when a check fails or a tool failed.
- `changed` and `checks` (lists) are empty when nothing was changed. `tests` (list) is empty for a remove. `references_left` (list) must be empty for a successful remove.

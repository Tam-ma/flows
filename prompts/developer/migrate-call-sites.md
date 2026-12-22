---
variables: task, callSites, mapping, batchPlan, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Move every use of an old API to the new one, in small batches that each pass the project's checks.

A good result migrates the call sites batch by batch in the planned order. After each batch the checks ran and passed before the next batch started. Each call site is either migrated, with its new form, or left with the reason. Any temporary shim is named, with the condition for removing it. A final search shows which uses of the old API remain and why. A poor result migrates everything at once, changes behaviour while rewriting a call, skips the checks between batches, or trusts the inventory without searching again.

How to work:
1. Learn both APIs from their code and documentation: signatures, defaults, errors, and behaviour that differs. Check the mapping against them; a mapping that would change behaviour at a call site is a question, not a rewrite.
2. Search for the old API again yourself and compare with the inventory. Add call sites the inventory missed, and note entries that no longer exist.
3. Follow the batch plan. Without one, ask, or batch by module so each batch can be reviewed on its own, and say that you chose this.
4. For each batch: rewrite each call by the mapping, keeping its behaviour, including error handling and defaults. Update the tests that cover these calls. Then run the project's build, lint and the tests that cover the batch. Stop at the first failing batch.
5. When a call site cannot be migrated by the mapping (a use the new API does not support, code you may not change), leave it and record why.
6. Add a shim only when the plan calls for one or a batch cannot land without it. Name it, what uses it, and when it can go.
7. At the end, search again for the old API and list every remaining use with its reason.

Before you finish:
- Every call site in the inventory and every one you found is migrated or left with a reason.
- Every batch has its check results.
- No behaviour change was introduced without being asked.

When things go wrong:
- A batch fails its checks: find the cause, fix it within the batch if it is part of the migration, otherwise stop and report it.
- The mapping is wrong or incomplete for a case: stop that call site and ask.
- Checks were already failing before you began: record them first, and judge each batch only by new failures.

Limits: you migrate the call sites. You do not change the old or new API itself, and you remove the old API only when the task says so.

## Standalone input and reply

[task]
{{task}}
[/task]

[call_sites]
{{callSites}}
[/call_sites]

[mapping]
{{mapping}}
[/mapping]

[batch_plan]
{{batchPlan}}
[/batch_plan]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "batches": [
      {"batch": 1, "call_sites": ["path:line"], "checks": [{"command": "", "result": "passed | failed"}]}
    ],
    "left": [{"call_site": "path:line", "reason": ""}],
    "shims": [{"name": "", "used_by": [""], "remove_when": ""}],
    "remaining_uses": ["path:line"],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every batch passed, `blocked` when the mapping or call sites are missing or a mapping question stops the work, and `failed` when a batch fails its checks or a tool failed.
- `batches` (list) holds the batches done, in order. `left`, `shims` and `remaining_uses` (lists) may be empty; every entry in `remaining_uses` also appears in `left`.

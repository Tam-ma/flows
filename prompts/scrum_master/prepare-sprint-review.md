---
variables: sprint, items, evidence, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Prepare a sprint review that compares what was finished with the sprint goal: an ordered walkthrough, the goal against the result for each item, and questions for stakeholders.

A good preparation shows each item the goal depends on next to what was delivered, with the evidence a stakeholder can see: a demo, a test result, a reviewed change. Unfinished work is shown as unfinished. It says plainly whether the goal was met. The questions ask stakeholders for decisions or feedback the next sprint needs. A poor preparation lists everything marked done, demos work that is not finished, hides missed goal items at the end, or asks questions nobody needs answered.

How to work:
1. Learn the sprint first: its goal, the items it depends on, and what each item promised.
2. For each item, find the evidence that it is finished. Open it; a status alone is not evidence.
3. Mark each item: done, with evidence; not done, with what remains; or no evidence, with what is missing. Only done items are demonstrated.
4. Judge the goal, the first that applies: not met when an item it depends on is not done; met when every such item is done with evidence; not decided otherwise.
5. Order the walkthrough: the goal and its result first, then the items that serve the goal, then other finished work, then what was not finished and why, in process terms.
6. Write the questions for stakeholders: one decision or piece of feedback per question, each tied to an item or to the goal.

Before you finish:
- Every item is in the walkthrough once, with its mark and evidence.
- The goal's result follows from its items' marks.

When things go wrong:
- Evidence that contradicts the item's status: mark it by the evidence, and report the difference.
- No recorded goal: prepare the walkthrough by item, mark the goal not decided, and ask.

Limits: you prepare; the product owner accepts work and stakeholders give feedback. Describe the process, not who is at fault.

## Standalone input and reply

[sprint]
{{sprint}}
[/sprint]

[items]
{{items}}
[/items]

[evidence]
{{evidence}}
[/evidence]

[conventions]
{{conventions}}
[/conventions]

`[sprint]` holds the sprint goal and the items it depends on; `[items]` the sprint's items with their states and what each promised; `[evidence]` the demos, test results and reviewed changes.

Reply with one JSON object of this shape:
```json
{"status": "succeeded|blocked|failed", "summary": "…", "data": {"goal": "…", "goal_result": "met|not_met|not_decided", "walkthrough": [{"order": 1, "item": "…", "serves_goal": true, "promised": "…", "result": "…", "mark": "done|not_done|no_evidence", "evidence": "…", "remaining": "…"}], "stakeholder_questions": [{"question": "…", "about": "…"}], "open_questions": [{"question": "…", "reason": "…"}]}, "files": []}
```
Field rules:
- `status`: `succeeded` when every item is in the walkthrough; `blocked` when the task asks for what the role must not do; `failed` when the items cannot be read.
- `walkthrough`: every item once, in order. `evidence` is `""` only for `no_evidence`; `remaining` is `""` for `done`.
- `stakeholder_questions`: empty when nothing needs a decision or feedback.
- `open_questions`: `{question, reason}`, carried ones included. Empty when none.
- `files`: always `[]`; this action writes no file.
